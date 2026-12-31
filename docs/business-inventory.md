# Business inventory integration (review / staging)

This change builds on the upstream **dev** branch. It is not a replacement website.
The existing React 18 / Vite / Tailwind frontend and Python FastAPI backend remain
in place. The public website and lab-lending and legacy invoice routes are retained.
Use the same admin account to open `/workspace`; the workspace has a vertical
navigation menu and the existing theme provider. New business, certificate and
invoice functionality uses the existing authenticated protected-module mechanism.

## Local QA (no Google or production database)

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt pytest
(cd frontend && npm install --legacy-peer-deps && npm run build:protected)
python -m pytest backend/tests -q
```

For local visual verification, create a private `backend/.env` with a **new**
admin username/password, a random JWT secret and a fresh certificate key.
Use a new scratch database path via `HEXHIVE_DB_PATH` and a scratch
`HEXHIVE_UPLOAD_DIR`. Do not copy live production secrets or data.
Launch `python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000`
from the root and `npm run dev` from `frontend/`. Open
`http://localhost:3000/login`, then navigate to `/workspace`.
The frontend development server proxies API requests to Python.

Generate fresh secrets locally using `python -c 'import secrets; print(secrets.token_hex(32))'`
separately for each key; never put actual secrets in Git or PR comments. Any keys
previously shared in chat must be replaced before real issuance or backup.

## SQL storage and document rendering

New tables have prefix `hh_biz_` and live in the existing local SQLite database
during development (WAL + foreign keys). On a Render/Supabase host they require
a persistent PostgreSQL URL in `BUSINESS_DATABASE_URL`, preferably an SSL-verified
connection with a least-privilege server role. Initialize only a dedicated staging
database first:

```bash
# Set BUSINESS_DATABASE_URL securely in the shell/environment beforehand.
CONFIRM_BUSINESS_SCHEMA=yes python -m backend.business_db
```

PostgreSQL DDL enables RLS and revokes direct public/client role access.
The existing lab and legacy invoice schema is not modified. There is no automatic
import of the separate Next.js inventory, existing invoices, or certificates.
Plan and validate any data migration separately.

Business invoices and quotations store immutable buyer/company and line-item
snapshots, monetary amounts in integer paise and stock movements in SQL.
A paid sale deducts product stock and creates a payment within one transaction;
a quotation does not. The new series uses BI- and QT- prefixes to avoid overlap
with existing invoice IDs; the numeric sequence can be entered manually.
The compact new business PDF is rendered in the browser for preview/download;
no PDF files or binary document data are stored on the server. The existing
invoice generator is available separately and retains its original layout.

## Certificate verification

Set, in the backend's secret environment:

- `CERTIFICATE_KEYS`: comma-separated key versions, e.g. `v1:<64 hex characters>`
- `CERTIFICATE_ACTIVE_KEY`: e.g. `v1`

The protected certificate generator issues a SQL record and uses server-side
HMAC-SHA256 over its canonical signed fields, then renders a downloadable PDF
containing a verification code. `/verify-certificate` checks the code and displays
the signed record; compare those fields with the presented PDF. A code alone
does not prove that all visible PDF contents are unaltered. Revoked records fail
verification. Keep old key versions available for verification and rotate secrets
securely; no HMAC key is included in a client bundle. The dev branch's existing
legacy Base62/AES-CTR utility is retained but is not treated as authentication.
Confirm the maintainer's existing HMAC implementation/version and migration
format before production use.

## Daily Google Drive backup

A single scheduled request targets midnight Indian time (18:30 UTC) with a
change-only database revision check; no second Python server or scheduler
process runs continuously on the 512 MB host. GitHub Actions schedules are
best effort and can be delayed. The scheduled workflow only runs in upstream
after adoption on its default branch and secret setup. To test, use a separate
staging Drive folder and database.

Backend secret/env settings:

- `BACKUP_KEY`: a separate 64-hex-character AES-256 key.
- `BACKUP_JOB_TOKEN`: independent random token (minimum 32 characters).
- `BACKUP_INSTANCE`: unique identifier for the database (different for staging
  and production; use another unique ID after a restore).
- `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`,
  `GOOGLE_DRIVE_REFRESH_TOKEN`, `GOOGLE_DRIVE_ROOT_ID`: authorized OAuth
  credentials and dedicated destination folder.

Repository Actions secrets: `BUSINESS_BACKUP_ENDPOINT` (HTTPS endpoint ending
in `/api/internal/business-backup`) and `BUSINESS_BACKUP_JOB_TOKEN` (matching the
server setting). Do not expose this token to web clients.

A successful backup uploads one compressed, encrypted SQL-record snapshot per
changed revision, updates the backed-up revision only on success, and no-ops
when unchanged. Changes since a failed run remain pending. The admin can also
request a backup manually and open the last Drive file. No invoice/certificate
PDFs are uploaded. Only the new business tables and signed certificate data are
included; lab lending, legacy invoice, user/auth data, uploaded images, and
signing keys are not included. Retain keys securely and arrange separate backups
for those other data sets. The pilot caps the raw snapshot at 8 MiB and encrypted
upload at 5 MiB; plan streaming backups as data grows. Restore helpers are
intended for separate empty test databases, not blind production restoration.

## Production review gates

- Review original `main` deployment workflow and its explicit file allowlist
  before promoting dev: include `backend/business_api.py`,
  `backend/business_db.py`, `backend/business_domain.py`,
  `backend/business_signing.py`, `backend/business_backup.py`, and the generated
  `backend/protected_modules/business.js` in its deploy commit. Regenerate all
  three protected bundles, including the changed certificate bundle.
  Do not add environment files. The dev PR intentionally does not replace the
  main/deploy pipeline.
- Verify full frontend build and actual signed-in browser behavior at desktop
  and mobile widths, including PDF download and same-origin protected modules.
- Test PostgreSQL and a real encrypted Drive upload/restore in separate
  staging services; check scheduler setup and failure retry.
- Confirm existing certificate code compatibility, company data, invoice
  numbering and PDF requirements with the maintainer.
- Profile single-worker FastAPI plus static assets on an actual 512 MB server.
  Build Vite assets in CI, not on that host. No Next.js runtime is needed.
- Keep the PR in draft until remaining integration gates pass; do not deploy
  or merge automatically.
