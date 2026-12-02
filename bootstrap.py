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

from models import db, Role, User, Admin, Department, Appointment

DEFAULT_ROLES = ('Admin', 'Doctor', 'Patient')
DEFAULT_DEPARTMENTS = ('General medicine', 'Cardiology', 'Neurology', 'Pediatrics', 'Orthopedics')
OLD_APPOINTMENT_CONSTRAINT = 'uix_doctor_datetime'


def ensure_schema():
    db.create_all()
    upgrade_appointment_unique_index()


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


def bootstrap_all():
    ensure_schema()
    ensure_roles()
    email, generated = ensure_admin()
    seed_departments()
    return email, generated
