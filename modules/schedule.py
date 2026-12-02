"""Recurring weekly schedules that generate day-by-day availability."""
from datetime import date, datetime, timedelta

from flask import Blueprint, render_template, redirect, url_for, flash, request

from auth_utils import role_required, current_doctor, to_int
from models import db, ScheduleTemplate, DoctorAvailability

bp = Blueprint('schedule', __name__, url_prefix='/doctor/schedule')

WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


def generate_from_templates(doctor, weeks=4, start=None, commit=True):
    """Create availability for dates that have none yet. Leave/blocked days a doctor edited are kept."""
    start = start or date.today()
    templates = {t.weekday: t for t in ScheduleTemplate.query.filter_by(doctor_id=doctor.id, is_active=True).all()}
    if not templates:
        return 0
    existing = {a.date for a in DoctorAvailability.query.filter(
        DoctorAvailability.doctor_id == doctor.id, DoctorAvailability.date >= start,
        DoctorAvailability.date < start + timedelta(weeks=weeks)).all()}
    created = 0
    for offset in range(weeks * 7):
        day = start + timedelta(days=offset)
        t = templates.get(day.weekday())
        if t and day not in existing:
            db.session.add(DoctorAvailability(doctor_id=doctor.id, date=day, day_of_week=WEEKDAYS[day.weekday()],
                                              start_time=t.start_time, end_time=t.end_time, is_available=True,
                                              is_recurring=True))
            created += 1
    if commit:
        db.session.commit()
    return created


@bp.route('/', methods=['GET', 'POST'])
@role_required('Doctor')
def weekly():
    doctor = current_doctor()
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'save':
            for wd in range(7):
                t = ScheduleTemplate.query.filter_by(doctor_id=doctor.id, weekday=wd).first()
                enabled = bool(request.form.get(f'on_{wd}'))
                try:
                    st = datetime.strptime(request.form.get(f'start_{wd}', ''), '%H:%M').time()
                    et = datetime.strptime(request.form.get(f'end_{wd}', ''), '%H:%M').time()
                except ValueError:
                    st = et = None
                if enabled and (not st or not et or st >= et):
                    flash(f'{WEEKDAYS[wd]}: end time must be after start time.', 'danger')
                    return redirect(url_for('schedule.weekly'))
                if not t and enabled:
                    t = ScheduleTemplate(doctor_id=doctor.id, weekday=wd, start_time=st, end_time=et)
                    db.session.add(t)
                if t:
                    t.is_active = enabled
                    if enabled:
                        t.start_time, t.end_time = st, et
            db.session.commit()
            flash('Weekly schedule saved.', 'success')
        elif action == 'generate':
            weeks = min(max(to_int(request.form.get('weeks'), 4), 1), 12)
            n = generate_from_templates(doctor, weeks=weeks)
            flash(f'Created availability for {n} day(s) over the next {weeks} week(s).', 'success')
        elif action == 'leave':
            try:
                start = datetime.strptime(request.form.get('leave_from', ''), '%Y-%m-%d').date()
                end = datetime.strptime(request.form.get('leave_to', ''), '%Y-%m-%d').date()
            except ValueError:
                flash('Choose leave dates.', 'danger')
                return redirect(url_for('schedule.weekly'))
            if end < start or (end - start).days > 60:
                flash('Leave must be 60 days or less, and end on or after the start date.', 'danger')
                return redirect(url_for('schedule.weekly'))
            day = start
            while day <= end:
                slot = DoctorAvailability.query.filter_by(doctor_id=doctor.id, date=day).first()
                if not slot:
                    from datetime import time
                    slot = DoctorAvailability(doctor_id=doctor.id, date=day, day_of_week=WEEKDAYS[day.weekday()],
                                              start_time=time(9, 0), end_time=time(17, 0))
                    db.session.add(slot)
                slot.is_available = False
                day += timedelta(days=1)
            db.session.commit()
            flash(f'Marked unavailable from {start:%d %b} to {end:%d %b}. Existing bookings are not cancelled automatically.',
                  'info')
        return redirect(url_for('schedule.weekly'))
    templates = {t.weekday: t for t in ScheduleTemplate.query.filter_by(doctor_id=doctor.id).all()}
    return render_template('doctor/weekly_schedule.html', templates=templates, weekdays=WEEKDAYS)
