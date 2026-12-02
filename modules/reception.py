"""Front desk: today's appointments, check-in and queue tokens, walk-in registration and the queue display."""
import secrets
import uuid
from datetime import date, datetime

from flask import Blueprint, render_template, redirect, url_for, flash, request
from sqlalchemy import func, or_
from werkzeug.security import generate_password_hash

from auth_utils import role_required, audit, clean, to_int
from models import db, Appointment, Doctor, User, Patient, Role
from services.appointments import on_booked, validate_slot, free_times, consultation_invoice
from services.notify import PLACEHOLDER_EMAIL_DOMAIN, notify

bp = Blueprint('reception', __name__, url_prefix='/reception')

DESK = ('Receptionist', 'Admin')


@bp.route('/')
@role_required(*DESK)
def dashboard():
    today = date.today()
    doctor_id = to_int(request.args.get('doctor'))
    query = Appointment.query.filter(Appointment.appointment_date == today)
    if doctor_id:
        query = query.filter(Appointment.doctor_id == doctor_id)
    appts = query.order_by(Appointment.appointment_time.asc()).all()
    doctors = Doctor.query.join(User).filter(User.is_active == True).order_by(User.first_name).all()
    return render_template('reception/dashboard.html', appts=appts, doctors=doctors, doctor_id=doctor_id,
                           today=today, invoice_for=consultation_invoice)


@bp.route('/appointments/<int:appointment_id>/check-in', methods=['POST'])
@role_required(*DESK)
def check_in(appointment_id):
    appt = Appointment.query.get_or_404(appointment_id)
    if appt.status != 'Booked' or appt.appointment_date != date.today():
        flash('Only today\'s booked appointments can be checked in.', 'warning')
        return redirect(url_for('reception.dashboard'))
    if not appt.queue_number:
        last = db.session.query(func.max(Appointment.queue_number)).filter(
            Appointment.doctor_id == appt.doctor_id, Appointment.appointment_date == appt.appointment_date).scalar()
        appt.queue_number = (last or 0) + 1
    appt.checked_in_at = datetime.utcnow()
    notify(appt.doctor.user, 'Patient checked in',
           f'{appt.patient.full_name} (token {appt.queue_number}) is waiting.', email=False, commit=False)
    audit('UPDATE', 'appointment', appt.id, patient_id=appt.patient_id, detail='Checked in', commit=False)
    db.session.commit()
    flash(f'{appt.patient.full_name} checked in. Token #{appt.queue_number}.', 'success')
    return redirect(url_for('reception.dashboard'))


@bp.route('/appointments/<int:appointment_id>/no-show', methods=['POST'])
@role_required(*DESK)
def no_show(appointment_id):
    appt = Appointment.query.get_or_404(appointment_id)
    if appt.status == 'Booked' and not appt.checked_in_at:
        appt.status = 'No-Show'
        db.session.commit()
        flash('Marked as no-show.', 'info')
    return redirect(url_for('reception.dashboard'))


@bp.route('/walk-in', methods=['GET', 'POST'])
@role_required(*DESK)
def walk_in():
    today = date.today()
    doctors = Doctor.query.join(User).filter(User.is_active == True).order_by(User.first_name).all()
    q = request.args.get('q', '').strip()
    matches = []
    if q:
        like = f'%{q}%'
        matches = Patient.query.join(User).filter(or_(User.phone.ilike(like), User.first_name.ilike(like),
                                                      User.last_name.ilike(like), User.email.ilike(like))).limit(20).all()
    if request.method == 'POST':
        doctor = Doctor.query.get_or_404(to_int(request.form.get('doctor_id'), 0))
        try:
            appt_time = datetime.strptime(request.form.get('appointment_time', ''), '%H:%M').time()
        except ValueError:
            flash('Choose a time.', 'danger')
            return redirect(url_for('reception.walk_in'))
        error = validate_slot(doctor, today, appt_time)
        if error:
            flash(error, 'danger')
            return redirect(url_for('reception.walk_in'))

        patient = Patient.query.get(to_int(request.form.get('patient_id'), 0)) if request.form.get('patient_id') else None
        if not patient:
            first, last = clean(request.form.get('first_name'), 100), clean(request.form.get('last_name'), 100)
            phone = clean(request.form.get('phone'), 15)
            email = (clean(request.form.get('email'), 120) or '').lower()
            if not first or not last or not phone:
                flash('Name and phone are required for a new patient.', 'danger')
                return redirect(url_for('reception.walk_in'))
            if email and User.query.filter(func.lower(User.email) == email).first():
                flash('A patient with that email already exists. Search for them instead.', 'danger')
                return redirect(url_for('reception.walk_in', q=email))
            user = User(email=email or f'walkin-{uuid.uuid4().hex}@{PLACEHOLDER_EMAIL_DOMAIN}',
                        password=generate_password_hash(secrets.token_urlsafe(24)), first_name=first, last_name=last,
                        phone=phone, is_active=bool(email))  # with an email they can set a password via "Forgot password"
            user.roles.append(Role.query.filter_by(name='Patient').first())
            db.session.add(user)
            db.session.flush()
            patient = Patient(user_id=user.id, gender=clean(request.form.get('gender'), 10))
            db.session.add(patient)
            db.session.flush()

        appt = Appointment(patient_id=patient.id, doctor_id=doctor.id, appointment_date=today,
                           appointment_time=appt_time, reason=clean(request.form.get('reason'), 500) or 'Walk-in',
                           status='Booked', booked_by_user_id=None)
        db.session.add(appt)
        db.session.flush()
        inv = on_booked(appt, commit=False)
        last_token = db.session.query(func.max(Appointment.queue_number)).filter(
            Appointment.doctor_id == doctor.id, Appointment.appointment_date == today).scalar()
        appt.queue_number = (last_token or 0) + 1
        appt.checked_in_at = datetime.utcnow()
        audit('CREATE', 'appointment', appt.id, patient_id=patient.id, detail='Walk-in', commit=False)
        db.session.commit()
        flash(f'Walk-in booked for {patient.full_name} at {appt_time:%H:%M}. Token #{appt.queue_number}.', 'success')
        return redirect(url_for('billing.invoice_detail', invoice_id=inv.id))

    times = {d.id: [t.strftime('%H:%M') for t in free_times(d, today)] for d in doctors}
    return render_template('reception/walk_in.html', doctors=doctors, times=times, q=q, matches=matches)


@bp.route('/queue')
@role_required(*DESK, 'Doctor')
def queue_display():
    """Big-screen view for the waiting area (auto-refreshes)."""
    today = date.today()
    rows = []
    for d in Doctor.query.join(User).filter(User.is_active == True).order_by(User.first_name).all():
        waiting = Appointment.query.filter(Appointment.doctor_id == d.id, Appointment.appointment_date == today,
                                           Appointment.status == 'Booked', Appointment.queue_number.isnot(None)) \
            .order_by(Appointment.queue_number).all()
        done = Appointment.query.filter(Appointment.doctor_id == d.id, Appointment.appointment_date == today,
                                        Appointment.status == 'Completed', Appointment.queue_number.isnot(None)) \
            .order_by(Appointment.queue_number.desc()).first()
        if waiting or done:
            rows.append({'doctor': d, 'now': waiting[0] if waiting else None, 'next': waiting[1:4],
                         'last_done': done})
    return render_template('reception/queue.html', rows=rows, now=datetime.now())
