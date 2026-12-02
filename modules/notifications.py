"""In-app notifications and scheduled reminders.

Reminders run either as a CLI command (`flask send-reminders`) or through
GET /tasks/reminders with an `Authorization: Bearer <CRON_SECRET>` header, e.g. from a Vercel Cron job.
"""
import hmac
import os
from datetime import date, datetime, timedelta

import click
from flask import Blueprint, render_template, redirect, url_for, request, abort, jsonify
from flask_login import current_user, login_required

from models import db, Notification, Appointment, Treatment, Doctor, DoctorAvailability, ScheduleTemplate
from services.notify import notify_patient

bp = Blueprint('notifications', __name__)


@bp.route('/notifications')
@login_required
def index():
    items = Notification.query.filter_by(user_id=current_user.id).order_by(Notification.created_at.desc()).limit(100).all()
    return render_template('notifications/index.html', notifications=items)


@bp.route('/notifications/<int:notification_id>/open')
@login_required
def open_notification(notification_id):
    n = Notification.query.get_or_404(notification_id)
    if n.user_id != current_user.id:
        abort(404)
    n.is_read = True
    db.session.commit()
    link = n.link or url_for('notifications.index')
    return redirect(link if link.startswith('/') and not link.startswith('//') else url_for('notifications.index'))


@bp.route('/notifications/read-all', methods=['POST'])
@login_required
def read_all():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({'is_read': True})
    db.session.commit()
    return redirect(url_for('notifications.index'))


# --------------------- Reminders ---------------------
def send_reminders(today=None):
    """Remind patients about tomorrow's appointments and follow-ups; top up doctor schedules."""
    today = today or date.today()
    tomorrow = today + timedelta(days=1)
    sent = 0
    appts = Appointment.query.filter_by(appointment_date=tomorrow, status='Booked').all()
    for a in appts:
        kind = 'video consultation' if a.is_online else 'appointment'
        notify_patient(a.patient, 'Reminder: appointment tomorrow',
                       f'Your {kind} with {a.doctor.full_name} is tomorrow at {a.appointment_time:%H:%M}.',
                       link='/patient/dashboard', sms=True, commit=False)
        sent += 1
    followups = Treatment.query.filter_by(follow_up_required=True, follow_up_date=tomorrow).all()
    for t in followups:
        notify_patient(t.appointment.patient, 'Follow-up due tomorrow',
                       f'{t.appointment.doctor.full_name} asked to see you again tomorrow. Book a slot if you have not yet.',
                       link=f'/patient/book/{t.appointment.doctor_id}', sms=True, commit=False)
        sent += 1
    from modules.schedule import generate_from_templates
    generated = sum(generate_from_templates(d, weeks=2, commit=False) for d in
                    Doctor.query.join(ScheduleTemplate).distinct().all())
    db.session.commit()
    return {'reminders_sent': sent, 'availability_days_generated': generated}


@bp.route('/tasks/reminders')
def reminders_task():
    secret = os.environ.get('CRON_SECRET')
    supplied = request.headers.get('Authorization', '').removeprefix('Bearer ').strip()
    if not secret or not hmac.compare_digest(supplied.encode(), secret.encode()):
        abort(404)
    return jsonify(send_reminders())


def register_cli(app):
    @app.cli.command('send-reminders')
    def send_reminders_command():
        """Send appointment and follow-up reminders for tomorrow."""
        click.echo(send_reminders())
