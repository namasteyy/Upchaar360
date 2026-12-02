"""Video consultations. Rooms are Jitsi-compatible links (set VIDEO_BASE_URL for a self-hosted or JaaS server)."""
from datetime import datetime

from flask import Blueprint, render_template, abort
from flask_login import current_user, login_required

from auth_utils import current_patient, current_doctor, family_patient_ids, audit
from models import Appointment
from services.appointments import can_join_now, join_window, new_meeting_link
from models import db

bp = Blueprint('telemed', __name__, url_prefix='/consult')


@bp.route('/<int:appointment_id>')
@login_required
def join(appointment_id):
    appt = Appointment.query.get_or_404(appointment_id)
    role = None
    if current_user.has_role('Doctor'):
        doctor = current_doctor()
        if doctor and doctor.id == appt.doctor_id:
            role = 'doctor'
    if role is None and current_user.has_role('Patient'):
        if appt.patient_id in family_patient_ids(current_patient()):
            role = 'patient'
    if role is None or not appt.is_online:
        abort(404)
    if not appt.meeting_link:
        appt.meeting_link = new_meeting_link()
        db.session.commit()
    opens, closes = join_window(appt)
    open_now = can_join_now(appt)
    if open_now and role == 'patient' and not appt.checked_in_at:
        appt.checked_in_at = datetime.utcnow()
        db.session.commit()
    if open_now:
        audit('VIEW', 'video_consult', appt.id, patient_id=appt.patient_id, detail=f'{role} joined')
    return render_template('telemed/join.html', appt=appt, role=role, open_now=open_now, opens=opens, closes=closes)
