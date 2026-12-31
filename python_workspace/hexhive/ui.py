"""Small server-rendered components; untrusted values are always escaped."""
from html import escape
import json
from urllib.parse import quote
from .domain import today

def e(value):return escape(str(value if value is not None else ""),quote=True)
def currency(value):return f"₹{value/100:,.2f}"
def field(label,name,value="",type="text",required=False,extra=""):
    return f'<label>{e(label)}<input name="{e(name)}" type="{e(type)}" value="{e(value)}" {"required" if required else ""} {extra}></label>'
def textarea(label,name,value=""):
    return f'<label>{e(label)}<textarea name="{e(name)}" rows="3">{e(value)}</textarea></label>'
def select(label,name,options,value=""):
    return f'<label>{e(label)}<select name="{e(name)}">'+''.join(f'<option value="{e(v)}" {"selected" if v==value else ""}>{e(l)}</option>' for v,l in options)+'</select></label>'
def csrf(token):return f'<input type="hidden" name="csrf" value="{e(token)}">'
def submit(label):return f'<button class="primary" type="submit">{e(label)}</button>'
def form(action,token,body,label="Save",cls=""):
    return f'<form method="post" action="{e(action)}" class="{e(cls)}">{csrf(token)}{body}{submit(label)}</form>'
def card(title,body):
    return f'<section class="card"><h2>{e(title)}</h2>{body}</section>'
def table(headers,rows):
    return '<div class="table-wrap"><table><thead><tr>'+''.join(f'<th>{e(h)}</th>' for h in headers)+'</tr></thead><tbody>'+(''.join('<tr>'+''.join(f'<td>{v}</td>' for v in row)+'</tr>' for row in rows) if rows else f'<tr><td colspan="{len(headers)}" class="empty">No records yet.</td></tr>')+'</tbody></table></div>'
def link(label,path,cls="link"):
    return f'<a class="{e(cls)}" href="{e(path)}">{e(label)}</a>'

NAV=[("dashboard","Dashboard","grid"),("inventory","Inventory","box"),("lab","Lab lending","layers"),("billing","Create invoice","invoice"),("invoices","Invoice history","history"),("certificates","Certificates","award"),("customers","Customers","users"),("suppliers","Suppliers","truck"),("purchases","Purchases","cart"),("payments","Payments","wallet"),("reports","Reports","chart"),("backup","Google Drive","cloud"),("settings","Settings","settings")]
PATHS={
"grid":"M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
"box":"M12 3 3 7.5v9L12 21l9-4.5v-9L12 3z M3 7.5l9 5 9-5 M12 12.5V21",
"layers":"M12 3 3 8l9 5 9-5-9-5z M3 12l9 5 9-5 M3 16l9 5 9-5",
"invoice":"M6 3h9l4 4v14H6z M14 3v5h5 M9 12h7 M9 16h7",
"history":"M3 11a9 9 0 1 1 2 6 M3 4v7h7 M12 7v5l3 2",
"award":"M12 3a6 6 0 1 0 0 12 6 6 0 0 0 0-12z M8 14l-2 7 6-3 6 3-2-7",
"users":"M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M2 21v-3a7 7 0 0 1 14 0v3 M17 5a4 4 0 0 1 0 7 M22 21v-3a6 6 0 0 0-4-5",
"truck":"M2 5h13v12H2z M15 10h4l3 4v3h-7 M5 20a2 2 0 1 0 0-4 2 2 0 0 0 0 4 M18 20a2 2 0 1 0 0-4 2 2 0 0 0 0 4",
"cart":"M3 3h2l3 12h11l3-8H6 M9 20h.01 M18 20h.01",
"wallet":"M3 6h16a2 2 0 0 1 2 2v12H3z M3 6l14-3v3 M14 11h7v5h-7z",
"chart":"M3 3v18h18 M7 17v-5 M12 17V7 M17 17v-8",
"cloud":"M6 18a5 5 0 0 1-1-10 7 7 0 0 1 13-1 5 5 0 0 1 0 10z",
"settings":"M12 3v3 M12 18v3 M3 12h3 M18 12h3 M5 5l2 2 M17 17l2 2 M19 5l-2 2 M7 17l-2 2 M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10z",
}
def icon(name):return f'<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="{PATHS[name]}"/></svg>'
def logo():return '<span class="logo"><img src="/workspace/static/logo.png" alt=""><span>HexHive<small>WORKSPACE</small></span></span>'
def shell(title,body,active="",session=None,notice=""):
    links=''.join(f'<a href="/workspace/{key}" {"aria-current=page" if key==active else ""}>{icon(ico)}<span>{e(label)}</span></a>' for key,label,ico in NAV)
    auth=bool(session)
    sidebar=f'<aside id="sidebar">{logo()}<nav aria-label="Workspace navigation">{links}</nav><div class="sidebar-end">{link("Visit website","https://hexhivesolutions.com/")}{form("/workspace/logout",session["csrf"],"","Sign out","signout")}</div></aside>' if auth else ""
    head=f'<header class="top"><button class="icon-button mobile-menu" id="menu" type="button" aria-label="Open menu" aria-controls="sidebar" aria-expanded="false">☰</button><div><span class="crumb">Workspace</span> / <strong>{e(title)}</strong></div><div class="top-actions"><span class="online"><i></i>Online</span><button class="icon-button" id="theme" aria-label="Toggle theme" type="button">◐</button></div></header>' if auth else ""
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(title)} · HexHive</title><link rel="stylesheet" href="/workspace/static/app.css"><script defer src="/workspace/static/app.js"></script></head><body class="{"workspace" if auth else "public"}">{sidebar}<div class="main">{head}<main>{("<div class=notice role=alert>"+e(notice)+"</div>") if notice else ""}{body}</main></div></body></html>'
def title(text,subtitle="",action=""):
    return f'<div class="page-heading"><div><h1>{e(text)}</h1><p>{e(subtitle)}</p></div>{action}</div>'
