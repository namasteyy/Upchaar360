# Upchaar360 — System Design for a Top-Class Hospital Management System

> **Status:** Target architecture (v2). It builds on the existing Flask app in this repo (`app.py`, `api.py`, `models.py`) and describes how to grow it into a production-grade, multi-hospital platform.
>
> **Audience:** developers, reviewers, and evaluators of the project.

---

## Table of Contents

1. [Vision & Goals](#1-vision--goals)
2. [Requirements](#2-requirements)
3. [Capacity Estimation](#3-capacity-estimation)
4. [High-Level Architecture](#4-high-level-architecture)
5. [Domain Modules](#5-domain-modules)
6. [Data Model](#6-data-model)
7. [Critical Flows](#7-critical-flows)
8. [API Design](#8-api-design)
9. [Security, Privacy & Compliance](#9-security-privacy--compliance)
10. [Scalability, Availability & Disaster Recovery](#10-scalability-availability--disaster-recovery)
11. [Observability](#11-observability)
12. [Frontend Architecture](#12-frontend-architecture)
13. [External Integrations](#13-external-integrations)
14. [Infrastructure & DevOps](#14-infrastructure--devops)
15. [Current State → Target: Gap Analysis & Roadmap](#15-current-state--target-gap-analysis--roadmap)
16. [Technology Summary](#16-technology-summary)

---

## 1. Vision & Goals

A single platform that runs the **whole hospital**: the patient's journey from discovery and booking through consultation, diagnostics, pharmacy, admission, billing, and follow-up, plus the back office (staff, inventory, analytics).

| Goal | What it means in practice |
|---|---|
| **Patient-first** | Book in under 60 seconds, see all records in one place, pay online, run teleconsults from a phone. |
| **Clinician-efficient** | One-screen patient chart, e-prescriptions with drug-interaction checks, minimal clicks per encounter. |
| **Safe & compliant** | Encrypted PHI, audit trail of every record access, consent-driven sharing (DPDP Act 2023 / HIPAA-aligned, ABDM-ready). |
| **Always on** | 99.95% availability for clinical paths; the emergency department never waits on the software. |
| **Multi-tenant** | One deployment serves a hospital chain: many branches, each with its own departments, pricing, and staff. |
| **Interoperable** | HL7 FHIR R4 APIs, DICOM for imaging, and integrations with labs, insurers, and payment gateways. |

**Non-goals (v2):** building a full PACS viewer or an LIS from scratch; we integrate with existing ones.

---

## 2. Requirements

### 2.1 Actors

| Actor | Description |
|---|---|
| Patient / Guardian | Self-service portal and mobile web; a guardian can manage dependants (children, elderly parents). |
| Doctor | OPD/IPD consultations, e-prescriptions, orders, discharge summaries. |
| Nurse | Vitals, medication administration (MAR), bed-side charting, shift handover. |
| Receptionist / Front desk | Walk-in registration, token queue, check-in, OPD billing. |
| Lab / Radiology technician | Sample collection, result entry, report upload. |
| Pharmacist | Dispense against e-prescription, stock management. |
| Billing / Insurance desk | Invoices, packages, TPA / insurance pre-auth and claims. |
| Hospital Admin | Staff, departments, rosters, pricing, configuration. |
| Super Admin (chain) | Tenants/branches, global reporting, feature flags. |

### 2.2 Functional Requirements (by module)

**Patient Portal**
- Registration with OTP (phone/email), optional ABHA (Ayushman Bharat Health Account) linking.
- Search doctors by specialty, symptom, language, branch, fee, rating, and next available slot.
- Book, reschedule, or cancel in-person and video appointments; join a waitlist when fully booked.
- Pay online (UPI, cards, net-banking) and download invoices and receipts.
- Personal health record: visits, prescriptions, lab reports, imaging, vaccinations, discharge summaries.
- Family profiles, reminders (appointments, medicine, follow-ups), feedback and ratings.

**OPD & Scheduling**
- Doctor rosters: recurring weekly templates, exceptions (leave, OT, conferences), slot length per visit type.
- Real-time slot availability, double-booking prevention, overbooking rules for emergencies.
- Live token/queue display for walk-ins and the "doctor running late by X min" signal.

**Clinical / EMR**
- Encounter notes (SOAP), vitals, diagnoses (ICD-10/ICD-11 coded), allergies, problem list.
- E-prescriptions with drug master, dosage templates, and drug–drug / drug–allergy interaction alerts.
- Lab and radiology orders → results flow back into the chart; critical-value alerts to the doctor.
- Follow-up scheduling straight from the encounter.

**IPD (Admissions)**
- Admission, bed management (ward / room / bed board), transfers, discharge.
- Nursing notes, MAR, intake/output charts, doctor rounds.
- Discharge summary generation and post-discharge follow-ups.

**Emergency**
- Quick registration (unknown or unconscious patient with a temporary MRN), triage level (ESI 1–5), fast-track orders.

**Diagnostics (Lab & Radiology)**
- Sample barcode, collection, processing, result validation, report PDF.
- Radiology worklist; images stored in PACS and linked via DICOM study UID.

**Pharmacy & Inventory**
- Dispensing against prescriptions, batch/expiry tracking, reorder levels, purchase orders, GRN.
- Consumables tracking for OT and wards.

**Billing & Insurance**
- Service price master per branch, packages (e.g. maternity, cardiac), discounts with approval.
- Interim and final IPD bills, deposits, refunds.
- Insurance/TPA pre-authorization, claim submission, settlement reconciliation.

**Admin & HR**
- Staff onboarding, credential/licence expiry tracking, duty rosters, departments, roles and permissions.

**Analytics**
- Operational dashboards: OPD volume, no-show rate, bed occupancy, ALOS (average length of stay), revenue per department, TAT for labs.

**Notifications**
- SMS, WhatsApp, email, push; templated and localized (English, Hindi, regional languages).

### 2.3 Non-Functional Requirements

| Attribute | Target |
|---|---|
| Availability | 99.95% for clinical and booking paths (≈ 22 min/month downtime); 99.9% for analytics. |
| Latency | p95 < 300 ms for reads, < 500 ms for writes; slot search p95 < 200 ms. |
| Durability | RPO ≤ 5 min, RTO ≤ 30 min; medical records never lost (retained ≥ 10 years or per law). |
| Consistency | **Strong** for bookings, billing, medication orders; eventual is acceptable for search, analytics, notifications. |
| Security | Encryption in transit (TLS 1.2+) and at rest (AES-256); MFA for staff; full audit logging. |
| Accessibility | WCAG 2.1 AA; works on low-end Android over 3G. |
| Localization | Multi-language UI, INR and multi-currency, IST and multi-timezone. |
| Maintainability | Modular codebase, ≥ 80% coverage on domain logic, zero-downtime deploys. |

---

## 3. Capacity Estimation

Sizing assumption: a chain of **20 hospitals**, ~500 beds each, plus the online patient portal.

| Metric | Estimate |
|---|---|
| Registered patients | 5 million |
| Daily active users | ~200k patients + ~15k staff |
| Appointments / day | 20 hospitals × 3,000 OPD = **60k/day** (peak 9–11 AM ≈ 25 bookings/s) |
| Peak API RPS | ~2,000 RPS (reads dominate ~10:1, slot search is the hottest path) |
| Clinical records | ~1 KB–20 KB each; ~1M new rows/day → ~5 GB/day structured |
| Documents / reports | ~200k files/day × 300 KB ≈ **60 GB/day** → object storage |
| Imaging (DICOM) | ~5–10 TB/month → PACS / cold storage tiers |

**Conclusion:** structured data fits comfortably in a single well-tuned PostgreSQL primary with read replicas for years. Files and imaging go to object storage. We do **not** need sharding on day one, but we design with `tenant_id` on every row so tenants can be split later.

---

## 4. High-Level Architecture

We choose a **modular monolith first** with a few independently deployed workers, rather than dozens of microservices. Hospitals need correctness and simplicity more than they need extreme independent scaling. Module boundaries are enforced in code, so a module can be extracted into a service when load or team size justifies it.

```mermaid
flowchart TB
    subgraph Clients
        PW[Patient Web / PWA]
        SW[Staff Web App]
        MA[Mobile App]
        KS[Kiosk / Queue Display]
        EXT[Partners: Labs, Insurers, ABDM]
    end

    CDN[CDN + WAF<br/>Cloudflare / CloudFront]
    GW[API Gateway<br/>auth, rate limit, routing]

    subgraph Core["HMS Core (modular monolith, stateless, autoscaled)"]
        IAM[Identity & Access]
        PAT[Patient & MPI]
        SCH[Scheduling / OPD]
        EMR[Clinical / EMR]
        IPD[IPD & Beds]
        DX[Lab & Radiology]
        PH[Pharmacy & Inventory]
        BIL[Billing & Insurance]
        ADM[Admin & HR]
    end

    subgraph Async["Async Workers"]
        NOTIF[Notification Worker]
        RPT[Report / PDF Worker]
        INT[Integration Worker<br/>FHIR, HL7, ABDM]
        ETL[Analytics ETL / CDC]
    end

    TELE[Telemedicine<br/>WebRTC SFU / managed video]

    subgraph Data
        PG[(PostgreSQL<br/>primary + replicas)]
        RD[(Redis<br/>cache, locks, sessions)]
        MQ[[Message Broker<br/>RabbitMQ / Kafka]]
        OS[(Object Storage<br/>S3-compatible, encrypted)]
        ES[(OpenSearch<br/>doctor & record search)]
        DW[(Data Warehouse<br/>BigQuery / ClickHouse)]
        AUD[(Audit Log Store<br/>append-only, WORM)]
    end

    PW & SW & MA & KS --> CDN --> GW
    EXT --> GW
    GW --> Core
    Core --> PG & RD & OS & ES
    Core -- domain events --> MQ
    Core --> AUD
    MQ --> NOTIF & RPT & INT & ETL
    ETL --> DW
    SCH --> TELE
```

### Why these choices

| Decision | Reasoning |
|---|---|
| Modular monolith | One deployable, one DB transaction for "book slot + create invoice". Avoids distributed transactions in safety-critical flows. |
| PostgreSQL | ACID, rich constraints (exclusion constraints for slots), JSONB for flexible clinical forms, mature replication. |
| Redis | Slot-hold locks with TTL, caching availability, rate limiting, session store. |
| Message broker | Decouples slow or unreliable work (SMS, PDFs, insurer APIs) from the request path; retries with a dead-letter queue. |
| Outbox pattern | Events are written in the same DB transaction as the state change, then relayed to the broker. No lost or phantom events. |
| Object storage | Reports and scans are big, immutable blobs; served via short-lived pre-signed URLs. |
| OpenSearch | Fuzzy, typo-tolerant, multilingual doctor and symptom search. |
| Separate warehouse | Analytics queries never slow down clinical OLTP traffic. |

---

## 5. Domain Modules

Each module owns its tables, exposes a service interface, and communicates with other modules through that interface or through domain events, never by reaching into another module's tables.

| Module | Owns | Publishes events | Consumes |
|---|---|---|---|
| **Identity & Access (IAM)** | users, credentials, roles, permissions, sessions, MFA | `UserCreated`, `LoginFailed` | — |
| **Patient / MPI** | patients, MRN, guardians, consents, ABHA link | `PatientRegistered`, `ConsentGranted` | `UserCreated` |
| **Scheduling** | rosters, slots, appointments, queue tokens, waitlist | `AppointmentBooked/Cancelled/CheckedIn/NoShow` | `LeaveApproved` |
| **Clinical / EMR** | encounters, vitals, diagnoses, prescriptions, orders, allergies | `EncounterClosed`, `PrescriptionIssued`, `OrderPlaced` | `AppointmentCheckedIn`, `ResultAvailable` |
| **IPD** | admissions, wards, beds, transfers, nursing notes, MAR | `PatientAdmitted`, `PatientDischarged` | `OrderPlaced` |
| **Diagnostics** | lab orders, samples, results, radiology studies | `ResultAvailable`, `CriticalValueDetected` | `OrderPlaced` |
| **Pharmacy & Inventory** | drug master, stock, batches, dispenses, POs | `MedicineDispensed`, `StockLow` | `PrescriptionIssued` |
| **Billing & Insurance** | price master, invoices, payments, refunds, claims | `PaymentSucceeded`, `InvoiceFinalized` | `AppointmentBooked`, `MedicineDispensed`, `OrderPlaced`, `PatientDischarged` |
| **Admin & HR** | tenants, branches, departments, staff, rosters, licences | `LeaveApproved`, `LicenceExpiring` | — |
| **Notifications** (worker) | templates, preferences, delivery log | — | almost everything |
| **Telemedicine** | video rooms, tokens, recordings (opt-in) | `ConsultStarted/Ended` | `AppointmentBooked` (online) |

Suggested code layout as the Flask app grows:

```
hms/
  app/                 # app factory, config, extensions
  modules/
    iam/        { models.py, service.py, api.py, views.py, events.py, tests/ }
    patients/
    scheduling/
    clinical/
    ipd/
    diagnostics/
    pharmacy/
    billing/
    admin/
  shared/              # auth decorators, audit, outbox, pagination, errors
  workers/             # notification, report, integration consumers
  migrations/          # Alembic
```

---

## 6. Data Model

### 6.1 Core ERD (extends the current `models.py`)

```mermaid
erDiagram
    TENANT ||--o{ BRANCH : has
    BRANCH ||--o{ DEPARTMENT : has
    USER }o--o{ ROLE : has
    ROLE }o--o{ PERMISSION : grants
    USER ||--o| PATIENT : "is"
    USER ||--o| STAFF : "is"
    STAFF ||--o| DOCTOR : "may be"
    DEPARTMENT ||--o{ DOCTOR : employs
    PATIENT ||--o{ GUARDIANSHIP : "managed by"
    PATIENT ||--o{ CONSENT : grants

    DOCTOR ||--o{ SCHEDULE_TEMPLATE : defines
    DOCTOR ||--o{ SLOT : offers
    SLOT ||--o| APPOINTMENT : "booked as"
    PATIENT ||--o{ APPOINTMENT : books
    APPOINTMENT ||--o| ENCOUNTER : "results in"
    APPOINTMENT ||--o| VIDEO_SESSION : "online"

    ENCOUNTER ||--o{ VITALS : records
    ENCOUNTER ||--o{ DIAGNOSIS : records
    ENCOUNTER ||--o{ PRESCRIPTION : issues
    PRESCRIPTION ||--o{ PRESCRIPTION_ITEM : contains
    DRUG ||--o{ PRESCRIPTION_ITEM : "is"
    ENCOUNTER ||--o{ ORDER : places
    ORDER ||--o{ RESULT : produces
    PATIENT ||--o{ DOCUMENT : owns

    PATIENT ||--o{ ADMISSION : has
    ADMISSION }o--|| BED : occupies
    BED }o--|| WARD : "in"

    PATIENT ||--o{ INVOICE : billed
    INVOICE ||--o{ INVOICE_LINE : contains
    INVOICE ||--o{ PAYMENT : "paid by"
    INVOICE ||--o| INSURANCE_CLAIM : "claimed via"

    DRUG ||--o{ STOCK_BATCH : stocked
```

### 6.2 Key Tables (abridged)

All tables carry `id (UUID or BIGINT)`, `tenant_id`, `branch_id` where relevant, `created_at`, `updated_at`, `created_by`, `updated_by`, and `version` (optimistic locking).

```sql
-- Slots are first-class rows, generated from schedule templates (e.g. 14 days ahead)
CREATE TABLE slot (
  id            BIGSERIAL PRIMARY KEY,
  tenant_id     BIGINT NOT NULL,
  doctor_id     BIGINT NOT NULL REFERENCES doctor(id),
  branch_id     BIGINT NOT NULL,
  starts_at     TIMESTAMPTZ NOT NULL,
  ends_at       TIMESTAMPTZ NOT NULL,
  visit_type    TEXT NOT NULL CHECK (visit_type IN ('IN_PERSON','VIDEO')),
  capacity      SMALLINT NOT NULL DEFAULT 1,
  status        TEXT NOT NULL DEFAULT 'OPEN',   -- OPEN | HELD | BOOKED | BLOCKED
  -- a doctor can never have two overlapping slots
  EXCLUDE USING gist (doctor_id WITH =, tstzrange(starts_at, ends_at) WITH &&)
);

CREATE TABLE appointment (
  id            BIGSERIAL PRIMARY KEY,
  tenant_id     BIGINT NOT NULL,
  slot_id       BIGINT NOT NULL REFERENCES slot(id),
  patient_id    BIGINT NOT NULL REFERENCES patient(id),
  doctor_id     BIGINT NOT NULL REFERENCES doctor(id),
  status        TEXT NOT NULL,  -- PENDING_PAYMENT | BOOKED | CHECKED_IN | IN_CONSULT | COMPLETED | CANCELLED | NO_SHOW
  reason        TEXT,
  idempotency_key TEXT UNIQUE,
  version       INT NOT NULL DEFAULT 1
);
-- only ACTIVE appointments occupy a slot, so a cancelled slot can be re-booked
CREATE UNIQUE INDEX uix_active_appt_per_slot
  ON appointment(slot_id)
  WHERE status NOT IN ('CANCELLED','NO_SHOW');

CREATE TABLE audit_log (            -- append-only; INSERT-only grants
  id          BIGSERIAL PRIMARY KEY,
  at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  actor_id    BIGINT, actor_role TEXT, ip INET, user_agent TEXT,
  action      TEXT NOT NULL,        -- VIEW | CREATE | UPDATE | DELETE | EXPORT | PRINT
  entity      TEXT NOT NULL, entity_id TEXT NOT NULL,
  patient_id  BIGINT,               -- lets us answer "who saw my record?"
  reason      TEXT,                 -- required for break-the-glass access
  diff        JSONB
);

CREATE TABLE outbox (
  id BIGSERIAL PRIMARY KEY, aggregate TEXT, aggregate_id TEXT,
  event_type TEXT, payload JSONB, created_at TIMESTAMPTZ DEFAULT now(),
  published_at TIMESTAMPTZ
);
```

### 6.3 Data Principles

- **Clinical records are never hard-deleted.** Corrections create a new version (`amends_id`); the original is kept for medico-legal reasons. The current `admin_delete_user` hard delete should become deactivation plus anonymization only where the law allows it.
- **Structured over free text.** Medicines become `prescription_item(drug_id, dose, route, frequency, duration)` instead of a `TEXT` blob, which enables interaction checks and pharmacy dispensing.
- **Coded vocabularies:** ICD-10/11 (diagnoses), LOINC (lab tests), SNOMED CT (findings, optional), and an internal drug master mapped to generic names.
- **Time:** store `TIMESTAMPTZ` in UTC and render in the branch timezone. Avoid separate `date` and `time` columns for events.
- **PHI segregation:** highly sensitive fields (HIV status, psychiatric notes, reproductive health) are flagged `sensitivity = 'RESTRICTED'` and need explicit permission plus an access reason.

---

## 7. Critical Flows

### 7.1 Appointment Booking (no double-booking, under high contention)

```mermaid
sequenceDiagram
    autonumber
    actor P as Patient
    participant UI as Web/App
    participant API as Scheduling API
    participant R as Redis
    participant DB as PostgreSQL
    participant PAY as Payment Gateway
    participant MQ as Broker → Notifications

    P->>UI: Pick doctor + slot
    UI->>API: POST /slots/{id}/hold (Idempotency-Key)
    API->>R: SET hold:slot:{id} patient NX EX 300
    alt hold acquired
        API->>DB: UPDATE slot SET status='HELD' WHERE id=? AND status='OPEN'
        API-->>UI: 200 hold_token, expires_in=300s
    else already held/booked
        API-->>UI: 409 Slot unavailable + next 3 alternatives
    end
    UI->>API: POST /appointments {hold_token}
    API->>DB: BEGIN; INSERT appointment(PENDING_PAYMENT); INSERT outbox; COMMIT
    API-->>UI: payment order id
    UI->>PAY: Pay (UPI/card)
    PAY-->>API: Webhook payment.captured (signed)
    API->>DB: BEGIN; appointment→BOOKED; slot→BOOKED; invoice PAID; outbox AppointmentBooked; COMMIT
    DB-->>MQ: Outbox relay publishes event
    MQ-->>P: SMS / WhatsApp / email confirmation + calendar invite
```

**Guarantees**
- **Redis hold** keeps the UX smooth (no slot "stolen" during payment). The **database partial unique index is the real source of truth**, so even if Redis fails, two active appointments can't share a slot.
- **Idempotency keys** on every POST make retries after network loss safe.
- **Payment webhooks** are signature-verified and processed idempotently by `payment_id`.
- A **sweeper job** releases `HELD` and `PENDING_PAYMENT` after the TTL and refunds late captures automatically.
- "Pay at hospital" bookings skip the payment step and go straight to `BOOKED`.

### 7.2 Appointment State Machine

```mermaid
stateDiagram-v2
    [*] --> PENDING_PAYMENT
    PENDING_PAYMENT --> BOOKED: payment ok / pay-at-desk
    PENDING_PAYMENT --> CANCELLED: hold expired
    BOOKED --> CHECKED_IN: arrival / joins video
    BOOKED --> CANCELLED: patient/doctor/admin
    BOOKED --> NO_SHOW: +30 min after slot end
    CHECKED_IN --> IN_CONSULT
    IN_CONSULT --> COMPLETED: encounter closed
    COMPLETED --> [*]
    CANCELLED --> [*]
    NO_SHOW --> [*]
```

Transitions live in one place, `scheduling.service.transition()`, which generalizes the current `validate_status_transition` and emits an event for every change.

### 7.3 Consultation → Orders → Pharmacy → Billing

1. Patient checks in (kiosk or QR at reception) → token issued → doctor queue updates live over WebSocket/SSE.
2. Doctor opens the **single-screen chart** (history, allergies, last vitals, active meds, pending results).
3. Doctor writes the SOAP note, adds ICD codes, prescribes; the **interaction engine** checks drug–drug, drug–allergy, and dose ranges; blocking alerts need an override reason.
4. Lab and radiology orders → `OrderPlaced` → diagnostics worklist; billing adds charge lines.
5. `EncounterClosed` → PDF prescription generated (signed, with QR verification) → patient app and pharmacy queue.
6. Pharmacy dispenses using FEFO (first-expiry-first-out) batch picking → stock decremented → charges posted.
7. Results arrive → `ResultAvailable` → patient notified; **critical values** page the ordering doctor immediately (SMS plus in-app, escalating to the HOD if unacknowledged within 15 min).

### 7.4 IPD Admission & Discharge

- Bed board uses optimistic locking (`version`) to assign beds; a transfer is one transaction (release old bed, occupy new bed).
- Running bill accrues daily charges (room rent, nursing, procedures) via a nightly job plus real-time posting.
- Discharge checklist: summary signed, pharmacy returns, bill settled or insurance approved, then the bed goes to `CLEANING` and then `AVAILABLE`.

### 7.5 Telemedicine

- On an online booking, a room is created at a managed video provider (or a self-hosted LiveKit/Jitsi SFU).
- Join tokens are short-lived, bound to the appointment and the user, and valid only from T−10 min to T+60 min.
- In-call e-prescription; recording only with explicit consent, stored encrypted with a retention policy.
- Network fallback: audio-only, then a phone bridge.

---

## 8. API Design

- **Style:** REST + JSON for the apps, **HL7 FHIR R4** façade for interoperability, and WebSocket/SSE for live queues and bed boards.
- **Versioning:** `/api/v1/...`; breaking changes go to `/v2`, with a 6-month deprecation window.
- **Conventions:** cursor pagination (`?cursor=&limit=`), `Idempotency-Key` header on POST, `ETag`/`If-Match` for concurrent edits, RFC 7807 problem+json errors.
- **Docs:** OpenAPI 3.1 spec generated from code; contract tests in CI.

| Method | Endpoint | Who | Notes |
|---|---|---|---|
| POST | `/api/v1/auth/otp/request` · `/verify` | Public | Patient login and registration |
| POST | `/api/v1/auth/token/refresh` | Any | Rotating refresh tokens |
| GET | `/api/v1/doctors?specialty=&branch=&date=&lang=` | Public | Served from search index plus cache |
| GET | `/api/v1/doctors/{id}/slots?from=&to=` | Public | Cached 30 s; invalidated on booking events |
| POST | `/api/v1/slots/{id}/hold` | Patient | Returns `hold_token` (5-min TTL) |
| POST | `/api/v1/appointments` | Patient / Front desk | Body: `hold_token`, `reason`, `visit_type` |
| PATCH | `/api/v1/appointments/{id}` | Role-scoped | Reschedule or cancel; state-machine enforced |
| GET | `/api/v1/patients/{id}/timeline` | Patient (self), treating clinician | Audited read |
| POST | `/api/v1/encounters/{id}/prescriptions` | Doctor | Runs interaction checks |
| POST | `/api/v1/orders` | Doctor | Lab or radiology |
| POST | `/api/v1/results` | Lab system / technician | Triggers notifications |
| GET | `/api/v1/beds?ward=&status=` | Nurse / Admin | Live via SSE |
| POST | `/api/v1/invoices/{id}/payments` | Billing / Patient | Gateway order creation |
| POST | `/api/v1/webhooks/payments` | Gateway | HMAC-verified |
| GET | `/fhir/r4/Patient/{id}` · `/Encounter` · `/Observation` | Partner apps | SMART-on-FHIR OAuth scopes |

**Rate limits** (at the gateway): public search 60 req/min/IP; OTP 5/hour per phone; authenticated 600 req/min/user.

---

## 9. Security, Privacy & Compliance

### 9.1 Identity & Access

- **Patients:** OTP or password login, optional passkeys (WebAuthn).
- **Staff:** SSO (OIDC via Keycloak / Azure AD), **mandatory MFA**, device trust for workstations, auto-lock after 10 min idle at shared terminals.
- **Tokens:** short-lived access JWT (10 min) plus rotating refresh token in an HttpOnly, Secure, SameSite cookie. Server-side session revocation list in Redis.
- **Authorization = RBAC + ABAC:**
  - RBAC: fine-grained permissions (`emr.read`, `emr.write`, `rx.sign`, `billing.refund`) grouped into roles. This replaces the current coarse `Admin/Doctor/Patient` check.
  - ABAC: *care relationship* rules. A doctor can read a chart only if they treat the patient (active appointment, admission, or referral) **or** invoke **break-the-glass** with a reason, which is logged and reviewed.
  - Tenant isolation: every query is scoped by `tenant_id`, enforced by PostgreSQL **Row-Level Security** as defense in depth.

### 9.2 Data Protection

| Layer | Control |
|---|---|
| Transit | TLS 1.2+ everywhere, HSTS, mTLS between internal services |
| At rest | Disk/volume encryption, encrypted backups, S3 SSE-KMS |
| Field level | Envelope encryption (KMS) for Aadhaar/ABHA numbers, insurance IDs, restricted notes |
| Files | Private buckets, pre-signed URLs (≤ 5 min), antivirus scan on upload, MIME/size validation |
| Secrets | Vault / cloud secret manager; no defaults in code |
| Logs | PHI redaction in application logs; PHI only in the audit store |

### 9.3 Application Security (OWASP Top 10)

- CSRF protection (already via Flask-WTF) for cookie-auth forms; strict CSP; output encoding via Jinja autoescape.
- Parameterized queries only (SQLAlchemy); no string-built SQL.
- Safe redirects: validate `next` against an allow-list of internal paths.
- Password hashing with Argon2id (or scrypt/pbkdf2 with a high cost factor), breach-password check, lockout with exponential backoff.
- Dependency scanning (Dependabot, pip-audit), SAST (Bandit, Semgrep), DAST (OWASP ZAP) in CI, annual third-party penetration test.

### 9.4 Compliance Map

| Regulation / Standard | How we address it |
|---|---|
| **DPDP Act 2023 (India)** | Consent manager, purpose limitation, data-principal rights (access, correction, erasure where lawful), breach notification workflow |
| **ABDM (Ayushman Bharat Digital Mission)** | ABHA creation and linking, HIP/HIU integration, consent artefacts, FHIR bundles |
| **HIPAA (if serving US patients)** | Access controls, audit, BAAs with vendors, minimum-necessary principle |
| **Clinical Establishments Act / MCI-NMC telemedicine guidelines** | Doctor registration verification, e-prescription rules, teleconsult consent |
| **ISO 27001 / NABH digital standards** | ISMS policies, risk register, access reviews, BCP/DR drills |
| Record retention | Configurable per record type (e.g. IPD ≥ 10 years, MLC indefinitely) with legal hold |

---

## 10. Scalability, Availability & Disaster Recovery

### 10.1 Scaling Strategy

| Tier | Approach |
|---|---|
| App servers | Stateless containers behind a load balancer; HPA on CPU/RPS; min 3 replicas across zones |
| Reads | Read replicas for timelines, search, and reports; Redis cache for slots, doctor profiles, and price master |
| Writes | Single primary is sufficient at this scale; partition large tables (`audit_log`, `vitals`, `outbox`) by month |
| Search | OpenSearch fed by CDC (Debezium) or outbox events |
| Async | Worker pools scaled on queue depth; separate queues per priority (critical alerts ≫ marketing SMS) |
| Growth path | Shard by `tenant_id` (Citus) or extract hot modules (Scheduling, Billing) into services |

**Caching rules:** cache-aside with explicit invalidation on domain events. Never cache authorization decisions longer than 60 s. Never cache PHI in shared caches without encryption and per-user keys.

### 10.2 High Availability

- Multi-AZ deployment; managed PostgreSQL with synchronous standby (automatic failover < 60 s).
- Redis in cluster/sentinel mode; the system **degrades gracefully** if Redis is down (DB constraints still prevent double-booking).
- Broker clustered with persistent queues; outbox ensures nothing is lost while the broker is down.
- **Downtime procedures:** read-only "emergency view" of today's appointments, active admissions, and allergies, cached at each branch (local edge node or printed snapshot every hour), so wards keep functioning during a WAN outage.

### 10.3 Backup & DR

| Item | Policy |
|---|---|
| PostgreSQL | Continuous WAL archiving (PITR) + daily snapshots, 35-day retention, monthly archive for 10 years |
| Object storage | Versioning + cross-region replication, object lock for legal hold |
| DR region | Warm standby in a second region; **RPO ≤ 5 min, RTO ≤ 30 min** |
| Drills | Quarterly restore tests, semi-annual full region failover game day |

---

## 11. Observability

- **Metrics** (Prometheus + Grafana): RED metrics per endpoint, queue depth, DB connections, cache hit ratio.
- **Business SLIs:** booking success rate, payment success rate, notification delivery rate, lab TAT, critical-alert acknowledgement time.
- **Tracing** (OpenTelemetry → Tempo/Jaeger): trace booking → payment → notification end to end.
- **Logs** (structured JSON → Loki/ELK) with request IDs; PHI redacted.
- **Alerting:** SLO burn-rate alerts to on-call (PagerDuty/Opsgenie); clinical-path alerts have a tighter threshold.
- **Security monitoring:** SIEM rules for unusual access, e.g. a staff member opening 50 charts in 10 minutes, VIP record access, or off-hours bulk export.

---

## 12. Frontend Architecture

| Surface | Approach |
|---|---|
| Public site & patient portal | **Next.js (React) SSR/SSG** for SEO on doctor and department pages; installable **PWA**; offline-cached appointment card and prescriptions |
| Staff app | React SPA (or keep Flask + Jinja + HTMX for speed of delivery), keyboard-first, dense layouts, multi-tab safe |
| Mobile | React Native / Flutter sharing the same API, or the PWA initially |
| Design system | Tokenized components (the existing glassmorphism look for the marketing site; a calmer, high-contrast theme for clinical screens) |
| Real-time | SSE/WebSocket for queue tokens, bed board, new results |
| Accessibility | WCAG 2.1 AA, screen-reader labels, large touch targets (already started), language switcher |
| Performance budget | LCP < 2.5 s on mid-range Android over 4G; JS < 200 KB gzip on patient pages |

---

## 13. External Integrations

| Integration | Protocol | Purpose |
|---|---|---|
| Payment gateway (Razorpay / Stripe / PayU) | REST + signed webhooks | Online payments, refunds, UPI |
| SMS / WhatsApp (Gupshup, Twilio, MSG91) | REST | OTP, reminders, reports ready (DLT-registered templates in India) |
| Email (SES / SendGrid) | SMTP/REST | Invoices, summaries |
| ABDM gateway | FHIR R4 + ABDM APIs | ABHA, health-record sharing with consent |
| LIS (lab analyzers) | HL7 v2 / ASTM via interface engine (Mirth/NextGen Connect) | Orders out, results in |
| PACS / RIS | DICOM, DICOMweb, HL7 ORM/ORU | Imaging worklists and viewer links |
| Insurance / TPA, NHCX | REST / FHIR claim bundles | Pre-auth, claims |
| Video (Twilio / Daily / LiveKit) | WebRTC | Teleconsultation |
| Maps | REST | Branch locator, ambulance ETA |

All integrations run through the **Integration Worker** with retries, exponential backoff, circuit breakers, and a dead-letter queue with an admin replay UI.

---

## 14. Infrastructure & DevOps

```mermaid
flowchart LR
    DEV[Developer] -->|PR| GH[GitHub]
    GH --> CI[CI: lint, tests, SAST,<br/>pip-audit, build image]
    CI --> REG[(Container Registry)]
    REG --> STG[Staging<br/>anonymized data]
    STG -->|e2e + ZAP + approval| PROD[Production<br/>blue/green or canary]
    IaC[Terraform] --> STG & PROD
```

- **Runtime:** Kubernetes (EKS/GKE/AKS), or ECS/Cloud Run for a smaller team. Vercel/Heroku, as used today, are fine for demos but not for PHI workloads (no BAA/data-residency guarantees on hobby tiers).
- **Data residency:** primary region in India (e.g. Mumbai/Hyderabad) per data-localization expectations.
- **IaC:** Terraform for all infra; environments are identical except for size.
- **Migrations:** Alembic with expand/contract pattern for zero-downtime schema changes.
- **Releases:** feature flags (Unleash / LaunchDarkly), canary 5% → 50% → 100% with automatic rollback on SLO breach.
- **Environments:** dev → staging (synthetic or anonymized data only, **never** real PHI) → prod.
- **Testing pyramid:** unit (domain rules: state machine, slot generation, billing math), integration (DB constraints, webhooks), contract (OpenAPI/FHIR), e2e (Playwright: book → pay → consult → prescribe), load (k6: 9 AM booking rush).

---

## 15. Current State → Target: Gap Analysis & Roadmap

### 15.1 What already exists in this repo (good foundation)

- Role-based Flask app with Admin, Doctor, and Patient dashboards (`app.py`) and a JSON API blueprint (`api.py`).
- Normalized schema: users ↔ roles, departments, doctors, availability, appointments, treatments, medical records (`models.py`).
- DB-level double-booking guard (`uix_doctor_datetime`) plus an application conflict check and an appointment status-transition validator.
- Password hashing, CSRF via Flask-WTF, responsive UI, PostgreSQL support via `DATABASE_URL`.

### 15.2 Gaps found during review (fix first)

| # | Finding | Location | Risk | Fix |
|---|---|---|---|---|
| 1 | `/setup-db` is publicly reachable and runs `create_all()` plus seeding | `app.py:113` | Anyone can trigger DB initialization | Remove the route; use a CLI command (`flask db upgrade`, `flask seed`) |
| 2 | `SECRET_KEY` falls back to a hard-coded value | `config.py:4` | Session forgery if the env var is missing | Fail fast when unset in production |
| 3 | Login redirects to an unvalidated `next` parameter | `app.py:192` | Open redirect / phishing | Allow only relative internal paths |
| 4 | Default admin credentials are published in the README | `README.md` | Account takeover on any deployment | Generate on first run or force a password change; remove from docs |
| 5 | Unique constraint `(doctor_id, date, time)` includes cancelled rows, while the conflict check only looks at `Booked` | `models.py` `Appointment`, `app.py:70` | A cancelled slot can never be re-booked; users see "just booked by someone else" | Partial unique index `WHERE status NOT IN ('Cancelled','No-Show')` (see §6.2) |
| 6 | Hard delete of patients/doctors | `app.py:575` | Loss of medico-legal records | Soft delete / deactivate; keep clinical data |
| 7 | No audit log of who viewed or changed records | — | Compliance gap | Add `audit_log` + decorator on PHI routes |
| 8 | Medicines and prescriptions stored as free text | `Treatment.medicines` | No interaction checks, no pharmacy link | Structured `prescription_item` + drug master |
| 9 | Separate `date` + `time` columns, naive `datetime.utcnow` | models | Timezone bugs | `TIMESTAMPTZ` in UTC |
| 10 | `db.create_all()` instead of migrations | `db_init.py`, `/setup-db` | Schema drift, risky upgrades | Flask-Migrate (Alembic) |
| 11 | No automated tests | repo | Regressions | pytest suite for booking, transitions, permissions |
| 12 | Compiled `__pycache__`, `.DS_Store`, and a SQL dump in `instance/` are committed | repo root | Noise; possible data leakage | `.gitignore` them and remove from git |

> **Update:** items 1–8, 11 and 12 are fixed (tests in `tests/`). Item 6 is fixed by blocking deletion of anyone with appointments or medical records (they must be deactivated instead). Items 9–10 remain.

### 15.3 What has been built since (December 2026)

Most of phases 2-4 below are now implemented in this repo as Flask blueprints under `modules/` with shared logic in `services/`:

| Area | Implemented |
|---|---|
| Patient experience | Online payments (Razorpay + local demo gateway), desk payments, refunds, PDF invoices; email/SMS/in-app notifications and daily reminders; video consultations; family profiles; password reset; symptom/language/fee/rating search; reviews; health plans with verified discounts; PWA |
| Clinical | Vitals, structured e-prescriptions with drug master, allergy and interaction checks, signed PDF prescriptions with public verification, lab orders from the consultation |
| Diagnostics | Test catalogue, patient self-booking with home collection, lab worklist, result release with report upload, critical-value alerts |
| Pharmacy | Order from prescription, dispensing workflow with stock reservation, inventory and low-stock alerts |
| Operations | Receptionist, Pharmacist and Lab Technician roles; check-in and queue tokens; walk-ins; queue display; IPD bed board, admit, transfer, discharge with billing; weekly schedule templates and leave |
| Governance | Audit log (item 7) with a patient-facing access log; care-relationship access rule for doctors; CSRF on all forms; analytics dashboard |

Still open: Alembic migrations (a column-adding upgrade in `bootstrap.py` covers additive changes for now), timezone-aware timestamps, OTP login, multi-branch tenancy, FHIR/ABDM integration, insurer claim submission, multi-language UI, native mobile apps and the DR/observability items in sections 10-11.

### 15.4 Phased Roadmap

| Phase | Duration | Scope | Outcome |
|---|---|---|---|
| **0 — Harden** | 1–2 weeks | Fix gaps 1–7, 10–12; add pytest + CI; move to Postgres everywhere | Safe, testable base |
| **1 — Modularize** | 3–4 weeks | Restructure into `modules/`; app factory; permissions-based RBAC; audit log; slot table + hold/booking flow; OpenAPI | Clean boundaries, reliable booking |
| **2 — Patient experience** | 4–6 weeks | OTP login, online payments, notifications worker (SMS/WhatsApp/email), reminders, PDF prescriptions, family profiles | Production-grade portal |
| **3 — Clinical depth** | 6–8 weeks | Structured EMR (SOAP, vitals, ICD), e-prescriptions with interaction checks, lab/radiology orders and results, document storage on S3 | Real EMR |
| **4 — Hospital operations** | 8–10 weeks | IPD and bed board, pharmacy and inventory, billing and insurance, staff rosters | Full HMS |
| **5 — Scale & interoperate** | ongoing | Multi-tenant RLS, FHIR façade, ABDM integration, telemedicine, analytics warehouse, DR region, ISO 27001 controls | Enterprise / chain-ready |

---

## 16. Technology Summary

| Layer | Recommended | Alternative |
|---|---|---|
| Backend | Python 3.12, Flask (current) → FastAPI for new API modules; SQLAlchemy 2 + Alembic | Django, NestJS, Spring Boot |
| Async jobs | Celery / Dramatiq workers | RQ, Temporal for long workflows (discharge, claims) |
| Database | PostgreSQL 16 (managed, Multi-AZ) | — |
| Cache / locks | Redis 7 | Memcached (cache only) |
| Messaging | RabbitMQ (simple) → Kafka (high volume / CDC) | AWS SQS/SNS, GCP Pub/Sub |
| Search | OpenSearch | Meilisearch (smaller deployments) |
| Files | S3 / GCS / MinIO with KMS | — |
| Frontend | Next.js + TypeScript, Tailwind/design tokens, PWA | Keep Jinja + HTMX for staff screens |
| Identity | Keycloak (OIDC, MFA, SSO) | Auth0, AWS Cognito |
| Video | LiveKit / Daily | Twilio Video, Jitsi |
| Integration engine | NextGen Connect (Mirth) | Custom workers |
| Observability | OpenTelemetry, Prometheus, Grafana, Loki, Tempo, Sentry | Datadog, New Relic |
| Infra | Terraform + Kubernetes, GitHub Actions | ECS/Cloud Run |

---

*This document is meant to evolve. Record major decisions as ADRs in `docs/adr/` (e.g. `0001-modular-monolith.md`, `0002-slot-booking-strategy.md`).*
