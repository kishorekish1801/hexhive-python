# HexHive Python workspace — isolated pilot

This is a new, independently runnable Python workspace designed to replace the Next.js inventory backend and integrate the protected website workspace. It does **not** overwrite, deploy, or migrate either production application. Keep the original public website (React/Vite static frontend) running separately, linking its workspace navigation to the Python service. A full public-website template conversion is not part of this pilot.

Source references: website `shankarx831/Hexhive@dev` (41f8f6d); inventory `kishorekish1801/hexhiveinvenotry@hexhive-qa` (0352d31). The existing website already uses FastAPI and legacy AES-CTR/Base62 certificate codes, not certificate HMAC in that inspected branch. The inventory contracts informed invoice number formats, integer paise tax rounding, paid vs quotation stock behavior, supplier receipt validation, and the dashboard design.

## What's implemented

- FastAPI, server-rendered escaped HTML, vanilla CSS/JS; no Node runtime or Jinja dependency.
- Vertical responsive workspace, original HexHive logo, one global light/dark toggle.
- SQL products/services, lab equipment, partial/full returns, customers/suppliers, purchases, stock history, paid/quotation documents, payments recorded at issue, settings, report and backup status.
- Admin scrypt password hash, opaque revocable SQL sessions, HttpOnly cookies, origin/CSRF checks, protected billing JS and document routes with no-store.
- HMAC-SHA256 (versioned keys, canonical certificate fields, constant-time comparison), public verification/revocation, QR code on dynamically generated PDF. Existing AES-CTR codes are **not** proof of authenticity; import authoritative issued-code catalog before verifying them.
- SQL snapshots for invoice/company and certificate fields. PDFs generated in memory on demand; no persisted PDFs.
- Encrypted gzip JSON of SQL records (not a raw SQL dump) with durable revision, Drive per-instance/revision deduplication, and restore into a separate empty test DB. No authentication sessions or secret keys in backup.

## Local setup (Ubuntu)

From the fork root:
```bash
cd python_workspace
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
python -m hexhive hash-password
python -m hexhive make-keys
```
Edit .env using a local editor. Single-quote values containing shell metacharacters, especially the password hash (which contains dollar signs), so that sourcing the file will not expand them. Set ADMIN_USERNAME and the generated ADMIN_PASSWORD_HASH, CERTIFICATE_KEYS, CERTIFICATE_ACTIVE_KEY and BACKUP_KEY. Choose a unique BACKUP_INSTANCE for each database (e.g. staging, production plus a random suffix); don't reuse an instance after restore. Keep signing keys and backup key securely backed up outside Drive and GitHub. Do not paste secrets into chat. Then:
```bash
set -a
source .env
set +a
python -m hexhive init
python -m hexhive serve
```
Visit http://127.0.0.1:8000/workspace. Use a separate, configured PostgreSQL database for staging and production (Supabase direct connection/pooler DSN). Never use the live app DSN in local tests. The SQLite default is for local QA only unless an explicitly persistent disk is available. For PostgreSQL, use a dedicated DB role owning only these application tables, TLS-verified connection, and secure credentials. No anonymous/authenticated access is granted to the tables; the server is the only data path.

### QA

```bash
python -m unittest discover -s tests -v
pip install playwright
python -m playwright install chromium
PYTHONPATH=. python tests/browser_check.py
```
These use temporary local SQLite databases and mock Drive calls. Browser script covers 1366, 390 and 320 px Chromium widths in both themes. No live tests are triggered. PostgreSQL integration, real Drive backup/restore, real mobile browsers (Safari/Firefox), and concurrent workload memory measurements must pass before deployment.

## Backup scheduling

Set GOOGLE_CLIENT_ID (or NEXT_PUBLIC_GOOGLE_CLIENT_ID), GOOGLE_CLIENT_SECRET, GOOGLE_DRIVE_REFRESH_TOKEN, GOOGLE_DRIVE_ROOT_ID (a dedicated restricted backup folder), BACKUP_INSTANCE, BACKUP_KEY. On the always-on Ubuntu host, inspect and adapt the two systemd backup unit files in deploy/ using a dedicated unprivileged service account. The timer schedules 00:00 Asia/Kolkata once per day, with catch-up after downtime. The service uses the persisted database revision and skips unchanged days. A failed upload never acknowledges the revision; a later retry includes pending changes. Concurrent backup runs use a DB advisory lock (PostgreSQL) or a local file lock (SQLite). Keep a separate test folder and OAuth credentials for QA.

Run manually only against a test DB/folder:
```bash
python -m hexhive backup
```
This pilot intentionally refuses backups exceeding 32 MiB raw / 5 MiB encrypted to keep RAM bounded. Add streamed/resumable transfer before larger datasets. No automatic deletion/retention policy. On an ephemeral or sleeping hosting platform, use a separately scheduled, reliable job; an in-process timer is not sufficient. The supplied timer is not installed or active until the host is configured.

## Migration and test restore (never run on production)

Export the authenticated existing inventory snapshot as JSON from the current application; keep it private. Make a separate empty DB and initialize the schema. The shared importer retains historical stock without replaying invoice stock decrements, retains original invoice IDs/numbers and recorded payments, and rolls everything back on a conflict. Historical unpaid invoices are explicitly rejected rather than mislabeled paid; reconcile them first. For the original website lab system, provide a read-only copy of its SQLite DB. Lab and retail SKUs are distinguished. Website-only historical invoices and image uploads require a separate migration and reconciliation. Existing lab source may be in Supabase; export a consistent SQLite-compatible copy first.

```bash
export ALLOW_TEST_RESTORE=yes
python -m hexhive import-shared --file /private/shared-snapshot.json
python -m hexhive import-lab --file /private/copied-website.db
python -m hexhive import-legacy-certs --file /private/issued-certificate-catalog.json
# OR for a blank separately configured restore database:
python -m hexhive restore-test --file /private/hexhive-backup.json.gz.enc
unset ALLOW_TEST_RESTORE
```
Legacy catalog is a JSON list with `certificate_no`, `code`, `name`, optional `topic`, `issue_date`. Only import authoritative previously issued codes. Existing certificates using a different HMAC format need the original signing implementation/key ID scheme and an approved migration; never synthesize a new signature for old documents silently. Keep originals during migration; verify counts, balances, invoice numbers, certificate authenticity and permissions before cutover.

## Remaining work before production

- Existing customer/supplier archiving and payment reconciliation for old unpaid invoices, website-only invoice migration, image upload processing, original marketing pages and exact original PDF print layout parity.
- Original offline/PWA queue is **not** ported; this pilot requires an online connection. Existing Next.js PWA stays available.
- PostgreSQL integration tests, browser/mobile regression tests, real test-folder OAuth and backup restore, rate limiting/operational monitoring, and representative 512 MB memory/load test.
- Connect the original site to the new workspace via HTTPS reverse proxy or designated subdomain only after staging approval. One Python web worker; do not start Next.js on the target server.
