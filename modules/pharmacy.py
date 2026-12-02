"""Pharmacy: order medicines from a prescription, dispensing workflow and inventory."""
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort

from auth_utils import role_required, current_patient, family_patient_ids, audit, clean, to_int, to_float
from models import db, Drug, MedicineOrder, MedicineOrderItem, Treatment
from services import billing
from services.notify import notify_patient

bp = Blueprint('pharmacy', __name__, url_prefix='/pharmacy')

PHARMACY_STAFF = ('Pharmacist', 'Admin')
FLOW = ['Placed', 'Confirmed', 'Packed', 'Out for delivery', 'Delivered']


def suggested_quantity(item):
    """Quantity from the prescription, or a best guess from frequency x duration (e.g. 1-0-1 for 5 days = 10)."""
    if item.quantity:
        return item.quantity
    per_day = 1
    if item.frequency and all(p.strip().isdigit() for p in item.frequency.split('-')):
        per_day = sum(int(p) for p in item.frequency.split('-')) or 1
    return per_day * (item.duration_days or 1)


# --------------------- Patient ---------------------
@bp.route('/order/<int:treatment_id>', methods=['GET', 'POST'])
@role_required('Patient')
def order_from_prescription(treatment_id):
    t = Treatment.query.get_or_404(treatment_id)
    me = current_patient()
    if t.appointment.patient_id not in family_patient_ids(me):
        abort(403)
    orderable = [i for i in t.items if i.drug and i.drug.is_active]
    if request.method == 'POST':
        lines = []
        for item in orderable:
            qty = to_int(request.form.get(f'qty_{item.id}'), 0) or 0
            if qty > 0:
                lines.append((item.drug, min(qty, 500)))
        if not lines:
            flash('Select at least one medicine.', 'danger')
            return redirect(request.url)
        delivery = request.form.get('delivery_type')
        delivery = delivery if delivery in ('Home delivery', 'Pickup') else 'Pickup'
        address = clean(request.form.get('address')) or me.user.address
        if delivery == 'Home delivery' and not address:
            flash('Enter a delivery address.', 'danger')
            return redirect(request.url)
        order = MedicineOrder(patient_id=t.appointment.patient_id, treatment_id=t.id, delivery_type=delivery,
                              delivery_address=address if delivery == 'Home delivery' else None)
        for drug, qty in lines:
            order.items.append(MedicineOrderItem(drug_id=drug.id, quantity=qty, unit_price=drug.price or 0.0))
        items = [(f'{d.name} x {q}', q, d.price or 0.0) for d, q in lines]
        if delivery == 'Home delivery':
            items.append(('Home delivery', 1, 40.0))
        inv = billing.create_invoice(t.appointment.patient, 'pharmacy', items, commit=False)
        order.invoice_id = inv.id
        db.session.add(order)
        db.session.commit()
        flash('Medicine order placed. Pay online now or on delivery / pickup.', 'success')
        return redirect(url_for('billing.invoice_detail', invoice_id=inv.id))
    return render_template('pharmacy/order.html', t=t, orderable=orderable, suggested_quantity=suggested_quantity,
                           me=me)


@bp.route('/my-orders')
@role_required('Patient')
def my_orders():
    orders = MedicineOrder.query.filter(MedicineOrder.patient_id.in_(family_patient_ids(current_patient()))) \
        .order_by(MedicineOrder.created_at.desc()).all()
    return render_template('pharmacy/my_orders.html', orders=orders, flow=FLOW)


# --------------------- Pharmacist ---------------------
@bp.route('/orders')
@role_required(*PHARMACY_STAFF)
def staff_orders():
    status = request.args.get('status', 'open')
    query = MedicineOrder.query
    if status == 'open':
        query = query.filter(MedicineOrder.status.in_(FLOW[:-1]))
    elif status:
        query = query.filter(MedicineOrder.status == status)
    orders = query.order_by(MedicineOrder.created_at.desc()).limit(300).all()
    low_stock = Drug.query.filter(Drug.is_active == True, Drug.stock <= Drug.reorder_level).all()
    return render_template('pharmacy/staff_orders.html', orders=orders, status=status, low_stock=low_stock, flow=FLOW)


