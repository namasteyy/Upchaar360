"""Medical documents: uploads, secure downloads, PDF prescriptions and patient access logs."""
from datetime import date, datetime

from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, make_response
from flask_login import current_user, login_required

from auth_utils import (role_required, current_patient, current_doctor, family_patient_ids, can_access_patient,
                        doctor_has_care_relationship, audit, clean)
from models import db, MedicalRecord, Patient, Treatment, AuditLog
from services.notify import notify_patient
from services.pdf import prescription_pdf, signature_for

bp = Blueprint('records', __name__)

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
ALLOWED = {
    'pdf': ('application/pdf', (b'%PDF',)),
    'png': ('image/png', (b'\x89PNG',)),
    'jpg': ('image/jpeg', (b'\xff\xd8\xff',)),
    'jpeg': ('image/jpeg', (b'\xff\xd8\xff',)),
}
RECORD_TYPES = ('Lab Report', 'X-Ray', 'Scan', 'Prescription', 'Discharge Summary', 'Vaccination', 'Insurance', 'Other')


def read_upload(file_storage):
    """Validate an uploaded file. Returns (data, filename, mime) or raises ValueError."""
    if not file_storage or not file_storage.filename:
        raise ValueError('Choose a file to upload.')
    name = file_storage.filename.rsplit('/', 1)[-1].rsplit('\\', 1)[-1][:200]
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if ext not in ALLOWED:
        raise ValueError('Only PDF, PNG and JPG files are allowed.')
    data = file_storage.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError('File is larger than 5 MB.')
    mime, magics = ALLOWED[ext]
    if not any(data.startswith(m) for m in magics):
        raise ValueError('The file content does not match its extension.')
    return data, name, mime


def save_record(patient_id, record_type, title, description, file_storage, recorded_date=None, commit=True):
    data, name, mime = read_upload(file_storage)
    rec = MedicalRecord(patient_id=patient_id, record_type=record_type, title=title, description=description,
                        file_data=data, file_name=name, mime_type=mime, file_size=len(data),
                        uploaded_by_id=current_user.id, recorded_date=recorded_date or date.today())
    db.session.add(rec)
    db.session.flush()
    audit('CREATE', 'medical_record', rec.id, patient_id=patient_id, detail=f'Uploaded {name}', commit=False)
    if commit:
        db.session.commit()
    return rec


@bp.route('/records/upload/<int:patient_id>', methods=['GET', 'POST'])
@login_required
def upload(patient_id):
    patient = Patient.query.get_or_404(patient_id)
    allowed = (
        (current_user.has_role('Patient') and patient.id in family_patient_ids(current_patient()))
        or (current_user.has_role('Doctor') and doctor_has_care_relationship(current_doctor(), patient.id))
        or current_user.has_role('Admin')
    )
    if not allowed:
        abort(403)
    if request.method == 'POST':
        record_type = request.form.get('record_type')
        record_type = record_type if record_type in RECORD_TYPES else 'Other'
        title = clean(request.form.get('title'), 200)
        if not title:
            flash('Please give the document a title.', 'danger')
            return redirect(request.url)
        try:
            recorded = datetime.strptime(request.form.get('recorded_date', ''), '%Y-%m-%d').date()
        except ValueError:
            recorded = date.today()
        try:
            save_record(patient.id, record_type, title, clean(request.form.get('description')),
                        request.files.get('file'), recorded_date=recorded, commit=False)
        except ValueError as e:
            flash(str(e), 'danger')
            return redirect(request.url)
        if not current_user.has_role('Patient'):
            notify_patient(patient, 'New document in your records', f'"{title}" was added to your health records.',
                           link=url_for('patient_history', member=patient.id), commit=False)
        db.session.commit()
        flash('Document uploaded.', 'success')
        if current_user.has_role('Patient'):
            return redirect(url_for('patient_history', member=patient.id))
        if current_user.has_role('Doctor'):
            return redirect(url_for('doctor_view_patient_history', patient_id=patient.id))
        return redirect(url_for('admin_view_patient_history', patient_id=patient.id))
    return render_template('records/upload.html', patient=patient, record_types=RECORD_TYPES)


@bp.route('/records/<int:record_id>/download')
@login_required
def download(record_id):
    rec = MedicalRecord.query.get_or_404(record_id)
    staff_ok = current_user.has_role('LabTechnician') and rec.uploaded_by_id == current_user.id
    if not (can_access_patient(rec.patient_id) or staff_ok):
        abort(403)
    if not rec.file_data:
        abort(404)
    audit('DOWNLOAD', 'medical_record', rec.id, patient_id=rec.patient_id, detail=rec.file_name)
    resp = make_response(rec.file_data)
    resp.headers['Content-Type'] = rec.mime_type or 'application/octet-stream'
    safe_name = (rec.file_name or f'record-{rec.id}').replace('"', '')
    resp.headers['Content-Disposition'] = f'inline; filename="{safe_name}"'
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['Cache-Control'] = 'private, no-store'
    return resp


@bp.route('/prescriptions/<int:treatment_id>/pdf')
@login_required
def prescription(treatment_id):
    t = Treatment.query.get_or_404(treatment_id)
    if not can_access_patient(t.appointment.patient_id):
        abort(403)
    audit('DOWNLOAD', 'prescription', t.id, patient_id=t.appointment.patient_id)
    verify_url = url_for('records.verify_prescription', treatment_id=t.id, sig=signature_for('rx', t.id),
                         _external=True)
    resp = make_response(prescription_pdf(t, verify_url))
    resp.headers['Content-Type'] = 'application/pdf'
    resp.headers['Content-Disposition'] = f'inline; filename=prescription-{t.id}.pdf'
    return resp


@bp.route('/verify/prescription/<int:treatment_id>/<sig>')
def verify_prescription(treatment_id, sig):
    """Public check that a printed prescription is genuine (shows no clinical details)."""
    t = Treatment.query.get(treatment_id)
    valid = bool(t) and sig == signature_for('rx', treatment_id)
    return render_template('records/verify.html', valid=valid, t=t if valid else None)


@bp.route('/patient/access-log')
@role_required('Patient')
def access_log():
    ids = family_patient_ids(current_patient())
    entries = AuditLog.query.filter(AuditLog.patient_id.in_(ids)).order_by(AuditLog.at.desc()).limit(200).all()
    return render_template('records/access_log.html', entries=entries)
