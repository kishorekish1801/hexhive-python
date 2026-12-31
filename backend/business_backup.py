"""Change-only, encrypted SQL-record backup with a persisted revision and idempotent Drive key."""
import os, re, json, gzip, hashlib, secrets, tempfile, time
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import urlparse
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import httpx
from .business_db import DATA_TABLES
from .business_signing import canonical

MAX_RAW=8*1024*1024
MAX_ENCRYPTED=5*1024*1024
AAD=b"hexhive-sql-backup-v1"

def make_snapshot(db):
    with db.transaction(snapshot=True) as c:
        state=db.one(c,"SELECT * FROM hh_biz_state WHERE id=1")
        if state["revision"]<=state["backed_revision"]: return None
        # Cap memory on a small host. All rows are typed SQL records; no generated PDFs.
        data={"format":"hexhive-sql-backup-v1","revision":state["revision"],"tables":{}}
        size=0
        for table in DATA_TABLES:
            rows=[]
            for row in db.execute(c,f"SELECT * FROM {table} ORDER BY id"):
                row=dict(row); size+=len(canonical(row))+2
                if size>MAX_RAW: raise ValueError("Snapshot exceeds configured memory limit; use a streamed backup strategy.")
                rows.append(row)
            data["tables"][table]=rows
        return data

def encrypt_snapshot(data,key):
    if len(key)!=32: raise ValueError("BACKUP_KEY must be 32 bytes.")
    compressed=gzip.compress(canonical(data),compresslevel=6,mtime=0)
    nonce=secrets.token_bytes(12)
    result=b"HHB1"+nonce+AESGCM(key).encrypt(nonce,compressed,AAD)
    if len(result)>MAX_ENCRYPTED: raise ValueError("Encrypted backup exceeds 5 MiB pilot upload limit.")
    return result

def decrypt_snapshot(blob,key):
    if len(blob)>MAX_ENCRYPTED or not blob.startswith(b"HHB1"): raise ValueError("Not a supported backup.")
    import io
    raw=AESGCM(key).decrypt(blob[4:16],blob[16:],AAD)
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        content=stream.read(MAX_RAW+1)
    if len(content)>MAX_RAW: raise ValueError("Backup exceeds restore limit.")
    data=json.loads(content)
    if data.get("format")!="hexhive-sql-backup-v1" or set(data.get("tables",{}))!=set(DATA_TABLES): raise ValueError("Invalid backup format.")
    return data

class GoogleDrive:
    def __init__(self,client_id,client_secret,refresh_token,folder,instance,client=None):
        if not all((client_id,client_secret,refresh_token,folder,instance)) or not re.fullmatch(r"[A-Za-z0-9_-]{10,200}",folder) or not re.fullmatch(r"[A-Za-z0-9_-]{1,50}",instance):
            raise ValueError("Configure Drive OAuth, dedicated folder and backup instance.")
        self.client_id,self.client_secret,self.refresh_token=client_id,client_secret,refresh_token
        self.folder,self.instance=folder,instance
        self.client=client or httpx.Client(timeout=60,follow_redirects=False)

    def upload(self,revision,blob):
        token=self.client.post("https://oauth2.googleapis.com/token",data={"client_id":self.client_id,"client_secret":self.client_secret,"refresh_token":self.refresh_token,"grant_type":"refresh_token"})
        token.raise_for_status();headers={"Authorization":"Bearer "+token.json()["access_token"]}
        key=self.instance+"-r"+str(revision)
        q=f"'{self.folder}' in parents and trashed = false and appProperties has {{ key='hexhiveBackup' and value='{key}' }}"
        listed=self.client.get("https://www.googleapis.com/drive/v3/files",headers=headers,params={"q":q,"fields":"nextPageToken,files(id,appProperties)","pageSize":100})
        listed.raise_for_status(); data=listed.json()
        if data.get("nextPageToken") or len(data.get("files",[]))>1: raise RuntimeError("Ambiguous existing backup")
        if data.get("files"):
            # A successful previous upload may have lost its response. Never overwrite.
            return self._id(data["files"][0]["id"])
        boundary="hh-"+secrets.token_hex(16)
        meta={"name":f"hexhive-{self.instance}-r{revision}.json.gz.enc","parents":[self.folder],"mimeType":"application/octet-stream","appProperties":{"hexhiveBackup":key}}
        body=(f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()+canonical(meta)+f"\r\n--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n".encode()+blob+f"\r\n--{boundary}--\r\n".encode())
        resp=self.client.post("https://www.googleapis.com/upload/drive/v3/files",params={"uploadType":"multipart","fields":"id"},headers={**headers,"Content-Type":f"multipart/related; boundary={boundary}"},content=body)
        resp.raise_for_status();return self._id(resp.json()["id"])
    def _id(self,value):
        if not re.fullmatch(r"[A-Za-z0-9_-]{10,200}",str(value)): raise RuntimeError("Invalid Drive file ID")
        return value

@contextmanager
def backup_lock(db):
    if db.postgres:
        conn=db.connect()
        try:
            acquired=db.one(conn,"SELECT pg_try_advisory_lock(801243523) AS acquired")["acquired"]
            if not acquired: raise RuntimeError("Backup is already running.")
            yield
        finally: conn.close()
    else:
        import fcntl
        lock=Path(str(db.path)+".backup.lock")
        fd=os.open(lock,os.O_CREAT|os.O_RDWR,0o600)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);yield
        finally: os.close(fd)

def run_backup(db,drive,key):
    with backup_lock(db):
        snapshot=make_snapshot(db)
        if snapshot is None: return {"state":"unchanged"}
        revision=snapshot["revision"]
        file_id=drive.upload(revision,encrypt_snapshot(snapshot,key))
        with db.transaction(write=True) as c:
            db.execute(c,"UPDATE hh_biz_state SET backed_revision=?,last_backup=?,drive_file=? WHERE id=1 AND backed_revision<?",(revision,datetime.now(timezone.utc).isoformat(),file_id,revision))
        return {"state":"backed_up","revision":revision,"file_id":file_id}

def restore_empty(db,data):
    # A restore is a separate, empty test database operation, never an implicit merge.
    with db.transaction(write=True,revision=True) as c:
        for table in DATA_TABLES:
            if table=="hh_biz_settings": continue
            if db.one(c,f"SELECT id FROM {table} LIMIT 1"): raise ValueError("Restore target is not empty.")
        for table in DATA_TABLES:
            if table=="hh_biz_settings": db.execute(c,"DELETE FROM hh_biz_settings")
            allowed=set(db.one(c,f"SELECT * FROM {table} LIMIT 1") or {})
            # Determine schema without depending on an existing row.
            cursor=db.execute(c,f"SELECT * FROM {table} WHERE 1=0")
            columns=[x[0] for x in cursor.description]
            for row in data["tables"][table]:
                if set(row)!=set(columns): raise ValueError("Backup schema mismatch.")
                db.execute(c,f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",tuple(row[k] for k in columns))
        rev=data["revision"]
        if not isinstance(rev,int) or rev<0: raise ValueError("Invalid backup revision.")
        db.execute(c,"UPDATE hh_biz_state SET revision=?,backed_revision=0,last_backup='',drive_file='' WHERE id=1",(rev,))
