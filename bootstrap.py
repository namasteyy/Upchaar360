"""
Database bootstrap helpers shared by the CLI scripts and the protected /setup-db route.

- ensure_schema():   create tables and upgrade the old appointment unique constraint
- ensure_roles():    Admin / Doctor / Patient roles
- ensure_admin():    initial admin from ADMIN_EMAIL / ADMIN_PASSWORD (random password if unset)
- seed_departments(): default departments

All functions must be called inside an application context and are safe to run repeatedly.
"""
import os
import secrets
from datetime import datetime

from sqlalchemy import inspect, text
from werkzeug.security import generate_password_hash

from models import (db, Role, User, Admin, Department, Appointment, Drug, DrugInteraction,
                    LabTest, Ward, Bed, HealthPlan)

DEFAULT_ROLES = ('Admin', 'Doctor', 'Patient', 'Receptionist', 'Pharmacist', 'LabTechnician')
STAFF_ROLES = ('Receptionist', 'Pharmacist', 'LabTechnician')
DEFAULT_DEPARTMENTS = ('General medicine', 'Cardiology', 'Neurology', 'Pediatrics', 'Orthopedics')
OLD_APPOINTMENT_CONSTRAINT = 'uix_doctor_datetime'


def ensure_schema():
    db.create_all()
    add_missing_columns()
    upgrade_appointment_unique_index()


def add_missing_columns():
    """Lightweight migration: add columns that exist on the models but not yet in the database.

    New columns are always nullable, so existing rows stay valid. Returns the list of added columns.
    """
    engine = db.engine
    insp = inspect(engine)
    existing_tables = set(insp.get_table_names())
    added = []
    for table in db.metadata.tables.values():
        if table.name not in existing_tables:
            continue
        present = {c['name'] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in present:
                continue
            col_type = col.type.compile(dialect=engine.dialect)
            with engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col_type}'))
            added.append(f'{table.name}.{col.name}')
    if added:
        print('Added columns: ' + ', '.join(added))
    return added


def upgrade_appointment_unique_index():
    """Replace the old (doctor, date, time) unique constraint, which also blocked
    cancelled appointments, with the partial index defined on Appointment."""
    engine = db.engine
    insp = inspect(engine)
    if 'appointment' not in insp.get_table_names():
        return False
    has_old = any(
        uc.get('name') == OLD_APPOINTMENT_CONSTRAINT
        or sorted(uc.get('column_names', [])) == ['appointment_date', 'appointment_time', 'doctor_id']
        for uc in insp.get_unique_constraints('appointment')
    )
    if not has_old:
        # Make sure the partial index exists (e.g. table created before this change without the constraint)
        for idx in Appointment.__table__.indexes:
            idx.create(engine, checkfirst=True)
        return False

    if engine.dialect.name == 'sqlite':
        _rebuild_sqlite_appointment_table(engine)
    else:
        with engine.begin() as conn:
            conn.execute(text(f'ALTER TABLE appointment DROP CONSTRAINT IF EXISTS {OLD_APPOINTMENT_CONSTRAINT}'))
        for idx in Appointment.__table__.indexes:
            idx.create(engine, checkfirst=True)
    print('Upgraded appointment table: cancelled / no-show slots can now be re-booked.')
    return True


def _rebuild_sqlite_appointment_table(engine):
    """SQLite cannot drop an inline UNIQUE constraint, so rebuild the table and keep all rows and ids."""
    new_cols = [c.name for c in Appointment.__table__.columns]
    with engine.begin() as conn:
        conn.execute(text('PRAGMA foreign_keys=OFF'))
        conn.execute(text('PRAGMA legacy_alter_table=ON'))  # keep treatment.appointment_id pointing at "appointment"
        old_cols = [row[1] for row in conn.execute(text('PRAGMA table_info(appointment)'))]
        conn.execute(text('ALTER TABLE appointment RENAME TO appointment_old'))
        for (name,) in conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='appointment_old' AND sql IS NOT NULL"
        )).fetchall():
            conn.execute(text(f'DROP INDEX "{name}"'))
        Appointment.__table__.create(conn)
        cols = ', '.join(f'"{c}"' for c in new_cols if c in old_cols)
        conn.execute(text(f'INSERT INTO appointment ({cols}) SELECT {cols} FROM appointment_old'))
        conn.execute(text('DROP TABLE appointment_old'))
        conn.execute(text('PRAGMA legacy_alter_table=OFF'))
        conn.execute(text('PRAGMA foreign_keys=ON'))


