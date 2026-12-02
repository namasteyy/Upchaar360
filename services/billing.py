"""Invoices, health-plan discounts and payment gateways.

Gateways:
  * Razorpay  - used when RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET are set
                (optional RAZORPAY_WEBHOOK_SECRET for the /billing/webhooks/razorpay endpoint)
  * Demo      - a simulated gateway for local development and demos. Disabled in production
                unless ALLOW_DEMO_PAYMENTS=1, so nobody can mark a real invoice as paid for free.
  * Desk      - cash / card at the hospital, recorded by reception or admin.
"""
import base64
import hashlib
import hmac
import json
import os
import urllib.request
from datetime import datetime

from models import db, Invoice, InvoiceItem, Payment

RAZORPAY_API = 'https://api.razorpay.com/v1'


# --------------------- Invoices ---------------------
def plan_discount_percent(patient, kind):
    # Family members use the guardian's plan when they have none of their own
    for p in (patient, patient.guardian if patient.guardian_patient_id else None):
        if p and p.health_plan and p.plan_verified and p.health_plan.is_active and p.health_plan.covers_kind(kind):
            return p.health_plan.discount_percent or 0.0
    return 0.0


def create_invoice(patient, kind, items, appointment=None, notes=None, commit=True):
    """items: list of (description, quantity, unit_price)."""
    inv = Invoice(patient_id=patient.id, kind=kind, appointment_id=appointment.id if appointment else None,
                  notes=notes)
    db.session.add(inv)
    for desc, qty, price in items:
        inv.items.append(InvoiceItem(description=desc[:255], quantity=qty, unit_price=round(price, 2),
                                     amount=round(qty * price, 2)))
    recalc(inv, patient)
    db.session.flush()
    inv.number = f'INV-{datetime.utcnow():%Y%m}-{inv.id:05d}'
    if inv.total <= 0:
        inv.status = 'Paid'
        inv.paid_at = datetime.utcnow()
    if commit:
        db.session.commit()
    return inv


def recalc(inv, patient):
    inv.subtotal = round(sum(i.amount for i in inv.items), 2)
    pct = plan_discount_percent(patient, inv.kind)
    inv.discount = round(inv.subtotal * pct / 100.0, 2)
    inv.tax = 0.0  # healthcare services are GST-exempt in India; medicine MRP is tax-inclusive
    inv.total = round(inv.subtotal - inv.discount + inv.tax, 2)


def amount_paid(inv):
    return round(sum(p.amount for p in inv.payments if p.status == 'Captured'), 2)


def mark_paid(inv, provider, amount=None, provider_payment_id=None, provider_order_id=None, commit=True):
    """Idempotent: a provider_payment_id is recorded only once."""
    if provider_payment_id and Payment.query.filter_by(provider_payment_id=provider_payment_id).first():
        return inv
    payment = None
    if provider_order_id:
        payment = Payment.query.filter_by(invoice_id=inv.id, provider_order_id=provider_order_id).first()
    if not payment:
        payment = Payment(invoice_id=inv.id, provider=provider, provider_order_id=provider_order_id,
                          amount=amount if amount is not None else inv.total)
        db.session.add(payment)
    payment.status = 'Captured'
    payment.provider_payment_id = provider_payment_id
    if amount is not None:
        payment.amount = amount
    inv.status = 'Paid'
    inv.paid_at = datetime.utcnow()
    if commit:
        db.session.commit()
    return inv


def cancel_invoice(inv, commit=True):
    """Void an unpaid invoice, or refund a paid one. Returns 'void', 'refunded' or None."""
    if not inv or inv.status in ('Void', 'Refunded'):
        return None
    result = None
    if inv.status == 'Unpaid':
        inv.status = 'Void'
        result = 'void'
    elif inv.status == 'Paid':
        for p in inv.payments:
            if p.status != 'Captured':
                continue
            if p.provider == 'razorpay' and p.provider_payment_id and razorpay_enabled():
                razorpay_refund(p.provider_payment_id, p.amount)
            p.status = 'Refunded'
        inv.status = 'Refunded'
        result = 'refunded'
    if commit:
        db.session.commit()
    return result


# --------------------- Gateways ---------------------
def is_production():
    return bool(os.environ.get('VERCEL') or os.environ.get('DATABASE_URL')
                or os.environ.get('FLASK_ENV') == 'production')


def razorpay_enabled():
    return bool(os.environ.get('RAZORPAY_KEY_ID') and os.environ.get('RAZORPAY_KEY_SECRET'))


def demo_payments_enabled():
    return not razorpay_enabled() and (not is_production() or os.environ.get('ALLOW_DEMO_PAYMENTS') == '1')


def online_payments_available():
    return razorpay_enabled() or demo_payments_enabled()


def _razorpay_request(method, path, payload=None):
    key, secret = os.environ['RAZORPAY_KEY_ID'], os.environ['RAZORPAY_KEY_SECRET']
    auth = base64.b64encode(f'{key}:{secret}'.encode()).decode()
    req = urllib.request.Request(f'{RAZORPAY_API}{path}', method=method,
                                 data=json.dumps(payload).encode() if payload is not None else None,
                                 headers={'Authorization': f'Basic {auth}', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())


def razorpay_create_order(inv):
    data = _razorpay_request('POST', '/orders', {
        'amount': int(round(inv.total * 100)), 'currency': 'INR', 'receipt': inv.number,
        'notes': {'invoice_id': str(inv.id)},
    })
    db.session.add(Payment(invoice_id=inv.id, provider='razorpay', provider_order_id=data['id'],
                           amount=inv.total, status='Created'))
    db.session.commit()
    return data


def razorpay_verify_signature(order_id, payment_id, signature):
    secret = os.environ.get('RAZORPAY_KEY_SECRET', '')
    expected = hmac.new(secret.encode(), f'{order_id}|{payment_id}'.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or '')


def razorpay_verify_webhook(body_bytes, signature):
    secret = os.environ.get('RAZORPAY_WEBHOOK_SECRET')
    if not secret:
        return False
    expected = hmac.new(secret.encode(), body_bytes, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or '')


def razorpay_refund(payment_id, amount):
    try:
        return _razorpay_request('POST', f'/payments/{payment_id}/refund', {'amount': int(round(amount * 100))})
    except Exception:
        # Refund is marked locally; the finance team reconciles failures from the Razorpay dashboard.
        return None
