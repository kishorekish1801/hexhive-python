"""Isolated business integration tests against the real upstream FastAPI app."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend import config, database, main
from backend.business_api import storage
from backend.business_backup import run_backup, decrypt_snapshot
from backend.business_signing import verify_certificate, parse_keys

class Drive:
    def __init__(self): self.uploads=[];self.fail=False
    def upload(self,revision,blob):
        if self.fail: raise RuntimeError("test failure")
        self.uploads.append((revision,blob));return "fake_drive_file"

class BusinessIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        path=Path(self.tmp.name)/"qa.db"
        self.env=patch.dict(os.environ,{"BUSINESS_DATABASE_URL":"","SUPABASE_URL":"","RENDER":"","CERTIFICATE_KEYS":"test:"+"11"*32,"CERTIFICATE_ACTIVE_KEY":"test","BACKUP_JOB_TOKEN":""})
        self.env.start()
        self.dbpatch=patch.object(database,"DB_PATH",path);self.dbpatch.start()
        self.up=patch.object(main,"UPLOAD_DIR",Path(self.tmp.name));self.up.start()
        self.client=TestClient(main.app);self.client.__enter__()
        r=self.client.post("/api/auth/login",json={"username":config.DEFAULT_ADMIN_USERNAME,"password":config.DEFAULT_ADMIN_PASSWORD})
        self.assertEqual(r.status_code,200)
        self.headers={"Authorization":"Bearer "+r.json()["access_token"]}

    def tearDown(self):
        self.client.__exit__(None,None,None);self.up.stop();self.dbpatch.stop();self.env.stop();self.tmp.cleanup()

    def post(self,path,data):
        return self.client.post("/api/business/"+path,json=data,headers=self.headers)
    def get(self,path):
        return self.client.get("/api/business/"+path,headers=self.headers)
    def item(self):
        r=self.post("items",{"sku":"QA-1","name":"QA Board","kind":"product","stock":10,"cost":100,"price":500,"gst":18})
        self.assertEqual(r.status_code,201,r.text);return r.json()["id"]
    def invoice(self,id,kind,number,qty=2):
        return self.post("invoices",{"details":{"kind":kind,"number":number,"date":"2026-12-30","valid_until":"2027-01-15","name":"Sample buyer","mode":"inclusive","tax_type":"local"},"lines":[{"item_id":id,"quantity":qty,"rate":"500","gst":18,"description":"QA Board"}]})

    def test_protected_and_original_routes(self):
        for path in ("/api/business/dashboard","/api/business/records/items","/api/admin/modules/business.js"):
            self.assertEqual(self.client.get(path).status_code,401)
        self.assertEqual(self.client.post("/api/internal/business-backup").status_code,403)
        for path in ("/api/inventory/products","/api/inventory/loans","/api/invoices","/api/auth/me"):
            self.assertEqual(self.client.get(path,headers=self.headers).status_code,200,path)
        self.assertEqual(self.get("dashboard").headers["cache-control"],"private, no-store")
        self.item()
        self.assertEqual(self.client.get("/api/inventory/products",headers=self.headers).json()["products"],[])

    def test_paid_quote_and_rollback(self):
        id=self.item()
        self.assertEqual(self.invoice(id,"quotation","1",30).status_code,201)
        self.assertEqual(self.get("records/items").json()["records"][0]["stock"],10)
        self.assertEqual(self.invoice(id,"paid","1",11).status_code,400)
        r=self.invoice(id,"paid","1")
        self.assertEqual(r.status_code,201,r.text)
        i=r.json()["invoice"]
        self.assertEqual(i["number"],"BI-1/2026-27")
        self.assertEqual(i["total"],100000)
        self.assertEqual((i["lines"][0]["base"],i["lines"][0]["cgst"],i["lines"][0]["sgst"]),(84746,7627,7627))
        self.assertEqual(self.get("records/items").json()["records"][0]["stock"],8)
        self.assertEqual(self.invoice(id,"paid","1").status_code,400)
        self.assertEqual(self.get("records/items").json()["records"][0]["stock"],8)
        self.assertEqual(len(self.get("records/payments").json()["records"]),1)
        self.assertFalse(list(Path(self.tmp.name).glob("*.pdf")))
        self.assertEqual(self.get("invoices/"+i["id"]).json()["invoice"],i)

    def test_duplicate_sku_purchase_and_negative_stock(self):
        id=self.item()
        self.assertEqual(self.post("items",{"sku":"qa-1","name":"Duplicate","kind":"product"}).status_code,400)
        self.assertEqual(self.post("items/"+id+"/stock",{"delta":-11,"reason":"test"}).status_code,400)
        p=self.post("parties/supplier",{"name":"QA Supplier"});self.assertEqual(p.status_code,201)
        data={"supplier_id":p.json()["id"],"item_id":id,"quantity":3,"reference":"QA Bill","date":"2026-12-30","cost":100}
        self.assertEqual(self.post("purchases",data).status_code,201)
        self.assertEqual(self.post("purchases",data).status_code,400)
        self.assertEqual(self.get("records/items").json()["records"][0]["stock"],13)

    def test_certificate_signing_and_revocation(self):
        data={"certificate_no":"TEST-1","name":"Sample Student","reg_no":"QA","college":"Sample College","topic":"Programming","signatory":"QA Admin","start_date":"2026-12-01","end_date":"2026-12-20","issue_date":"2026-12-30"}
        self.assertEqual(self.client.post("/api/business/certificates",json=data).status_code,401)
        r=self.post("certificates",data);self.assertEqual(r.status_code,201,r.text)
        result=r.json();signed=result["certificate"];code=result["code"]
        self.assertTrue(self.client.post("/api/certificates/verify",json={"code":code}).json()["valid"])
        self.assertFalse(self.client.post("/api/certificates/verify",json={"code":code[:-1]+("A" if code[-1]!="A" else "B")}).json()["valid"])
        self.assertFalse(verify_certificate({**signed["data"],"name":"Altered"},signed["key_id"],signed["signature"],parse_keys(os.environ["CERTIFICATE_KEYS"])))
        self.assertEqual(self.post("certificates",data).status_code,400)
        self.assertEqual(self.post("certificates/"+signed["id"]+"/revoke",{}).status_code,200)
        self.assertFalse(self.client.post("/api/certificates/verify",json={"code":code}).json()["valid"])

    def test_change_only_backup_and_failure(self):
        drive=Drive();key=b"K"*32;db=storage()
        self.assertEqual(run_backup(db,drive,key)["state"],"unchanged")
        self.item();drive.fail=True
        with self.assertRaises(RuntimeError):run_backup(db,drive,key)
        drive.fail=False
        self.assertEqual(run_backup(db,drive,key)["state"],"backed_up")
        self.assertEqual(run_backup(db,drive,key)["state"],"unchanged")
        snapshot=decrypt_snapshot(drive.uploads[0][1],key)
        self.assertEqual(snapshot["tables"]["hh_biz_items"][0]["stock"],10)
        self.assertNotIn("users",snapshot["tables"])

    def test_render_requires_persistence(self):
        with patch.dict(os.environ,{"RENDER":"true","BUSINESS_DATABASE_URL":""}):
            self.assertEqual(self.get("dashboard").status_code,503)

if __name__=="__main__":unittest.main()