def metric(label,value,sub=""):
    return f'<article class="metric"><span>{e(label)}</span><strong>{e(value)}</strong><small>{e(sub)}</small></article>'
def login(nonce,error=""):
    return shell("Sign in",f'<div class="login-card"><section class="login-brand">{logo()}<h1>Manage your business,<br>from one place.</h1><p>Inventory, billing, lab equipment and certificates in your private workspace.</p></section><section class="login-form"><h1>Sign in</h1><p>Access your HexHive workspace.</p>{form("/workspace/login",nonce,field("Username","username",required=True,extra="autocomplete=username")+field("Password","password",type="password",required=True,extra="autocomplete=current-password"),"Sign in")}</section></div>',notice=error)
def party_fields(p=None):
    p=p or {}
    return field("Name","name",p.get("name",""),required=True)+field("Phone","phone",p.get("phone",""),type="tel")+field("Email","email",p.get("email",""),type="email")+field("GSTIN","gstin",p.get("gstin",""))+field("State","state",p.get("state",""))+textarea("Address","address",p.get("address",""))
def item_options(items,kind=None):
    return [("", "Select item")]+[(i["id"],i["sku"]+" · "+i["name"]+(" ("+str(i["stock"])+" available)" if i["kind"]!="service" else "")) for i in items if not i["archived"] and (i["kind"]==kind if kind else i["kind"]!="lab")]
def item_fields(i=None,kind="product"):
    i=i or {}
    return field("SKU / item code","sku",i.get("sku",""),required=True)+field("Item name","name",i.get("name",""),required=True)+select("Type","kind",[(kind,"Lab equipment")] if kind=="lab" else [("product","Product"),("service","Service")],i.get("kind",kind))+field("Category","category",i.get("category",""))+field("HSN / SAC","hsn",i.get("hsn",""))+field("Unit","unit",i.get("unit","pcs"))+field("Purchase price (₹)","cost",i.get("cost",0)/100,"number",extra='min="0" step="0.01"')+field("Selling price (₹)","price",i.get("price",0)/100,"number",extra='min="0" step="0.01"')+field("GST %","gst",i.get("gst",18),"number",extra='min="0" max="100"')+field("Low stock threshold","reorder_level",i.get("reorder_level",2),"number",extra='min="0"')+(field("Opening stock","stock",0,"number",extra='min="0"') if not i else "")
