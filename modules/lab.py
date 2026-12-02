"""Diagnostics: test catalogue, orders (by doctors or patients), sample tracking and results."""
from datetime import date, datetime

from flask import Blueprint, render_template, redirect, url_for, flash, request, abort

from auth_utils import role_required, current_patient, family_patient_ids, audit, clean, to_int
from models import db, LabTest, LabOrder, Patient
from services import billing
from services.notify import notify, notify_patient

bp = Blueprint('lab', __name__, url_prefix='/lab')

LAB_STAFF = ('LabTechnician', 'Admin')
FLOW = ['Ordered', 'Sample Collected', 'Processing', 'Completed']


def create_lab_order(patient, test, appointment=None, doctor=None, home_collection=False, address=None,
                     scheduled_date=None, commit=True):
    order = LabOrder(patient_id=patient.id, test_id=test.id, appointment_id=appointment.id if appointment else None,
                     ordered_by_doctor_id=doctor.id if doctor else None, home_collection=home_collection,
                     collection_address=address, scheduled_date=scheduled_date)
    items = [(f'{test.name} ({test.code})', 1, test.price or 0.0)]
    if home_collection:
        items.append(('Home sample collection', 1, 100.0))
    inv = billing.create_invoice(patient, 'lab', items, appointment=appointment, commit=False)
    order.invoice_id = inv.id
    db.session.add(order)
    by = f' by {doctor.full_name}' if doctor else ''
    notify_patient(patient, 'Lab test ordered', f'{test.name} was ordered{by}. Pay online or at the lab counter.',
                   link=url_for('billing.invoice_detail', invoice_id=inv.id), commit=False)
    if commit:
        db.session.commit()
    return order


# --------------------- Patient ---------------------
@bp.route('/tests', methods=['GET', 'POST'])
@role_required('Patient')
def catalog():
    me = current_patient()
    family = [me] + list(me.dependents)
    if request.method == 'POST':
        test = LabTest.query.get_or_404(to_int(request.form.get('test_id'), 0))
        patient_id = to_int(request.form.get('patient_id'), me.id)
        if patient_id not in family_patient_ids(me) or not test.is_active:
            abort(403)
        home = bool(request.form.get('home_collection')) and test.home_collection
        address = clean(request.form.get('address')) or me.user.address
        if home and not address:
            flash('Enter an address for home sample collection.', 'danger')
            return redirect(url_for('lab.catalog'))
        try:
            when = datetime.strptime(request.form.get('scheduled_date', ''), '%Y-%m-%d').date()
        except ValueError:
            when = date.today()
        if when < date.today():
            when = date.today()
        order = create_lab_order(Patient.query.get(patient_id), test, home_collection=home, address=address,
                                 scheduled_date=when)
        flash(f'{test.name} booked for {when:%d %b}.', 'success')
        return redirect(url_for('billing.invoice_detail', invoice_id=order.invoice_id))
    q = request.args.get('q', '').strip()
    query = LabTest.query.filter_by(is_active=True)
    if q:
        query = query.filter(LabTest.name.ilike(f'%{q}%') | LabTest.category.ilike(f'%{q}%') | LabTest.code.ilike(f'%{q}%'))
    tests = query.order_by(LabTest.category, LabTest.name).all()
    orders = LabOrder.query.filter(LabOrder.patient_id.in_(family_patient_ids(me))) \
        .order_by(LabOrder.created_at.desc()).limit(50).all()
    return render_template('lab/catalog.html', tests=tests, family=family, orders=orders, q=q, today=date.today())


# --------------------- Lab staff ---------------------
@bp.route('/orders')
@role_required(*LAB_STAFF)
def staff_orders():
    status = request.args.get('status', 'open')
    query = LabOrder.query
    if status == 'open':
        query = query.filter(LabOrder.status.in_(FLOW[:-1]))
    elif status:
        query = query.filter(LabOrder.status == status)
    orders = query.order_by(LabOrder.created_at.asc() if status == 'open' else LabOrder.created_at.desc()).limit(300).all()
    return render_template('lab/staff_orders.html', orders=orders, status=status, flow=FLOW)


