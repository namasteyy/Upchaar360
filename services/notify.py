"""Notifications: in-app (always), email (when SMTP is configured) and SMS (when a webhook is configured).

Environment variables:
  MAIL_SERVER, MAIL_PORT (587), MAIL_USERNAME, MAIL_PASSWORD, MAIL_USE_TLS (1), MAIL_FROM
  SMS_WEBHOOK_URL  - optional; receives POST JSON {"to": phone, "message": text}
"""
import json
import logging
import os
import smtplib
import urllib.request
from email.message import EmailMessage

from flask import current_app, has_request_context, request

from models import db, Notification

log = logging.getLogger(__name__)

PLACEHOLDER_EMAIL_DOMAIN = 'members.invalid'


def mail_configured():
    return bool(os.environ.get('MAIL_SERVER'))


def absolute_link(link):
    if not link or link.startswith('http'):
        return link
    base = os.environ.get('APP_BASE_URL')
    if not base and has_request_context():
        base = request.host_url.rstrip('/')
    return f'{base}{link}' if base else link


def send_email(to, subject, body):
    """Send a plain-text email. Returns True on success; never raises."""
    if not to or to.endswith('@' + PLACEHOLDER_EMAIL_DOMAIN):
        return False
    if current_app.config.get('TESTING'):
        current_app.config.setdefault('OUTBOX', []).append({'to': to, 'subject': subject, 'body': body})
        return True
    if not mail_configured():
        log.info('Email (not sent, MAIL_SERVER unset) to=%s subject=%s', to, subject)
        return False
    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = os.environ.get('MAIL_FROM') or os.environ.get('MAIL_USERNAME') or 'no-reply@hospital.local'
    msg['To'] = to
    msg.set_content(body)
    try:
        with smtplib.SMTP(os.environ['MAIL_SERVER'], int(os.environ.get('MAIL_PORT', 587)), timeout=10) as smtp:
            if os.environ.get('MAIL_USE_TLS', '1') == '1':
                smtp.starttls()
            if os.environ.get('MAIL_USERNAME'):
                smtp.login(os.environ['MAIL_USERNAME'], os.environ.get('MAIL_PASSWORD', ''))
            smtp.send_message(msg)
        return True
    except Exception:
        log.exception('Email send failed to %s', to)
        return False


def send_sms(phone, message):
    url = os.environ.get('SMS_WEBHOOK_URL')
    if not url or not phone:
        return False
    try:
        req = urllib.request.Request(url, data=json.dumps({'to': phone, 'message': message}).encode(),
                                     headers={'Content-Type': 'application/json'}, method='POST')
        urllib.request.urlopen(req, timeout=5).close()
        return True
    except Exception:
        log.exception('SMS send failed to %s', phone)
        return False


def notify(user, title, body='', link=None, email=True, sms=False, commit=True):
    """Create an in-app notification and optionally email / SMS the user."""
    if user is None:
        return None
    n = Notification(user_id=user.id, title=title[:150], body=body, link=link)
    db.session.add(n)
    if email:
        text = body + (f'\n\nOpen: {absolute_link(link)}' if link else '') + '\n\n- Upchaar360'
        n.email_sent = send_email(user.email, f'Upchaar360 | {title}', text)
    if sms:
        send_sms(user.phone, f'Upchaar360: {title}. {body}'[:300])
    if commit:
        db.session.commit()
    return n


def notify_patient(patient, title, body='', link=None, **kwargs):
    """Family members have no login, so their guardian receives the message."""
    target = patient.guardian if patient.guardian_patient_id else patient
    if patient.guardian_patient_id:
        title = f'{title} ({patient.user.first_name})'
    return notify(target.user, title, body, link, **kwargs)