def inventory(b,token,lab=False):
    rows=b.list("hh_py_items","WHERE kind='lab' ORDER BY name" if lab else "WHERE kind<>'lab' ORDER BY name")
    path="/workspace/lab" if lab else "/workspace/inventory"
    active=[i for i in rows if not i["archived"]]
    stats='<div class="metrics">'+metric("Active items",len(active))+metric("Available units",sum(i["stock"] for i in active))+metric("Low-stock alerts",sum(i["kind"]!="service" and i["stock"]<=i["reorder_level"] for i in active))+'</div>'
    trs=[]
    for i in rows:
        edit=f'<details><summary>Edit</summary>{form(path+"/item/"+i["id"],token,item_fields(i,"lab" if lab else "product"),"Update","fields")}</details>'
        stock=form(path+"/stock/"+i["id"],token,field("Quantity change","delta",1,"number",required=True)+field("Reason","reason",required=True),"Adjust","inline") if i["kind"]!="service" and not i["archived"] else ""
        archive=form(path+"/archive/"+i["id"],token,f'<input type="hidden" name="flag" value="{0 if i["archived"] else 1}">',"Restore" if i["archived"] else "Archive","inline")
        trs.append([e(i["name"])+"<small>"+e(i["sku"])+"</small>",e(i["category"]),e(i["stock"]) if i["kind"]!="service" else "—",currency(i["price"]),'<span class="status">'+("Archived" if i["archived"] else "Service" if i["kind"]=="service" else "Low stock" if i["stock"]<=i["reorder_level"] else "In stock")+'</span>',edit+stock+archive])
    content=title("Lab lending" if lab else "Inventory","Manage equipment and borrowing." if lab else "Manage products, services and stock movements.")+stats+card("Add equipment" if lab else "Add item",f'<details><summary>New {"equipment" if lab else "item"}</summary>{form(path+"/item",token,item_fields(kind="lab" if lab else "product"),"Save item","fields")}</details>')+card("Equipment" if lab else "Items",'<input class="search-input" type="search" placeholder="Search items…" data-table-search aria-label="Search items">'+table(["Item / SKU","Category","Available","Selling price","Status","Actions"],trs))
    if lab:
        content+=card("Issue equipment",form(path+"/borrow",token,select("Equipment","item_id",item_options(rows,"lab"))+field("Quantity","quantity",1,"number",True,extra='min="1"')+field("Borrower","borrower")+field("Phone","phone")+field("Expected return","due_date",type="date")+textarea("Notes","note"),"Issue","fields"))
        loans=b.list("hh_py_loans","ORDER BY created_at DESC"); names={i["id"]:i["name"] for i in rows}
        lr=[]
        for l in loans:
            remaining=l["quantity"]-l["returned"]
            status="Returned" if not remaining else "Overdue" if l["due_date"] and l["due_date"]<today() else "Borrowed" if not l["returned"] else "Partial return"
            lr.append([e(names.get(l["item_id"],l["item_id"])),e(l["borrower"]),e(remaining),e(l["due_date"] or "—"),e(status),form(path+"/return/"+l["id"],token,field("Return quantity","quantity",remaining,"number",True,extra=f'min="1" max="{remaining}"'),"Return","inline") if remaining else "—"])
        content+=card("Loans",table(["Equipment","Borrower","Outstanding","Due","Status","Actions"],lr))
    return content
