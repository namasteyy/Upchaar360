# Hospital Management System

A role-based hospital management web application for handling patient registrations, doctor schedules, appointment booking, and treatment records.

## Features

### Patients
- Register, log in, reset a forgotten password by email, change password
- Find doctors by **symptom** ("chest pain" -> Cardiology), name, department, language, fee and rating; see the next available day
- Verified doctor profiles with ratings and reviews from completed visits
- Book **in-person or video** consultations, reschedule or cancel (automatic refund if already paid)
- **Pay online** (Razorpay: UPI, cards, net-banking) or at the hospital; download PDF invoices
- **Video consultations**: secure room link, opens 15 minutes before the start
- **Family profiles**: book and manage care for children, parents or a spouse from one account
- **Lab tests**: book from the catalogue with optional home sample collection; reports appear in your records
- **Medicines**: order straight from a prescription for home delivery or pickup, and track the order
- **Health plans**: link a corporate, insurance or membership plan for automatic discounts (verified by the hospital)
- Health records: visits, vitals, prescriptions (signed PDF with a public verification link), lab results and uploaded documents
- In-app notifications plus email/SMS for bookings, payments, results and reminders
- "Who viewed my records" access log
- Installable app (PWA) with an offline page

### Doctors
- Dashboard with today's queue (video badge, token number, check-in status, allergy alerts)
- **Weekly schedule** templates that publish availability automatically, plus leave blocking
- Consultation screen: vitals, structured e-prescription with medicine search, **allergy and drug-interaction checks**, lab orders, follow-up
- Join video consultations, see in-patients, get alerts for results (critical results are escalated by email/SMS)
- Patient charts limited to patients under their care (appointment, admission or lab order)

### Front desk (Receptionist)
- Today's appointments, check-in with queue tokens, no-show marking
- Walk-in registration and same-day booking
- Desk payments (cash / card / UPI) and a big-screen queue display
- Admissions and bed board

### Pharmacy (Pharmacist)
- Order queue: confirm (stock is reserved), pack, dispatch, deliver; cancellations restock
- Inventory with low-stock alerts and restocking

### Laboratory (Lab technician)
- Worklist from sample collection to result release, PDF/image report upload
- Results held until the bill is paid; critical values alert the ordering doctor
- Test catalogue and pricing

### In-patients (IPD)
- Bed board across wards, admit, transfer, discharge with a summary PDF and an automatic final bill for the stay

### Admin
- Everything above, plus staff accounts, doctor licence verification, health plans and member verification
- **Analytics**: revenue by month and service, no-show and cancellation rates, video share, bed occupancy, lab turnaround, top-rated doctors
- **Audit log** of every view, change and download of patient data
- Manage doctors, patients and appointments; CSV export

## Setup & Configuration

No credentials are hard-coded. Configure the app with environment variables:

| Variable | Required | Purpose |
|---|---|---|
| `SECRET_KEY` | **Yes in production** | Signs sessions. The app refuses to start on a deployed host without it. Generate one with `python -c "import secrets; print(secrets.token_hex(32))"`. |
| `DATABASE_URL` | Production | PostgreSQL URL. Falls back to local SQLite (`instance/hmdbms.sql`). |
| `ADMIN_EMAIL` | No | Email of the initial admin (default `jannu@gmail.com`). |
| `ADMIN_PASSWORD` | No | Password for the initial admin. If unset, a random one is generated and printed once. An existing admin's password is never changed. |
| `SETUP_TOKEN` | Only for first deploy | Enables `/setup-db?token=<SETUP_TOKEN>` on hosts without a shell (e.g. Vercel). Remove it after setup; the route returns 404 when it is unset. |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` | For online payments | Enables Razorpay checkout. Without them, online payment uses a **demo gateway** in local development only. |
| `RAZORPAY_WEBHOOK_SECRET` | Recommended | Verifies `POST /billing/webhooks/razorpay`, which confirms payments even if the patient closes the browser. |
| `ALLOW_DEMO_PAYMENTS` | No | Set to `1` to allow the demo gateway on a deployed demo site. Never set it on a real hospital deployment. |
| `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_USE_TLS`, `MAIL_FROM` | For email | SMTP settings for notifications and password-reset emails. Without them, notifications are in-app only. |
| `SMS_WEBHOOK_URL` | No | Receives `POST {"to", "message"}` for SMS / WhatsApp via your provider. |
| `APP_BASE_URL` | Recommended | Public URL used in email links, e.g. `https://hospital.example.com`. |
| `CRON_SECRET` | For reminders | Protects `GET /tasks/reminders` (Vercel Cron sends it automatically; see `vercel.json`). |
| `VIDEO_BASE_URL` | No | Video server for consultation rooms (default `https://meet.jit.si`; use a self-hosted Jitsi or JaaS for production). |

