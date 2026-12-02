"""
Database Models for Hospital Management System

Models:
- Role: User roles (Admin, Doctor, Patient)
- User: Base user model with authentication
- Admin: Admin user profile
- Doctor: Doctor profile with specialization
- Patient: Patient profile with medical info
- Department: Medical departments/specializations
- DoctorAvailability: Doctor availability slots
- Appointment: Appointment booking system
- Treatment: Treatment records linked to appointments
- MedicalRecord: Additional patient medical records

Relationships:
- User (1) -> (many) Roles
- Doctor (1) -> (many) Appointments
- Patient (1) -> (many) Appointments
- Doctor (1) -> (many) Availability Slots
- Department (1) -> (many) Doctors
- Appointment (1) -> (1) Treatment
- Patient (1) -> (many) MedicalRecords
"""

from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from datetime import datetime
from sqlalchemy import Index, text

# initializing sqlalchemy
db = SQLAlchemy()

# this table is for user roles (many to many)
user_roles = db.Table('user_roles',
    db.Column('user_id', db.Integer, db.ForeignKey('user.id'), primary_key=True),
    db.Column('role_id', db.Integer, db.ForeignKey('role.id'), primary_key=True)
)


class Role(db.Model):
    """User roles for RBAC"""
    __tablename__ = 'role'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)  # Admin, Doctor, Patient
    
    def __repr__(self):
        # printing the role name
        return '<Role %r>' % self.name


class User(db.Model, UserMixin):
    """Base User model with authentication"""
    __tablename__ = 'user'
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password = db.Column(db.String(255), nullable=False)
    first_name = db.Column(db.String(100), nullable=False) # first name
    last_name = db.Column(db.String(100), nullable=False) # last name
    phone = db.Column(db.String(15)) # phone number
    address = db.Column(db.Text)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    roles = db.relationship('Role', secondary=user_roles, backref='users')
    
    def has_role(self, role_name):
        """Check if user has a specific role"""
        return any(role.name == role_name for role in self.roles)
    
    def __repr__(self):
        return '<User %r>' % self.email

class Admin(db.Model):
    """Admin user profile (predefined)"""
    __tablename__ = 'admin'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), unique=True, nullable=False)
    is_super_admin = db.Column(db.Boolean, default=False)  # For multi-level admin
    last_login = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Relationships
    user = db.relationship('User', backref='admin_profile')
    
    def __repr__(self):
        return f'<Admin {self.user.first_name} {self.user.last_name}>'


class Department(db.Model):
    """Medical departments/specializations"""
    __tablename__ = 'department'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False, index=True)
    description = db.Column(db.Text)
    head_doctor_id = db.Column(db.Integer, db.ForeignKey('doctor.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Relationships
    doctors = db.relationship('Doctor', backref='department', lazy='dynamic', foreign_keys='Doctor.department_id')
    
    def __repr__(self):
        return f'<Department {self.name}>'

class Doctor(db.Model):
    """Doctor profile with specialization"""
    __tablename__ = 'doctor'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), unique=True, nullable=False, index=True)
    department_id = db.Column(db.Integer, db.ForeignKey('department.id'), nullable=False, index=True)
    specialization = db.Column(db.String(100), nullable=False)
    license_number = db.Column(db.String(50), unique=True, nullable=False)
    qualification = db.Column(db.String(200))
    experience_years = db.Column(db.Integer, default=0)
    is_available = db.Column(db.Boolean, default=True)
    consultation_fee = db.Column(db.Float, default=0.0)
    bio = db.Column(db.Text)
    languages = db.Column(db.String(200))  # e.g. "English, Hindi"
    is_verified = db.Column(db.Boolean, default=False)  # licence verified by admin
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Relationships
    user = db.relationship('User', backref='doctor_profile')
    appointments = db.relationship('Appointment', backref='doctor', lazy='dynamic', foreign_keys='Appointment.doctor_id')
    availability_slots = db.relationship('DoctorAvailability', backref='doctor', lazy='dynamic')
    
    @property
    def full_name(self):
        return f'Dr. {self.user.first_name} {self.user.last_name}'

    @property
    def average_rating(self):
        ratings = [r.rating for r in self.reviews]
        return round(sum(ratings) / len(ratings), 1) if ratings else None

    @property
    def review_count(self):
        return len(self.reviews)

    def __repr__(self):
        return f'<Doctor Dr. {self.user.first_name} {self.user.last_name}>'