def billing(b,token):
    items=b.list("hh_py_items","WHERE kind<>'lab' AND archived=0 ORDER BY name")
    customers=b.list("hh_py_parties","WHERE kind='customer' AND archived=0 ORDER BY name")
    company=b.company(); day=today()
    opts=item_options(items)
    metadata={i["id"]:{"description":i["name"],"hsn":i["hsn"],"unit":i["unit"],"rate":i["price"]/100,"gst":i["gst"]} for i in items}
    custmeta={c["id"]:{k:c[k] for k in ("name","address","phone","gstin","email","state")} for c in customers}
    row='<div class="invoice-line">'+select("Inventory item","item_id",opts)+field("Description","description")+field("HSN/SAC","hsn")+field("Quantity","quantity",1,"number",True,extra='min="1" max="100000"')+field("Rate (₹)","rate",0,"number",True,extra='min="0" step="0.01"')+field("Unit","unit","NOS")+select("GST slab","gst",[(str(v),str(v)+"%") for v in (0,5,12,18,28)],"18")+'<button type="button" class="remove-line">Remove</button></div>'
    numbers=b.list("hh_py_invoices")
    from .domain import doc_number
    current=doc_number("1","paid",day).split("/")[1]
    high=max([18 if current=="2026-27" else 0]+[int(v["number"].split("/")[0]) for v in numbers if v["kind"]=="paid" and v["number"].endswith("/"+current) and v["number"].split("/")[0].isdigit()])
    try:qhigh=max([0]+[int(v["number"][3:]) for v in numbers if v["kind"]=="quotation" and v["number"].startswith("QT-") and v["number"][3:].isdigit()])
    except ValueError:qhigh=0
    fields=select("Document type","kind",[("paid","Paid"),("quotation","Quotation")],"paid")+field("Invoice number","number",doc_number(str(high+1),"paid",day),required=True)+field("Date","date",day,"date",True)+field("Valid until (quotation)","valid_until",day,"date")+select("GST pricing","mode",[("inclusive","Inclusive GST"),("exclusive","Exclusive GST")],"inclusive")+select("Tax type","tax_type",[("local","CGST + SGST"),("interstate","IGST (Inter-state)")],"local")
    content=title("Invoice generator","Create paid invoices or quotations with live GST calculations.",link("Invoice history","/workspace/invoices","secondary"))+f'<div class="billing-grid"><section class="card"><h2>Billing details</h2><form method="post" action="/workspace/billing" id="invoice-form">{csrf(token)}<div class="fields">{fields}</div><h3>Customer details</h3>{select("Saved customer","customer_id",[("","Manual entry")]+[(c["id"],c["name"]) for c in customers])}<div class="fields">{party_fields()}</div><h3>Items</h3><div id="invoice-lines">{row}</div><template id="line-template">{row}</template><button type="button" class="secondary" id="add-line">+ Add item</button><div class="save-footer"><strong id="total">Total ₹0.00</strong>{submit("Save document")}</div></form></section><section class="card preview"><div class="preview-top"><h2>Live paper</h2><span>A4 · Draft</span></div><div class="paper"><h2 id="paper-title">Tax Invoice</h2><div class="paper-parties"><div><b>{e(company["name"])}</b><p>{e(company["address"])}</p><p>GSTIN: {e(company["gstin"])}</p><p>{e(company["phone"])}</p><p>{e(company["email"])}</p></div><div><b id="paper-number"></b><p id="paper-date"></p></div><div><b>Buyer (Bill to)</b><p id="paper-buyer"></p><p id="paper-address"></p></div></div><table><thead><tr><th>Description</th><th>HSN/SAC</th><th>Qty</th><th>Rate</th><th>Amount</th></tr></thead><tbody id="paper-lines"></tbody><tfoot id="paper-totals"></tfoot></table></div></section></div><script type="application/json" id="billing-data">{json.dumps({"items":metadata,"customers":custmeta,"paid":doc_number(str(high+1),"paid",day),"quote":doc_number(str(qhigh+1),"quotation",day)}).replace("<","\\u003c")}</script><script defer src="/workspace/modules/billing.js"></script>'
    return content
def certs(b,token):
    rows=b.list("hh_py_certificates","ORDER BY issued_at DESC")
    fields=field("Certificate ID","certificate_no",required=True)+field("Recipient name","name",required=True)+field("Registration number","reg_no",required=True)+field("Institution / college","college",required=True)+field("Internship title","topic",required=True)+field("Start date","start_date",type="date",required=True)+field("End date","end_date",type="date",required=True)+field("Issue date","issue_date",today(),"date",True)+field("Signatory","signatory",required=True)
    return title("Certificates","Issue signed completion certificates and verify existing records.")+card("Generate certificate",form("/workspace/certificates",token,fields,"Issue certificate","fields"))+card("Issued certificates",table(["Certificate ID","Recipient","Issued","Status","Actions"],[[e(r["certificate_no"]),e(json.loads(r["data"])["name"]),e(json.loads(r["data"])["issue_date"]),"Revoked" if r["revoked_at"] else "Valid",link("PDF","/workspace/certificates/"+r["id"]+"/pdf")+" · "+link("Verify","/verify/"+r["id"]+"/"+r["signature"])+(form("/workspace/certificates/"+r["id"]+"/revoke",token,"","Revoke","inline") if not r["revoked_at"] else "")] for r in rows]))
