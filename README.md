<div align="center">

# Upchaar360

**A complete, role-based hospital management platform: from booking and video consultations to pharmacy, lab, in-patient care and billing.**

[![CI](https://github.com/namasteyy/Upchaar360/actions/workflows/ci.yml/badge.svg)](https://github.com/namasteyy/Upchaar360/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.0-000000?logo=flask&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-ready-4169E1?logo=postgresql&logoColor=white)
![Tests](https://img.shields.io/badge/tests-48%20passing-2ea44f)
![PWA](https://img.shields.io/badge/PWA-installable-5A0FC8)

[Live demo](https://hospitalplus.vercel.app) · [System design](docs/SYSTEM_DESIGN.md) · [Report an issue](../../issues/new/choose)

<img src="docs/screenshots/landing.png" alt="Upchaar360 landing page" width="900">

</div>

---

## Contents

- [Why Upchaar360](#why-upchaar360)
- [Screenshots](#screenshots)
- [Features](#features)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Deployment](#deployment)
- [Project structure](#project-structure)
- [Testing](#testing)
- [Security & privacy](#security--privacy)
- [Roadmap](#roadmap)
- [Author](#author)

## Why Upchaar360

*Upchaar* (उपचार) means **treatment**; *360* means the whole journey. Many hospitals still run on paper
registers or disconnected tools, which causes double bookings, lost records and slow billing.
Upchaar360 puts every step of care in one place, for every person involved:

| Role | What they get |
|---|---|
| **Patients & families** | Find the right doctor, book in-person or video visits, pay online, order medicines and lab tests, and keep every record in one place |
| **Doctors** | A focused consultation screen with vitals, e-prescriptions, allergy and drug-interaction checks, lab orders and their daily queue |
| **Front desk** | Check-in with queue tokens, walk-in registration, desk payments and a waiting-room display |
| **Pharmacy & lab** | Order worklists, stock control, result release with report upload and critical-value alerts |
| **Administrators** | Staff, plans and doctor verification, a bed board, revenue and operations analytics, and a full audit trail |

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/patient-dashboard.png" alt="Patient dashboard"><br><sub><b>Patient home</b>: upcoming visits, video join, unpaid bills and quick actions</sub></td>
    <td width="50%"><img src="docs/screenshots/doctor-search.png" alt="Doctor search"><br><sub><b>Symptom-aware search</b>: "chest pain" suggests Cardiology; filter by fee, rating and language</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/consultation-safety-check.png" alt="Consultation with allergy warning"><br><sub><b>Consultation</b>: vitals, structured prescription and an allergy check that blocks unsafe saves</sub></td>
    <td><img src="docs/screenshots/doctor-dashboard.png" alt="Doctor dashboard"><br><sub><b>Doctor's day</b>: queue tokens, check-in status, video visits and allergy flags</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/health-records.png" alt="Health records"><br><sub><b>Health records</b>: visits, signed PDF prescriptions, lab results and documents</sub></td>
    <td><img src="docs/screenshots/invoice-payment.png" alt="Invoice and payment"><br><sub><b>Billing</b>: online payment (Razorpay), desk payment, refunds and PDF invoices</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/analytics.png" alt="Analytics"><br><sub><b>Analytics</b>: revenue, no-shows, video share, bed occupancy and lab turnaround</sub></td>
    <td><img src="docs/screenshots/bed-board.png" alt="Bed board"><br><sub><b>In-patients</b>: live bed board with admit, transfer and discharge billing</sub></td>
  </tr>
</table>

<p align="center"><img src="docs/screenshots/mobile.png" alt="Mobile view" width="260"><br><sub>Fully responsive and installable as an app (PWA)</sub></p>

## Features

<details open>
<summary><b>Patients</b></summary>

- Register, log in, reset a forgotten password by email
- Find doctors by **symptom**, name, department, language, fee or rating, with the next available day
- Verified doctor profiles with ratings and reviews from completed visits only
- Book **in-person or video** consultations; reschedule or cancel with an automatic refund
- **Pay online** (UPI, cards, net-banking via Razorpay) or at the hospital; download PDF invoices
- **Family profiles**: manage care for children, parents or a spouse from one account
- **Lab tests** with optional home sample collection; reports appear in the patient's records
- **Medicine orders** straight from a prescription, for home delivery or pickup
- **Health plans**: corporate, insurance or membership discounts once verified by the hospital
- Signed **PDF prescriptions** with a public verification link
- Notifications in-app, by email and SMS, plus day-before reminders
- A "who viewed my records" access log
</details>

<details>
<summary><b>Doctors</b></summary>

- Today's queue with video visits, token numbers, check-in status and allergy flags
- Weekly schedule templates that publish availability automatically, plus leave blocking
- Consultation screen: vitals, structured e-prescription with medicine search, **allergy and drug-interaction checks**, lab orders and follow-up
- Video consultation rooms; in-patient list; result alerts (critical values escalate by email and SMS)
- Access is limited to patients under the doctor's care
</details>

<details>
<summary><b>Front desk, pharmacy, laboratory and in-patients</b></summary>

- **Front desk:** check-in with queue tokens, no-shows, walk-in registration, desk payments, waiting-room display
- **Pharmacy:** order workflow that reserves stock on confirmation, restocks on cancellation, and tracks inventory with low-stock alerts
- **Laboratory:** worklist from sample to result, report upload, results held until paid, critical-value alerts
- **In-patients:** bed board, admit, transfer, discharge with a summary PDF and an automatic final bill
</details>

<details>
<summary><b>Administration</b></summary>

- Staff accounts for receptionists, pharmacists and lab technicians
- Doctor licence verification, health plans and member verification
- Analytics: revenue by month and service, no-show and cancellation rates, video share, bed occupancy, lab turnaround and top-rated doctors
- Audit log of every view, change and download of patient data
- Manage doctors, patients and appointments, with CSV export
</details>

## Architecture

Upchaar360 is a **modular monolith**: one deployable Flask application whose features live in separate
blueprints with shared services. Safety-critical steps such as booking a slot and raising its invoice
happen in a single database transaction. The full design, with scaling, security and compliance plans,
is in [`docs/SYSTEM_DESIGN.md`](docs/SYSTEM_DESIGN.md).

```mermaid
flowchart LR
    subgraph Clients
        P[Patient web / PWA]
        S[Staff web app]
    end
    subgraph App["Upchaar360 (Flask)"]
        CORE[Core routes<br/>auth · dashboards · booking]
        MOD[Feature modules<br/>billing · lab · pharmacy · IPD<br/>reception · telemed · records · admin]
        AUTH[Access control<br/>roles · care relationship · audit]
        SVC[Services<br/>billing · notifications · PDFs<br/>clinical checks · appointment events]
    end
    DB[(PostgreSQL)]
    EXT[Razorpay · SMTP · SMS · Jitsi]
    P & S --> CORE & MOD
    CORE & MOD --> AUTH --> SVC --> DB
    SVC --> EXT
```

Key design decisions:

- **No double bookings, even under load**: a partial unique index allows one active appointment per doctor and slot, and cancelled slots can be rebooked
- **Additive, automatic schema upgrades** on startup, so a deploy never needs a manual migration step
- **Clinical records are never hard-deleted**: anyone with clinical history can only be deactivated
- **Payments are idempotent and signature-verified**, and a webhook confirms them even if the browser closes

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python, Flask 3, SQLAlchemy 2, Flask-Login, Flask-WTF (CSRF) |
| Database | PostgreSQL in production, SQLite for local development |
| Frontend | Jinja2, Bootstrap 5, Font Awesome, vanilla JS, PWA (manifest and service worker) |
| Integrations | Razorpay payments, SMTP email, SMS webhook, Jitsi-compatible video, fpdf2 PDFs |
| Quality | pytest (48 end-to-end and security tests), GitHub Actions CI |
| Hosting | Vercel (serverless) or any WSGI host via Gunicorn |

## Getting started

**Prerequisites:** Python 3.11 or newer.

```bash
git clone https://github.com/namasteyy/Upchaar360.git
cd Upchaar360
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python scripts/db_init.py       # tables, roles, admin, catalogues
python scripts/seed_minimal.py  # optional demo doctors and availability
python app.py                   # http://localhost:5001
```

`db_init.py` prints the admin email and a generated password (or uses `ADMIN_PASSWORD`).
Create receptionist, pharmacist and lab-technician accounts from **Hospital → Staff accounts**.
Locally, a **demo payment gateway** stands in for Razorpay, so you can try the full flow without real payments.

## Configuration

All settings come from environment variables; nothing secret is hard-coded. [`.env.example`](.env.example) lists them all.

| Variable | Required | Purpose |
|---|---|---|
| `SECRET_KEY` | **Production** | Signs sessions. The app refuses to start on a deployed host without it. |
| `DATABASE_URL` / `POSTGRES_URL` | **Production** | PostgreSQL connection string. Falls back to local SQLite in development. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | No | Initial admin account; a random password is generated if unset. Never overwrites an existing admin. |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` | For payments | Enables Razorpay checkout. |
| `RAZORPAY_WEBHOOK_SECRET` | Recommended | Verifies payment webhooks at `/billing/webhooks/razorpay`. |
| `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_USE_TLS`, `MAIL_FROM` | For email | SMTP for notifications and password resets. |
| `SMS_WEBHOOK_URL` | No | Receives `POST {"to", "message"}` for your SMS or WhatsApp provider. |
| `APP_BASE_URL` | Recommended | Public URL used in email links. |
| `CRON_SECRET` | For reminders | Protects `GET /tasks/reminders`. |
| `VIDEO_BASE_URL` | No | Video server for consultation rooms (default `https://meet.jit.si`). |
| `SETUP_TOKEN` | First deploy only | Enables `/setup-db?token=…` to create the first admin on hosts without a shell. |
| `AUTO_MIGRATE` | No | Set to `0` to turn off the automatic schema upgrade on startup. |
| `ALLOW_DEMO_PAYMENTS` | No | Set to `1` only on a demo deployment, never on a real hospital. |

## Deployment

### Vercel

1. Import the repository in Vercel and connect a Postgres database (Storage tab; Neon works on the free plan).
2. Add `SECRET_KEY` and `CRON_SECRET` under **Settings → Environment Variables**, plus the optional variables above.
3. Deploy. The database schema is created or upgraded automatically on startup.
4. To create the first admin on an empty database, set `ADMIN_PASSWORD` and `SETUP_TOKEN`, visit `/setup-db?token=<SETUP_TOKEN>` once, then remove `SETUP_TOKEN`.

`vercel.json` routes all traffic to `index.py`. If the app ever fails to start, `index.py` shows a page naming the
missing setting instead of a generic error. A daily Vercel Cron job sends reminders at 09:00 IST.

### Any WSGI host

```bash
gunicorn app:app
```

Schedule `flask --app app send-reminders` once a day.

## Project structure

```
Upchaar360/
├── app.py                 # App setup and core routes (auth, dashboards, booking, treatment)
├── index.py               # Vercel entry point with startup diagnostics
├── models.py              # SQLAlchemy models
├── config.py              # Environment-driven configuration
├── auth_utils.py          # Roles, care-relationship access rules, audit logging
├── bootstrap.py           # Automatic schema upgrade and seed catalogues
├── api.py                 # JSON API
├── modules/               # Feature blueprints
│   ├── billing.py         #   invoices, Razorpay, desk payments, refunds
│   ├── telemed.py         #   video consultations
│   ├── records.py         #   uploads, downloads, PDF prescriptions, access log
│   ├── lab.py             #   lab catalogue, orders, results
│   ├── pharmacy.py        #   medicine orders, inventory
│   ├── reception.py       #   check-in, queue, walk-ins
│   ├── ipd.py             #   beds, admissions, discharge
│   ├── schedule.py        #   weekly schedules and leave
│   ├── account.py         #   password reset, family members, health plans
│   ├── reviews.py         #   ratings and reviews
│   ├── notifications.py   #   notifications and reminders
│   └── admin_tools.py     #   staff, plans, analytics, audit log
├── services/              # Business logic shared by modules
├── templates/             # Jinja2 templates, one folder per area
├── static/                # CSS, JS, icons, PWA manifest and service worker
├── scripts/               # db_init.py, seed_minimal.py
├── tests/                 # pytest suite
└── docs/                  # System design, screenshots, project report
```

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The suite covers booking, payments and refunds, video access windows, family isolation, prescription safety
checks, PDFs, pharmacy stock, lab results, uploads, reviews, the front desk, admissions, health plans, password
reset, reminders, CSRF, and a render check of every page for every role. CI runs it on every push and pull request.

## Security & privacy

- CSRF protection on every form, secure cookie settings and a strict upload policy (type sniffing, size limits)
- Role-based access plus a **care-relationship rule**: doctors see only their own patients
- An **append-only audit log** of every view, change and download, visible to patients for their own records
- No secrets in code; the app refuses to start in production without a secret key
- Medical records cannot be hard-deleted

[SECURITY.md](SECURITY.md) explains how to report a vulnerability.

## Roadmap

- [x] Payments, video consultations, family profiles, lab, pharmacy, in-patients, analytics, audit log
- [ ] Alembic migrations and timezone-aware timestamps
- [ ] OTP login and multi-language UI (Hindi and regional languages)
- [ ] ABHA / ABDM health-record integration and FHIR APIs
- [ ] Insurance claim submission (NHCX / TPA)
- [ ] Multi-branch hospital chains

The detailed plan is in [`docs/SYSTEM_DESIGN.md`](docs/SYSTEM_DESIGN.md#15-current-state--target-gap-analysis--roadmap).

## Author

Built by **Jannu Vashisht** as an academic project at **IIT Madras**.
The original project report is in [`docs/`](docs/).

Contributions are welcome; [CONTRIBUTING.md](CONTRIBUTING.md) explains how.