@bp.route('/orders/<int:order_id>', methods=['GET', 'POST'])
@role_required(*LAB_STAFF)
def staff_order(order_id):
    order = LabOrder.query.get_or_404(order_id)
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'advance' and order.status in FLOW[:-2]:
            order.status = FLOW[FLOW.index(order.status) + 1]
            audit('UPDATE', 'lab_order', order.id, patient_id=order.patient_id, detail=order.status, commit=False)
            db.session.commit()
            flash(f'Order #{order.id} is now "{order.status}".', 'success')
        elif action == 'cancel' and order.status != 'Completed':
            order.status = 'Cancelled'
            if order.invoice:
                billing.cancel_invoice(order.invoice, commit=False)
            notify_patient(order.patient, 'Lab test cancelled', f'{order.test.name} was cancelled.', commit=False)
            db.session.commit()
            flash('Order cancelled.', 'info')
        elif action == 'result' and order.status in ('Sample Collected', 'Processing'):
            if order.invoice and order.invoice.status == 'Unpaid':
                flash('Collect payment before releasing results.', 'warning')
                return redirect(request.url)
            flag = request.form.get('result_flag')
            order.result_flag = flag if flag in ('Normal', 'Abnormal', 'Critical') else 'Normal'
            order.result_text = clean(request.form.get('result_text'))
            file = request.files.get('report')
            if file and file.filename:
                from modules.records import save_record
                try:
                    rec = save_record(order.patient_id, 'Lab Report', f'{order.test.name} report',
                                      order.result_text, file, commit=False)
                except ValueError as e:
                    db.session.rollback()
                    flash(str(e), 'danger')
                    return redirect(request.url)
                order.report_record_id = rec.id
            if not order.result_text and not order.report_record_id:
                flash('Enter the result or attach the report.', 'danger')
                return redirect(request.url)
            order.status = 'Completed'
            order.completed_at = datetime.utcnow()
            audit('UPDATE', 'lab_order', order.id, patient_id=order.patient_id, detail='Result released', commit=False)
            notify_patient(order.patient, 'Lab report ready', f'Your {order.test.name} report is ready.',
                           link=url_for('patient_history', member=order.patient_id), sms=True, commit=False)
            if order.ordered_by:
                critical = order.result_flag == 'Critical'
                notify(order.ordered_by.user, ('CRITICAL result: ' if critical else 'Result ready: ') + order.test.name,
                       f'{order.patient.full_name}: {order.result_flag}. {order.result_text or ""}',
                       link=url_for('doctor_view_patient_history', patient_id=order.patient_id),
                       email=critical, sms=critical, commit=False)
            db.session.commit()
            flash('Result released to the patient.', 'success')
        else:
            flash('That action is not allowed for this order.', 'warning')
        return redirect(url_for('lab.staff_order', order_id=order.id))
    return render_template('lab/staff_order.html', order=order, flow=FLOW)


@bp.route('/catalog/manage', methods=['GET', 'POST'])
@role_required(*LAB_STAFF)
def manage_catalog():
    if request.method == 'POST':
        test = LabTest.query.get(to_int(request.form.get('test_id'), 0)) or LabTest()
        code = clean(request.form.get('code'), 20)
        name = clean(request.form.get('name'), 150)
        if not code or not name:
            flash('Code and name are required.', 'danger')
            return redirect(request.url)
        test.code, test.name = code.upper(), name
        test.category = clean(request.form.get('category'), 60)
        test.sample_type = clean(request.form.get('sample_type'), 40)
        test.price = float(request.form.get('price') or 0)
        test.turnaround_hours = to_int(request.form.get('turnaround_hours'), 24)
        test.home_collection = bool(request.form.get('home_collection'))
        test.is_active = bool(request.form.get('is_active'))
        db.session.add(test)
        try:
            db.session.commit()
            flash('Test saved.', 'success')
        except Exception:
            db.session.rollback()
            flash('A test with that code already exists.', 'danger')
        return redirect(request.url)
    return render_template('lab/manage_catalog.html', tests=LabTest.query.order_by(LabTest.category, LabTest.name).all())