**Local development**

```bash
pip install -r requirements.txt
python db_init.py        # create tables, roles, admin, departments
python seed_minimal.py   # optional demo doctors + availability
python app.py
```

Demo doctors created by `seed_minimal.py` use the password `doctor123`. They are for local use only; do not run the seeder against a production database.

Running `db_init.py` (or `/setup-db`) again on an existing database is safe: it adds new tables and columns, upgrades old constraints and seeds the medicine, lab-test, ward and health-plan catalogues only when they are empty.

**Staff accounts:** log in as admin and open *Hospital -> Staff accounts* to create receptionists, pharmacists and lab technicians.

**Reminders:** run `flask --app app send-reminders` daily (or let Vercel Cron call `/tasks/reminders`). It reminds patients about tomorrow's appointments and follow-ups and keeps two weeks of doctor availability published from weekly schedules.

**Tests**

```bash
pip install pytest
python -m pytest tests
```

## Premium Responsive Experience

The Hospital Management System has been fully optimized for a **seamless multi-device experience**, ensuring clinicians and patients can access critical data on any screen size.

- **Multi-Device Support**: Specially tailored layouts for **mobile phones, tablets, and laptops**.
- **Responsive Dashboards**: All Admin, Doctor, and Patient dashboards now feature **horizontal-scroll enabled data tables** and stacking grid layouts.
- **Mobile Navigation**: A dedicated slide-out mobile menu for the landing page and a standard Bootstrap collapse menu for the internal application.
- **Glassmorphism & 3D Effects**: Maintained high-end visual fidelity (glassmorphism, 3D tilt, magnetic buttons) while ensuring performance on mobile browsers.
- **Touch-Friendly UI**: Larger hit targets for buttons and interactive elements to improve usability on touchscreens.

## Technologies

- Backend: Flask
- Frontend: Jinja2 templates, Vanilla CSS3 (Custom Design System), HTML5
- Database: PostgreSQL in production, SQLite locally (via SQLAlchemy / Flask‑SQLAlchemy)
- Payments: Razorpay; PDFs: fpdf2; video: Jitsi-compatible rooms
- Security: CSRF protection on every form, role- and care-relationship-based access, audit log
- Authentication: Flask‑Login
- Forms & validation: Flask‑WTF
- Interactivity: IntersectionObserver API, custom CSS Keyframe animations, magnetic logic.

## Database Schema (High Level)

- `user` with many‑to‑many `role`
- `admin`, `doctor`, `patient` profiles (one‑to‑one with `user`)
- `department` (one‑to‑many with `doctor`)
- `appointment` (many‑to‑one with `doctor` and `patient`)
- `treatment` (one‑to‑one with `appointment`)
- `doctor_availability` (one‑to‑many with `doctor`)
- `medical_record` (one‑to‑many with `patient`, optional uploaded file)
- `invoice`, `invoice_item`, `payment`, `health_plan`
- `notification`, `review`, `audit_log`
- `drug`, `drug_interaction`, `prescription_item`, `medicine_order`, `medicine_order_item`
- `lab_test`, `lab_order`
- `ward`, `bed`, `admission`
- `schedule_template`

Code layout: `app.py` (core routes), `modules/` (one Flask blueprint per feature), `services/` (billing, notifications, PDFs, clinical checks, appointment events), `auth_utils.py` (access control and audit), `bootstrap.py` (schema upgrade and seed data).