class DoctorAvailability(db.Model):
    """Doctor availability slots"""
    __tablename__ = 'doctor_availability'
    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctor.id'), nullable=False, index=True)
    date = db.Column(db.Date, nullable=False, index=True)
    day_of_week = db.Column(db.String(10))  # Monday, Tuesday, etc.
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    slot_duration = db.Column(db.Integer, default=30)  # Slot duration in minutes
    is_available = db.Column(db.Boolean, default=True)
    is_recurring = db.Column(db.Boolean, default=False)  # For recurring slots
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    def __repr__(self):
        return f'<Availability {self.date} {self.start_time}-{self.end_time}>'

class Patient(db.Model):
    """Patient profile with medical information"""
    __tablename__ = 'patient'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), unique=True, nullable=False, index=True)
    date_of_birth = db.Column(db.Date)
    age = db.Column(db.Integer)
    gender = db.Column(db.String(10))  # Male, Female, Other
    blood_group = db.Column(db.String(5))  # A+, B+, etc.
    weight = db.Column(db.Float)  # in kg
    height = db.Column(db.Float)  # in cm
    emergency_contact = db.Column(db.String(15))
    emergency_contact_name = db.Column(db.String(100))
    allergies = db.Column(db.Text)
    medical_history = db.Column(db.Text)
    chronic_diseases = db.Column(db.Text)
    # Family members are Patient rows managed by a guardian patient (no login of their own)
    guardian_patient_id = db.Column(db.Integer, db.ForeignKey('patient.id'), index=True)
    relation = db.Column(db.String(30))  # Child, Parent, Spouse, ...
    health_plan_id = db.Column(db.Integer, db.ForeignKey('health_plan.id'))
    plan_member_id = db.Column(db.String(60))
    plan_verified = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    user = db.relationship('User', backref='patient_profile')
    appointments = db.relationship('Appointment', backref='patient', lazy='dynamic', foreign_keys='Appointment.patient_id')
    medical_records = db.relationship('MedicalRecord', backref='patient', lazy='dynamic')
    dependents = db.relationship('Patient', backref=db.backref('guardian', remote_side=[id]),
                                 foreign_keys=[guardian_patient_id])
    health_plan = db.relationship('HealthPlan')

    @property
    def full_name(self):
        return f'{self.user.first_name} {self.user.last_name}'

    @property
    def is_dependent(self):
        return self.guardian_patient_id is not None

    def __repr__(self):
        return f'<Patient {self.user.first_name} {self.user.last_name}>'

class Appointment(db.Model):
    """Appointment booking system"""
    __tablename__ = 'appointment'
    # Only active appointments occupy a slot, so a cancelled / no-show slot can be booked again.
    __table_args__ = (
        Index(
            'uix_doctor_datetime_active',
            'doctor_id', 'appointment_date', 'appointment_time',
            unique=True,
            postgresql_where=text("status NOT IN ('Cancelled', 'No-Show')"),
            sqlite_where=text("status NOT IN ('Cancelled', 'No-Show')"),
        ),
    )
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patient.id'), nullable=False, index=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctor.id'), nullable=False, index=True)
    appointment_date = db.Column(db.Date, nullable=False, index=True)
    appointment_time = db.Column(db.Time, nullable=False)
    status = db.Column(db.String(20), default='Booked', index=True)  # Booked, Completed, Cancelled, No-Show
    reason = db.Column(db.Text)
    notes = db.Column(db.Text)  # Notes from patient about symptoms
    is_online = db.Column(db.Boolean, default=False)  # Online or in-person
    meeting_link = db.Column(db.String(255))  # For online appointments
    checked_in_at = db.Column(db.DateTime)
    queue_number = db.Column(db.Integer)
    booked_by_user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    treatment = db.relationship('Treatment', backref='appointment', uselist=False, cascade='all, delete-orphan')
    
    def __repr__(self):
        return f'<Appointment {self.id} - {self.status}>'