def ensure_roles():
    for name in DEFAULT_ROLES:
        if not Role.query.filter_by(name=name).first():
            db.session.add(Role(name=name))
    db.session.commit()


def ensure_admin():
    """Create the initial admin if missing. Never resets an existing admin's password.

    Returns (email, password) where password is only set when a new admin was created
    with a generated password, so the caller can show it once.
    """
    email = os.environ.get('ADMIN_EMAIL', 'jannu@gmail.com').strip().lower()
    admin_role = Role.query.filter_by(name='Admin').first()
    user = User.query.filter_by(email=email).first()
    generated = None

    if not user:
        password = os.environ.get('ADMIN_PASSWORD')
        if not password:
            password = generated = secrets.token_urlsafe(12)
        user = User(email=email, password=generate_password_hash(password),
                    first_name='Admin', last_name='User', is_active=True)
        db.session.add(user)
        db.session.flush()
    if admin_role not in user.roles:
        user.roles.append(admin_role)
    if not Admin.query.filter_by(user_id=user.id).first():
        db.session.add(Admin(user_id=user.id, is_super_admin=True, last_login=datetime.utcnow()))
    db.session.commit()
    return email, generated


def seed_departments():
    for name in DEFAULT_DEPARTMENTS:
        if not Department.query.filter_by(name=name).first():
            db.session.add(Department(name=name, description=f'{name} department'))
    db.session.commit()


DEFAULT_DRUGS = [
    # name, generic, form, strength, price per unit, stock
    ('Paracetamol 500', 'paracetamol', 'Tablet', '500 mg', 2.0, 500),
    ('Amoxicillin 500', 'amoxicillin', 'Capsule', '500 mg', 8.0, 300),
    ('Azithromycin 500', 'azithromycin', 'Tablet', '500 mg', 25.0, 200),
    ('Ibuprofen 400', 'ibuprofen', 'Tablet', '400 mg', 3.0, 400),
    ('Aspirin 75', 'aspirin', 'Tablet', '75 mg', 1.5, 400),
    ('Warfarin 5', 'warfarin', 'Tablet', '5 mg', 6.0, 100),
    ('Metformin 500', 'metformin', 'Tablet', '500 mg', 2.5, 500),
    ('Atorvastatin 10', 'atorvastatin', 'Tablet', '10 mg', 7.0, 300),
    ('Clarithromycin 500', 'clarithromycin', 'Tablet', '500 mg', 30.0, 100),
    ('Amlodipine 5', 'amlodipine', 'Tablet', '5 mg', 3.0, 300),
    ('Pantoprazole 40', 'pantoprazole', 'Tablet', '40 mg', 5.0, 300),
    ('Cetirizine 10', 'cetirizine', 'Tablet', '10 mg', 1.5, 400),
    ('Salbutamol Inhaler', 'salbutamol', 'Inhaler', '100 mcg', 150.0, 40),
    ('ORS Sachet', 'oral rehydration salts', 'Powder', '21 g', 20.0, 200),
]
DEFAULT_INTERACTIONS = [
    ('aspirin', 'warfarin', 'Major', 'Increased bleeding risk.'),
    ('ibuprofen', 'warfarin', 'Major', 'Increased bleeding risk.'),
    ('aspirin', 'ibuprofen', 'Moderate', 'Ibuprofen may reduce the cardioprotective effect of aspirin.'),
    ('atorvastatin', 'clarithromycin', 'Major', 'Raised statin levels; risk of muscle damage (rhabdomyolysis).'),
    ('amlodipine', 'clarithromycin', 'Moderate', 'Raised amlodipine levels; risk of low blood pressure.'),
]
DEFAULT_LAB_TESTS = [
    # code, name, category, sample, price, tat hours
    ('CBC', 'Complete Blood Count', 'Haematology', 'Blood', 350, 12),
    ('LFT', 'Liver Function Test', 'Biochemistry', 'Blood', 650, 24),
    ('KFT', 'Kidney Function Test', 'Biochemistry', 'Blood', 600, 24),
    ('LIPID', 'Lipid Profile', 'Biochemistry', 'Blood', 550, 24),
    ('HBA1C', 'HbA1c (Glycated Haemoglobin)', 'Diabetes', 'Blood', 450, 24),
    ('FBS', 'Fasting Blood Sugar', 'Diabetes', 'Blood', 120, 6),
    ('TSH', 'Thyroid Stimulating Hormone', 'Hormones', 'Blood', 400, 24),
    ('URINE', 'Urine Routine & Microscopy', 'Pathology', 'Urine', 200, 12),
    ('XRAY-CH', 'X-Ray Chest PA View', 'Radiology', 'Imaging', 500, 4),
    ('ECG', 'Electrocardiogram (ECG)', 'Cardiology', 'In-clinic', 300, 1),
]
DEFAULT_WARDS = [
    # name, type, daily rate, bed count
    ('General Ward A', 'General', 1500, 10),
    ('Semi-Private B', 'Semi-private', 3000, 6),
    ('Private Suites', 'Private', 6000, 4),
    ('ICU', 'ICU', 12000, 4),
]
DEFAULT_PLANS = [
    ('Upchaar360 Care Membership', 'CARE10', 'Membership', None, 10, 'consultation,lab,pharmacy'),
    ('Corporate Wellness (Demo Corp)', 'DEMOCORP', 'Corporate', 'Demo Corp Pvt Ltd', 20, 'consultation,lab'),
]


