"""Shared access-control, input and audit helpers used by app.py and the feature modules."""
from functools import wraps

from flask import flash, redirect, url_for, request, abort
from flask_login import current_user
from markupsafe import escape

from models import db, Patient, Doctor, Appointment, Admission, LabOrder, AuditLog


def role_required(*roles):
    """Allow the view only for users that hold at least one of the given roles."""
    def wrapper(func):
        @wraps(func)
        def decorated_view(*args, **kwargs):
            if not current_user.is_authenticated:
                return redirect(url_for('login', next=request.path))
            if not any(current_user.has_role(role) for role in roles):
                flash('You do not have permission to access this page.', 'danger')
                return redirect(url_for('index'))
            return func(*args, **kwargs)
        return decorated_view
    return wrapper


def sanitize_input(text):
    """Remove potentially harmful characters from input"""
    if text:
        return escape(text).strip()
    return text


def clean(text, max_len=None):
    """Strip whitespace; templates autoescape, so plain text is stored as-is."""
    if text is None:
        return None
    text = str(text).strip()
    if max_len:
        text = text[:max_len]
    return text or None


def to_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def to_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# --------------------- Patients & family ---------------------
def current_patient():
    if not current_user.is_authenticated:
        return None
    return Patient.query.filter_by(user_id=current_user.id).first()


def current_doctor():
    if not current_user.is_authenticated:
        return None
    return Doctor.query.filter_by(user_id=current_user.id).first()


def family_patient_ids(patient):
    """The patient plus every family member they manage."""
    if not patient:
        return []
    return [patient.id] + [d.id for d in patient.dependents]


def doctor_has_care_relationship(doctor, patient_id):
    """A doctor may see a chart only for patients they treat (appointment, admission or lab order)."""
    if not doctor:
        return False
    return bool(
        Appointment.query.filter_by(doctor_id=doctor.id, patient_id=patient_id).first()
        or Admission.query.filter_by(doctor_id=doctor.id, patient_id=patient_id).first()
        or LabOrder.query.filter_by(ordered_by_doctor_id=doctor.id, patient_id=patient_id).first()
    )


def can_access_patient(patient_id, user=None):
    """Central rule for reading a patient's clinical data."""
    user = user or current_user
    if not user.is_authenticated:
        return False
    if user.has_role('Admin'):
        return True
    if user.has_role('Doctor'):
        return doctor_has_care_relationship(Doctor.query.filter_by(user_id=user.id).first(), patient_id)
    if user.has_role('Patient'):
        me = Patient.query.filter_by(user_id=user.id).first()
        return patient_id in family_patient_ids(me)
    return False


def require_patient_access(patient_id):
    if not can_access_patient(patient_id):
        abort(403)


# --------------------- Audit ---------------------
def primary_role(user):
    for name in ('Admin', 'Doctor', 'Receptionist', 'Pharmacist', 'LabTechnician', 'Patient'):
        if user.has_role(name):
            return name
    return None


def audit(action, entity, entity_id=None, patient_id=None, detail=None, commit=True):
    """Record who did what to which patient record. Never raises into the request."""
    try:
        actor = current_user if current_user.is_authenticated else None
        db.session.add(AuditLog(
            actor_id=actor.id if actor else None,
            actor_role=primary_role(actor) if actor else None,
            action=action, entity=entity,
            entity_id=str(entity_id) if entity_id is not None else None,
            patient_id=patient_id,
            ip=(request.headers.get('X-Forwarded-For', request.remote_addr) or '')[:64] if request else None,
            detail=(detail or '')[:255] or None,
        ))
        if commit:
            db.session.commit()
    except Exception:
        db.session.rollback()
