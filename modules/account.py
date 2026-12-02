"""Account self-service: password reset/change, family members and health-plan enrolment."""
import secrets
import uuid
from datetime import datetime

from flask import Blueprint, render_template, redirect, url_for, flash, request, current_app, abort
from flask_login import current_user, login_required
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from werkzeug.security import generate_password_hash, check_password_hash

from auth_utils import role_required, current_patient, clean
from models import db, User, Role, Patient, HealthPlan
from services.billing import is_production
from services.notify import send_email, PLACEHOLDER_EMAIL_DOMAIN, notify

bp = Blueprint('account', __name__)

RESET_MAX_AGE = 3600
RELATIONS = ('Child', 'Spouse', 'Parent', 'Sibling', 'Grandparent', 'Other')
MIN_PASSWORD = 8


def _serializer():
    return URLSafeTimedSerializer(current_app.config['SECRET_KEY'], salt='password-reset')


def make_reset_token(user):
    # Binding the token to the current hash makes it single-use: it dies once the password changes.
    return _serializer().dumps({'uid': user.id, 'h': user.password[-16:]})


def user_from_token(token):
    try:
        data = _serializer().loads(token, max_age=RESET_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    user = User.query.get(data.get('uid'))
    if not user or user.password[-16:] != data.get('h'):
        return None
    return user


@bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = (request.form.get('email') or '').strip().lower()
        user = User.query.filter(db.func.lower(User.email) == email).first()
        dev_link = None
        if user and user.is_active and not email.endswith('@' + PLACEHOLDER_EMAIL_DOMAIN):
            link = url_for('account.reset_password', token=make_reset_token(user), _external=True)
            sent = send_email(user.email, 'Upchaar360 | Reset your password',
                              f'Hi {user.first_name},\n\nReset your password within 1 hour:\n{link}\n\n'
                              'If you did not ask for this, ignore this email.')
            if not sent and not is_production():
                dev_link = link  # local development without SMTP
        # Same message whether or not the account exists, so emails cannot be enumerated.
        flash('If that email is registered, a reset link has been sent.', 'info')
        return render_template('account/forgot_password.html', dev_link=dev_link)
    return render_template('account/forgot_password.html', dev_link=None)


@bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    user = user_from_token(token)
    if not user:
        flash('This reset link is invalid or has expired.', 'danger')
        return redirect(url_for('account.forgot_password'))
    if request.method == 'POST':
        pw, confirm = request.form.get('password', ''), request.form.get('confirm_password', '')
        if len(pw) < MIN_PASSWORD or pw != confirm:
            flash(f'Passwords must match and be at least {MIN_PASSWORD} characters.', 'danger')
            return redirect(request.url)
        user.password = generate_password_hash(pw)
        notify(user, 'Your password was changed', 'If this was not you, contact the hospital immediately.',
               commit=False)
        db.session.commit()
        flash('Password updated. Please log in.', 'success')
        return redirect(url_for('login'))
    return render_template('account/reset_password.html')


@bp.route('/account/password', methods=['GET', 'POST'])
@login_required
def change_password():
    if request.method == 'POST':
        if not check_password_hash(current_user.password, request.form.get('current_password', '')):
            flash('Current password is incorrect.', 'danger')
            return redirect(request.url)
        pw, confirm = request.form.get('password', ''), request.form.get('confirm_password', '')
        if len(pw) < MIN_PASSWORD or pw != confirm:
            flash(f'New passwords must match and be at least {MIN_PASSWORD} characters.', 'danger')
            return redirect(request.url)
        current_user.password = generate_password_hash(pw)
        db.session.commit()
        flash('Password changed.', 'success')
        return redirect(url_for('dashboard'))
    return render_template('account/change_password.html')


# --------------------- Family members ---------------------
@bp.route('/patient/family', methods=['GET', 'POST'])
@role_required('Patient')
def family():
    me = current_patient()
    if me.is_dependent:
        abort(403)
    if request.method == 'POST':
        first, last = clean(request.form.get('first_name'), 100), clean(request.form.get('last_name'), 100)
        relation = request.form.get('relation')
        if not first or not last or relation not in RELATIONS:
            flash('First name, last name and relation are required.', 'danger')
            return redirect(url_for('account.family'))
        if len(me.dependents) >= 10:
            flash('You can add up to 10 family members.', 'warning')
            return redirect(url_for('account.family'))
        # Family members have no login of their own: an inactive placeholder user holds their name.
        user = User(email=f'family-{uuid.uuid4().hex}@{PLACEHOLDER_EMAIL_DOMAIN}',
                    password=generate_password_hash(secrets.token_urlsafe(24)),
                    first_name=first, last_name=last, phone=current_user.phone, is_active=False)
        user.roles.append(Role.query.filter_by(name='Patient').first())
        db.session.add(user)
        db.session.flush()
        dob = None
        try:
            dob = datetime.strptime(request.form.get('date_of_birth', ''), '%Y-%m-%d').date()
        except ValueError:
            pass
        db.session.add(Patient(user_id=user.id, guardian_patient_id=me.id, relation=relation, date_of_birth=dob,
                               gender=clean(request.form.get('gender'), 10),
                               blood_group=clean(request.form.get('blood_group'), 5),
                               allergies=clean(request.form.get('allergies'))))
        db.session.commit()
        flash(f'{first} added to your family.', 'success')
        return redirect(url_for('account.family'))
    return render_template('account/family.html', me=me, members=me.dependents, relations=RELATIONS)


@bp.route('/patient/family/<int:patient_id>/edit', methods=['POST'])
@role_required('Patient')
def edit_family_member(patient_id):
    me = current_patient()
    member = Patient.query.get_or_404(patient_id)
    if member.guardian_patient_id != me.id:
        abort(403)
    member.allergies = clean(request.form.get('allergies'))
    member.blood_group = clean(request.form.get('blood_group'), 5) or member.blood_group
    member.chronic_diseases = clean(request.form.get('chronic_diseases'))
    db.session.commit()
    flash('Family member updated.', 'success')
    return redirect(url_for('account.family'))


# --------------------- Health plans ---------------------
@bp.route('/patient/plan', methods=['GET', 'POST'])
@role_required('Patient')
def health_plan():
    me = current_patient()
    plans = HealthPlan.query.filter_by(is_active=True).order_by(HealthPlan.name).all()
    if request.method == 'POST':
        if request.form.get('action') == 'remove':
            me.health_plan_id, me.plan_member_id, me.plan_verified = None, None, False
            db.session.commit()
            flash('Plan removed from your profile.', 'info')
            return redirect(url_for('account.health_plan'))
        plan = HealthPlan.query.filter_by(code=(request.form.get('code') or '').strip().upper(), is_active=True).first()
        member_id = clean(request.form.get('member_id'), 60)
        if not plan or not member_id:
            flash('Enter a valid plan code and your member / employee ID.', 'danger')
            return redirect(url_for('account.health_plan'))
        me.health_plan_id, me.plan_member_id = plan.id, member_id
        me.plan_verified = False  # the hospital verifies membership / employment before discounts apply
        db.session.commit()
        flash('Plan linked. The hospital will verify it before discounts apply.', 'success')
        return redirect(url_for('account.health_plan'))
    return render_template('account/health_plan.html', me=me, plans=plans)
