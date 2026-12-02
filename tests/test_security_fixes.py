import os
import subprocess
import sys
from datetime import date, time, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


@pytest.fixture()
def app_ctx(tmp_path, monkeypatch):
    monkeypatch.setenv('SECRET_KEY', 'test-secret')
    monkeypatch.setenv('DATABASE_URL', f"sqlite:///{tmp_path / 'test.db'}")
    for mod in ('app', 'api', 'config', 'models', 'forms', 'bootstrap'):
        sys.modules.pop(mod, None)
    import app as app_module
    from models import db

    app = app_module.app
    app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    with app.app_context():
        from bootstrap import bootstrap_all
        bootstrap_all()
        yield app_module, db
        db.session.remove()
        db.drop_all()


def make_user(db, role_name, email, password='pw12345'):
    from models import Role, User
    user = User(email=email, password=generate_password_hash(password), first_name='T', last_name='U')
    user.roles.append(Role.query.filter_by(name=role_name).first())
    db.session.add(user)
    db.session.flush()
    return user


def make_doctor_and_patient(db):
    from models import Department, Doctor, Patient
    dept = Department.query.first()
    doc = Doctor(user_id=make_user(db, 'Doctor', 'doc@test.local').id, department_id=dept.id,
                 specialization='General', license_number='LIC-1')
    pat = Patient(user_id=make_user(db, 'Patient', 'pat@test.local').id)
    db.session.add_all([doc, pat])
    db.session.commit()
    return doc, pat


# 1. /setup-db is locked down
def test_setup_db_disabled_without_token(app_ctx, monkeypatch):
    app_module, _ = app_ctx
    monkeypatch.delenv('SETUP_TOKEN', raising=False)
    client = app_module.app.test_client()
    assert client.get('/setup-db').status_code == 404


def test_setup_db_rejects_wrong_token_and_accepts_right_one(app_ctx, monkeypatch):
    app_module, _ = app_ctx
    monkeypatch.setenv('SETUP_TOKEN', 'correct-token')
    client = app_module.app.test_client()
    assert client.get('/setup-db?token=nope').status_code == 404
    resp = client.get('/setup-db?token=correct-token')
    assert resp.status_code == 200
    assert b'admin123' not in resp.data


# 2. No hard-coded admin password
def test_admin_password_is_not_default(app_ctx):
    _, db = app_ctx
    from werkzeug.security import check_password_hash
    from models import User
    admin = User.query.filter_by(email='jannu@gmail.com').first()
    assert admin is not None
    assert not check_password_hash(admin.password, 'admin123')


# 3. SECRET_KEY is required in production
def test_missing_secret_key_fails_in_production():
    env = {k: v for k, v in os.environ.items() if k != 'SECRET_KEY'}
    env['DATABASE_URL'] = 'postgresql://example/db'
    proc = subprocess.run([sys.executable, '-c', 'import config'], cwd=ROOT, env=env,
                          capture_output=True, text=True)
    assert proc.returncode != 0
    assert 'SECRET_KEY' in proc.stderr


# 4. Open redirect
@pytest.mark.parametrize('target,ok', [
    ('/patient/dashboard', True),
    ('/admin/doctors?page=2', True),
    ('https://evil.example', False),
    ('//evil.example', False),
    ('/\\evil.example', False),
    ('javascript:alert(1)', False),
    ('', False),
    (None, False),
])
def test_is_safe_redirect_target(app_ctx, target, ok):
    app_module, _ = app_ctx
    assert app_module.is_safe_redirect_target(target) is ok


def test_login_ignores_external_next(app_ctx):
    app_module, db = app_ctx
    make_user(db, 'Patient', 'login@test.local', 'secret123')
    db.session.commit()
    client = app_module.app.test_client()
    resp = client.post('/login?next=https://evil.example',
                       data={'email': 'login@test.local', 'password': 'secret123'})
    assert resp.status_code == 302
    assert 'evil.example' not in resp.headers['Location']


