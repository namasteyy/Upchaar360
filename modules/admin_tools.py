"""Admin tools: staff accounts, health plans, doctor verification, analytics and the audit log."""
import secrets
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from flask import Blueprint, render_template, redirect, url_for, flash, request
from sqlalchemy import func
from werkzeug.security import generate_password_hash

from auth_utils import role_required, clean, to_int, to_float
from bootstrap import STAFF_ROLES
from models import (db, User, Role, Doctor, Patient, Department, Appointment, Invoice, HealthPlan, AuditLog, Bed,
                    LabOrder, Review)
from services.notify import notify

bp = Blueprint('admin_tools', __name__, url_prefix='/admin')


# --------------------- Staff ---------------------
@bp.route('/staff', methods=['GET', 'POST'])
@role_required('Admin')
def staff():
    if request.method == 'POST':
        role_name = request.form.get('role')
        email = (clean(request.form.get('email'), 120) or '').lower()
        first, last = clean(request.form.get('first_name'), 100), clean(request.form.get('last_name'), 100)
        if role_name not in STAFF_ROLES or not email or not first or not last:
            flash('Name, email and a valid role are required.', 'danger')
            return redirect(url_for('admin_tools.staff'))
        if User.query.filter(func.lower(User.email) == email).first():
            flash('A user with that email already exists.', 'danger')
            return redirect(url_for('admin_tools.staff'))
        password = request.form.get('password') or secrets.token_urlsafe(9)
        user = User(email=email, password=generate_password_hash(password), first_name=first, last_name=last,
                    phone=clean(request.form.get('phone'), 15), is_active=True)
        user.roles.append(Role.query.filter_by(name=role_name).first())
        db.session.add(user)
        db.session.commit()
        flash(f'{role_name} account created for {email}. Temporary password: {password} '
              '(share it securely; they should change it after first login).', 'success')
        return redirect(url_for('admin_tools.staff'))
    staff_users = User.query.join(User.roles).filter(Role.name.in_(STAFF_ROLES)).order_by(User.first_name).all()
    return render_template('admin/staff.html', staff=staff_users, roles=STAFF_ROLES)


@bp.route('/staff/<int:user_id>/toggle', methods=['POST'])
@role_required('Admin')
def toggle_staff(user_id):
    user = User.query.get_or_404(user_id)
    if any(user.has_role(r) for r in STAFF_ROLES):
        user.is_active = not user.is_active
        db.session.commit()
        flash(f'{user.email} {"activated" if user.is_active else "deactivated"}.', 'info')
    return redirect(url_for('admin_tools.staff'))


# --------------------- Doctors ---------------------
@bp.route('/doctors/<int:doctor_id>/verify', methods=['POST'])
@role_required('Admin')
def verify_doctor(doctor_id):
    doctor = Doctor.query.get_or_404(doctor_id)
    doctor.is_verified = not doctor.is_verified
    doctor.languages = clean(request.form.get('languages'), 200) or doctor.languages
    db.session.commit()
    flash(f'{doctor.full_name} is {"verified" if doctor.is_verified else "no longer verified"}.', 'info')
    return redirect(request.referrer or url_for('admin_doctors'))


# --------------------- Health plans ---------------------
@bp.route('/plans', methods=['GET', 'POST'])
@role_required('Admin')
def plans():
    if request.method == 'POST':
        action = request.form.get('action')
        if action in ('verify', 'reject'):
            p = Patient.query.get_or_404(to_int(request.form.get('patient_id'), 0))
            if action == 'verify':
                p.plan_verified = True
                notify(p.user, 'Health plan verified', f'Your {p.health_plan.name} benefits are now active.',
                       commit=False)
            else:
                p.health_plan_id, p.plan_member_id, p.plan_verified = None, None, False
            db.session.commit()
            flash('Plan membership updated.', 'success')
            return redirect(url_for('admin_tools.plans'))
        plan = HealthPlan.query.get(to_int(request.form.get('plan_id'), 0)) or HealthPlan()
        name, code = clean(request.form.get('name'), 120), (clean(request.form.get('code'), 30) or '').upper()
        if not name or not code:
            flash('Name and code are required.', 'danger')
            return redirect(url_for('admin_tools.plans'))
        plan.name, plan.code = name, code
        plan.kind = request.form.get('kind') if request.form.get('kind') in ('Corporate', 'Insurance', 'Membership') else 'Corporate'
        plan.company_name = clean(request.form.get('company_name'), 120)
        plan.discount_percent = min(max(to_float(request.form.get('discount_percent')), 0), 100)
        plan.covers = ','.join(k for k in ('consultation', 'lab', 'pharmacy', 'admission') if request.form.get(f'covers_{k}'))
        plan.is_active = bool(request.form.get('is_active'))
        db.session.add(plan)
        try:
            db.session.commit()
            flash('Plan saved.', 'success')
        except Exception:
            db.session.rollback()
            flash('A plan with that code already exists.', 'danger')
        return redirect(url_for('admin_tools.plans'))
    pending = Patient.query.filter(Patient.health_plan_id.isnot(None), Patient.plan_verified.isnot(True)).all()
    members = Patient.query.filter(Patient.health_plan_id.isnot(None), Patient.plan_verified == True).all()
    return render_template('admin/plans.html', plans=HealthPlan.query.order_by(HealthPlan.name).all(),
                           pending=pending, members=members)