@bp.route('/orders/<int:order_id>/status', methods=['POST'])
@role_required(*PHARMACY_STAFF)
def update_status(order_id):
    order = MedicineOrder.query.get_or_404(order_id)
    action = request.form.get('action')
    if action == 'cancel' and order.status not in ('Delivered', 'Cancelled'):
        if order.status != 'Placed':  # stock was taken at confirmation
            for i in order.items:
                i.drug.stock = (i.drug.stock or 0) + i.quantity
        order.status = 'Cancelled'
        if order.invoice:
            billing.cancel_invoice(order.invoice, commit=False)
        notify_patient(order.patient, 'Medicine order cancelled', f'Order #{order.id} was cancelled.', commit=False)
    elif action == 'advance' and order.status in FLOW[:-1]:
        nxt = FLOW[FLOW.index(order.status) + 1]
        if order.delivery_type == 'Pickup' and nxt == 'Out for delivery':
            nxt = 'Delivered'
        if nxt == 'Confirmed':
            short = [i.drug.name for i in order.items if (i.drug.stock or 0) < i.quantity]
            if short:
                flash('Not enough stock for: ' + ', '.join(short), 'danger')
                return redirect(url_for('pharmacy.staff_orders'))
            for i in order.items:
                i.drug.stock -= i.quantity
        if nxt == 'Delivered' and order.invoice and order.invoice.status == 'Unpaid':
            flash('Collect payment (mark the invoice paid) before completing the order.', 'warning')
            return redirect(url_for('pharmacy.staff_orders'))
        order.status = nxt
        notify_patient(order.patient, f'Medicine order {nxt.lower()}', f'Order #{order.id} is now "{nxt}".',
                       link=url_for('pharmacy.my_orders'), sms=nxt in ('Out for delivery', 'Delivered'), commit=False)
    else:
        flash('That action is not allowed for this order.', 'warning')
        return redirect(url_for('pharmacy.staff_orders'))
    audit('UPDATE', 'medicine_order', order.id, patient_id=order.patient_id, detail=order.status, commit=False)
    db.session.commit()
    flash(f'Order #{order.id}: {order.status}.', 'success')
    return redirect(url_for('pharmacy.staff_orders'))


@bp.route('/inventory', methods=['GET', 'POST'])
@role_required(*PHARMACY_STAFF)
def inventory():
    if request.method == 'POST':
        drug = Drug.query.get(to_int(request.form.get('drug_id'), 0))
        if request.form.get('action') == 'restock' and drug:
            qty = to_int(request.form.get('quantity'), 0) or 0
            if qty <= 0:
                flash('Enter a positive quantity.', 'danger')
            else:
                drug.stock = (drug.stock or 0) + qty
                db.session.commit()
                flash(f'Added {qty} units of {drug.name}.', 'success')
            return redirect(url_for('pharmacy.inventory'))
        drug = drug or Drug()
        name, generic = clean(request.form.get('name'), 120), clean(request.form.get('generic_name'), 120)
        if not name or not generic:
            flash('Name and generic name are required.', 'danger')
            return redirect(url_for('pharmacy.inventory'))
        drug.name, drug.generic_name = name, generic.lower()
        drug.form = clean(request.form.get('form'), 40)
        drug.strength = clean(request.form.get('strength'), 40)
        drug.price = to_float(request.form.get('price'))
        drug.stock = to_int(request.form.get('stock'), drug.stock or 0)
        drug.reorder_level = to_int(request.form.get('reorder_level'), 20)
        drug.is_active = bool(request.form.get('is_active'))
        db.session.add(drug)
        try:
            db.session.commit()
            flash('Medicine saved.', 'success')
        except Exception:
            db.session.rollback()
            flash('A medicine with that name already exists.', 'danger')
        return redirect(url_for('pharmacy.inventory'))
    q = request.args.get('q', '').strip()
    query = Drug.query
    if q:
        query = query.filter(Drug.name.ilike(f'%{q}%') | Drug.generic_name.ilike(f'%{q}%'))
    return render_template('pharmacy/inventory.html', drugs=query.order_by(Drug.name).all(), q=q)