def parties(b,token,kind):
    n=kind.capitalize()+"s";path="/workspace/"+kind+"s"
    rows=b.list("hh_py_parties","WHERE kind=? ORDER BY name",(kind,))
    return title(n,"Manage "+kind+" contact and billing details.")+card("Add "+kind,form(path,token,party_fields(),"Save "+kind,"fields"))+card(n,table(["Name","Phone","Email","GSTIN","Actions"],[[e(r["name"]),e(r["phone"]),e(r["email"]),e(r["gstin"]),'<details><summary>Edit</summary>'+form(path+"/"+r["id"],token,party_fields(r),"Update","fields")+"</details>"] for r in rows]))
def invoice_history(b):
    rows=b.list("hh_py_invoices","ORDER BY date DESC,number DESC")
    return title("Invoice history","Retrieve saved invoices and quotations on demand.",link("Create invoice","/workspace/billing","primary"))+card("Documents",table(["Number","Date","Customer","Type","Amount","Actions"],[[e(r["number"]),e(r["date"]),e(json.loads(r["buyer"])["name"]),e(r["kind"].capitalize()),currency(r["total"]),link("View PDF","/workspace/invoices/"+r["id"]+"/pdf")+" · "+link("Download","/workspace/invoices/"+r["id"]+"/pdf?download=1")] for r in rows]))
def purchases(b,token):
    items=b.list("hh_py_items"); suppliers=b.list("hh_py_parties","WHERE kind='supplier' AND archived=0")
    fields=select("Supplier","supplier_id",[("","Select supplier")]+[(r["id"],r["name"]) for r in suppliers])+select("Product","item_id",item_options(items,"product"))+field("Supplier bill number","reference",required=True)+field("Date","date",today(),"date",True)+field("Quantity","quantity",1,"number",True,extra='min="1"')+field("Unit cost (₹)","cost",0,"number",True,extra='step="0.01" min="0"')
    rows=b.list("hh_py_purchases","ORDER BY date DESC")
    names={i["id"]:i["name"] for i in items};sn={s["id"]:s["name"] for s in suppliers}
    return title("Purchases","Receive products and track supplier bills.")+card("Receive stock",form("/workspace/purchases",token,fields,"Receive","fields"))+card("Purchase history",table(["Supplier","Reference","Product","Quantity","Cost"],[[e(sn.get(r["supplier_id"],"Supplier")),e(r["reference"]),e(names.get(r["item_id"],"Product")),e(r["quantity"]),currency(r["quantity"]*r["cost"])] for r in rows]))
def dashboard(b):
    items=b.list("hh_py_items","WHERE archived=0"); invoices=b.list("hh_py_invoices");certificates=b.list("hh_py_certificates");loans=b.list("hh_py_loans")
    low=[i for i in items if i["kind"]=="product" and i["stock"]<=i["reorder_level"]]
    return title("Business overview","Manage your business from one place.")+'<div class="metrics">'+metric("Active products",sum(i["kind"]=="product" for i in items))+metric("Paid sales",currency(sum(i["total"] for i in invoices if i["kind"]=="paid")))+metric("Valid certificates",sum(not r["revoked_at"] for r in certificates))+metric("Equipment on loan",sum(r["quantity"]-r["returned"] for r in loans))+'</div><div class="two-col">'+card("Stock alerts",table(["Item","Stock"],[[e(i["name"]),e(i["stock"])] for i in low]))+card("Recent documents",table(["Number","Amount"],[[link(i["number"],"/workspace/invoices/"+i["id"]+"/pdf"),currency(i["total"])] for i in sorted(invoices,key=lambda i:i["created_at"],reverse=True)[:8]]))+'</div>'+card("Quick actions",'<div class="actions">'+link("Create invoice","/workspace/billing","primary")+link("Issue certificate","/workspace/certificates","secondary")+link("Inventory","/workspace/inventory","secondary")+link("Lab lending","/workspace/lab","secondary")+'</div>')
