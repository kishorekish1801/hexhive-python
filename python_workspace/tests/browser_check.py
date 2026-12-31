"""Isolated browser smoke test. Uses a temporary DB, no live services."""
import os, sys, time, tempfile, threading, socket
from pathlib import Path
from playwright.sync_api import sync_playwright
import uvicorn
from hexhive.db import Database
from hexhive.app import create_app
from hexhive.security import password_hash

def main():
    with tempfile.TemporaryDirectory() as directory:
        with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
        origin=f"http://127.0.0.1:{port}"
        env={"DATABASE_URL":"sqlite:///"+str(Path(directory)/"test.db"),"PUBLIC_ORIGIN":origin,"ADMIN_USERNAME":"qa","ADMIN_PASSWORD_HASH":password_hash("qa-only-password-123"),"CERTIFICATE_KEYS":"v1:"+"ab"*32,"CERTIFICATE_ACTIVE_KEY":"v1"}
        Database(env["DATABASE_URL"]).init();app=create_app(env)
        app.state.business.save_item({"sku":"QA-001","name":"Development board","kind":"product","stock":10,"price":500,"gst":18,"cost":300,"unit":"pcs"})
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(100):
            if server.started:break
            time.sleep(.1)
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"),args=["--no-sandbox"])
                for label,width,height in [("desktop",1366,768),("mobile",390,844),("small phone",320,568)]:
                    context=browser.new_context(viewport={"width":width,"height":height},is_mobile=width<500,has_touch=width<500,device_scale_factor=1)
                    page=context.new_page();errors=[];page.on("pageerror",lambda error:errors.append(str(error)))
                    page.goto(origin+"/workspace/login")
                    page.get_by_label("Username",exact=True).fill("qa")
                    page.get_by_label("Password",exact=True).fill("qa-only-password-123")
                    page.get_by_role("button",name="Sign in").click();page.wait_for_url("**/workspace/dashboard")
                    for theme in ("light","dark"):
                        page.evaluate("(theme)=>{localStorage.setItem('hh-theme',theme);document.documentElement.dataset.theme=theme}",theme)
                        for section in ("dashboard","inventory","lab","billing","invoices","certificates","customers","suppliers","purchases","payments","reports","backup","settings"):
                            page.goto(origin+"/workspace/"+section)
                            assert page.locator("h1").is_visible(),(label,theme,section)
                            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"),(label,theme,section,"overflow")
                    page.goto(origin+"/workspace/billing")
                    assert page.locator("#invoice-form").is_visible()
                    page.locator("select[name=item_id]").first.select_option(label="QA-001 · Development board (10 available)")
                    page.locator("input[name=quantity]").first.fill("2")
                    assert "1,000.00" in page.locator("#total").inner_text(),page.locator("#total").inner_text()
                    page.locator("select[name=kind]").select_option("quotation")
                    page.locator("input[name=name]").fill("QA buyer")
                    page.locator("input[name=number]").fill(str(width))
                    page.get_by_role("button",name="Save document").click()
                    page.wait_for_url("**/workspace/invoices")
                    assert page.get_by_text(f"QT-{width:08d}",exact=True).is_visible()
                    if width<500:
                        page.get_by_role("button",name="Open menu").click();assert page.get_by_role("navigation",name="Workspace navigation").is_visible()
                        page.keyboard.press("Escape")
                    assert not errors, errors
                    print(f"PASS {label}: all 13 sections, light/dark, GST live preview, quote save, navigation")
                    if label=="desktop":
                        page.goto(origin+"/workspace/dashboard")
                        page.screenshot(path="/tmp/hexhive-python-dashboard.png")
                    context.close()
                browser.close()
        finally:server.should_exit=True;thread.join(timeout=10)
if __name__=="__main__":main()
