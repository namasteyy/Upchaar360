"""Side effects of appointment lifecycle events: invoices, video rooms and notifications."""
import os
import secrets
from datetime import datetime, timedelta

from flask import url_for

from models import db, Invoice
from services import billing
from services.notify import notify, notify_patient

JOIN_EARLY_MINUTES = 15
JOIN_LATE_MINUTES = 60


def new_meeting_link():
    base = os.environ.get('VIDEO_BASE_URL', 'https://meet.jit.si').rstrip('/')
    return f'{base}/hospitalplus-{secrets.token_urlsafe(12)}'


def appointment_start(appt):
    return datetime.combine(appt.appointment_date, appt.appointment_time)


def join_window(appt):
    start = appointment_start(appt)
    return start - timedelta(minutes=JOIN_EARLY_MINUTES), start + timedelta(minutes=JOIN_LATE_MINUTES)


def can_join_now(appt, now=None):
    now = now or datetime.now()
    opens, closes = join_window(appt)
    return appt.is_online and appt.status == 'Booked' and opens <= now <= closes


def consultation_invoice(appt):
    return appt.invoices.filter_by(kind='consultation').order_by(Invoice.id.desc()).first()


def on_booked(appt, commit=True):
    doctor, patient = appt.doctor, appt.patient
    if appt.is_online and not appt.meeting_link:
        appt.meeting_link = new_meeting_link()
    fee = doctor.consultation_fee or 0.0
    label = 'Video consultation' if appt.is_online else 'OPD consultation'
    inv = billing.create_invoice(patient, 'consultation',
                                 [(f'{label} - {doctor.full_name} on {appt.appointment_date}', 1, fee)],
                                 appointment=appt, commit=False)
    when = f'{appt.appointment_date:%a %d %b} at {appt.appointment_time:%H:%M}'
    notify_patient(patient, 'Appointment booked',
                   f'{label} with {doctor.full_name} on {when}.'
                   + (' Join from your dashboard 15 minutes before the start.' if appt.is_online else ''),
                   link=url_for('patient_dashboard'), sms=True, commit=False)
    notify(doctor.user, 'New appointment',
           f'{patient.full_name} booked a {label.lower()} on {when}.',
           link=url_for('doctor_dashboard'), email=False, commit=False)
    if commit:
        db.session.commit()
    return inv


def on_cancelled(appt, cancelled_by='patient', commit=True):
    inv = consultation_invoice(appt)
    outcome = billing.cancel_invoice(inv, commit=False) if inv else None
    when = f'{appt.appointment_date:%a %d %b} at {appt.appointment_time:%H:%M}'
    body = f'Your appointment with {appt.doctor.full_name} on {when} was cancelled.'
    if outcome == 'refunded':
        body += ' A full refund has been issued to the original payment method.'
    notify_patient(appt.patient, 'Appointment cancelled', body, link=url_for('patient_dashboard'),
                   sms=True, commit=False)
    if cancelled_by != 'doctor':
        notify(appt.doctor.user, 'Appointment cancelled',
               f'{appt.patient.full_name} cancelled the appointment on {when}.', email=False, commit=False)
    if commit:
        db.session.commit()
    return outcome


def on_rescheduled(appt, commit=True):
    when = f'{appt.appointment_date:%a %d %b} at {appt.appointment_time:%H:%M}'
    notify_patient(appt.patient, 'Appointment rescheduled',
                   f'Your appointment with {appt.doctor.full_name} is now on {when}.',
                   link=url_for('patient_dashboard'), sms=True, commit=False)
    notify(appt.doctor.user, 'Appointment rescheduled',
           f'{appt.patient.full_name} moved their appointment to {when}.', email=False, commit=False)
    if commit:
        db.session.commit()


def on_completed(appt, commit=True):
    notify_patient(appt.patient, 'Your prescription is ready',
                   f'{appt.doctor.full_name} has added your visit summary. Download the prescription '
                   'or order medicines from your history page, and rate your visit.',
                   link=url_for('patient_history'), commit=False)
    if commit:
        db.session.commit()


def validate_slot(doctor, appt_date, appt_time, exclude_id=None):
    """Return an error message if the slot cannot be booked, else None."""
    from models import Appointment, DoctorAvailability
    if not doctor.user.is_active:
        return 'This doctor is not accepting appointments.'
    if datetime.combine(appt_date, appt_time) < datetime.now() - timedelta(minutes=1):
        return 'That time has already passed.'
    avail = DoctorAvailability.query.filter_by(doctor_id=doctor.id, date=appt_date, is_available=True).first()
    if not avail or not (avail.start_time <= appt_time <= avail.end_time):
        return 'The doctor is not available at that time.'
    q = Appointment.query.filter(Appointment.doctor_id == doctor.id, Appointment.appointment_date == appt_date,
                                 Appointment.appointment_time == appt_time,
                                 Appointment.status.notin_(('Cancelled', 'No-Show')))
    if exclude_id:
        q = q.filter(Appointment.id != exclude_id)
    if q.first():
        return 'That time slot is already booked.'
    return None


def free_times(doctor, appt_date, step_minutes=30):
    """Open slot start times for a doctor on a date."""
    from models import Appointment, DoctorAvailability
    avail = DoctorAvailability.query.filter_by(doctor_id=doctor.id, date=appt_date, is_available=True).first()
    if not avail:
        return []
    taken = {a.appointment_time for a in Appointment.query.filter(
        Appointment.doctor_id == doctor.id, Appointment.appointment_date == appt_date,
        Appointment.status.notin_(('Cancelled', 'No-Show'))).all()}
    times, cur = [], datetime.combine(appt_date, avail.start_time)
    end = datetime.combine(appt_date, avail.end_time)
    now = datetime.now()
    while cur <= end:
        if cur.time() not in taken and cur >= now:
            times.append(cur.time())
        cur += timedelta(minutes=step_minutes)
    return times
