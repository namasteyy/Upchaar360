"""Invoices and payments: online (Razorpay / demo), at the desk, refunds and PDF receipts."""
import json
import os

from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, jsonify, make_response
from flask_login import current_user, login_required

from auth_utils import role_required, current_patient, family_patient_ids, audit
from models import db, Invoice, Payment, Patient
from services import billing
from services.notify import notify_patient
from services.pdf import invoice_pdf

bp = Blueprint('billing', __name__, url_prefix='/billing')

STAFF_BILLING_ROLES = ('Admin', 'Receptionist')


def _can_view(inv):
    if any(current_user.has_role(r) for r in STAFF_BILLING_ROLES + ('Pharmacist', 'LabTechnician')):
        return True
    if current_user.has_role('Patient'):
        return inv.patient_id in family_patient_ids(current_patient())
    return False


def _get_invoice(invoice_id):
    inv = Invoice.query.get_or_404(invoice_id)
    if not _can_view(inv):
        abort(403)
    return inv


def _after_payment(inv):
    notify_patient(inv.patient, 'Payment received',
                   f'We received Rs. {inv.total:.2f} for invoice {inv.number}. Thank you!',
                   link=url_for('billing.invoice_detail', invoice_id=inv.id), commit=False)
    db.session.commit()


@bp.route('/invoices')
@login_required
def invoices():
    status = request.args.get('status', '')
    if any(current_user.has_role(r) for r in STAFF_BILLING_ROLES):
        query = Invoice.query
        q = request.args.get('q', '').strip()
        if q:
            query = query.join(Patient).filter(Invoice.number.ilike(f'%{q}%') | (Patient.id == (int(q) if q.isdigit() else -1)))
        staff_view = True
    elif current_user.has_role('Patient'):
        query = Invoice.query.filter(Invoice.patient_id.in_(family_patient_ids(current_patient())))
        staff_view = False
    else:
        abort(403)
    if status:
        query = query.filter(Invoice.status == status)
    items = query.order_by(Invoice.created_at.desc()).limit(300).all()
    return render_template('billing/invoices.html', invoices=items, staff_view=staff_view, status=status)


@bp.route('/invoices/<int:invoice_id>')
@login_required
def invoice_detail(invoice_id):
    inv = _get_invoice(invoice_id)
    return render_template('billing/invoice_detail.html', inv=inv, paid=billing.amount_paid(inv),
                           razorpay_enabled=billing.razorpay_enabled(),
                           demo_enabled=billing.demo_payments_enabled(),
                           razorpay_key=os.environ.get('RAZORPAY_KEY_ID', ''),
                           is_staff=any(current_user.has_role(r) for r in STAFF_BILLING_ROLES))


@bp.route('/invoices/<int:invoice_id>/pdf')
@login_required
def invoice_download(invoice_id):
    inv = _get_invoice(invoice_id)
    resp = make_response(invoice_pdf(inv, billing.amount_paid(inv)))
    resp.headers['Content-Type'] = 'application/pdf'
    resp.headers['Content-Disposition'] = f'inline; filename={inv.number}.pdf'
    return resp


# --------------------- Demo gateway (local development / demos) ---------------------
@bp.route('/invoices/<int:invoice_id>/pay/demo', methods=['POST'])
@login_required
def pay_demo(invoice_id):
    inv = _get_invoice(invoice_id)
    if not billing.demo_payments_enabled():
        abort(404)
    if inv.status != 'Unpaid':
        flash('This invoice is not awaiting payment.', 'info')
        return redirect(url_for('billing.invoice_detail', invoice_id=inv.id))
    outcome = request.form.get('outcome', 'success')
    if outcome != 'success':
        db.session.add(Payment(invoice_id=inv.id, provider='demo', amount=inv.total, status='Failed'))
        db.session.commit()
        flash('Payment failed (simulated). You can try again.', 'danger')
        return redirect(url_for('billing.invoice_detail', invoice_id=inv.id))
    billing.mark_paid(inv, 'demo', amount=inv.total, provider_payment_id=f'demo_{inv.id}_{os.urandom(4).hex()}',
                      commit=False)
    _after_payment(inv)
    flash('Payment successful (demo gateway).', 'success')
    return redirect(url_for('billing.invoice_detail', invoice_id=inv.id))


