"""In-patient department: bed board, admissions, transfers and discharge with billing."""
import math
from datetime import datetime

from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, make_response
from flask_login import current_user
from sqlalchemy import or_

from auth_utils import role_required, current_doctor, audit, clean, to_int, to_float
from models import db, Ward, Bed, Admission, Patient, Doctor, User
from services import billing
from services.notify import notify, notify_patient
from services.pdf import discharge_pdf

bp = Blueprint('ipd', __name__, url_prefix='/ipd')

IPD_STAFF = ('Admin', 'Receptionist', 'Doctor')
BED_STATES = ('Available', 'Occupied', 'Cleaning', 'Maintenance')


def current_user_has(role):
    return current_user.has_role(role)


def _can_manage(adm):
    if current_user_has('Admin') or current_user_has('Receptionist'):
        return True
    doc = current_doctor()
    return bool(doc and adm.doctor_id == doc.id)


@bp.route('/beds')
@role_required(*IPD_STAFF)
def bed_board():
    wards = Ward.query.order_by(Ward.name).all()
    active = {a.bed_id: a for a in Admission.query.filter_by(status='Admitted').all()}
    total = Bed.query.count()
    occupied = Bed.query.filter_by(status='Occupied').count()
    return render_template('ipd/bed_board.html', wards=wards, active=active, total=total, occupied=occupied,
                           bed_states=BED_STATES)


@bp.route('/beds/<int:bed_id>/status', methods=['POST'])
@role_required('Admin', 'Receptionist')
def bed_status(bed_id):
    bed = Bed.query.get_or_404(bed_id)
    status = request.form.get('status')
    if bed.status == 'Occupied' or status not in ('Available', 'Cleaning', 'Maintenance'):
        flash('Occupied beds are released by discharging or transferring the patient.', 'warning')
    else:
        bed.status = status
        db.session.commit()
    return redirect(url_for('ipd.bed_board'))


@bp.route('/admit', methods=['GET', 'POST'])
@role_required('Admin', 'Receptionist', 'Doctor')
def admit():
    q = request.args.get('q', '').strip()
    matches = []
    if q:
        like = f'%{q}%'
        matches = Patient.query.join(User).filter(or_(User.first_name.ilike(like), User.last_name.ilike(like),
                                                      User.phone.ilike(like), User.email.ilike(like))).limit(20).all()
    if request.method == 'POST':
        patient = Patient.query.get_or_404(to_int(request.form.get('patient_id'), 0))
        doctor = Doctor.query.get_or_404(to_int(request.form.get('doctor_id'), 0))
        bed = Bed.query.get_or_404(to_int(request.form.get('bed_id'), 0))
        if Admission.query.filter_by(patient_id=patient.id, status='Admitted').first():
            flash(f'{patient.full_name} is already admitted.', 'danger')
            return redirect(url_for('ipd.admit'))
        # Conditional update so two clerks can't assign the same bed at once
        claimed = Bed.query.filter_by(id=bed.id, status='Available').update({'status': 'Occupied'})
        if not claimed:
            db.session.rollback()
            flash('That bed is no longer available.', 'danger')
            return redirect(url_for('ipd.admit'))
        adm = Admission(patient_id=patient.id, doctor_id=doctor.id, bed_id=bed.id,
                        reason=clean(request.form.get('reason')))
        db.session.add(adm)
        db.session.flush()
        audit('CREATE', 'admission', adm.id, patient_id=patient.id, detail=f'Bed {bed.number}', commit=False)
        notify(doctor.user, 'New admission', f'{patient.full_name} admitted to {bed.ward.name} bed {bed.number}.',
               link=url_for('ipd.admission_detail', admission_id=adm.id), email=False, commit=False)
        notify_patient(patient, 'Admission confirmed', f'Admitted to {bed.ward.name}, bed {bed.number}.',
                       commit=False)
        db.session.commit()
        flash(f'{patient.full_name} admitted to bed {bed.number}.', 'success')
        return redirect(url_for('ipd.admission_detail', admission_id=adm.id))
    doctors = Doctor.query.join(User).filter(User.is_active == True).order_by(User.first_name).all()
    beds = Bed.query.filter_by(status='Available').join(Ward).order_by(Ward.name, Bed.number).all()
    return render_template('ipd/admit.html', q=q, matches=matches, doctors=doctors, beds=beds)


