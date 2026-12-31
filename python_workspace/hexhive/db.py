"""Portable SQL storage. A dedicated database is required; never point at production during QA."""
import os, sqlite3, json
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS hh_py_state (id INTEGER PRIMARY KEY CHECK(id=1), revision BIGINT NOT NULL, backed_revision BIGINT NOT NULL, last_backup TEXT NOT NULL, drive_file TEXT NOT NULL);
INSERT INTO hh_py_state VALUES (1,0,0,'','') ON CONFLICT(id) DO NOTHING;
CREATE TABLE IF NOT EXISTS hh_py_settings (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hh_py_items (id TEXT PRIMARY KEY, sku TEXT UNIQUE NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('product','service','lab')), category TEXT NOT NULL, hsn TEXT NOT NULL, unit TEXT NOT NULL, stock INTEGER NOT NULL CHECK(stock>=0), reorder_level INTEGER NOT NULL CHECK(reorder_level>=0), cost BIGINT NOT NULL CHECK(cost>=0), price BIGINT NOT NULL CHECK(price>=0), gst INTEGER NOT NULL CHECK(gst>=0 AND gst<=100), archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)));
CREATE TABLE IF NOT EXISTS hh_py_parties (id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('customer','supplier')), name TEXT NOT NULL, phone TEXT NOT NULL, email TEXT NOT NULL, address TEXT NOT NULL, gstin TEXT NOT NULL, state TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS hh_py_movements (id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES hh_py_items(id), delta INTEGER NOT NULL, balance INTEGER NOT NULL CHECK(balance>=0), reason TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hh_py_loans (id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES hh_py_items(id), quantity INTEGER NOT NULL CHECK(quantity>0), returned INTEGER NOT NULL DEFAULT 0 CHECK(returned>=0 AND returned<=quantity), borrower TEXT NOT NULL, phone TEXT NOT NULL, due_date TEXT NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hh_py_invoices (id TEXT PRIMARY KEY, number TEXT UNIQUE NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('paid','quotation')), date TEXT NOT NULL, valid_until TEXT NOT NULL, buyer TEXT NOT NULL, company TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('inclusive','exclusive')), tax_type TEXT NOT NULL CHECK(tax_type IN ('local','interstate')), total BIGINT NOT NULL CHECK(total>=0), created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hh_py_invoice_lines (id TEXT PRIMARY KEY, invoice_id TEXT NOT NULL REFERENCES hh_py_invoices(id), position INTEGER NOT NULL, item_id TEXT REFERENCES hh_py_items(id), description TEXT NOT NULL, hsn TEXT NOT NULL, unit TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity>0), rate BIGINT NOT NULL CHECK(rate>=0), gst INTEGER NOT NULL, base BIGINT NOT NULL, cgst BIGINT NOT NULL, sgst BIGINT NOT NULL, igst BIGINT NOT NULL, total BIGINT NOT NULL, UNIQUE(invoice_id,position));
CREATE TABLE IF NOT EXISTS hh_py_purchases (id TEXT PRIMARY KEY, supplier_id TEXT NOT NULL REFERENCES hh_py_parties(id), item_id TEXT NOT NULL REFERENCES hh_py_items(id), reference TEXT NOT NULL, date TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity>0), cost BIGINT NOT NULL CHECK(cost>=0), UNIQUE(supplier_id,item_id,reference));
CREATE TABLE IF NOT EXISTS hh_py_payments (id TEXT PRIMARY KEY, invoice_id TEXT NOT NULL REFERENCES hh_py_invoices(id), date TEXT NOT NULL, reference TEXT NOT NULL, method TEXT NOT NULL, amount BIGINT NOT NULL CHECK(amount>0));
CREATE TABLE IF NOT EXISTS hh_py_certificates (id TEXT PRIMARY KEY, certificate_no TEXT UNIQUE NOT NULL, data TEXT NOT NULL, signature TEXT NOT NULL, key_id TEXT NOT NULL, revoked_at TEXT NOT NULL DEFAULT '', issued_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hh_py_legacy_certificates (id TEXT PRIMARY KEY, certificate_no TEXT UNIQUE NOT NULL, code_hash TEXT UNIQUE NOT NULL, data TEXT NOT NULL, revoked_at TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS hh_py_sessions (token_hash TEXT PRIMARY KEY, csrf TEXT NOT NULL, expires BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS hh_py_login_guard (id INTEGER PRIMARY KEY CHECK(id=1), attempts INTEGER NOT NULL, window_start BIGINT NOT NULL);
INSERT INTO hh_py_login_guard VALUES(1,0,0) ON CONFLICT(id) DO NOTHING;
CREATE INDEX IF NOT EXISTS hh_py_invoice_date ON hh_py_invoices(date);
CREATE INDEX IF NOT EXISTS hh_py_moves_item ON hh_py_movements(item_id,created_at);
CREATE INDEX IF NOT EXISTS hh_py_loan_item ON hh_py_loans(item_id);
"""
DATA_TABLES = (
    "hh_py_settings", "hh_py_items", "hh_py_parties", "hh_py_movements",
    "hh_py_loans", "hh_py_invoices", "hh_py_invoice_lines", "hh_py_purchases",
    "hh_py_payments", "hh_py_certificates", "hh_py_legacy_certificates",
)
DEFAULT_COMPANY = {"name":"HEXHIVE SOLUTIONS","address":"First Floor, No. 58, Canteen Street, Heritage Town, Puducherry - 605001","gstin":"34HYFPK1653H1ZE","state":"Puducherry (34)","phone":"+91 9751 397500","email":"contact@hexhivesolutions.com","bank":""}

class Database:
    def __init__(self, url: str):
        self.url = url
        self.postgres = url.startswith(("postgresql://","postgres://"))
        if not self.postgres and not url.startswith("sqlite:///"):
            raise ValueError("DATABASE_URL must be postgresql:// or sqlite:///")
        if not self.postgres:
            self.path = Path(url[len("sqlite:///"):]).resolve()

    def connect(self):
        if self.postgres:
            import psycopg
            from psycopg.rows import dict_row
            return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=10)
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        return conn

    def execute(self, conn, sql, params=()):
        return conn.execute(sql.replace("?", "%s") if self.postgres else sql, params)

    @contextmanager
    def transaction(self, *, write=False, revision=False, snapshot=False):
        conn = self.connect()
        try:
            if not self.postgres:
                conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            elif snapshot:
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            if revision:
                # Serialize business writes and advance revision in the SAME transaction.
                self.execute(conn,"UPDATE hh_py_state SET revision=revision+1 WHERE id=1")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init(self):
        if not self.postgres:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
            with self.connect() as conn:
                conn.execute("PRAGMA journal_mode=WAL")
        with self.transaction(write=True) as conn:
            for sql in SCHEMA.split(";"):
                if sql.strip():
                    self.execute(conn,sql)
            self.execute(conn,"INSERT INTO hh_py_settings VALUES (1,?) ON CONFLICT(id) DO NOTHING",(json.dumps(DEFAULT_COMPANY),))
            # On Supabase, never expose server tables via PostgREST client roles.
            if self.postgres:
                for table in (*DATA_TABLES,"hh_py_state","hh_py_sessions","hh_py_login_guard"):
                    self.execute(conn, f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
                    for role in ("anon","authenticated"):
                        if self.execute(conn,"SELECT 1 FROM pg_roles WHERE rolname=?",(role,)).fetchone():
                            self.execute(conn,f"REVOKE ALL ON TABLE {table} FROM {role}")

    def rows(self, conn, sql, params=()):
        return [dict(row) for row in self.execute(conn,sql,params).fetchall()]

    def one(self, conn, sql, params=()):
        row = self.execute(conn,sql,params).fetchone()
        return dict(row) if row is not None else None
