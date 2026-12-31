"""Business inventory routes: reuse upstream JWT auth; keep lab routes unchanged."""
import hmac
import os
import re
from pathlib import Path
from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field
from . import database
from .business_db import Database
from .business_domain import Business
from .business_signing import parse_keys
from .business_backup import GoogleDrive, run_backup

def storage():
    url=os.getenv("BUSINESS_DATABASE_URL","").strip()
    if not url:
        if os.getenv("RENDER")=="true" or os.getenv("SUPABASE_URL"):
            raise HTTPException(503,"Configure persistent BUSINESS_DATABASE_URL.")
        url="sqlite:///"+str(database.DB_PATH)
    if not url.startswith(("postgresql://","postgres://","sqlite:///")):
        raise HTTPException(503,"Invalid business database configuration.")
    if (os.getenv("RENDER")=="true" or os.getenv("SUPABASE_URL")) and not url.startswith(("postgresql://","postgres://")):
        raise HTTPException(503,"Persistent PostgreSQL is required on this host.")
    return Database(url)

def init_local():
    # Never automatically run schema changes on a remote DB.
    try:
        db=storage()
    except HTTPException:
        return
    if not db.postgres:
        db.init()

def service():
    db=storage()
    try:
        keys=parse_keys(os.getenv("CERTIFICATE_KEYS",""))
    except ValueError:
        raise HTTPException(503,"Invalid certificate key configuration.") from None
    return Business(db,keys,os.getenv("CERTIFICATE_ACTIVE_KEY",""))

class InvoiceInput(BaseModel):
    details: dict
    lines: list[dict] = Field(min_length=1,max_length=100)

class VerifyInput(BaseModel):
    code: str = Field(min_length=1,max_length=150)

TABLES={"items":"hh_biz_items","customers":"hh_biz_parties","suppliers":"hh_biz_parties","movements":"hh_biz_movements","purchases":"hh_biz_purchases","payments":"hh_biz_payments","invoices":"hh_biz_invoices","certificates":"hh_biz_certificates"}

def handle(action):
    try:
        return action()
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from None
    except HTTPException:
        raise
    except Exception:
        # DB or Drive errors may contain sensitive connection data.
        raise HTTPException(503,"Business storage unavailable; retry later.") from None

