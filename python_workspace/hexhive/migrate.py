"""Explicit, isolated migration from a shared HexHive JSON snapshot.

This never reads the live API. Supply a locally exported copy. A conflicting
or unsupported historical record aborts the entire transaction.
"""
import json, re, uuid
from pathlib import Path
from .domain import amounts, money, integer, party, valid_date, now
from .db import DEFAULT_COMPANY, DATA_TABLES
from .security import digest_token

def stable_id(source, value):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"hexhive:{source}:{value}"))

def import_shared(db, snapshot):
    if snapshot.get("format")!="hexhive-shared-v1":raise ValueError("Expected a HexHive shared snapshot.")
    for key in ("items","customers","invoices","movements"):
        if not isinstance(snapshot.get(key),list):raise ValueError(f"Missing {key}.")
    counts={}
    with db.transaction(write=True,revision=True) as c:
        for table in DATA_TABLES:
            if table!="hh_py_settings" and db.one(c,f"SELECT id FROM {table} LIMIT 1"):raise ValueError("Migration requires an empty test DB.")
        for i in snapshot["items"]:
            kind=i["type"]
            if kind not in ("product","service"):raise ValueError("Unsupported imported inventory type.")
            stock=integer(i["stock"],"stock")
            if kind=="service" and stock:raise ValueError("Service with stock requires manual reconciliation.")
            db.execute(c,"INSERT INTO hh_py_items VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(i["id"],i["sku"].strip().upper(),i["name"],kind,i.get("category",""),i.get("hsn",""),i.get("unit","pcs"),stock,integer(i.get("reorderLevel",0),"threshold"),money(i.get("purchasePrice",0)),money(i.get("sellingPrice",0)),integer(i.get("gst",0),"GST",0,100),int(bool(i.get("archived")))))
        for list_name,kind in (("customers","customer"),("suppliers","supplier")):
            for p in snapshot.get(list_name,[]):
                data=party(p)
                db.execute(c,"INSERT INTO hh_py_parties VALUES(?,?,?,?,?,?,?,?,?)",(p["id"],kind,*data.values(),int(bool(p.get("archived")))))
        item_ids={i["id"] for i in snapshot["items"]}
        for m in snapshot["movements"]:
            db.execute(c,"INSERT INTO hh_py_movements VALUES(?,?,?,?,?,?)",(m["id"],m["itemId"],integer(m["delta"],"movement",-100000000),integer(m["balance"],"balance"),m["reason"],m["createdAt"]))
        payment_ids=set()
        for i in snapshot["invoices"]:
            kind="quotation" if i.get("documentType")=="quotation" else "paid"
            # Never silently mark a historical unpaid invoice as paid.
            if kind=="paid" and not i.get("paid"):raise ValueError("Historical unpaid invoices require payment reconciliation before migration.")
            number=i.get("requestedNumber") or i["number"]
            if not number or not i.get("lines"):raise ValueError("Invalid historical document.")
            mode=i["mode"];tax_type=i["taxType"]
            if mode not in ("inclusive","exclusive") or tax_type not in ("local","interstate"):raise ValueError("Unsupported historical GST type.")
            lines=[]
            for n,l in enumerate(i["lines"]):
                qty=integer(l["quantity"],"quantity",1,100000);rate=money(l["rate"]);gst=integer(l["gst"],"GST",0,100)
                calc=amounts(qty,rate,gst,mode,tax_type)
                ref=l.get("itemId") or None
                if ref and ref not in item_ids:raise ValueError("Invoice references missing inventory item.")
                lines.append((stable_id("invoice-line",i["id"]+":"+str(n)),i["id"],n,ref,l["description"],l.get("hsn",""),l.get("unit",""),qty,rate,gst,*[calc[k] for k in ("base","cgst","sgst","igst","total")]))
            total=sum(l[-1] for l in lines)
            db.execute(c,"INSERT INTO hh_py_invoices VALUES(?,?,?,?,?,?,?,?,?,?,?)",(i["id"],number,kind,valid_date(i["date"]),i.get("validUntil") or "",json.dumps(i["buyer"]),json.dumps(i["company"]),mode,tax_type,total,i["createdAt"]))
            for line in lines:db.execute(c,"INSERT INTO hh_py_invoice_lines VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",line)
            payments=[p for p in snapshot.get("payments",[]) if p.get("invoiceId")==i["id"]]
            if kind=="quotation" and payments:raise ValueError("Quotation has recorded payments.")
            paid=sum(integer(p["paise"],"payment",1,10**15) for p in payments)
            if paid>total:raise ValueError("Historical payment exceeds invoice total.")
            for p in payments:
                db.execute(c,"INSERT INTO hh_py_payments VALUES(?,?,?,?,?,?)",(p["id"],i["id"],p["date"],p.get("reference",""),p.get("method",""),p["paise"]));payment_ids.add(p["id"])
            if kind=="paid" and paid<total:
                db.execute(c,"INSERT INTO hh_py_payments VALUES(?,?,?,?,?,?)",(stable_id("import-paid",i["id"]),i["id"],i["date"],"Imported paid invoice","Imported",total-paid))
        if len(payment_ids)!=len(snapshot.get("payments",[])):raise ValueError("Orphan or duplicate historical payments.")
        for p in snapshot.get("purchases",[]):
            db.execute(c,"INSERT INTO hh_py_purchases VALUES(?,?,?,?,?,?,?)",(p["id"],p["supplierId"],p["itemId"],p["reference"].strip().upper(),p["date"],p["quantity"],p["unitPaise"]))
        prefs=snapshot.get("preferences") or []
        if prefs:
            company={**DEFAULT_COMPANY,**{k:v for k,v in prefs[0].items() if k in DEFAULT_COMPANY}}
            db.execute(c,"UPDATE hh_py_settings SET data=? WHERE id=1",(json.dumps(company),))
        for table in DATA_TABLES:counts[table]=db.one(c,f"SELECT COUNT(*) AS n FROM {table}")["n"]
    return counts

def import_legacy_catalog(db,records):
    """Authoritative issued-certificate catalog: code is never stored in plaintext."""
    if not isinstance(records,list):raise ValueError("Expected a list of issued certificate records.")
    with db.transaction(write=True,revision=True) as c:
        for r in records:
            code=r["code"]
            if not re.fullmatch(r"[A-Za-z0-9]{1,500}",code):raise ValueError("Invalid legacy code.")
            if db.one(c,"SELECT id FROM hh_py_certificates WHERE certificate_no=?",(r["certificate_no"],)):raise ValueError("Certificate ID already in use.")
            db.execute(c,"INSERT INTO hh_py_legacy_certificates VALUES(?,?,?,?,?)",(stable_id("legacy-cert",r["certificate_no"]),r["certificate_no"],digest_token(code),json.dumps({"name":r["name"],"topic":r.get("topic",""),"issue_date":r.get("issue_date","")}),""))
    return len(records)

def import_lab_sqlite(db,source):
    """Read only a copied SQLite database from the website dev backend.
    Reject unsupported orphaned history rather than discarding it.
    """
    import sqlite3
    path=Path(source).resolve()
    if not path.is_file():raise ValueError("A copied website SQLite database is required.")
    legacy=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True);legacy.row_factory=sqlite3.Row
    try:
        products=[dict(r) for r in legacy.execute("SELECT * FROM products")]
        loans=[dict(r) for r in legacy.execute("SELECT * FROM loans")]
        movements=[dict(r) for r in legacy.execute("SELECT * FROM transactions")]
        invoice_count=legacy.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]
        with db.transaction(write=True,revision=True) as c:
            if db.one(c,"SELECT id FROM hh_py_items WHERE kind='lab'"):raise ValueError("Lab migration target already contains lab items.")
            known={}
            for p in products:
                id=stable_id("lab-product",p["id"]);known[p["id"]]=id
                # Namespaced SKUs distinguish lending from retail inventory.
                sku="LAB-"+str(p.get("sku") or p["id"]).strip().upper()
                db.execute(c,"INSERT INTO hh_py_items VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(id,sku,p["name"],"lab",p.get("category") or "Lab Hardware","",p.get("unit") or "pcs",p["quantity"],p.get("min_stock",2),0,money(p.get("unit_price",0)),0,0))
            for l in loans:
                if l["product_id"] not in known:raise ValueError("Orphan lab loan, reconcile first.")
                db.execute(c,"INSERT INTO hh_py_loans VALUES(?,?,?,?,?,?,?,?,?)",(stable_id("lab-loan",l["id"]),known[l["product_id"]],l["quantity_borrowed"],l["quantity_returned"],l.get("borrower_name") or "",l.get("borrower_phone") or "",l.get("expected_return_date") or "",l.get("note") or "",l["borrowed_at"]))
            for m in movements:
                if m["product_id"] not in known:raise ValueError("Orphan transaction, reconcile first.")
                db.execute(c,"INSERT INTO hh_py_movements VALUES(?,?,?,?,?,?)",(stable_id("lab-movement",m["id"]),known[m["product_id"]],m["new_quantity"]-m["previous_quantity"],m["new_quantity"],"Legacy "+m["type"]+" · "+str(m.get("note") or ""),m["created_at"]))
        return {"lab_products":len(products),"loans":len(loans),"movements":len(movements),"website_invoices_requiring_reconciliation":invoice_count,"images_not_imported":sum(bool(p.get("image_path") or p.get("image_url")) for p in products)}
    finally:legacy.close()
