import os, unittest, tempfile, json, re, io
from pathlib import Path
from fastapi.testclient import TestClient
from hexhive.app import create_app
from hexhive.db import Database
from hexhive.security import password_hash, sign_certificate, verify_certificate
from hexhive.domain import amounts, doc_number
from hexhive.backup import run_backup, decrypt_snapshot, restore_empty, GoogleDrive
from hexhive.pdf import invoice_pdf
import httpx

class MockDrive:
    def __init__(self):self.uploads=[];self.fail=False
    def upload(self,revision,blob):
        if self.fail:raise RuntimeError("mock failure")
        self.uploads.append((revision,blob));return "mock_file_123456"

class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.pwhash=password_hash("isolated-only-password")
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)
        self.env={"DATABASE_URL":"sqlite:///"+str(self.path/"test.db"),"PUBLIC_ORIGIN":"http://testserver","ADMIN_USERNAME":"tester","ADMIN_PASSWORD_HASH":self.pwhash,"CERTIFICATE_KEYS":"v1:"+"11"*32,"CERTIFICATE_ACTIVE_KEY":"v1"}
        self.db=Database(self.env["DATABASE_URL"]);self.db.init()
        self.app=create_app(self.env);self.b=self.app.state.business
        self.client=TestClient(self.app,follow_redirects=False)
    def tearDown(self):self.client.close();self.temp.cleanup()
    def login(self):
        r=self.client.get("/workspace/login");csrf=re.search(r'name="csrf" value="([^"]+)"',r.text)[1]
        r=self.client.post("/workspace/login",data={"username":"tester","password":"isolated-only-password","csrf":csrf},headers={"Origin":"http://testserver"})
        self.assertEqual(r.status_code,303)
        s=self.client.get("/workspace/dashboard")
        self.csrf=re.search(r'name="csrf" value="([^"]+)"',s.text)[1]
    def item(self,kind="product",sku="ABC",stock=10):
        return self.b.save_item({"sku":sku,"name":"Test item","kind":kind,"stock":stock,"cost":20,"price":100,"gst":18,"unit":"pcs","reorder_level":2})
    def invoice(self,item,kind="paid",qty=2,number="21"):
        return self.b.invoice({"kind":kind,"mode":"inclusive","tax_type":"local","date":"2026-12-30","valid_until":"2027-01-15","number":number,"name":"QA buyer"},[{"item_id":item,"quantity":qty,"rate":"500","gst":18,"description":"Test service","unit":"pcs"}])
    def cert(self):
        return self.b.issue_certificate({"certificate_no":"HEX/INT/2026/150","name":"QA Student","reg_no":"QA-1","college":"Test College","topic":"Development","signatory":"QA Admin","start_date":"2026-12-01","end_date":"2026-12-28","issue_date":"2026-12-30"})
    def test_auth_and_private_modules(self):
        self.assertEqual(self.client.get("/workspace/modules/billing.js").status_code,401)
        self.assertEqual(self.client.get("/workspace/invoices/a/pdf").status_code,401)
        self.assertEqual(self.client.get("/workspace/certificates/a/pdf").status_code,401)
        self.login()
        r=self.client.get("/workspace/modules/billing.js");self.assertEqual(r.status_code,200);self.assertIn("no-store",r.headers["cache-control"])
        self.assertEqual(self.client.get("/workspace/modules/unknown.js").status_code,404)
        r=self.client.post("/workspace/logout",data={"csrf":self.csrf},headers={"Origin":"http://testserver"})
        self.assertEqual(r.status_code,303);self.assertEqual(self.client.get("/workspace/modules/billing.js").status_code,401)
    def test_native_form_origin_policy(self):
        login=self.client.get("/workspace/login")
        self.assertEqual(login.headers["referrer-policy"],"same-origin")
        csrf=re.search(r'name="csrf" value="([^"]+)"',login.text)[1]
        data={"username":"tester","password":"isolated-only-password","csrf":csrf}
        for headers in ({},{"Origin":"null"},{"Origin":"https://untrusted.example"}):
            self.assertEqual(self.client.post("/workspace/login",data=data,headers=headers).status_code,403)
        self.assertEqual(self.client.post("/workspace/login",data={**data,"csrf":"bad"},headers={"Origin":"http://testserver"}).status_code,403)
        self.assertEqual(self.client.post("/workspace/login",data=data,headers={"Origin":"http://testserver"}).status_code,303)
        self.assertEqual(self.client.get("/workspace/dashboard").headers["referrer-policy"],"same-origin")
        self.assertEqual(self.client.get("/verify/not-found/invalid").headers["referrer-policy"],"no-referrer")
    def test_csrf_and_origin(self):
        self.login()
        self.assertEqual(self.client.post("/workspace/settings",data={"csrf":self.csrf}).status_code,403)
        self.assertEqual(self.client.post("/workspace/settings",data={"csrf":"bad"},headers={"Origin":"http://testserver"}).status_code,403)
    def test_all_sections(self):
        self.login()
        for s in ["dashboard","inventory","lab","billing","invoices","certificates","customers","suppliers","purchases","payments","reports","backup","settings"]:
            r=self.client.get("/workspace/"+s)
            self.assertEqual(r.status_code,200,s);self.assertIn("Workspace navigation",r.text)
    def test_negative_stock_and_duplicate(self):
        id=self.item()
        with self.assertRaises(ValueError):self.item(sku="abc")
        with self.assertRaises(ValueError):self.b.stock(id,-11,"invalid")
        self.assertEqual(self.b.list("hh_py_items")[0]["stock"],10)
    def test_paid_and_quote(self):
        id=self.item()
        q=self.invoice(id,"quotation",20,"1")
        self.assertEqual(self.b.list("hh_py_items")[0]["stock"],10)
        with self.assertRaises(ValueError):self.invoice(id,qty=11)
        i=self.invoice(id);self.assertEqual(self.b.list("hh_py_items")[0]["stock"],8)
        self.assertEqual(self.b.get_invoice(i)["total"],100000)
        self.assertEqual(self.b.get_invoice(q)["number"],"QT-00000001")
        self.assertEqual(len(self.b.list("hh_py_payments")),1)
        self.assertTrue(invoice_pdf(self.b.get_invoice(i)).startswith(b"%PDF-"))
        self.login();r=self.client.get("/workspace/invoices/"+i+"/pdf");self.assertEqual(r.status_code,200);self.assertEqual(r.headers["content-type"],"application/pdf")
        self.assertFalse(list(self.path.glob("*.pdf")))
    def test_gst_and_numbering(self):
        self.assertEqual(amounts(2,50000,18,"inclusive","local"),dict(base=84746,cgst=7627,sgst=7627,igst=0,total=100000))
        self.assertEqual(amounts(1,10000,18,"exclusive","interstate")["total"],11800)
        self.assertEqual(doc_number("21","paid","2026-12-30"),"21/2026-27")
        with self.assertRaises(ValueError):doc_number("21/2025-26","paid","2026-12-30")
    def test_lab_partial_return_and_purchase(self):
        lab=self.item("lab","LAB",5);loan=self.b.borrow({"item_id":lab,"quantity":3,"borrower":"QA"})
        self.b.return_loan(loan,1)
        with self.assertRaises(ValueError):self.b.return_loan(loan,3)
        self.b.return_loan(loan,2)
        item=self.item(sku="P");supplier=self.b.save_party({"name":"QA Supplier"},"supplier")
        receipt={"supplier_id":supplier,"item_id":item,"reference":"bill","date":"2026-12-30","quantity":3,"cost":10}
        self.b.purchase(receipt)
        with self.assertRaises(ValueError):self.b.purchase(receipt)
        self.assertEqual(next(i["stock"] for i in self.b.list("hh_py_items") if i["id"]==item),13)
    def test_hmac_tamper_and_revocation(self):
        id=self.cert();row=self.b.certificate(id);signature=row["signature"]
        self.assertTrue(self.b.verify(id,signature));self.assertFalse(self.b.verify(id,"A"*43))
        self.assertFalse(verify_certificate({**row["data"],"name":"Different"},row["key_id"],signature,self.b.keys))
        self.assertEqual(self.client.get("/verify/"+id+"/"+signature).status_code,200)
        self.login();self.assertTrue(self.client.get("/workspace/certificates/"+id+"/pdf").content.startswith(b"%PDF"))
        self.b.revoke(id);self.assertFalse(self.b.verify(id,signature))
        self.assertEqual(self.client.get("/workspace/certificates/"+id+"/pdf").status_code,404)
    def test_backup_and_restore(self):
        drive=MockDrive();key=b"K"*32
        self.assertEqual(run_backup(self.db,drive,key)["state"],"unchanged")
        self.item();drive.fail=True
        with self.assertRaises(RuntimeError):run_backup(self.db,drive,key)
        drive.fail=False;self.assertEqual(run_backup(self.db,drive,key)["state"],"backed_up")
        self.assertEqual(run_backup(self.db,drive,key)["state"],"unchanged")
        data=decrypt_snapshot(drive.uploads[0][1],key)
        self.assertNotIn("hh_py_sessions",data["tables"])
        restore=Database("sqlite:///"+str(self.path/"restore.db"));restore.init();restore_empty(restore,data)
        with restore.transaction() as c:self.assertEqual(restore.one(c,"SELECT stock FROM hh_py_items")["stock"],10)
        with self.assertRaises(ValueError):restore_empty(restore,data)
    def test_shared_migration_and_legacy_catalog(self):
        from hexhive.migrate import import_shared,import_legacy_catalog
        snap={"format":"hexhive-shared-v1","items":[{"id":"test-item","sku":"X1","name":"Sample","type":"product","stock":7,"reorderLevel":2,"purchasePrice":50,"sellingPrice":100,"gst":18}],"customers":[],"invoices":[{"id":"test-inv","number":"20/2026-27","date":"2026-12-30","paid":True,"buyer":{"name":"QA"},"company":{"name":"QA company"},"mode":"inclusive","taxType":"local","lines":[{"itemId":"test-item","description":"Sample","quantity":2,"rate":100,"gst":18}],"createdAt":"2026-12-30"}],"movements":[]}
        counts=import_shared(self.db,snap)
        self.assertEqual(counts["hh_py_invoices"],1)
        self.assertEqual(self.b.list("hh_py_items")[0]["stock"],7)
        self.assertEqual(self.b.get_invoice("test-inv")["number"],"20/2026-27")
        self.assertEqual(import_legacy_catalog(self.db,[{"certificate_no":"OLD1","code":"ABC123","name":"QA person"}]),1)
        self.assertIn("Legacy record verified",self.client.get("/verify?code=ABC123").text)
        self.assertNotIn("ABC123",str(self.b.list("hh_py_legacy_certificates")))
        self.assertIn("Not verified",self.client.get("/verify?code=wrong").text)

    def test_drive_mock_upload_and_dedup(self):
        calls=[]
        def handler(req):
            calls.append(req)
            if req.url.host=="oauth2.googleapis.com":return httpx.Response(200,json={"access_token":"fake"})
            if req.method=="GET":return httpx.Response(200,json={"files":[] if len(calls)<=2 else [{"id":"fake_file_123456"}]})
            self.assertIn(b"hexhive-test-r1",req.content)
            return httpx.Response(200,json={"id":"fake_file_123456"})
        client=httpx.Client(transport=httpx.MockTransport(handler))
        drive=GoogleDrive("test","test","test","fake_folder_1234","test",client)
        self.assertEqual(drive.upload(1,b"fake encrypted bytes"),"fake_file_123456")
        self.assertEqual(drive.upload(1,b"fake encrypted bytes"),"fake_file_123456")
        self.assertEqual(sum(r.url.path=="/upload/drive/v3/files" for r in calls),1)

if __name__=="__main__":unittest.main()
