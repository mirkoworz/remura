import unittest,threading,urllib.request,urllib.error
from unittest.mock import patch
import cloudflare_desk as d
class Tests(unittest.TestCase):
 def test_routes(self):
  for role in ("owner","collaborator"):
   self.assertEqual(d.route("/",role),"/index.html")
   self.assertEqual(d.route("/cot-public.json",role),"/cot-public.json")
   for p in ("/.env","/desk_server.py","/private/ctrader.json","/index.html?x=1","/../index.html","/api/v1/cot/AAAAAA"): self.assertIsNone(d.route(p,role))
  for p in ("/api/v1/desk","/api/v1/cot/067651","/api/v1/market-bars/EURUSD"):
   self.assertIsNone(d.route(p,"collaborator")); self.assertEqual(d.route(p,"owner"),p)
 def test_tokens_and_live_routes(self):
  tokens={"owner":b"a"*43,"collaborator":b"b"*43}
  with d.server(0,tokens) as server:
   th=threading.Thread(target=server.serve_forever,daemon=True); th.start()
   def get(path,token=None):
    req=urllib.request.Request("http://127.0.0.1:"+str(server.server_port)+path,headers={"Authorization":"Bearer "+token.decode()} if token else {})
    try:
     with urllib.request.urlopen(req,timeout=5) as r: return r.status,r.read(),r.headers
    except urllib.error.HTTPError as e: return e.code,e.read(),e.headers
   try:
    with patch.object(d.web,"payload",return_value=b'{"test":true}') as payload:
     self.assertEqual(get("/api/v1/desk")[0],403)
     self.assertEqual(get("/api/v1/desk",tokens["collaborator"])[0],404)
     self.assertEqual(payload.call_count,0)
     self.assertEqual(get("/api/v1/desk",tokens["owner"])[0],200)
     self.assertEqual(get("/.env",tokens["owner"])[0],404)
     for role in tokens:
      status,body,headers=get("/",tokens[role]);self.assertEqual(status,200)
      self.assertIn(b'data-mode="private"' if role=="owner" else b'data-mode="public"',body)
      self.assertIn(d.RELEASE.encode(),body); self.assertEqual(headers["Cache-Control"],"private, no-store")
   finally: server.shutdown();th.join()
 def test_role_assets(self):
  for role in ("owner","collaborator"):
   for file in ("index.html","app.js","dashboard.js","shell.js","sw.js"):
    raw=(d.web.src.WEB/file).read_bytes()
    view=d.asset_for_role(file,raw,role).decode()
    if file=="index.html":
     self.assertIn(d.RELEASE+" · "+d.RELEASE_AT,view)
     self.assertIn('data-access="'+role+'"',view)
     self.assertNotIn("LAB pubblico",view)
     self.assertEqual('href="#control"' in view,role=="owner")
     self.assertEqual('href="#segnali"' in view,role=="owner")
    elif file=="app.js":
     self.assertEqual(d.B_CHECKPOINT in view,role=="owner")
     self.assertEqual("const visiblePages" in view,role=="collaborator")
     if role=="collaborator":
      self.assertNotIn("780.890",view)
      self.assertNotIn("R2-NEW.085",view)
      self.assertIn('if(page[0]===\'admin\'){pwaPanel(root);return}',view)
    elif file=="dashboard.js":
     self.assertIn("Accedi con Google",view)
     self.assertEqual(d.B_CHECKPOINT in view,role=="owner")
     self.assertNotIn("R2-NEW.085",view)
    elif file=="shell.js" and role=="collaborator":
     self.assertIn("pages.some(p=>p[0]===link)",view)
    elif file=="sw.js":
     self.assertIn(d.RELEASE+" · "+d.RELEASE_AT,view)
     self.assertNotIn("Tailscale",view)
    self.assertEqual(raw,(d.web.src.WEB/file).read_bytes())
  with self.assertRaises(ValueError):d.asset_for_role("index.html",b"unexpected","owner")
  with self.assertRaises(ValueError):d.asset_for_role("sw.js",b"unexpected","unknown")
 def test_bad_tokens(self):
  with self.assertRaises(ValueError):d.server(0,{"owner":b"a"*43,"collaborator":b"a"*43})
if __name__=="__main__":unittest.main()