class Treatment(db.Model):
    """Treatment records linked to appointments"""
    __tablename__ = 'treatment'
    id = db.Column(db.Integer, primary_key=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey('appointment.id'), unique=True, nullable=False, index=True)
    diagnosis = db.Column(db.Text, nullable=False)
    prescription = db.Column(db.Text)
    medicines = db.Column(db.Text)  # Detailed medicine info with dosage
    notes = db.Column(db.Text)
    follow_up_date = db.Column(db.Date)
    follow_up_required = db.Column(db.Boolean, default=False)
    # Vitals recorded during the visit
    bp_systolic = db.Column(db.Integer)
    bp_diastolic = db.Column(db.Integer)
    pulse = db.Column(db.Integer)
    temperature = db.Column(db.Float)  # Celsius
    spo2 = db.Column(db.Integer)
    weight = db.Column(db.Float)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    items = db.relationship('PrescriptionItem', backref='treatment', cascade='all, delete-orphan',
                            order_by='PrescriptionItem.id')
    
    def __repr__(self):
        return f'<Treatment for Appointment {self.appointment_id}>'


class MedicalRecord(db.Model):
    """Additional patient medical records"""
    __tablename__ = 'medical_record'
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patient.id'), nullable=False, index=True)
    record_type = db.Column(db.String(50), nullable=False)  # Lab Report, X-Ray, Test, etc.
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    file_path = db.Column(db.String(255))  # For storing document URLs/paths
    file_name = db.Column(db.String(255))
    mime_type = db.Column(db.String(100))
    file_size = db.Column(db.Integer)
    file_data = db.Column(db.LargeBinary)  # stored in DB so it works on read-only hosts (Vercel)
    uploaded_by_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    recorded_date = db.Column(db.Date, nullable=False, default=datetime.now)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    def __repr__(self):
        return f'<MedicalRecord {self.record_type} - {self.patient_id}>'


# =====================================================================
# Billing, payments and health plans
# =====================================================================
class HealthPlan(db.Model):
    """Corporate, insurance or membership plan that discounts covered services"""
    __tablename__ = 'health_plan'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    code = db.Column(db.String(30), unique=True, nullable=False)
    kind = db.Column(db.String(20), default='Corporate')  # Corporate | Insurance | Membership
    company_name = db.Column(db.String(120))
    discount_percent = db.Column(db.Float, default=0.0)
    covers = db.Column(db.String(100), default='consultation,lab,pharmacy')  # comma separated invoice kinds
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def covers_kind(self, kind):
        return kind in [c.strip() for c in (self.covers or '').split(',')]


class Invoice(db.Model):
    __tablename__ = 'invoice'
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(30), unique=True, index=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patient.id'), nullable=False, index=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey('appointment.id'), index=True)
    kind = db.Column(db.String(20), nullable=False, default='consultation')  # consultation | lab | pharmacy | admission
    subtotal = db.Column(db.Float, default=0.0)
    discount = db.Column(db.Float, default=0.0)
    tax = db.Column(db.Float, default=0.0)
    total = db.Column(db.Float, default=0.0)
    status = db.Column(db.String(20), default='Unpaid', index=True)  # Unpaid | Paid | Refunded | Void
    notes = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    paid_at = db.Column(db.DateTime)

    patient = db.relationship('Patient', backref=db.backref('invoices', lazy='dynamic'))
    appointment = db.relationship('Appointment', backref=db.backref('invoices', lazy='dynamic'))
    items = db.relationship('InvoiceItem', backref='invoice', cascade='all, delete-orphan', order_by='InvoiceItem.id')
    payments = db.relationship('Payment', backref='invoice', cascade='all, delete-orphan', order_by='Payment.id')


class InvoiceItem(db.Model):
    __tablename__ = 'invoice_item'
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoice.id'), nullable=False, index=True)
    description = db.Column(db.String(255), nullable=False)
    quantity = db.Column(db.Integer, default=1)
    unit_price = db.Column(db.Float, default=0.0)
    amount = db.Column(db.Float, default=0.0)


class Payment(db.Model):
    __tablename__ = 'payment'
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoice.id'), nullable=False, index=True)
    provider = db.Column(db.String(20), nullable=False)  # razorpay | demo | cash | card-desk
    provider_order_id = db.Column(db.String(100), index=True)
    provider_payment_id = db.Column(db.String(100), unique=True)
    amount = db.Column(db.Float, nullable=False)
    status = db.Column(db.String(20), default='Created')  # Created | Captured | Failed | Refunded
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# =====================================================================
# Notifications, reviews, audit
# =====================================================================
class Notification(db.Model):
    __tablename__ = 'notification'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    title = db.Column(db.String(150), nullable=False)
    body = db.Column(db.Text)
    link = db.Column(db.String(255))
    is_read = db.Column(db.Boolean, default=False, index=True)
    email_sent = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    user = db.relationship('User', backref=db.backref('notifications', lazy='dynamic'))