# --------------------- Razorpay ---------------------
@bp.route('/invoices/<int:invoice_id>/razorpay/order', methods=['POST'])
@login_required
def razorpay_order(invoice_id):
    inv = _get_invoice(invoice_id)
    if not billing.razorpay_enabled():
        abort(404)
    if inv.status != 'Unpaid':
        return jsonify({'error': 'Invoice is not awaiting payment'}), 409
    try:
        order = billing.razorpay_create_order(inv)
    except Exception:
        return jsonify({'error': 'Could not reach the payment gateway. Please try again.'}), 502
    return jsonify({'order_id': order['id'], 'amount': order['amount'], 'currency': order['currency']})


@bp.route('/invoices/<int:invoice_id>/razorpay/verify', methods=['POST'])
@login_required
def razorpay_verify(invoice_id):
    inv = _get_invoice(invoice_id)
    order_id = request.form.get('razorpay_order_id')
    payment_id = request.form.get('razorpay_payment_id')
    signature = request.form.get('razorpay_signature')
    payment = Payment.query.filter_by(invoice_id=inv.id, provider_order_id=order_id).first()
    if not payment or not billing.razorpay_verify_signature(order_id, payment_id, signature):
        flash('Payment could not be verified. If money was deducted it will be reconciled automatically.', 'danger')
        return redirect(url_for('billing.invoice_detail', invoice_id=inv.id))
    if inv.status == 'Unpaid':
        billing.mark_paid(inv, 'razorpay', amount=payment.amount, provider_payment_id=payment_id,
                          provider_order_id=order_id, commit=False)
        _after_payment(inv)
    flash('Payment successful.', 'success')
    return redirect(url_for('billing.invoice_detail', invoice_id=inv.id))


@bp.route('/webhooks/razorpay', methods=['POST'])
def razorpay_webhook():
    """Server-to-server confirmation; covers users who close the browser after paying."""
    body = request.get_data()
    if not billing.razorpay_verify_webhook(body, request.headers.get('X-Razorpay-Signature')):
        abort(400)
    event = json.loads(body.decode() or '{}')
    if event.get('event') in ('payment.captured', 'order.paid'):
        entity = event.get('payload', {}).get('payment', {}).get('entity', {})
        payment = Payment.query.filter_by(provider_order_id=entity.get('order_id')).first()
        if payment and payment.invoice.status == 'Unpaid':
            billing.mark_paid(payment.invoice, 'razorpay', amount=entity.get('amount', 0) / 100.0,
                              provider_payment_id=entity.get('id'), provider_order_id=entity.get('order_id'),
                              commit=False)
            _after_payment(payment.invoice)
    return jsonify({'ok': True})


# --------------------- Desk payments & refunds (staff) ---------------------
@bp.route('/invoices/<int:invoice_id>/pay/desk', methods=['POST'])
@role_required(*STAFF_BILLING_ROLES)
def pay_desk(invoice_id):
    inv = Invoice.query.get_or_404(invoice_id)
    if inv.status != 'Unpaid':
        flash('This invoice is not awaiting payment.', 'info')
    else:
        method = request.form.get('method', 'cash')
        method = method if method in ('cash', 'card-desk', 'upi-desk') else 'cash'
        billing.mark_paid(inv, method, amount=inv.total, commit=False)
        audit('UPDATE', 'invoice', inv.id, patient_id=inv.patient_id, detail=f'Paid at desk ({method})', commit=False)
        _after_payment(inv)
        flash(f'Invoice {inv.number} marked as paid ({method}).', 'success')
    return redirect(request.referrer or url_for('billing.invoice_detail', invoice_id=inv.id))


@bp.route('/invoices/<int:invoice_id>/refund', methods=['POST'])
@role_required('Admin')
def refund(invoice_id):
    inv = Invoice.query.get_or_404(invoice_id)
    result = billing.cancel_invoice(inv, commit=False)
    audit('UPDATE', 'invoice', inv.id, patient_id=inv.patient_id, detail=f'Admin {result or "no-op"}', commit=False)
    db.session.commit()
    flash(f'Invoice {inv.number}: {result or "nothing to refund"}.', 'info')
    return redirect(url_for('billing.invoice_detail', invoice_id=inv.id))
