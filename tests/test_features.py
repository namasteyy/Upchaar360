"""End-to-end tests for the patient, clinical and operations features."""
import io
import os
import sys
from datetime import date, datetime, time, timedelta

import pytest
from werkzeug.security import generate_password_hash

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PDF_BYTES = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF'
TOMORROW = date.today() + timedelta(days=1)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv('SECRET_KEY', 'test-secret')
    monkeypatch.setenv('DATABASE_URL', f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv('ALLOW_DEMO_PAYMENTS', '1')
    monkeypatch.delenv('RAZORPAY_KEY_ID', raising=False)
    for mod in list(sys.modules):
        if mod in ('app', 'api', 'config', 'models', 'forms', 'bootstrap', 'auth_utils') or \
                mod.startswith(('modules', 'services')):
            sys.modules.pop(mod, None)
    import app as app_module
    from models import db
    app = app_module.app
    app.config.update(TESTING=True, WTF_CSRF_ENABLED=False, SESSION_COOKIE_SECURE=False, SERVER_NAME='localhost')
    ctx = app.app_context()
    ctx.push()

    # The test keeps one app context open for direct DB access, so forget the cached user between requests
    def _forget_cached_user():
        from flask import g
        g.pop('_login_user', None)
    app.before_request_funcs.setdefault(None, []).insert(0, _forget_cached_user)
    from bootstrap import bootstrap_all
    bootstrap_all()
    data = seed(db)
    yield app, db, data
    db.session.remove()
    ctx.pop()


def make_user(db, role, email, first='Test', last='User', password='password1'):
    from models import Role, User
    u = User(email=email, password=generate_password_hash(password), first_name=first, last_name=last,
             phone='9000000000', address='1 Test Street')
    u.roles.append(Role.query.filter_by(name=role).first())
    db.session.add(u)
    db.session.flush()
    return u


def seed(db):
    from models import Department, Doctor, Patient, DoctorAvailability
    dept = Department.query.filter_by(name='Cardiology').first()
    doc_user = make_user(db, 'Doctor', 'doc@test.local', 'Asha', 'Rao')
    doctor = Doctor(user_id=doc_user.id, department_id=dept.id, specialization='Cardiologist', license_number='LIC-9',
                    consultation_fee=500, languages='English, Hindi')
    other_doc_user = make_user(db, 'Doctor', 'doc2@test.local', 'Ravi', 'Iyer')
    other_doctor = Doctor(user_id=other_doc_user.id, department_id=dept.id, specialization='Cardiologist',
                          license_number='LIC-10', consultation_fee=300)
    pat_user = make_user(db, 'Patient', 'pat@test.local', 'Meera', 'Shah')
    patient = Patient(user_id=pat_user.id, allergies='Penicillin')
    other_user = make_user(db, 'Patient', 'other@test.local', 'Karan', 'Mehta')
    other = Patient(user_id=other_user.id)
    db.session.add_all([doctor, other_doctor, patient, other])
    db.session.flush()
    for d in (doctor, other_doctor):
        for offset in range(0, 4):
            db.session.add(DoctorAvailability(doctor_id=d.id, date=date.today() + timedelta(days=offset),
                                              start_time=time(0, 0), end_time=time(23, 30), is_available=True))
    make_user(db, 'Admin', 'admin@test.local')
    make_user(db, 'Receptionist', 'desk@test.local')
    make_user(db, 'Pharmacist', 'pharma@test.local')
    make_user(db, 'LabTechnician', 'lab@test.local')
    db.session.commit()
    return {'doctor_id': doctor.id, 'other_doctor_id': other_doctor.id, 'patient_id': patient.id, 'other_id': other.id}


def client_for(app, email, password='password1'):
    c = app.test_client()
    resp = c.post('/login', data={'email': email, 'password': password})
    assert resp.status_code == 302, f'login failed for {email}'
    return c


def book(c, doctor_id, when=TOMORROW, at='10:00', online=False, patient_id=None):
    data = {'appointment_date': when.isoformat(), 'appointment_time': at, 'reason': 'Chest discomfort for 2 days',
            'visit_type': 'online' if online else 'in_person'}
    if patient_id:
        data['patient_id'] = patient_id
    return c.post(f'/patient/book/{doctor_id}', data=data)


def latest_appt(patient_id=None):
    from models import Appointment
    q = Appointment.query
    if patient_id:
        q = q.filter_by(patient_id=patient_id)
    return q.order_by(Appointment.id.desc()).first()


# --------------------- Booking, payment, video, refunds ---------------------
def test_online_booking_creates_invoice_link_and_notifications(env):
    app, db, d = env
    from models import Notification, Invoice
    c = client_for(app, 'pat@test.local')
    resp = book(c, d['doctor_id'], online=True)
    appt = latest_appt(d['patient_id'])
    assert appt.is_online and appt.meeting_link.startswith('https://meet.jit.si/hospitalplus-')
    inv = Invoice.query.filter_by(appointment_id=appt.id).one()
    assert inv.total == 500 and inv.status == 'Unpaid'
    assert resp.headers['Location'].endswith(f'/billing/invoices/{inv.id}')
    assert Notification.query.filter_by(user_id=appt.patient.user_id, title='Appointment booked').count() == 1
    assert Notification.query.filter_by(user_id=appt.doctor.user_id, title='New appointment').count() == 1
    assert any(m['to'] == 'pat@test.local' for m in app.config['OUTBOX'])

    assert c.post(f'/billing/invoices/{inv.id}/pay/demo', data={'outcome': 'success'}).status_code == 302
    db.session.refresh(inv)
    assert inv.status == 'Paid'
    pdf = c.get(f'/billing/invoices/{inv.id}/pdf')
    assert pdf.status_code == 200 and pdf.data.startswith(b'%PDF')

    c.post(f'/patient/cancel/{appt.id}')
    db.session.refresh(inv)
    assert inv.status == 'Refunded'
    # the slot can be booked again after cancellation
    book(c, d['doctor_id'], online=True)
    assert latest_appt(d['patient_id']).id != appt.id


def test_other_patient_cannot_see_or_pay_invoice(env):
    app, db, d = env
    from models import Invoice
    book(client_for(app, 'pat@test.local'), d['doctor_id'])
    inv = Invoice.query.order_by(Invoice.id.desc()).first()
    other = client_for(app, 'other@test.local')
    assert other.get(f'/billing/invoices/{inv.id}').status_code == 403
    assert other.post(f'/billing/invoices/{inv.id}/pay/demo').status_code == 403


def test_demo_gateway_disabled_in_production(env, monkeypatch):
    app, db, d = env
    from models import Invoice
    monkeypatch.delenv('ALLOW_DEMO_PAYMENTS')
    c = client_for(app, 'pat@test.local')
    book(c, d['doctor_id'])
    inv = Invoice.query.order_by(Invoice.id.desc()).first()
    assert c.post(f'/billing/invoices/{inv.id}/pay/demo').status_code == 404


def test_desk_payment_by_receptionist(env):
    app, db, d = env
    from models import Invoice
    book(client_for(app, 'pat@test.local'), d['doctor_id'])
    inv = Invoice.query.order_by(Invoice.id.desc()).first()
    client_for(app, 'desk@test.local').post(f'/billing/invoices/{inv.id}/pay/desk', data={'method': 'card-desk'})
    db.session.refresh(inv)
    assert inv.status == 'Paid' and inv.payments[0].provider == 'card-desk'


def test_video_join_window(env):
    app, db, d = env
    from services.appointments import can_join_now
    c = client_for(app, 'pat@test.local')
    book(c, d['doctor_id'], online=True)
    appt = latest_appt(d['patient_id'])
    start = datetime.combine(appt.appointment_date, appt.appointment_time)
    assert not can_join_now(appt, now=start - timedelta(minutes=30))
    assert can_join_now(appt, now=start - timedelta(minutes=10))
    assert not can_join_now(appt, now=start + timedelta(minutes=61))
    assert c.get(f'/consult/{appt.id}').status_code == 200
    assert client_for(app, 'other@test.local').get(f'/consult/{appt.id}').status_code == 404
    assert client_for(app, 'doc@test.local').get(f'/consult/{appt.id}').status_code == 200
    assert client_for(app, 'doc2@test.local').get(f'/consult/{appt.id}').status_code == 404


def test_razorpay_signature_verification(env, monkeypatch):
    import hmac, hashlib
    from services import billing
    monkeypatch.setenv('RAZORPAY_KEY_SECRET', 'shh')
    good = hmac.new(b'shh', b'order_1|pay_1', hashlib.sha256).hexdigest()
    assert billing.razorpay_verify_signature('order_1', 'pay_1', good)
    assert not billing.razorpay_verify_signature('order_1', 'pay_2', good)


# --------------------- Family ---------------------
def test_family_member_booking_and_isolation(env):
    app, db, d = env
    from models import Patient
    c = client_for(app, 'pat@test.local')
    c.post('/patient/family', data={'first_name': 'Riya', 'last_name': 'Shah', 'relation': 'Child'})
    child = Patient.query.filter_by(guardian_patient_id=d['patient_id']).one()
    assert not child.user.is_active  # no login of their own
    book(c, d['doctor_id'], patient_id=child.id, at='11:00')
    appt = latest_appt(child.id)
    assert appt and appt.booked_by_user_id == Patient.query.get(d['patient_id']).user_id
    # another patient cannot book for or cancel the child's appointment
    other = client_for(app, 'other@test.local')
    book(other, d['doctor_id'], patient_id=child.id, at='12:00')
    assert latest_appt(child.id).id == appt.id
    other.post(f'/patient/cancel/{appt.id}')
    db.session.refresh(appt)
    assert appt.status == 'Booked'
    c.post(f'/patient/cancel/{appt.id}')
    db.session.refresh(appt)
    assert appt.status == 'Cancelled'


# --------------------- Clinical: prescriptions, safety checks, PDFs ---------------------
def treatment_form(**extra):
    data = {'diagnosis': 'Acute bronchitis', 'drug_name[]': ['Amoxicillin 500', 'Paracetamol 500'],
            'dosage[]': ['500 mg', '500 mg'], 'frequency[]': ['1-0-1', '1-1-1'], 'duration_days[]': ['5', '3'],
            'quantity[]': ['', ''], 'instructions[]': ['after food', ''], 'bp_systolic': '120', 'bp_diastolic': '80',
            'pulse': '78', 'temperature': '37.8', 'spo2': '98'}
    data.update(extra)
    return data


def test_allergy_warning_blocks_until_override(env):
    app, db, d = env
    from models import LabTest, Treatment, LabOrder
    book(client_for(app, 'pat@test.local'), d['doctor_id'])
    appt = latest_appt(d['patient_id'])
    doc = client_for(app, 'doc@test.local')
    resp = doc.post(f'/doctor/appointment/{appt.id}/treatment', data=treatment_form())
    assert resp.status_code == 200 and b'ALLERGY' in resp.data
    assert Treatment.query.filter_by(appointment_id=appt.id).first() is None

    cbc = LabTest.query.filter_by(code='CBC').first()
    resp = doc.post(f'/doctor/appointment/{appt.id}/treatment',
                    data=treatment_form(override_warnings='on', lab_tests=[str(cbc.id)]))
    assert resp.status_code == 302
    t = Treatment.query.filter_by(appointment_id=appt.id).one()
    assert [i.drug_name for i in t.items] == ['Amoxicillin 500', 'Paracetamol 500']
    assert t.items[0].drug_id and t.bp_systolic == 120 and 'Safety warnings reviewed' in t.notes
    assert appt.status == 'Completed'
    assert LabOrder.query.filter_by(appointment_id=appt.id, test_id=cbc.id).count() == 1


def test_drug_interaction_detected(env):
    app, db, d = env
    from models import Patient
    from services.clinical import check_prescription
    p = Patient.query.get(d['other_id'])
    warnings = check_prescription(p, ['Aspirin 75', 'Warfarin 5'])
    assert any('INTERACTION (Major)' in w for w in warnings)
    assert check_prescription(p, ['Paracetamol 500']) == []


def test_prescription_pdf_and_public_verification(env):
    app, db, d = env
    from models import Treatment
    from services.pdf import signature_for
    pc = client_for(app, 'pat@test.local')
    book(pc, d['doctor_id'])
    appt = latest_appt(d['patient_id'])
    client_for(app, 'doc@test.local').post(f'/doctor/appointment/{appt.id}/treatment',
                                           data=treatment_form(override_warnings='on'))
    t = Treatment.query.filter_by(appointment_id=appt.id).one()
    pdf = pc.get(f'/prescriptions/{t.id}/pdf')
    assert pdf.status_code == 200 and pdf.data.startswith(b'%PDF')
    assert client_for(app, 'other@test.local').get(f'/prescriptions/{t.id}/pdf').status_code == 403
    anon = app.test_client()
    assert b'Genuine prescription' in anon.get(f'/verify/prescription/{t.id}/{signature_for("rx", t.id)}').data
    assert b'Not verified' in anon.get(f'/verify/prescription/{t.id}/deadbeef').data


def test_doctor_needs_care_relationship_and_views_are_audited(env):
    app, db, d = env
    from models import AuditLog
    book(client_for(app, 'pat@test.local'), d['doctor_id'])
    assert client_for(app, 'doc2@test.local').get(f'/doctor/patient/{d["patient_id"]}/history').status_code == 302
    assert client_for(app, 'doc@test.local').get(f'/doctor/patient/{d["patient_id"]}/history').status_code == 200
    log = AuditLog.query.filter_by(patient_id=d['patient_id'], action='VIEW').all()
    assert len(log) == 1 and log[0].actor_role == 'Doctor'
    assert b'patient history' in client_for(app, 'pat@test.local').get('/patient/access-log').data


# --------------------- Pharmacy ---------------------
def test_medicine_order_flow_updates_stock(env):
    app, db, d = env
    from models import Treatment, MedicineOrder, Drug
    pc = client_for(app, 'pat@test.local')
    book(pc, d['doctor_id'])
    appt = latest_appt(d['patient_id'])
    client_for(app, 'doc@test.local').post(f'/doctor/appointment/{appt.id}/treatment',
                                           data=treatment_form(override_warnings='on'))
    t = Treatment.query.filter_by(appointment_id=appt.id).one()
    para = Drug.query.filter_by(name='Paracetamol 500').one()
    stock_before = para.stock
    form = {f'qty_{i.id}': '0' for i in t.items}
    form[f'qty_{t.items[1].id}'] = '9'
    form.update(delivery_type='Home delivery', address='1 Test Street')
    pc.post(f'/pharmacy/order/{t.id}', data=form)
    order = MedicineOrder.query.one()
    assert order.invoice.total == 9 * para.price + 40

    ph = client_for(app, 'pharma@test.local')
    ph.post(f'/pharmacy/orders/{order.id}/status', data={'action': 'advance'})  # Confirmed
    db.session.refresh(para)
    assert order.status == 'Confirmed' and para.stock == stock_before - 9
    ph.post(f'/pharmacy/orders/{order.id}/status', data={'action': 'advance'})  # Packed
    ph.post(f'/pharmacy/orders/{order.id}/status', data={'action': 'advance'})  # Out for delivery
    ph.post(f'/pharmacy/orders/{order.id}/status', data={'action': 'advance'})  # blocked: unpaid
    assert order.status == 'Out for delivery'
    pc.post(f'/billing/invoices/{order.invoice_id}/pay/demo', data={'outcome': 'success'})
    ph.post(f'/pharmacy/orders/{order.id}/status', data={'action': 'advance'})
    db.session.refresh(order)
    assert order.status == 'Delivered'


# --------------------- Lab ---------------------
def test_lab_booking_result_upload_and_critical_alert(env):
    app, db, d = env
    from models import LabTest, LabOrder, Notification
    pc = client_for(app, 'pat@test.local')
    test = LabTest.query.filter_by(code='LIPID').one()
    pc.post('/lab/tests', data={'test_id': test.id, 'patient_id': d['patient_id'], 'home_collection': 'on',
                                'address': '1 Test Street', 'scheduled_date': TOMORROW.isoformat()})
    order = LabOrder.query.one()
    assert order.home_collection and order.invoice.total == test.price + 100
    order.ordered_by_doctor_id = d['doctor_id']  # simulate a doctor's order for the alert path
    db.session.commit()

    lab = client_for(app, 'lab@test.local')
    lab.post(f'/lab/orders/{order.id}', data={'action': 'advance'})
    resp = lab.post(f'/lab/orders/{order.id}', data={'action': 'result', 'result_flag': 'Normal', 'result_text': 'x'})
    assert order.status == 'Sample Collected'  # blocked until paid
    pc.post(f'/billing/invoices/{order.invoice_id}/pay/demo', data={'outcome': 'success'})
    lab.post(f'/lab/orders/{order.id}', data={'action': 'result', 'result_flag': 'Critical', 'result_text': 'LDL 250',
                                              'report': (io.BytesIO(PDF_BYTES), 'lipid.pdf')},
             content_type='multipart/form-data')
    db.session.refresh(order)
    assert order.status == 'Completed' and order.report_record_id
    assert pc.get(f'/records/{order.report_record_id}/download').data == PDF_BYTES
    assert client_for(app, 'other@test.local').get(f'/records/{order.report_record_id}/download').status_code == 403
    assert Notification.query.filter(Notification.title.like('CRITICAL%')).count() == 1


# --------------------- Records upload ---------------------
def test_upload_validates_file_content(env):
    app, db, d = env
    from models import MedicalRecord
    pc = client_for(app, 'pat@test.local')
    pc.post(f'/records/upload/{d["patient_id"]}', data={'title': 'Fake', 'record_type': 'Scan',
            'file': (io.BytesIO(b'MZ-not-a-pdf'), 'evil.pdf')}, content_type='multipart/form-data')
    assert MedicalRecord.query.count() == 0
    pc.post(f'/records/upload/{d["patient_id"]}', data={'title': 'X-ray', 'record_type': 'X-Ray',
            'file': (io.BytesIO(PDF_BYTES), 'xray.pdf')}, content_type='multipart/form-data')
    assert MedicalRecord.query.one().file_size == len(PDF_BYTES)
    assert client_for(app, 'other@test.local').post(
        f'/records/upload/{d["patient_id"]}', data={'title': 'x'}).status_code == 403


# --------------------- Reviews & search ---------------------
def test_review_only_after_completion_and_rating_shown(env):
    app, db, d = env
    from models import Doctor
    pc = client_for(app, 'pat@test.local')
    book(pc, d['doctor_id'])
    appt = latest_appt(d['patient_id'])
    pc.post(f'/appointments/{appt.id}/review', data={'rating': '5'})
    assert Doctor.query.get(d['doctor_id']).average_rating is None
    client_for(app, 'doc@test.local').post(f'/doctor/appointment/{appt.id}/status', data={'status': 'Completed'})
    pc.post(f'/appointments/{appt.id}/review', data={'rating': '4', 'comment': 'Very kind'})
    assert Doctor.query.get(d['doctor_id']).average_rating == 4
    assert b'Very kind' in pc.get(f'/patient/doctor/{d["doctor_id"]}').data


def test_symptom_and_filter_search(env):
    app, db, d = env
    pc = client_for(app, 'pat@test.local')
    page = pc.get('/patient/doctors?symptom=chest+pain').data
    assert b'Cardiology' in page and b'Asha' in page
    page = pc.get('/patient/doctors?max_fee=400').data
    assert b'Ravi' in page and b'Asha' not in page
    page = pc.get('/patient/doctors?language=hindi').data
    assert b'Asha' in page and b'Ravi' not in page


# --------------------- Front desk & IPD ---------------------
def test_check_in_queue_and_walk_in(env):
    app, db, d = env
    from models import Appointment, User
    pc = client_for(app, 'pat@test.local')
    later = (datetime.now() + timedelta(minutes=90)).replace(minute=0, second=0, microsecond=0)
    if later.date() != date.today():
        pytest.skip('too close to midnight for a same-day slot')
    book(pc, d['doctor_id'], when=date.today(), at=later.strftime('%H:%M'))
    appt = latest_appt(d['patient_id'])
    desk = client_for(app, 'desk@test.local')
    desk.post(f'/reception/appointments/{appt.id}/check-in')
    db.session.refresh(appt)
    assert appt.queue_number == 1 and appt.checked_in_at
    slot = (later + timedelta(minutes=30)).strftime('%H:%M')
    desk.post('/reception/walk-in', data={'doctor_id': d['doctor_id'], 'appointment_time': slot, 'first_name': 'Walk',
                                          'last_name': 'In', 'phone': '9111111111', 'reason': 'Fever'})
    walk = Appointment.query.order_by(Appointment.id.desc()).first()
    assert walk.patient.user.first_name == 'Walk' and walk.queue_number == 2
    assert not walk.patient.user.is_active  # no email, so no login yet
    assert desk.get('/reception/queue').status_code == 200


def test_admit_transfer_discharge_bills_stay(env):
    app, db, d = env
    from models import Admission, Bed
    desk = client_for(app, 'desk@test.local')
    bed = Bed.query.filter_by(status='Available').first()
    desk.post('/ipd/admit', data={'patient_id': d['patient_id'], 'doctor_id': d['doctor_id'], 'bed_id': bed.id,
                                  'reason': 'Observation'})
    adm = Admission.query.one()
    assert bed.status == 'Occupied'
    # a second admission of the same bed is refused
    desk.post('/ipd/admit', data={'patient_id': d['other_id'], 'doctor_id': d['doctor_id'], 'bed_id': bed.id})
    assert Admission.query.count() == 1
    adm.admitted_at = datetime.utcnow() - timedelta(days=2, hours=3)
    db.session.commit()
    desk.post(f'/ipd/admissions/{adm.id}', data={'action': 'discharge', 'discharge_summary': 'Stable, discharged home.',
                                                  'extra_description': 'ECG', 'extra_amount': '300'})
    db.session.refresh(adm)
    assert adm.status == 'Discharged' and bed.status == 'Cleaning'
    assert adm.invoice.total == 3 * bed.ward.daily_rate + 300
    assert client_for(app, 'pat@test.local').get(f'/ipd/admissions/{adm.id}/discharge.pdf').data.startswith(b'%PDF')


# --------------------- Health plans ---------------------
def test_plan_discount_applies_only_after_verification(env):
    app, db, d = env
    from models import Invoice
    pc = client_for(app, 'pat@test.local')
    pc.post('/patient/plan', data={'code': 'democorp', 'member_id': 'EMP-42'})
    book(pc, d['doctor_id'], at='09:00')
    assert Invoice.query.order_by(Invoice.id.desc()).first().discount == 0
    client_for(app, 'admin@test.local').post('/admin/plans', data={'action': 'verify', 'patient_id': d['patient_id']})
    book(pc, d['doctor_id'], at='09:30')
    inv = Invoice.query.order_by(Invoice.id.desc()).first()
    assert inv.discount == 100 and inv.total == 400  # 20% of 500


# --------------------- Accounts ---------------------
def test_password_reset_is_single_use(env):
    app, db, d = env
    from models import User
    from modules.account import make_reset_token
    user = User.query.filter_by(email='pat@test.local').one()
    token = make_reset_token(user)
    anon = app.test_client()
    anon.post('/forgot-password', data={'email': 'pat@test.local'})
    assert any('Reset your password' in m['subject'] for m in app.config['OUTBOX'])
    anon.post(f'/reset-password/{token}', data={'password': 'newpassword9', 'confirm_password': 'newpassword9'})
    client_for(app, 'pat@test.local', 'newpassword9')
    resp = anon.post(f'/reset-password/{token}', data={'password': 'another999', 'confirm_password': 'another999'})
    assert resp.headers['Location'].endswith('/forgot-password')


def test_staff_creation_and_role_redirects(env):
    app, db, d = env
    admin = client_for(app, 'admin@test.local')
    admin.post('/admin/staff', data={'role': 'Pharmacist', 'email': 'p2@test.local', 'first_name': 'P',
                                     'last_name': 'Two', 'password': 'temp-pass-1'})
    c = client_for(app, 'p2@test.local', 'temp-pass-1')
    assert c.get('/dashboard').headers['Location'].endswith('/pharmacy/orders')
    assert c.get('/admin/analytics').status_code == 302  # not an admin


# --------------------- Reminders, schedules, CSRF ---------------------
def test_reminders_task_requires_secret(env, monkeypatch):
    app, db, d = env
    from models import Notification
    book(client_for(app, 'pat@test.local'), d['doctor_id'])
    anon = app.test_client()
    assert anon.get('/tasks/reminders').status_code == 404
    monkeypatch.setenv('CRON_SECRET', 'cron-123')
    resp = anon.get('/tasks/reminders', headers={'Authorization': 'Bearer cron-123'})
    assert resp.status_code == 200 and resp.json['reminders_sent'] == 1
    assert Notification.query.filter_by(title='Reminder: appointment tomorrow').count() == 1


def test_weekly_schedule_generates_availability(env):
    app, db, d = env
    from models import DoctorAvailability
    doc = client_for(app, 'doc2@test.local')
    form = {'action': 'save'}
    for wd in range(7):
        form.update({f'on_{wd}': 'on', f'start_{wd}': '09:00', f'end_{wd}': '13:00'})
    doc.post('/doctor/schedule/', data=form)
    before = DoctorAvailability.query.filter_by(doctor_id=d['other_doctor_id']).count()
    doc.post('/doctor/schedule/', data={'action': 'generate', 'weeks': '2'})
    after = DoctorAvailability.query.filter_by(doctor_id=d['other_doctor_id']).count()
    assert after - before == 14 - 4  # 4 days were already set by hand


def test_csrf_enforced_on_forms(env):
    app, db, d = env
    app.config['WTF_CSRF_ENABLED'] = True
    try:
        c = app.test_client()
        assert c.post('/login', data={'email': 'pat@test.local', 'password': 'password1'}).status_code in (200, 400)
        assert c.get('/dashboard').status_code == 302  # not logged in
    finally:
        app.config['WTF_CSRF_ENABLED'] = False


# --------------------- Every page renders for every role ---------------------
ROLE_PAGES = {
    'pat@test.local': ['/patient/dashboard', '/patient/doctors', '/patient/history', '/lab/tests', '/billing/invoices',
                       '/pharmacy/my-orders', '/patient/family', '/patient/plan', '/patient/access-log',
                       '/notifications', '/account/password', '/patient/profile'],
    'doc@test.local': ['/doctor/dashboard', '/doctor/schedule/', '/doctor/availability', '/ipd/admissions', '/ipd/beds',
                       '/reception/queue', '/notifications'],
    'admin@test.local': ['/admin/dashboard', '/admin/analytics', '/admin/staff', '/admin/plans', '/admin/audit',
                         '/admin/doctors', '/admin/patients', '/billing/invoices', '/reception/', '/reception/walk-in',
                         '/ipd/beds', '/ipd/admit?q=Meera', '/pharmacy/orders', '/pharmacy/inventory', '/lab/orders',
                         '/lab/catalog/manage'],
    'desk@test.local': ['/reception/', '/reception/walk-in?q=meera', '/billing/invoices', '/ipd/beds'],
    'pharma@test.local': ['/pharmacy/orders', '/pharmacy/inventory'],
    'lab@test.local': ['/lab/orders', '/lab/catalog/manage'],
}


@pytest.mark.parametrize('email', list(ROLE_PAGES))
def test_pages_render(env, email):
    app, db, d = env
    book(client_for(app, 'pat@test.local'), d['doctor_id'], online=True)
    c = client_for(app, email)
    for page in ROLE_PAGES[email]:
        resp = c.get(page)
        assert resp.status_code == 200, f'{email} {page} -> {resp.status_code}'
    anon = app.test_client()
    for page in ('/', '/login', '/register', '/forgot-password', '/manifest.webmanifest', '/service-worker.js'):
        assert anon.get(page).status_code == 200, page