def seed_catalogs():
    """Seed drug master, interactions, lab tests, wards/beds and health plans if empty."""
    if not Drug.query.first():
        for name, generic, form, strength, price, stock in DEFAULT_DRUGS:
            db.session.add(Drug(name=name, generic_name=generic, form=form, strength=strength,
                                price=price, stock=stock, reorder_level=20))
    if not DrugInteraction.query.first():
        for a, b, sev, desc in DEFAULT_INTERACTIONS:
            a, b = sorted((a, b))
            db.session.add(DrugInteraction(generic_a=a, generic_b=b, severity=sev, description=desc))
    if not LabTest.query.first():
        for code, name, cat, sample, price, tat in DEFAULT_LAB_TESTS:
            db.session.add(LabTest(code=code, name=name, category=cat, sample_type=sample, price=price,
                                   turnaround_hours=tat, home_collection=sample in ('Blood', 'Urine')))
    if not Ward.query.first():
        for name, wtype, rate, count in DEFAULT_WARDS:
            ward = Ward(name=name, ward_type=wtype, daily_rate=rate)
            db.session.add(ward)
            db.session.flush()
            prefix = ''.join(w[0] for w in name.split()[:2]).upper()
            for i in range(1, count + 1):
                db.session.add(Bed(ward_id=ward.id, number=f'{prefix}-{i:02d}'))
    if not HealthPlan.query.first():
        for name, code, kind, company, disc, covers in DEFAULT_PLANS:
            db.session.add(HealthPlan(name=name, code=code, kind=kind, company_name=company,
                                      discount_percent=disc, covers=covers))
    db.session.commit()


def bootstrap_all():
    ensure_schema()
    ensure_roles()
    email, generated = ensure_admin()
    seed_departments()
    seed_catalogs()
    return email, generated


def auto_upgrade(app):
    """Bring an existing database up to date when the app starts (e.g. after a Vercel deploy).

    Additive only: creates missing tables and columns, adds new roles and seeds empty catalogues.
    It never creates or changes the admin account. Disable with AUTO_MIGRATE=0.
    """
    import logging
    if os.environ.get('AUTO_MIGRATE', '1') == '0' or app.config.get('TESTING'):
        return
    with app.app_context():
        try:
            ensure_schema()
            ensure_roles()
            seed_departments()
            seed_catalogs()
        except Exception:
            # Another instance may be upgrading at the same moment; never block startup on this.
            db.session.rollback()
            logging.getLogger(__name__).exception('Automatic database upgrade failed; run /setup-db or scripts/db_init.py')
