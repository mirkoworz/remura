"""Optional developer-side browser checks. Run with installed Playwright browsers.
Copies only approved public assets into an isolated temporary HTTP server.
Do not install browsers or run them on the production collector host merely for this test.
"""
import contextlib, functools, http.server, pathlib, shutil, tempfile, threading
from playwright.sync_api import sync_playwright, expect
ROOT=pathlib.Path(__file__).resolve().parent
ASSETS=("index.html","tokens.css","style.css","logo.svg","shell.js","dashboard.js","app.js","fx.js","cot-public.json","fx-public.json","manifest.webmanifest","sw.js","app-icon.svg","icon-180.png","icon-192.png","icon-512.png")
SIZES=((1920,1080),(1440,900),(1280,800),(1024,768),(768,1024),(390,844),(375,667),(844,390),(320,640))
def check(browser, engine, base, out):
    for w,h in SIZES:
        page=browser.new_page(viewport={"width":w,"height":h},device_scale_factor=1)
        errors=[]
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.goto(base,wait_until="networkidle")
        page.get_by_role("heading",name="Riferimenti giornalieri BCE").wait_for()
        page.locator(".home-chart .metric").wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"), (engine,w,h,"body overflow")
        assert page.locator("#nav a").count()==17
        mobile=w<=1023
        assert page.locator("#bottom-nav").is_visible()==mobile
        page.screenshot(path=str(out/f"{engine}-{w}x{h}-home.png"),full_page=True)
        for route,title in (("radar","Shark Radar"),("control","Control Center"),("prezzi","Prezzi")):
            if mobile:
                page.locator("#menu-toggle").click()
                assert page.locator("#menu-toggle").get_attribute("aria-expanded")=="true"
            page.locator(f'#nav a[href="#{route}"]').click()
            expect(page.locator("#heading")).to_have_text(title)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"), (engine,w,h,route,"body overflow")
            if mobile:
                assert page.locator("#menu-toggle").get_attribute("aria-expanded")=="false"
            if route in ("radar","control"):
                page.screenshot(path=str(out/f"{engine}-{w}x{h}-{route}.png"),full_page=True)
        if w<=760: page.locator("#search-toggle").click()
        page.locator("#page-find").fill("Home")
        page.locator("#page-find").press("Enter")
        expect(page.locator("#heading")).to_have_text("Home")
        assert not errors, (engine,w,h,errors)
        page.close()
        print(engine,w,h,"OK")
def main():
    out=ROOT/"design-browser-results";out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for name in ASSETS: shutil.copyfile(ROOT/name,pathlib.Path(tmp)/name)
        handler=functools.partial(http.server.SimpleHTTPRequestHandler,directory=tmp)
        server=http.server.ThreadingHTTPServer(("127.0.0.1",0),handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with sync_playwright() as p:
                for name in ("chromium","webkit"):
                    with contextlib.closing(getattr(p,name).launch()) as browser:
                        check(browser,name,f"http://127.0.0.1:{server.server_port}/",out)
        finally: server.shutdown();server.server_close();thread.join()
if __name__=="__main__":main()