# 5. Cancelled slots can be re-booked, active double-booking is still impossible
def test_cancelled_slot_can_be_rebooked(app_ctx):
    _, db = app_ctx
    from models import Appointment
    doc, pat = make_doctor_and_patient(db)
    d, t = date.today() + timedelta(days=1), time(10, 0)
    first = Appointment(patient_id=pat.id, doctor_id=doc.id, appointment_date=d, appointment_time=t, status='Booked')
    db.session.add(first)
    db.session.commit()
    first.status = 'Cancelled'
    db.session.commit()
    db.session.add(Appointment(patient_id=pat.id, doctor_id=doc.id, appointment_date=d, appointment_time=t, status='Booked'))
    db.session.commit()  # must not raise


def test_two_active_bookings_same_slot_rejected(app_ctx):
    _, db = app_ctx
    from models import Appointment
    doc, pat = make_doctor_and_patient(db)
    d, t = date.today() + timedelta(days=1), time(11, 0)
    db.session.add(Appointment(patient_id=pat.id, doctor_id=doc.id, appointment_date=d, appointment_time=t, status='Booked'))
    db.session.commit()
    db.session.add(Appointment(patient_id=pat.id, doctor_id=doc.id, appointment_date=d, appointment_time=t, status='Booked'))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_old_sqlite_constraint_is_upgraded(app_ctx):
    _, db = app_ctx
    from bootstrap import upgrade_appointment_unique_index
    # Recreate the pre-fix schema: inline UNIQUE over all statuses
    with db.engine.begin() as conn:
        conn.execute(text('DROP TABLE appointment'))
        conn.execute(text(
            'CREATE TABLE appointment (id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL, doctor_id INTEGER NOT NULL, '
            'appointment_date DATE NOT NULL, appointment_time TIME NOT NULL, status VARCHAR(20), reason TEXT, notes TEXT, '
            'is_online BOOLEAN, meeting_link VARCHAR(255), created_at DATETIME, updated_at DATETIME, '
            'CONSTRAINT uix_doctor_datetime UNIQUE (doctor_id, appointment_date, appointment_time))'))
        conn.execute(text("INSERT INTO appointment (id, patient_id, doctor_id, appointment_date, appointment_time, status) "
                          "VALUES (7, 1, 1, '2030-01-01', '10:00:00.000000', 'Cancelled')"))
    assert upgrade_appointment_unique_index() is True
    with db.engine.begin() as conn:
        assert conn.execute(text('SELECT id FROM appointment')).scalar() == 7
        conn.execute(text("INSERT INTO appointment (patient_id, doctor_id, appointment_date, appointment_time, status) "
                          "VALUES (1, 1, '2030-01-01', '10:00:00.000000', 'Booked')"))
    assert upgrade_appointment_unique_index() is False  # idempotent


# 6. Patients with medical records cannot be hard-deleted
def test_patient_with_medical_record_cannot_be_deleted(app_ctx):
    app_module, db = app_ctx
    from models import MedicalRecord, Patient, User
    _, pat = make_doctor_and_patient(db)
    db.session.add(MedicalRecord(patient_id=pat.id, record_type='Lab Report', title='CBC'))
    make_user(db, 'Admin', 'admin2@test.local', 'adminpw1')
    db.session.commit()
    pat_id = pat.id

    client = app_module.app.test_client()
    client.post('/login', data={'email': 'admin2@test.local', 'password': 'adminpw1'})
    client.post(f'/admin/delete_user/patient/{pat_id}')
    db.session.expire_all()
    assert Patient.query.get(pat_id) is not None


def test_patient_without_clinical_data_can_be_deleted(app_ctx):
    app_module, db = app_ctx
    from models import Patient, User
    _, pat = make_doctor_and_patient(db)
    make_user(db, 'Admin', 'admin3@test.local', 'adminpw1')
    db.session.commit()
    pat_id = pat.id

    client = app_module.app.test_client()
    client.post('/login', data={'email': 'admin3@test.local', 'password': 'adminpw1'})
    client.post(f'/admin/delete_user/patient/{pat_id}')
    db.session.expire_all()
    assert Patient.query.get(pat_id) is None
    assert User.query.filter_by(email='pat@test.local').first() is None