@bp.route('/admissions')
@role_required(*IPD_STAFF)
def admissions():
    status = request.args.get('status', 'Admitted')
    query = Admission.query
    if status:
        query = query.filter_by(status=status)
    doc = current_doctor()
    if doc and not (current_user_has('Admin') or current_user_has('Receptionist')):
        query = query.filter_by(doctor_id=doc.id)
    return render_template('ipd/admissions.html', admissions=query.order_by(Admission.admitted_at.desc()).all(),
                           status=status)


def _stay_days(adm, until=None):
    until = until or adm.discharged_at or datetime.utcnow()
    return max(1, math.ceil((until - adm.admitted_at).total_seconds() / 86400))


@bp.route('/admissions/<int:admission_id>', methods=['GET', 'POST'])
@role_required(*IPD_STAFF)
def admission_detail(admission_id):
    adm = Admission.query.get_or_404(admission_id)
    if not _can_manage(adm):
        abort(403)
    if request.method == 'POST' and adm.status == 'Admitted':
        action = request.form.get('action')
        if action == 'transfer':
            new_bed = Bed.query.get_or_404(to_int(request.form.get('bed_id'), 0))
            claimed = Bed.query.filter_by(id=new_bed.id, status='Available').update({'status': 'Occupied'})
            if not claimed:
                db.session.rollback()
                flash('That bed is no longer available.', 'danger')
            else:
                old = adm.bed
                old.status = 'Cleaning'
                adm.bed_id = new_bed.id
                audit('UPDATE', 'admission', adm.id, patient_id=adm.patient_id,
                      detail=f'Transfer {old.number} -> {new_bed.number}', commit=False)
                db.session.commit()
                flash(f'Transferred to bed {new_bed.number}.', 'success')
        elif action == 'discharge':
            summary = clean(request.form.get('discharge_summary'))
            if not summary or len(summary) < 10:
                flash('A discharge summary (at least 10 characters) is required.', 'danger')
                return redirect(request.url)
            adm.discharge_summary = summary
            adm.discharged_at = datetime.utcnow()
            adm.status = 'Discharged'
            adm.bed.status = 'Cleaning'
            days = _stay_days(adm)
            items = [(f'{adm.bed.ward.name} room charges', days, adm.bed.ward.daily_rate or 0.0)]
            extra_desc, extra_amt = clean(request.form.get('extra_description'), 200), to_float(request.form.get('extra_amount'))
            if extra_desc and extra_amt > 0:
                items.append((extra_desc, 1, extra_amt))
            inv = billing.create_invoice(adm.patient, 'admission', items, commit=False)
            adm.invoice_id = inv.id
            audit('UPDATE', 'admission', adm.id, patient_id=adm.patient_id, detail='Discharged', commit=False)
            notify_patient(adm.patient, 'Discharged', f'Discharge summary and final bill ({inv.number}) are ready.',
                           link=url_for('billing.invoice_detail', invoice_id=inv.id), commit=False)
            db.session.commit()
            flash(f'Patient discharged. Final bill {inv.number} created.', 'success')
        return redirect(url_for('ipd.admission_detail', admission_id=adm.id))
    free_beds = Bed.query.filter_by(status='Available').join(Ward).order_by(Ward.name, Bed.number).all()
    return render_template('ipd/admission_detail.html', adm=adm, free_beds=free_beds, days=_stay_days(adm))


@bp.route('/admissions/<int:admission_id>/discharge.pdf')
@role_required(*IPD_STAFF, 'Patient')
def discharge_summary_pdf(admission_id):
    from auth_utils import can_access_patient
    adm = Admission.query.get_or_404(admission_id)
    if adm.status != 'Discharged':
        abort(404)
    if current_user_has('Patient') and not can_access_patient(adm.patient_id):
        abort(403)
    audit('DOWNLOAD', 'discharge_summary', adm.id, patient_id=adm.patient_id)
    resp = make_response(discharge_pdf(adm))
    resp.headers['Content-Type'] = 'application/pdf'
    resp.headers['Content-Disposition'] = f'inline; filename=discharge-{adm.id}.pdf'
    return resp