# --------------------- Analytics ---------------------
@bp.route('/analytics')
@role_required('Admin')
def analytics():
    today = date.today()
    since = today - timedelta(days=180)
    paid = Invoice.query.filter(Invoice.status == 'Paid', Invoice.paid_at.isnot(None),
                                Invoice.paid_at >= datetime.combine(since, datetime.min.time())).all()
    revenue_by_month = defaultdict(float)
    revenue_by_kind = defaultdict(float)
    for inv in paid:
        revenue_by_month[inv.paid_at.strftime('%Y-%m')] += inv.total
        revenue_by_kind[inv.kind] += inv.total
    months = sorted(revenue_by_month)

    appts = Appointment.query.filter(Appointment.appointment_date >= since).all()
    status_counts = Counter(a.status for a in appts)
    past = [a for a in appts if a.appointment_date < today]
    no_show_rate = round(100 * sum(1 for a in past if a.status == 'No-Show') / len(past), 1) if past else 0
    cancel_rate = round(100 * sum(1 for a in appts if a.status == 'Cancelled') / len(appts), 1) if appts else 0
    online_share = round(100 * sum(1 for a in appts if a.is_online) / len(appts), 1) if appts else 0

    dept_counts = Counter()
    for a in appts:
        dept_counts[a.doctor.department.name if a.doctor.department else 'Unassigned'] += 1

    doctors = Doctor.query.all()
    top_doctors = sorted([d for d in doctors if d.review_count], key=lambda d: d.average_rating, reverse=True)[:5]

    beds_total = Bed.query.count()
    beds_occupied = Bed.query.filter_by(status='Occupied').count()
    done_labs = LabOrder.query.filter(LabOrder.completed_at.isnot(None), LabOrder.created_at >= since).all()
    lab_tat = round(max(0.0, sum((o.completed_at - o.created_at).total_seconds() for o in done_labs) / 3600 / len(done_labs)), 1) \
        if done_labs else None

    return render_template('admin/analytics.html',
                           months=months, revenue=[round(revenue_by_month[m], 2) for m in months],
                           revenue_by_kind=dict(revenue_by_kind), total_revenue=round(sum(revenue_by_month.values()), 2),
                           status_counts=dict(status_counts), no_show_rate=no_show_rate, cancel_rate=cancel_rate,
                           online_share=online_share, dept_counts=dict(dept_counts.most_common()),
                           top_doctors=top_doctors, beds_total=beds_total, beds_occupied=beds_occupied,
                           occupancy=round(100 * beds_occupied / beds_total, 1) if beds_total else 0,
                           lab_tat=lab_tat, appointment_total=len(appts),
                           patients_total=Patient.query.count(), reviews_total=Review.query.count())


# --------------------- Audit log ---------------------
@bp.route('/audit')
@role_required('Admin')
def audit_log():
    query = AuditLog.query
    patient_id = to_int(request.args.get('patient_id'))
    actor = request.args.get('actor', '').strip()
    action = request.args.get('action', '').strip()
    if patient_id:
        query = query.filter(AuditLog.patient_id == patient_id)
    if action:
        query = query.filter(AuditLog.action == action)
    if actor:
        query = query.join(User, AuditLog.actor_id == User.id).filter(User.email.ilike(f'%{actor}%'))
    entries = query.order_by(AuditLog.at.desc()).limit(500).all()
    return render_template('admin/audit.html', entries=entries, patient_id=patient_id, actor=actor, action=action)