def make_router(get_current_user):
    router=APIRouter()
    def admin(user=Depends(get_current_user)):
        if user.get("role")!="admin":
            raise HTTPException(403,"Admin access required.")
        return user
    def private(response):
        response.headers["Cache-Control"]="private, no-store"

    @router.get("/api/business/records/{section}")
    def records(section:str,response:Response,limit:int=100,offset:int=0,_=Depends(admin)):
        private(response)
        if section not in TABLES or not 1<=limit<=200 or not 0<=offset<=1000000:
            raise HTTPException(400,"Invalid record query.")
        def read():
            b=service();where={"customers":"WHERE kind='customer'","suppliers":"WHERE kind='supplier'"}.get(section,"")
            rows=b.list(TABLES[section],where+" ORDER BY id LIMIT ? OFFSET ?",(limit,offset))
            if section=="certificates":
                # Only authenticated admins can enumerate issued records.
                import json
                rows=[{**r,"data":json.loads(r["data"])} for r in rows]
            return {"records":rows}
        return handle(read)

    @router.get("/api/business/dashboard")
    def dashboard(response:Response,_=Depends(admin)):
        private(response)
        def read():
            b=service()
            with b.db.transaction() as c:
                metrics=b.db.one(c,"SELECT COUNT(*) AS items,COALESCE(SUM(stock*cost),0) AS cost,COALESCE(SUM(stock*price),0) AS value,COALESCE(SUM(CASE WHEN kind='product' AND stock<=reorder_level THEN 1 ELSE 0 END),0) AS alerts FROM hh_biz_items WHERE archived=0")
                sales=b.db.one(c,"SELECT COUNT(*) AS invoices,COALESCE(SUM(total),0) AS revenue FROM hh_biz_invoices WHERE kind='paid'")
                state=b.db.one(c,"SELECT revision,backed_revision,last_backup,drive_file FROM hh_biz_state WHERE id=1")
            return {**metrics,**sales,"backup":state}
        return handle(read)

    @router.post("/api/business/items",status_code=201)
    def create_item(data:dict,_=Depends(admin)):
        return handle(lambda:{"id":service().save_item(data)})

    @router.put("/api/business/items/{item_id}")
    def update_item(item_id:str,data:dict,_=Depends(admin)):
        def update():
            b=service()
            if not b.list("hh_biz_items","WHERE id=?",(item_id,)):
                raise HTTPException(404,"Item not found.")
            return {"id":b.save_item(data,item_id)}
        return handle(update)

    @router.post("/api/business/items/{item_id}/stock")
    def stock(item_id:str,data:dict,_=Depends(admin)):
        return handle(lambda:(service().stock(item_id,data.get("delta"),data.get("reason")) or {"ok":True}))

    @router.post("/api/business/items/{item_id}/archive")
    def archive(item_id:str,data:dict,_=Depends(admin)):
        if type(data.get("archived")) is not bool:
            raise HTTPException(400,"Choose archive or restore.")
        return handle(lambda:(service().archive(item_id,data["archived"]) or {"ok":True}))

    @router.post("/api/business/parties/{kind}",status_code=201)
    def party(kind:str,data:dict,_=Depends(admin)):
        return handle(lambda:{"id":service().save_party(data,kind)})

    @router.post("/api/business/purchases",status_code=201)
    def purchase(data:dict,_=Depends(admin)):
        return handle(lambda:{"id":service().purchase(data)})

    @router.post("/api/business/invoices",status_code=201)
    def invoice(data:InvoiceInput,_=Depends(admin)):
        def save():
            b=service();id=b.invoice(data.details,data.lines)
            return {"invoice":b.get_invoice(id)}
        return handle(save)

    @router.get("/api/business/invoices/{invoice_id}")
    def invoice_get(invoice_id:str,response:Response,_=Depends(admin)):
        private(response)
        row=handle(lambda:service().get_invoice(invoice_id))
        if row is None: raise HTTPException(404,"Invoice not found.")
        return {"invoice":row}

    @router.get("/api/business/settings")
    def settings(response:Response,_=Depends(admin)):
        private(response)
        return handle(lambda:service().company())

    @router.put("/api/business/settings")
    def save_settings(data:dict,_=Depends(admin)):
        return handle(lambda:(service().save_company(data) or {"ok":True}))

    @router.post("/api/business/certificates",status_code=201)
    def certificate(data:dict,_=Depends(admin)):
        def issue():
            b=service();uid=b.issue_certificate(data);row=b.certificate(uid)
            return {"certificate":row,"code":"HH1."+uid+"."+row["signature"]}
        return handle(issue)

    @router.post("/api/business/certificates/{certificate_id}/revoke")
    def revoke(certificate_id:str,_=Depends(admin)):
        return handle(lambda:(service().revoke(certificate_id) or {"ok":True}))

    @router.post("/api/certificates/verify")
    def verify(data:VerifyInput,response:Response):
        response.headers["Cache-Control"]="no-store"
        match=re.fullmatch(r"HH1\.([a-f0-9-]{36})\.([A-Za-z0-9_-]{43})",data.code.strip())
        if not match:
            return {"valid":False}
        result=handle(lambda:service().verify(match[1],match[2]))
        return {"valid":bool(result),"certificate":result}

    def backup():
        db=storage()
        # Refuse real backup when persistence is not configured.
        try:
            key=bytes.fromhex(os.getenv("BACKUP_KEY",""))
            if len(key)!=32: raise ValueError()
            drive=GoogleDrive(os.getenv("GOOGLE_CLIENT_ID"),os.getenv("GOOGLE_CLIENT_SECRET"),os.getenv("GOOGLE_DRIVE_REFRESH_TOKEN"),os.getenv("GOOGLE_DRIVE_ROOT_ID"),os.getenv("BACKUP_INSTANCE"))
        except ValueError:
            raise HTTPException(503,"Configure Drive credentials and a backup key.") from None
        try:
            return run_backup(db,drive,key)
        except Exception:
            raise HTTPException(503,"Backup incomplete; changes remain pending.") from None
        finally:
            drive.client.close()

    @router.post("/api/business/backup")
    def manual_backup(_=Depends(admin)):
        return backup()

    @router.post("/api/internal/business-backup")
    def scheduled_backup(x_backup_token:str=Header(default="")):
        token=os.getenv("BACKUP_JOB_TOKEN","")
        if len(token)<32 or not hmac.compare_digest(x_backup_token.encode(),token.encode()):
            raise HTTPException(403,"Backup job access denied.")
        return backup()

    return router
