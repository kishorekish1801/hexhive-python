"""FastAPI entry point for the Python-only workspace."""
import os, json, hmac, secrets, re, logging
from pathlib import Path
from urllib.parse import urlsplit
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from .db import Database
from .security import Auth, parse_keys, verify_certificate, digest_token
from .domain import Business
from .pdf import invoice_pdf, certificate_pdf
from . import ui

BASE=Path(__file__).resolve().parent
log=logging.getLogger("hexhive")
SESSION="hh_workspace_session"
LOGIN_CSRF="hh_login_nonce"

def create_app(env=None):
    env=os.environ if env is None else env
    origin=env.get("PUBLIC_ORIGIN","http://127.0.0.1:8000").rstrip("/")
    parsed=urlsplit(origin)
    if parsed.scheme not in ("http","https") or not parsed.netloc or parsed.path or parsed.query or parsed.fragment or parsed.username:
        raise ValueError("PUBLIC_ORIGIN must be a single HTTP(S) origin.")
    secure=parsed.scheme=="https"
    if not secure and parsed.hostname not in ("127.0.0.1","localhost","::1","testserver"): raise ValueError("HTTPS is required outside localhost.")
    url=env.get("DATABASE_URL","sqlite:///data/hexhive.db")
    if secure and not url.startswith(("postgresql://","postgres://")) and env.get("ALLOW_PERSISTENT_SQLITE")!="1": raise ValueError("Use PostgreSQL for deployment; local SQLite is for development.")
    db=Database(url)
    auth=Auth(db,env.get("ADMIN_USERNAME",""),env.get("ADMIN_PASSWORD_HASH",""))
    business=Business(db,parse_keys(env.get("CERTIFICATE_KEYS","")),env.get("CERTIFICATE_ACTIVE_KEY",""))
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    app.state.db=db;app.state.business=business
    app.mount("/workspace/static",StaticFiles(directory=BASE/"static"),name="static")

    @app.middleware("http")
    async def policy(request,call_next):
        if request.method=="POST":
            if request.headers.get("origin")!=origin: return HTMLResponse("Request origin denied.",403)
            try:
                size=int(request.headers.get("content-length","-1"))
            except ValueError: size=-1
            if not 0<=size<=1_000_000: return HTMLResponse("Request size not accepted.",413)
            if not request.headers.get("content-type","").startswith("application/x-www-form-urlencoded"): return HTMLResponse("Unsupported form.",415)
        response=await call_next(request)
        response.headers["Cache-Control"]="private, no-store" if not request.url.path.startswith("/workspace/static/") else "public, max-age=3600"
        response.headers["X-Content-Type-Options"]="nosniff"
        # Native same-origin form POSTs must retain their Origin header. Keep
        # referrers off external sites, and suppress them entirely on public
        # certificate verification URLs (which may contain signed tokens).
        workspace_path=request.url.path=="/workspace" or request.url.path.startswith("/workspace/")
        response.headers["Referrer-Policy"]="same-origin" if workspace_path else "no-referrer"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
        if secure: response.headers["Strict-Transport-Security"]="max-age=31536000"
        return response

    def session(request):return auth.session(request.cookies.get(SESSION,""))
    def require(request):
        s=session(request)
        if not s: raise HTTPException(401,"Sign in required.")
        return s
    async def post_form(request):
        s=require(request);f=await request.form()
        if not hmac.compare_digest(str(f.get("csrf","")),s["csrf"]): raise HTTPException(403,"Invalid form token.")
        return f,s
    def back(path):return RedirectResponse(path,status_code=303)
    def page(title,body,active,s,notice=""):return HTMLResponse(ui.shell(title,body,active,s,notice))
    def fail(s,path,error):
        # Validation messages are fixed; never return SQL errors, secrets or raw request bodies.
        return HTMLResponse(ui.shell("Check details",ui.card("Unable to save",f'<p>{ui.e(str(error))}</p>{ui.link("Return to workspace",path,"secondary")}'),"",s),400)

    @app.get("/api/health")
    def health():
        try:
            with db.transaction() as c:db.one(c,"SELECT id FROM hh_py_state WHERE id=1")
        except Exception:return Response(status_code=503)
        return {"ok":True}

    @app.get("/")
    def home():return back("/workspace")

    @app.get("/workspace")
    def workspace(request:Request):return back("/workspace/dashboard" if session(request) else "/workspace/login")

    @app.get("/workspace/login")
    def login_page(request:Request):
        if session(request):return back("/workspace/dashboard")
        nonce=secrets.token_urlsafe(32);r=HTMLResponse(ui.login(nonce))
        r.set_cookie(LOGIN_CSRF,nonce,httponly=True,secure=secure,samesite="strict",max_age=600,path="/workspace")
        return r

    @app.post("/workspace/login")
    async def login(request:Request):
        f=await request.form();nonce=request.cookies.get(LOGIN_CSRF,"")
        if not nonce or not hmac.compare_digest(str(f.get("csrf","")),nonce):raise HTTPException(403,"Invalid login form.")
        # Password hashing and SQL are synchronous and run outside the ASGI event loop.
        from starlette.concurrency import run_in_threadpool
        token=await run_in_threadpool(auth.login,str(f.get("username","")),str(f.get("password","")))
        if not token:return HTMLResponse(ui.login(nonce,"Sign-in failed or too many attempts. Please try again."),401)
        r=back("/workspace/dashboard")
        r.set_cookie(SESSION,token,httponly=True,secure=secure,samesite="strict",max_age=28800,path="/workspace")
        r.delete_cookie(LOGIN_CSRF,path="/workspace",secure=secure,httponly=True,samesite="strict")
        return r

    @app.post("/workspace/logout")
    async def logout(request:Request):
        await post_form(request);auth.logout(request.cookies[SESSION])
        r=back("/workspace/login");r.delete_cookie(SESSION,path="/workspace",secure=secure,httponly=True,samesite="strict");return r

    @app.get("/workspace/modules/{name}.js")
    def protected_module(name:str,request:Request):
        require(request)
        if name not in ("billing",):raise HTTPException(404)
        return Response((BASE/"protected"/(name+".js")).read_bytes(),media_type="application/javascript")

    @app.get("/workspace/invoices/{id}/pdf")
    def invoice_download(id:str,request:Request,download:bool=False):
        require(request);inv=business.get_invoice(id)
        if not inv:raise HTTPException(404)
        filename=re.sub(r"[^A-Za-z0-9_-]","-",inv["number"])
        return Response(invoice_pdf(inv),media_type="application/pdf",headers={"Content-Disposition":f'{"attachment" if download else "inline"}; filename="{filename}.pdf"'})

    @app.get("/workspace/certificates/{id}/pdf")
    def cert_download(id:str,request:Request):
        require(request);row=business.certificate(id)
        if not row or row["revoked_at"] or not verify_certificate(row["data"],row["key_id"],row["signature"],business.keys):raise HTTPException(404)
        return Response(certificate_pdf(row,origin+"/verify/"+row["id"]+"/"+row["signature"]),media_type="application/pdf",headers={"Content-Disposition":'inline; filename="hexhive-certificate.pdf"'})

    @app.get("/verify/{id}/{signature}")
    def verify(id:str,signature:str):
        data=business.verify(id,signature)
        body=ui.card("Certificate verified",f'<p>Issued by HexHive Solutions</p><h2>{ui.e(data["name"])}</h2><p>{ui.e(data["topic"])}</p><p>Certificate ID: {ui.e(data["certificate_no"])}</p><p>Issue date: {ui.e(data["issue_date"])}</p>') if data else ui.card("Certificate not verified","<p>This certificate is invalid, revoked or unknown.</p>")
        return HTMLResponse(ui.shell("Certificate verification",'<div class="verification">'+body+'</div>'),200 if data else 404)

    @app.get("/verify")
    def legacy_verify(code:str=""):
        # Only certificates migrated from an authoritative record can be verified.
        # Plain AES-CTR readability is deliberately not treated as proof of authenticity.
        row=None
        if 1<=len(code)<=500 and re.fullmatch(r"[A-Za-z0-9]+",code):
            with db.transaction() as c:row=db.one(c,"SELECT * FROM hh_py_legacy_certificates WHERE code_hash=? AND revoked_at=''",(digest_token(code),))
        content=ui.card("Verify an existing certificate",'<form method="get" action="/verify">'+ui.field("Legacy certificate code","code",required=True)+ui.submit("Verify")+'</form>')
        if code:
            data=json.loads(row["data"]) if row else None
            content+=ui.card("Legacy record verified",f'<p>{ui.e(data["name"])}</p><p>{ui.e(row["certificate_no"])}</p>') if data else ui.card("Not verified","<p>No authoritative certificate record matches this code.</p>")
        return HTMLResponse(ui.shell("Certificate verification",'<div class="verification">'+content+'</div>'))

    @app.get("/workspace/{section}")
    def index(section:str,request:Request):
        s=session(request)
        if not s:return back("/workspace/login")
        t=s["csrf"]
        if section=="dashboard":body=ui.dashboard(business)
        elif section=="inventory":body=ui.inventory(business,t)
        elif section=="lab":body=ui.inventory(business,t,True)
        elif section=="billing":body=ui.billing(business,t)
        elif section=="invoices":body=ui.invoice_history(business)
        elif section=="certificates":body=ui.certs(business,t)
        elif section=="customers":body=ui.parties(business,t,"customer")
        elif section=="suppliers":body=ui.parties(business,t,"supplier")
        elif section=="purchases":body=ui.purchases(business,t)
        elif section=="payments":
            rows=business.list("hh_py_payments","ORDER BY date DESC")
            body=ui.title("Payments","Payments recorded when a paid invoice is issued.")+ui.card("Payment history",ui.table(["Date","Method","Reference","Amount"],[[ui.e(r[k]) for k in ("date","method","reference")]+[ui.currency(r["amount"])] for r in rows]))
        elif section=="reports":
            rows=business.list("hh_py_movements","ORDER BY created_at DESC");items={i["id"]:i["name"] for i in business.list("hh_py_items")}
            body=ui.title("Reports","Stock movement audit history.")+ui.card("Movements",ui.table(["Item","Change","Balance","Reason","Time"],[[ui.e(items.get(r["item_id"],r["item_id"])),ui.e(r["delta"]),ui.e(r["balance"]),ui.e(r["reason"]),ui.e(r["created_at"][:19])] for r in rows]))
        elif section=="settings":
            company=business.company();body=ui.title("Settings","Company details are snapshotted at invoice issue.")+ui.card("Company details",ui.form("/workspace/settings",t,ui.party_fields(company)+ui.textarea("Company bank details","bank",company["bank"]),"Save settings","fields"))
        elif section=="backup":
            with db.transaction() as c:state=db.one(c,"SELECT * FROM hh_py_state WHERE id=1")
            folder=env.get("GOOGLE_DRIVE_ROOT_ID","")
            connected=bool(env.get("GOOGLE_CLIENT_ID") or env.get("NEXT_PUBLIC_GOOGLE_CLIENT_ID")) and all(env.get(k) for k in ("GOOGLE_CLIENT_SECRET","GOOGLE_DRIVE_REFRESH_TOKEN","GOOGLE_DRIVE_ROOT_ID","BACKUP_KEY","BACKUP_INSTANCE"))
            links=ui.link("Open backup folder","https://drive.google.com/drive/folders/"+folder,"secondary") if re.fullmatch(r"[A-Za-z0-9_-]{10,200}",folder) else ""
            if state["drive_file"]:links+=" "+ui.link("Open last backup","https://drive.google.com/open?id="+state["drive_file"],"secondary")
            body=ui.title("Google Drive","Encrypted SQL backups · every midnight IST when scheduled.")+'<div class="metrics">'+ui.metric("Configuration","Ready" if connected else "Not configured")+ui.metric("Current revision",state["revision"])+ui.metric("Backed-up revision",state["backed_revision"])+ui.metric("Last successful backup",state["last_backup"][:10] or "Never")+'</div>'+ui.card("Backup status",f'<p>{"Changes awaiting backup" if state["revision"]>state["backed_revision"] else "No unbacked changes"}.</p><p>The external scheduled command performs backups. No PDF files are stored or uploaded.</p><div class="actions">{links}</div>')
        else:raise HTTPException(404)
        return page(dict((key,label) for key,label,_ in ui.NAV)[section],body,section,s)

    @app.post("/workspace/{section}")
    async def save(section:str,request:Request):
        f,s=await post_form(request);path="/workspace/"+section
        from starlette.concurrency import run_in_threadpool
        try:
            if section=="settings":await run_in_threadpool(business.save_company,dict(f))
            elif section in ("customers","suppliers"):await run_in_threadpool(business.save_party,dict(f),"customer" if section=="customers" else "supplier")
            elif section=="purchases":await run_in_threadpool(business.purchase,dict(f))
            elif section=="certificates":
                await run_in_threadpool(business.issue_certificate,dict(f))
            elif section=="billing":
                keys=("item_id","description","hsn","quantity","rate","gst","unit")
                columns={k:f.getlist(k) for k in keys}
                if len({len(v) for v in columns.values()})!=1:raise ValueError("Invalid invoice line fields.")
                lines=[dict(zip(keys,values)) for values in zip(*(columns[k] for k in keys))]
                await run_in_threadpool(business.invoice,dict(f),lines)
                return back("/workspace/invoices")
            else:raise HTTPException(404)
            return back(path)
        except ValueError as error:return fail(s,path,error)

    @app.post("/workspace/{section}/{action}")
    @app.post("/workspace/{section}/{action}/{id}")
    async def mutate(section:str,action:str,request:Request,id:str=""):
        f,s=await post_form(request);path="/workspace/"+section
        from starlette.concurrency import run_in_threadpool
        try:
            if section in ("inventory","lab"):
                if action=="item":
                    data=dict(f)
                    if (section=="lab")!=(data.get("kind")=="lab"):raise ValueError("Invalid item type.")
                    await run_in_threadpool(business.save_item,data,id or None)
                elif action=="stock" and id:await run_in_threadpool(business.stock,id,f.get("delta"),f.get("reason"))
                elif action=="archive" and id:await run_in_threadpool(business.archive,id,f.get("flag")=="1")
                elif section=="lab" and action=="borrow":await run_in_threadpool(business.borrow,dict(f))
                elif section=="lab" and action=="return" and id:await run_in_threadpool(business.return_loan,id,f.get("quantity"))
                else:raise HTTPException(404)
            elif section=="certificates" and id and action=="revoke":await run_in_threadpool(business.revoke,id)
            elif section in ("customers","suppliers") and not id:await run_in_threadpool(business.save_party,dict(f),"customer" if section=="customers" else "supplier",action)
            else:raise HTTPException(404)
            return back(path)
        except ValueError as error:return fail(s,path,error)
    return app