class Review(db.Model):
    __tablename__ = 'review'
    id = db.Column(db.Integer, primary_key=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey('appointment.id'), unique=True, nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctor.id'), nullable=False, index=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patient.id'), nullable=False)
    rating = db.Column(db.Integer, nullable=False)  # 1..5
    comment = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    doctor = db.relationship('Doctor', backref='reviews')
    patient = db.relationship('Patient')
    appointment = db.relationship('Appointment', backref=db.backref('review', uselist=False))


class AuditLog(db.Model):
    """Append-only record of who viewed or changed patient data"""
    __tablename__ = 'audit_log'
    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey('user.id'), index=True)
    actor_role = db.Column(db.String(30))
    action = db.Column(db.String(30), nullable=False)  # VIEW | CREATE | UPDATE | DELETE | DOWNLOAD | EXPORT
    entity = db.Column(db.String(50), nullable=False)
    entity_id = db.Column(db.String(50))
    patient_id = db.Column(db.Integer, db.ForeignKey('patient.id'), index=True)
    ip = db.Column(db.String(64))
    detail = db.Column(db.String(255))

    actor = db.relationship('User')


# =====================================================================
# Prescriptions & pharmacy
# =====================================================================
class Drug(db.Model):
    __tablename__ = 'drug'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False, index=True)  # brand / display name
    generic_name = db.Column(db.String(120), nullable=False, index=True)
    form = db.Column(db.String(40))  # Tablet, Syrup, Injection...
    strength = db.Column(db.String(40))
    price = db.Column(db.Float, default=0.0)  # per unit
    stock = db.Column(db.Integer, default=0)
    reorder_level = db.Column(db.Integer, default=20)
    requires_prescription = db.Column(db.Boolean, default=True)
    is_active = db.Column(db.Boolean, default=True)

    @property
    def is_low_stock(self):
        return (self.stock or 0) <= (self.reorder_level or 0)


class DrugInteraction(db.Model):
    """Known interaction between two generic drug names (stored lower-case, a < b)"""
    __tablename__ = 'drug_interaction'
    id = db.Column(db.Integer, primary_key=True)
    generic_a = db.Column(db.String(120), nullable=False, index=True)
    generic_b = db.Column(db.String(120), nullable=False, index=True)
    severity = db.Column(db.String(20), default='Moderate')  # Minor | Moderate | Major
    description = db.Column(db.String(255))


class PrescriptionItem(db.Model):
    __tablename__ = 'prescription_item'
    id = db.Column(db.Integer, primary_key=True)
    treatment_id = db.Column(db.Integer, db.ForeignKey('treatment.id'), nullable=False, index=True)
    drug_id = db.Column(db.Integer, db.ForeignKey('drug.id'))
    drug_name = db.Column(db.String(120), nullable=False)
    dosage = db.Column(db.String(60))       # e.g. 500 mg
    frequency = db.Column(db.String(60))    # e.g. 1-0-1
    duration_days = db.Column(db.Integer)
    quantity = db.Column(db.Integer)
    instructions = db.Column(db.String(255))

    drug = db.relationship('Drug')


class MedicineOrder(db.Model):
    __tablename__ = 'medicine_order'
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patient.id'), nullable=False, index=True)
    treatment_id = db.Column(db.Integer, db.ForeignKey('treatment.id'))
    status = db.Column(db.String(30), default='Placed', index=True)
    # Placed -> Confirmed -> Packed -> Out for delivery -> Delivered ; or Cancelled
    delivery_type = db.Column(db.String(20), default='Home delivery')  # Home delivery | Pickup
    delivery_address = db.Column(db.Text)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoice.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    patient = db.relationship('Patient', backref=db.backref('medicine_orders', lazy='dynamic'))
    treatment = db.relationship('Treatment')
    invoice = db.relationship('Invoice')
    items = db.relationship('MedicineOrderItem', backref='order', cascade='all, delete-orphan')

    @property
    def total(self):
        return round(sum(i.quantity * i.unit_price for i in self.items), 2)


