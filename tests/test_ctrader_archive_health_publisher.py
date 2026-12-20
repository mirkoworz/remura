import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from collectors import ctrader_archive_period_catalog as c,ctrader_spot_pack as spot,ctrader_archive_reader as r
from collectors.ctrader_backfill_plan import schedule
from collectors.ctrader_shared_ticks import setup as ticks_setup
from collectors.ctrader_shared_m1 import setup as m1_setup
from engine.storage import Store
from engine import ctrader_archive_health_publisher as a
NOW=1797410000000000
A=1796688000000
B=A+60000

def health():
    return {"version":a.markets.VERSION,"generated_us":NOW,"markets":{x:{"state":"streaming","flags":[],"age_seconds":{}} for x in ("EURUSD",*a.markets.PRIORITY)},"flags":[],"storage":{},"growth":{},"hourly_samples":[]}

class PublisherTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        for role in r.ROLES:
            p=self.root/r.spec(role)[1];p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b"x")
        self.cfg={"version":a.VERSION,"active":[],"staged":[],"retained":[]}
    def tearDown(self):self.temp.cleanup()
    def test_explicit_config_and_pinned_catalog(self):
        pack=self.root/"private/p.sqlite";pack.write_bytes(b"x")
        cat=c.decode_manifest(c.encode_manifest("spot",[c.Period(0,spot.DAY,(c.describe(pack),))]))
        manifest=self.root/"private/m.json";manifest.write_bytes(c.encode_manifest("spot",cat.periods))
        entry={"role":"extra","manifest":"private/m.json","sha256":cat.sha256,"pack_folder":"private"}
        inv=a.load_config(self.root,{**self.cfg,"active":[entry]})
        self.assertEqual(inv["epoch"]["extra"]["manifest_sha"],cat.sha256)
        self.assertIsNone(inv["epoch"]["main"]["manifest_sha"])
        for bad in ({**entry,"sha256":"0"*64},{**entry,"role":"depth"},{**entry,"manifest":"../m.json"}):
            with self.assertRaises((ValueError,FileNotFoundError)):a.load_config(self.root,{**self.cfg,"active":[bad]})
    def test_failure_retains_timestamp_and_live_output(self):
        path=self.root/"private"/a.REPORTS["market"][0];path.write_text(json.dumps(health()))
        before=path.read_bytes()
        with a.PreviewWorkspace(self.root) as ws:
            q=ws.run({**self.cfg,"active":[{"role":"main"}]},NOW+1,{})
            self.assertEqual(q["status"],"unavailable")
            data=ws.old("market")
            self.assertEqual(data["generated_us"],NOW)
            self.assertTrue(all(a.FAULT in data["markets"][s]["flags"] for s in a.markets.PRIORITY))
        self.assertEqual(path.read_bytes(),before)
    def test_invalid_prior_explicit_unavailable(self):
        data=a.invalidate({"malformed":True})
        self.assertEqual(data["generated_us"],0)
        self.assertEqual(data["markets"]["XAUUSD"]["state"],"unavailable")
        self.assertGreater(a.projection_check("market",data),0)
    def test_output_limits_and_mapping(self):
        h=health();h["growth"]=None
        with self.assertRaises(ValueError):a.projection_check("market",h)
        h=health();h["padding"]="x"*100000
        with self.assertRaisesRegex(ValueError,"byte cap"):a.projection_check("market",h)
    def test_sqlite_failure_marks_market(self):
        import sqlite3
        with a.PreviewWorkspace(self.root) as ws:
            with patch.object(a.a,"preview",side_effect=sqlite3.OperationalError("locked")):
                q=ws.run(self.cfg,NOW,{})
            self.assertEqual(q["status"],"unavailable")
            self.assertEqual(ws.old("market")["generated_us"],0)
    def plan(self,market_health,primary=False):
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            store=Store(Path(tmp)/"planner.sqlite");store.init();m1_setup(store);ticks_setup(store)
            plan={"version":1,"enabled":True,"max_jobs_per_utc_day":8,"reserve_history_units":4,
                  "windows_ms":[[A,B]] if primary else [],"extra":{"enabled":True,"max_jobs_per_utc_day":4,"windows_ms":[[A,B]]}}
            quota={"mode":"configured_live","live_providers":{"ctrader_history":{"daily_units":20,"window":"UTC calendar day"}}}
            main={"generated_us":NOW,"flags":[],"diagnostics":{"session_outcome":"streaming"}}
            proc={"ActiveState":"active","SubState":"running"}
            q=schedule(store,plan,quota,main,proc,20*1024**3,1000,NOW,market_health)
            with store.connect() as db: count=db.execute("SELECT count(*) FROM ctrader_m1_jobs").fetchone()[0]
            return q,count
    def test_real_planner_healthy_and_failed_extra(self):
        q,n=self.plan(health());self.assertEqual((q["state"],q["market"],n),("queued","XAUUSD",1))
        q,n=self.plan(a.invalidate(health()));self.assertEqual((q["state"],n),("paused_extra_health",0))
    def test_real_planner_primary_independent(self):
        q,n=self.plan(a.invalidate(health()),primary=True)
        self.assertEqual((q["state"],q["market"],n),("queued","EURUSD",1))

if __name__=="__main__":unittest.main()
