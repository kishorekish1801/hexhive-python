"""Business rules adapted from the original shared workspace contracts."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json, re, uuid
from .security import sign_certificate, verify_certificate

def uid(): return str(uuid.uuid4())
def now(): return datetime.now(timezone.utc).isoformat()
def today(): return datetime.now(ZoneInfo('Asia/Kolkata')).date().isoformat()
def required(value,label,limit=200):
    value=str(value or "").strip()
    if not value or len(value)>limit: raise ValueError(f"Enter a valid {label}.")
    return value
def optional(value,limit=1000):
    value=str(value or "").strip()
    if len(value)>limit: raise ValueError("Field is too long.")
    return value
def integer(value,label,lo=0,hi=100_000_000):
    if not re.fullmatch(r"-?\d{1,12}",str(value)): raise ValueError(f"Invalid {label}.")
    n=int(value)
    if not lo<=n<=hi: raise ValueError(f"Invalid {label}.")
    return n
def money(value):
    try:
        d=Decimal(str(value))
        if not d.is_finite() or d<0 or d>100_000_000: raise ValueError()
        return int((d*100).quantize(Decimal(1),rounding=ROUND_HALF_UP))
    except (InvalidOperation,ValueError): raise ValueError("Invalid monetary amount.") from None
def valid_date(value):
    try: return date.fromisoformat(str(value)).isoformat()
    except ValueError: raise ValueError("Enter a valid date.") from None
def doc_number(number,kind,day):
    d=date.fromisoformat(day); start=d.year-(d.month<4); year=f"{start}-{str(start+1)[-2:]}"
    match=re.fullmatch(r"(?:QT-)?(\d{1,8})" if kind=="quotation" else r"(\d{1,8})(?:/(\d{4}-\d{2}))?", str(number).strip().upper())
    if not match or not int(match[1]) or (kind=="paid" and match[2] and match[2]!=year):
        raise ValueError("Check document number and financial year.")
    return f"QT-{int(match[1]):08d}" if kind=="quotation" else f"{int(match[1])}/{year}"
def amounts(qty,rate,gst,mode,tax_type):
    gross=qty*rate
    half=lambda x: int(x.quantize(Decimal(1),rounding=ROUND_HALF_UP))
    base=half(Decimal(gross)*100/(100+gst)) if mode=="inclusive" else gross
    tax=gross-base if mode=="inclusive" else half(Decimal(base)*gst/100)
    cgst=tax//2 if tax_type=="local" else 0
    return dict(base=base,cgst=cgst,sgst=tax-cgst if tax_type=="local" else 0,igst=tax if tax_type=="interstate" else 0,total=base+tax)
def party(f):
    return dict(name=required(f.get("name"),"name"),phone=optional(f.get("phone"),40),email=optional(f.get("email"),200),address=optional(f.get("address")),gstin=optional(f.get("gstin"),30).upper(),state=optional(f.get("state"),100))

class Business:
    def __init__(self,db,keys,active_key):
        self.db,self.keys,self.active_key=db,keys,active_key
        if active_key not in keys: raise ValueError("Configure an active certificate signing key.")
    def list(self,table,where="",params=()):
        with self.db.transaction() as c:
            return self.db.rows(c,"SELECT * FROM "+table+" "+where,params)
    def company(self,c=None):
        if c is None:
            with self.db.transaction() as conn: return self.company(conn)
        return json.loads(self.db.one(c,"SELECT data FROM hh_py_settings WHERE id=1")["data"])
    def save_company(self,f):
        data=party(f);data["bank"]=optional(f.get("bank"))
        with self.db.transaction(write=True,revision=True) as c:
            self.db.execute(c,"UPDATE hh_py_settings SET data=? WHERE id=1",(json.dumps(data),))
    def save_item(self,f, item_id=None):
        item_id=item_id or uid(); kind=f.get("kind")
        if kind not in ("product","service","lab"): raise ValueError("Invalid item type.")
        sku=required(f.get("sku"),"SKU",80).upper()
        item=(sku,required(f.get("name"),"item name"),kind,optional(f.get("category"),100),optional(f.get("hsn"),30),required(f.get("unit") or "pcs","unit",25),integer(f.get("reorder_level",0),"reorder level"),money(f.get("cost",0)),money(f.get("price",0)),integer(f.get("gst",0),"GST rate",0,100))
        stock=integer(f.get("stock",0),"stock")
        if kind=="service" and stock: raise ValueError("Services do not carry stock.")
        with self.db.transaction(write=True,revision=True) as c:
            old=self.db.one(c,"SELECT * FROM hh_py_items WHERE id=?",(item_id,))
            dup=self.db.one(c,"SELECT id FROM hh_py_items WHERE sku=? AND id<>?",(sku,item_id))
            if dup: raise ValueError("Duplicate SKU.")
            if old:
                if old["kind"]!=kind: raise ValueError("Item type cannot be changed.")
                self.db.execute(c,"UPDATE hh_py_items SET sku=?,name=?,kind=?,category=?,hsn=?,unit=?,reorder_level=?,cost=?,price=?,gst=? WHERE id=?",(*item,item_id))
            else:
                self.db.execute(c,"INSERT INTO hh_py_items(id,sku,name,kind,category,hsn,unit,reorder_level,cost,price,gst,stock) VALUES(?,?,?,?,?,?,?,?,?,?,?,0)",(item_id,*item))
                if stock: self.adjust(c,item_id,stock,"Opening stock")
        return item_id
    def adjust(self,c,item_id,delta,reason):
        item=self.db.one(c,"SELECT * FROM hh_py_items WHERE id=?",(item_id,))
        if not item or item["archived"] or item["kind"]=="service" or not delta: raise ValueError("Invalid stock item or movement.")
        balance=item["stock"]+delta
        if not 0<=balance<=100_000_000: raise ValueError("Insufficient stock or stock limit exceeded.")
        self.db.execute(c,"UPDATE hh_py_items SET stock=? WHERE id=?",(balance,item_id))
        self.db.execute(c,"INSERT INTO hh_py_movements VALUES(?,?,?,?,?,?)",(uid(),item_id,delta,balance,required(reason,"reason"),now()))
    def stock(self,item_id,delta,reason):
        with self.db.transaction(write=True,revision=True) as c: self.adjust(c,item_id,integer(delta,"quantity",-100_000_000),reason)
    def archive(self,id,flag):
        with self.db.transaction(write=True,revision=True) as c:
            if flag and self.db.one(c,"SELECT id FROM hh_py_loans WHERE item_id=? AND returned<quantity",(id,)): raise ValueError("Return outstanding loans before archiving.")
            self.db.execute(c,"UPDATE hh_py_items SET archived=? WHERE id=?",(int(flag),id))
    def save_party(self,f,kind,id=None):
        if kind not in ("customer","supplier"): raise ValueError("Invalid party.")
        p=party(f);id=id or uid()
        with self.db.transaction(write=True,revision=True) as c:
            self.db.execute(c,"INSERT INTO hh_py_parties(id,kind,name,phone,email,address,gstin,state) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,phone=excluded.phone,email=excluded.email,address=excluded.address,gstin=excluded.gstin,state=excluded.state",(id,kind,*p.values()))
        return id
    def borrow(self,f):
        id=uid();item=f.get("item_id");qty=integer(f.get("quantity"),"quantity",1,100000)
        due=valid_date(f["due_date"]) if f.get("due_date") else ""
        with self.db.transaction(write=True,revision=True) as c:
            row=self.db.one(c,"SELECT * FROM hh_py_items WHERE id=? AND kind='lab'",(item,))
            if not row: raise ValueError("Choose lab equipment.")
            self.adjust(c,item,-qty,"Lab loan "+id)
            self.db.execute(c,"INSERT INTO hh_py_loans(id,item_id,quantity,borrower,phone,due_date,note,created_at) VALUES(?,?,?,?,?,?,?,?)",(id,item,qty,optional(f.get("borrower"),200),optional(f.get("phone"),40),due,optional(f.get("note")),now()))
        return id
    def return_loan(self,id,quantity):
        qty=integer(quantity,"quantity",1,100000)
        with self.db.transaction(write=True,revision=True) as c:
            loan=self.db.one(c,"SELECT * FROM hh_py_loans WHERE id=?",(id,))
            if not loan or qty>loan["quantity"]-loan["returned"]: raise ValueError("Return exceeds outstanding loan.")
            self.adjust(c,loan["item_id"],qty,"Lab return "+id)
            self.db.execute(c,"UPDATE hh_py_loans SET returned=returned+? WHERE id=?",(qty,id))
    def purchase(self,f):
        id=uid(); qty=integer(f.get("quantity"),"quantity",1,100000)
        supplier,item=f.get("supplier_id"),f.get("item_id"); ref=required(f.get("reference"),"supplier bill",100).upper()
        with self.db.transaction(write=True,revision=True) as c:
            if not self.db.one(c,"SELECT id FROM hh_py_parties WHERE id=? AND kind='supplier' AND archived=0",(supplier,)): raise ValueError("Choose active supplier.")
            if not self.db.one(c,"SELECT id FROM hh_py_items WHERE id=? AND kind='product' AND archived=0",(item,)): raise ValueError("Choose active product.")
            if self.db.one(c,"SELECT id FROM hh_py_purchases WHERE supplier_id=? AND item_id=? AND reference=?",(supplier,item,ref)): raise ValueError("Supplier bill already received.")
            self.adjust(c,item,qty,"Purchase "+ref)
            self.db.execute(c,"INSERT INTO hh_py_purchases VALUES(?,?,?,?,?,?,?)",(id,supplier,item,ref,valid_date(f.get("date")),qty,money(f.get("cost"))))
        return id
    def invoice(self,f,lines):
        kind,mode,tax_type=f.get("kind"),f.get("mode"),f.get("tax_type")
        if kind not in ("paid","quotation") or mode not in ("inclusive","exclusive") or tax_type not in ("local","interstate"): raise ValueError("Invalid billing options.")
        day=valid_date(f.get("date")); valid=valid_date(f.get("valid_until")) if kind=="quotation" else ""
        if kind=="quotation" and valid<day: raise ValueError("Quotation validity precedes date.")
        number=doc_number(f.get("number"),kind,day); id=uid(); buyer=party(f)
        if not 1<=len(lines)<=100: raise ValueError("Enter 1–100 invoice lines.")
        with self.db.transaction(write=True,revision=True) as c:
            if self.db.one(c,"SELECT id FROM hh_py_invoices WHERE number=?",(number,)): raise ValueError("Document number already exists.")
            prepared=[]
            for index,line in enumerate(lines):
                item_id=line.get("item_id") or None
                item=self.db.one(c,"SELECT * FROM hh_py_items WHERE id=? AND archived=0 AND kind<>'lab'",(item_id,)) if item_id else None
                if item_id and not item: raise ValueError("Invalid or archived item.")
                qty=integer(line.get("quantity"),"quantity",1,100000); rate=money(line.get("rate")); gst=integer(line.get("gst"),"GST rate",0,100)
                description=required(line.get("description") or (item and item["name"]),"description")
                unit=optional(line.get("unit") or (item and item["unit"]) or "NOS",25)
                hsn=optional(line.get("hsn") or (item and item["hsn"]),30)
                if item and item["kind"]=="product" and kind=="paid": self.adjust(c,item_id,-qty,"Invoice "+number)
                calc=amounts(qty,rate,gst,mode,tax_type)
                prepared.append((uid(),id,index,item_id,description,hsn,unit,qty,rate,gst,*[calc[k] for k in ("base","cgst","sgst","igst","total")]))
            total=sum(l[-1] for l in prepared)
            self.db.execute(c,"INSERT INTO hh_py_invoices VALUES(?,?,?,?,?,?,?,?,?,?,?)",(id,number,kind,day,valid,json.dumps(buyer),json.dumps(self.company(c)),mode,tax_type,total,now()))
            for l in prepared: self.db.execute(c,"INSERT INTO hh_py_invoice_lines VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",l)
            if kind=="paid" and total:
                self.db.execute(c,"INSERT INTO hh_py_payments VALUES(?,?,?,?,?,?)",(uid(),id,day,"Paid at issue","Paid",total))
        return id
    def get_invoice(self,id):
        with self.db.transaction() as c:
            inv=self.db.one(c,"SELECT * FROM hh_py_invoices WHERE id=?",(id,))
            if not inv: return None
            inv["buyer"]=json.loads(inv["buyer"]);inv["company"]=json.loads(inv["company"])
            inv["lines"]=self.db.rows(c,"SELECT * FROM hh_py_invoice_lines WHERE invoice_id=? ORDER BY position",(id,))
            return inv
    def issue_certificate(self,f):
        data={k:required(f.get(k),label,400 if k in ("college","topic") else 200) for k,label in [("certificate_no","certificate ID"),("name","recipient name"),("reg_no","registration number"),("college","institution"),("topic","internship title"),("signatory","signatory")]}
        data.update({k:valid_date(f.get(k)) for k in ("start_date","end_date","issue_date")})
        if not data["start_date"]<=data["end_date"]<=data["issue_date"]: raise ValueError("Check certificate dates.")
        id=uid();data["id"]=id
        sig=sign_certificate(data,self.active_key,self.keys)
        with self.db.transaction(write=True,revision=True) as c:
            if self.db.one(c,"SELECT id FROM hh_py_certificates WHERE certificate_no=?",(data["certificate_no"],)) or self.db.one(c,"SELECT id FROM hh_py_legacy_certificates WHERE certificate_no=?",(data["certificate_no"],)): raise ValueError("Certificate ID already exists.")
            self.db.execute(c,"INSERT INTO hh_py_certificates(id,certificate_no,data,signature,key_id,issued_at) VALUES(?,?,?,?,?,?)",(id,data["certificate_no"],json.dumps(data),sig,self.active_key,now()))
        return id
    def certificate(self,id):
        with self.db.transaction() as c:
            row=self.db.one(c,"SELECT * FROM hh_py_certificates WHERE id=?",(id,))
            if row: row["data"]=json.loads(row["data"])
            return row
    def revoke(self,id):
        with self.db.transaction(write=True,revision=True) as c:
            self.db.execute(c,"UPDATE hh_py_certificates SET revoked_at=? WHERE id=? AND revoked_at=''",(now(),id))
    def verify(self,id,signature):
        row=self.certificate(id)
        if not row or row["revoked_at"] or not verify_certificate(row["data"],row["key_id"],signature,self.keys): return None
        return row["data"]
