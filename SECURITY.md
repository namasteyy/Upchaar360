# Security Policy

Upchaar360 handles health information, so we take security reports seriously.

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Instead, use GitHub's
[private vulnerability reporting](../../security/advisories/new) for this repository, and include:

- a description of the issue and its impact
- steps to reproduce, or a proof of concept
- the affected page, route or file, if known

You can expect an acknowledgement within 3 working days and an update on a fix within 14 days.

## Scope

Particularly important: access to another patient's records, authentication or session flaws,
payment manipulation, file upload issues, CSRF and injection.

## Deployment checklist

- Set a long random `SECRET_KEY` and use PostgreSQL over TLS.
- Configure `RAZORPAY_WEBHOOK_SECRET` if payments are enabled, and never set `ALLOW_DEMO_PAYMENTS` on a real deployment.
- Remove `SETUP_TOKEN` after the first admin is created.
- Review the audit log (**Hospital → Audit log**) regularly.