class MedicineOrderItem(db.Model):
    __tablename__ = 'medicine_order_item'
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('medicine_order.id'), nullable=False, index=True)
    drug_id = db.Column(db.Integer, db.ForeignKey('drug.id'), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    unit_price = db.Column(db.Float, nullable=False)

    drug = db.relationship('Drug')


# =====================================================================
# Diagnostics (lab)
# =====================================================================
class LabTest(db.Model):
    __tablename__ = 'lab_test'
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False)
    name = db.Column(db.String(150), nullable=False)
    category = db.Column(db.String(60))
    sample_type = db.Column(db.String(40))
    price = db.Column(db.Float, default=0.0)
    turnaround_hours = db.Column(db.Integer, default=24)
    home_collection = db.Column(db.Boolean, default=True)
    description = db.Column(db.Text)
    is_active = db.Column(db.Boolean, default=True)


class LabOrder(db.Model):
    __tablename__ = 'lab_order'
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patient.id'), nullable=False, index=True)
    test_id = db.Column(db.Integer, db.ForeignKey('lab_test.id'), nullable=False)
    appointment_id = db.Column(db.Integer, db.ForeignKey('appointment.id'))
    ordered_by_doctor_id = db.Column(db.Integer, db.ForeignKey('doctor.id'))
    status = db.Column(db.String(30), default='Ordered', index=True)
    # Ordered -> Sample Collected -> Processing -> Completed ; or Cancelled
    home_collection = db.Column(db.Boolean, default=False)
    collection_address = db.Column(db.Text)
    scheduled_date = db.Column(db.Date)
    result_text = db.Column(db.Text)
    result_flag = db.Column(db.String(20))  # Normal | Abnormal | Critical
    report_record_id = db.Column(db.Integer, db.ForeignKey('medical_record.id'))
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoice.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    completed_at = db.Column(db.DateTime)

    patient = db.relationship('Patient', backref=db.backref('lab_orders', lazy='dynamic'))
    test = db.relationship('LabTest')
    ordered_by = db.relationship('Doctor')
    report = db.relationship('MedicalRecord')
    invoice = db.relationship('Invoice')


# =====================================================================
# In-patient (IPD)
# =====================================================================
class Ward(db.Model):
    __tablename__ = 'ward'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    ward_type = db.Column(db.String(40))  # General | Semi-private | Private | ICU
    daily_rate = db.Column(db.Float, default=0.0)

    beds = db.relationship('Bed', backref='ward', order_by='Bed.number')


class Bed(db.Model):
    __tablename__ = 'bed'
    __table_args__ = (db.UniqueConstraint('ward_id', 'number', name='uix_ward_bed'),)
    id = db.Column(db.Integer, primary_key=True)
    ward_id = db.Column(db.Integer, db.ForeignKey('ward.id'), nullable=False, index=True)
    number = db.Column(db.String(10), nullable=False)
    status = db.Column(db.String(20), default='Available')  # Available | Occupied | Cleaning | Maintenance


class Admission(db.Model):
    __tablename__ = 'admission'
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patient.id'), nullable=False, index=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctor.id'), nullable=False)
    bed_id = db.Column(db.Integer, db.ForeignKey('bed.id'), nullable=False)
    reason = db.Column(db.Text)
    status = db.Column(db.String(20), default='Admitted', index=True)  # Admitted | Discharged
    admitted_at = db.Column(db.DateTime, default=datetime.utcnow)
    discharged_at = db.Column(db.DateTime)
    discharge_summary = db.Column(db.Text)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoice.id'))

    patient = db.relationship('Patient', backref=db.backref('admissions', lazy='dynamic'))
    doctor = db.relationship('Doctor')
    bed = db.relationship('Bed')
    invoice = db.relationship('Invoice')


# =====================================================================
# Scheduling templates
# =====================================================================
class ScheduleTemplate(db.Model):
    """Recurring weekly schedule used to generate DoctorAvailability rows"""
    __tablename__ = 'schedule_template'
    __table_args__ = (db.UniqueConstraint('doctor_id', 'weekday', name='uix_doctor_weekday'),)
    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctor.id'), nullable=False, index=True)
    weekday = db.Column(db.Integer, nullable=False)  # 0 = Monday
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    is_active = db.Column(db.Boolean, default=True)
