"""Local setup, server, backup and test-restore commands."""
import argparse, getpass, os, secrets, json
from pathlib import Path
from .db import Database
from .security import password_hash

def main():
    p=argparse.ArgumentParser(prog="python -m hexhive")
    p.add_argument("command",choices=["init","hash-password","make-keys","serve","backup","restore-test","import-shared","import-lab","import-legacy-certs"])
    p.add_argument("--file",type=Path)
    p.add_argument("--port",type=int,default=int(os.environ.get("PORT","8000")))
    p.add_argument("--host",default="127.0.0.1")
    a=p.parse_args()
    if a.command=="hash-password":
        password=getpass.getpass("New admin password: ");verify=getpass.getpass("Confirm: ")
        if password!=verify:raise SystemExit("Passwords do not match.")
        print(password_hash(password));return
    if a.command=="make-keys":
        print("CERTIFICATE_KEYS=v1:"+secrets.token_hex(32))
        print("CERTIFICATE_ACTIVE_KEY=v1")
        print("BACKUP_KEY="+secrets.token_hex(32));return
    db=Database(os.environ.get("DATABASE_URL","sqlite:///data/hexhive.db"))
    if a.command=="init":db.init();print("SQL schema initialized.");return
    if a.command=="serve":
        import uvicorn
        from .app import create_app
        uvicorn.run(create_app(),host=a.host,port=a.port,workers=1,access_log=False);return
    if a.command.startswith("import-"):
        if not a.file or os.environ.get("ALLOW_TEST_RESTORE")!="yes":raise SystemExit("Specify --file and ALLOW_TEST_RESTORE=yes for a separate test DB.")
        from .migrate import import_shared,import_lab_sqlite,import_legacy_catalog
        if a.command=="import-lab":result=import_lab_sqlite(db,a.file)
        else:
            if a.file.stat().st_size>32*1024*1024:raise SystemExit("Import exceeds pilot size limit.")
            data=json.loads(a.file.read_text())
            result=import_shared(db,data) if a.command=="import-shared" else import_legacy_catalog(db,data)
        print(json.dumps(result));return
    from .backup import GoogleDrive,run_backup,decrypt_snapshot,restore_empty
    key=bytes.fromhex(os.environ.get("BACKUP_KEY",""))
    if len(key)!=32:raise SystemExit("BACKUP_KEY must contain 64 hexadecimal characters.")
    if a.command=="backup":
        drive=GoogleDrive(os.environ.get("GOOGLE_CLIENT_ID") or os.environ.get("NEXT_PUBLIC_GOOGLE_CLIENT_ID"),os.environ.get("GOOGLE_CLIENT_SECRET"),os.environ.get("GOOGLE_DRIVE_REFRESH_TOKEN"),os.environ.get("GOOGLE_DRIVE_ROOT_ID"),os.environ.get("BACKUP_INSTANCE"))
        try: print(json.dumps(run_backup(db,drive,key)))
        except Exception: raise SystemExit("Backup failed; revision not acknowledged. Review configuration and retry.") from None
    elif a.command=="restore-test":
        if not a.file or os.environ.get("ALLOW_TEST_RESTORE")!="yes":raise SystemExit("Specify --file and ALLOW_TEST_RESTORE=yes for a separate empty test DB.")
        restore_empty(db,decrypt_snapshot(a.file.read_bytes(),key));print("Test restore complete.")
if __name__=="__main__": main()
