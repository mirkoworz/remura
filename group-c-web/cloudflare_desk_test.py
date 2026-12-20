import unittest,threading,urllib.request,urllib.error,copy,json
from unittest.mock import patch
import cloudflare_desk as d
class Tests(unittest.TestCase):
 def test_routes(self):
  for role in ("owner","collaborator"):
   self.assertEqual(d.route("/",role),"/index.html")
   self.assertEqual(d.route("/cot-public.json",role),"/cot-public.json")
   for p in ("/.env","/desk_server.py","/private/ctrader.json","/index.html?x=1","/../index.html","/api/v1/cot/AAAAAA"): self.assertIsNone(d.route(p,role))
  for p in ("/api/v1/desk","/api/v1/desk-lite","/api/v1/macro-history","/api/v1/cot/067651","/api/v1/market-bars/EURUSD"):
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
     self.assertEqual("function archiveRehearsalPanel" in view,role=="owner")
     self.assertEqual("function sourceCoveragePanel" in view,role=="owner")
     self.assertEqual("function nyfedSemanticPanel" in view,role=="owner")
     self.assertEqual("function historicalMacroPanel" in view,role=="owner")
     self.assertEqual("function monthlyEiaChart" in view,role=="owner")
     self.assertEqual("function ticTreasuryChart" in view,role=="owner")
     self.assertEqual("function archiveCatalogPanel" in view,role=="owner")
     self.assertEqual("function deskRefreshMinutes" in view,role=="owner")
     self.assertEqual("function refreshMacro" in view,role=="owner")
     self.assertEqual("./api/v1/desk-lite" in view,role=="owner")
     self.assertEqual("./api/v1/macro-history" in view,role=="owner")
    elif file=="shell.js" and role=="collaborator":
     self.assertIn("pages.some(p=>p[0]===link)",view)
    elif file=="sw.js":
     self.assertIn(d.RELEASE+" · "+d.RELEASE_AT,view)
     self.assertNotIn("Tailscale",view)
    self.assertEqual(raw,(d.web.src.WEB/file).read_bytes())
  with self.assertRaises(ValueError):d.asset_for_role("index.html",b"unexpected","owner")
  with self.assertRaises(ValueError):d.asset_for_role("sw.js",b"unexpected","unknown")
 def fixture_rotation(self):
  roles=[dict(role=r,rows=10,deleted_copy=9,tail=1,before_bytes=100,rotated_bytes=20,sessions=1,nonrotated_tables_exact=True,physical_restore_exact=True,rollback_exact=True,depth_book_exact=r=="depth",backup_sha256="secret") for r in d.ARCHIVE_ROLES]
  return dict(version="R2-NEW.099",finished_at="2026-01-01T00:00:00+00:00",live_rotation=False,live_space_saved_bytes=0,targeted_tests_passed=5,sandbox_removed_on_exit=True,roles=roles,before_bytes=300,rotated_bytes=60,pack_bytes=40,combined_candidate_bytes=100,candidate_saved_bytes=200,job_id="secret")
 def fixture_multipack(self):
  reports=[]
  for r in d.ARCHIVE_ROLES:
   for mode in ("full_native","tail_simulation"):
    reports.append(dict(role=r,mode=mode,rows=10,sessions=1,hot_tail=1,hot_pre_cutoff_unpacked=0,cutoff=10,sha256="a"*64,cold_only=0 if mode=="full_native" else 9,replicas=9 if mode=="full_native" else 0))
  return dict(version="R2-NEW.100",finished_at="2026-01-01T00:00:00+00:00",live_rotation=False,live_space_saved_bytes=0,targeted_tests_passed=11,temporary_packs=True,packs={k:[{"bytes":10},{"bytes":10}] for k in ("spot","depth")},total_pack_bytes=40,previous_pack_bytes=30,reports=reports,end=10,job_id="secret")
 def test_archive_rotation_projection(self):
  raw=self.fixture_rotation(); p=d.rotation_projection(raw)
  self.assertEqual(p["candidate_saved_bytes"],200)
  self.assertNotIn("secret",json.dumps(p))
  for key,val in (("candidate_saved_bytes",201),("live_rotation",True),("live_space_saved_bytes",1),("before_bytes",True)):
   bad=dict(raw,**{key:val})
   with self.assertRaises(ValueError):d.rotation_projection(bad)
  bad=copy.deepcopy(raw);bad["roles"][0]["tail"]=2
  with self.assertRaises(ValueError):d.rotation_projection(bad)
 def test_archive_multipack_projection(self):
  raw=self.fixture_multipack();p=d.multipack_projection(raw)
  self.assertEqual(p["pack_count"],4)
  self.assertNotIn("sha256",json.dumps(p))
  for key,val in (("total_pack_bytes",41),("temporary_packs",False),("live_rotation",True)):
   with self.assertRaises(ValueError):d.multipack_projection(dict(raw,**{key:val}))
  bad=copy.deepcopy(raw);bad["reports"][1]["sha256"]="b"*64
  with self.assertRaises(ValueError):d.multipack_projection(bad)
 def test_receipt_unavailable_degrades(self):
  with patch.object(d,"receipt",side_effect=FileNotFoundError):
   self.assertEqual(d.archive_rehearsals(),{"rotation":None,"multipack":None})
   self.assertEqual(json.loads(d.owner_desk(b'{"other":1}'))["other"],1)
 def fixture_semantic(self):
  series=[dict(keyid="A",semantic_coverage="full_catalog_description",description_status="official_exact_regime",description="defined",observations=10),dict(keyid="B",semantic_coverage="official_menu_exact_leaf",description_status="unavailable",description=None,menu_status="official_menu_exact_leaf",menu_paths=[{"has_children":False}],observations=20)]
  r=dict(regime="SBN2024",keys=2,described=1,missing_descriptions=1,observations=30,series=series,semantic_coverage_counts={"full_catalog_description":1,"official_menu_exact_leaf":1})
  return dict(version="R2-NEW.094",generated_at="2026-01-01T00:00:00+00:00",regimes=[r])
 def test_nyfed_semantic_projection(self):
  raw=self.fixture_semantic();out=d.nyfed_semantic_projection(raw)
  self.assertEqual(out["observations"],30);self.assertEqual(out["regimes"][0]["classes"]["full_catalog_description"],1)
  self.assertEqual(out["regimes"][0]["observations_by_class"]["official_menu_exact_leaf"],20)
  self.assertNotIn("keyid",json.dumps(out))
  for change in ("count","duplicate","leaf","misclassified"):
   bad=copy.deepcopy(raw);r=bad["regimes"][0]
   if change=="count":r["observations"]=31
   elif change=="duplicate":r["series"][1]["keyid"]="A"
   elif change=="leaf":r["series"][1]["menu_paths"][0]["has_children"]=True
   else:r["series"][1]["description_status"]="official_exact_regime"
   with self.assertRaises(ValueError):d.nyfed_semantic_projection(bad)
 def test_semantic_missing_degrades(self):
  with patch.object(d,"semantic_cached",side_effect=ValueError):
   self.assertIsNone(d.nyfed_semantic())
 def test_historical_macro_real(self):
  r=d.historical_macro(); e=r["eiaMonthly"]; t=r["ticHistory"]
  self.assertEqual(len(e["rows"]),16)
  self.assertGreaterEqual(e["count"],9810)
  self.assertEqual(len(t["rows"]),4)
  self.assertEqual(t["count"],39361)
  self.assertEqual(t["pre2020"],28557)
  self.assertNotIn("sha256",json.dumps(r))
  self.assertNotIn("values_json",json.dumps(r))
  self.assertEqual(next(x for x in e["rows"] if x["id"]=="PET.MCRFPUS2.M")["unit"],"MBBL/D")
 def test_monthly_chart_points(self):
  e=d.historical_macro()["eiaMonthly"]
  for r in e["rows"]:
   points=r["points"]
   self.assertEqual(len(points),min(120,r["count"]))
   self.assertEqual(points[-1],[r["last"],r["value"]])
   self.assertTrue(all(d.month_number(b[0])==d.month_number(a[0])+1 for a,b in zip(points,points[1:])))
   self.assertTrue(all(v is None or isinstance(v,str) for p,v in points))
  self.assertLess(len(json.dumps(e)),85000)
 def test_tic_treasury_real(self):
  t=d.historical_macro()["ticHistory"]["treasury"]
  self.assertEqual(len(t["geography"]["groups"]),12)
  self.assertEqual(t["periods"],137)
  self.assertEqual(t["missing_periods"],["2011-10","2011-11"])
  self.assertEqual(t["geography"]["groups"][0]["points"][-1],["2023-01","7402539","6462298","940241"])
  self.assertEqual(t["worldwide"]["points"][-1],["2023-01","6462298","3464289","2998009"])
  for g in t["geography"]["groups"]+[t["worldwide"]]:
   self.assertEqual(len(g["points"]),137)
   self.assertEqual(g["points"][1:3],[["2011-10",None,None,None],["2011-11",None,None,None]])
  self.assertLess(len(json.dumps(t)),120000)
 def test_tic_treasury_contract_rejects_mutation(self):
  import sqlite3
  with d.web.src.archive("treasury-tic-history") as real:
   with sqlite3.connect(":memory:") as db:
    db.executescript("CREATE TABLE snapshots(name,source_url,received_at,headers_json); CREATE TABLE holdings(name,code,period,country,values_json);")
    db.executemany("INSERT INTO snapshots VALUES(?,?,?,?)",real.execute("SELECT name,source_url,received_at,headers_json FROM snapshots WHERE name IN ('slt3d_globl.csv','slt2d_history.csv')"))
    codes=[x[0] for x in d.TIC_TREASURY_HOLDERS]
    db.executemany("INSERT INTO holdings VALUES(?,?,?,?,?)",real.execute("SELECT name,code,period,country,values_json FROM holdings WHERE name='slt2d_history.csv' OR (name='slt3d_globl.csv' AND code IN ("+",".join("?" for _ in codes)+"))",codes))
    self.assertEqual(len(d.tic_treasury_projection(db)["geography"]["groups"]),12)
    for sql in ("UPDATE snapshots SET headers_json='{}' WHERE name='slt2d_history.csv'","DELETE FROM holdings WHERE name='slt3d_globl.csv' AND code='42609' AND period='2023-01'","UPDATE holdings SET values_json='[\"100\",\"99\",\"1\"]' WHERE name='slt3d_globl.csv' AND code='99996' AND period='2023-01'","UPDATE holdings SET country='Japan' WHERE name='slt3d_globl.csv' AND code='41408' AND period='2023-01'"):
     db.execute("SAVEPOINT change")
     db.execute(sql)
     with self.assertRaises((ValueError,KeyError)):d.tic_treasury_projection(db)
     db.execute("ROLLBACK TO change");db.execute("RELEASE change")
 def test_archive_catalog_rehearsals(self):
  r=d.archive_catalog_rehearsals()
  self.assertEqual(r["consolidation"]["records"],780872)
  self.assertEqual(r["periods"]["records"],780890)
  self.assertEqual(r["concurrent"]["simulated_writes"],7504)
  self.assertEqual(r["global"]["records"],780890)
  self.assertEqual(r["global"]["range_records"],502887)
  self.assertTrue(all(x["live_rotation"] is False for x in r.values()))
  self.assertNotIn("sha256",json.dumps(r))
  self.assertNotIn("manifest_sha",json.dumps(r))
 def test_archive_catalog_invalid(self):
  with patch.object(d,"receipt",side_effect=FileNotFoundError):
   self.assertTrue(all(x is None for x in d.archive_catalog_rehearsals().values()))
  raw=d.receipt(d.web.src.PRIVATE/"ctrader-global-reader-rehearsal-v1.json")
  raw["range"][0]["global_complete"]=True
  with self.assertRaises(ValueError):d.catalog_global(raw)
 def test_historical_unavailable(self):
  with patch.object(d.web.src,"archive",side_effect=FileNotFoundError):
   self.assertEqual(d.historical_macro(),{"eiaMonthly":None,"ticHistory":None})
 def test_macro_split(self):
  full=d.historical_macro()
  with patch.object(d,"tic_treasury_projection",side_effect=AssertionError("chart queried by lite")):
   lite=d.historical_macro(detail=False)
  self.assertIsNotNone(lite["eiaMonthly"]);self.assertIsNotNone(lite["ticHistory"])
  stripped=copy.deepcopy(full)
  for r in stripped["eiaMonthly"]["rows"]:r.pop("points")
  stripped["ticHistory"].pop("treasury")
  self.assertEqual(stripped,lite)
  detail=json.loads(d.macro_history())
  self.assertEqual(detail["schema"],"remura.macro-history.v1")
  self.assertEqual(detail["eiaMonthly"],full["eiaMonthly"])
  self.assertEqual(detail["ticHistory"],full["ticHistory"])
  self.assertLess(len(json.dumps(lite)),len(json.dumps(full))/5)
 def test_macro_split_http(self):
  tokens={"owner":b"a"*43,"collaborator":b"b"*43}
  with d.server(0,tokens) as server:
   th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
   def get(path,role=None,method="GET"):
    req=urllib.request.Request("http://127.0.0.1:"+str(server.server_port)+path,headers={"Authorization":"Bearer "+tokens[role].decode()} if role else {},method=method)
    try:
     with urllib.request.urlopen(req,timeout=10) as r:return r.status,r.read(),r.headers
    except urllib.error.HTTPError as e:return e.code,e.read(),e.headers
   try:
    with patch.object(d.web,"payload",return_value=b'{"schema":"remura.desk.v1"}') as payload:
     for path in ("/api/v1/desk-lite","/api/v1/macro-history"):
      self.assertEqual(get(path)[0],403)
      self.assertEqual(get(path,"collaborator")[0],404)
      self.assertEqual(get(path+"?x=1","owner")[0],404)
      self.assertEqual(get(path,"owner","POST")[0],405)
     self.assertEqual(payload.call_count,0)
     code,raw,headers=get("/api/v1/macro-history","owner")
     self.assertEqual(code,200);self.assertEqual(headers["Cache-Control"],"private, no-store");self.assertEqual(payload.call_count,0)
     detail=json.loads(raw)
     status,raw,headers=get("/api/v1/desk-lite","owner")
     self.assertEqual(status,200);self.assertEqual(payload.call_args.args,("/api/v1/desk",))
     lite=json.loads(raw);self.assertNotIn("points",lite["eiaMonthly"]["rows"][0]);self.assertNotIn("treasury",lite["ticHistory"])
     full=json.loads(get("/api/v1/desk","owner")[1])
     self.assertEqual(full["eiaMonthly"],detail["eiaMonthly"]);self.assertEqual(full["ticHistory"],detail["ticHistory"])
   finally:server.shutdown();th.join()
 def test_month_validation(self):
  for m in ("2026-13","2026-1",None):
   with self.assertRaises(ValueError):d.month_number(m)
 def test_bad_tokens(self):
  with self.assertRaises(ValueError):d.server(0,{"owner":b"a"*43,"collaborator":b"a"*43})
if __name__=="__main__":unittest.main()
