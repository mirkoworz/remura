import json,sqlite3,tempfile,unittest,stat
from pathlib import Path
from unittest.mock import patch
from collectors.ctrader_live import SCHEMA
from collectors.ctrader_multisymbol import SOURCE,PRIORITY
from engine.storage import Store
from engine import ctrader_archive_health_runtime as r
from engine import ctrader_archive_health_publisher as p

NOW=1797590000000000
PROC={"ActiveState":"active","SubState":"running"}

class RuntimeTest(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        for folder in ("data","private","config"):(self.root/folder).mkdir()
        main=self.root/"data/remura.sqlite";Store(main).init()
        for path,source,symbols in ((main,"ctrader_fp_live",["EURUSD"]),(self.root/"private/ctrader-extra-live.sqlite",SOURCE,PRIORITY)):
            with sqlite3.connect(path) as db:
                db.executescript(SCHEMA)
                for name in symbols:
                    db.execute("INSERT INTO ctrader_sessions VALUES (?,?,?,?,?,?,?,?)",(name,source,name,NOW-10000000,NOW-9000000,None,"streaming",1))
                    db.execute("INSERT INTO ctrader_ticks VALUES (?,?,?,?,?,?,?,?,?,?)",(name,1,NOW-1000000,(NOW-1000000)//1000,None,"plausible_ms",1,2,None,0))
        with sqlite3.connect(self.root/"data/ctrader-depth.sqlite") as db:
            db.executescript("CREATE TABLE sessions(id,started_us,state,events,last_received_us,synthetic,instrument,source); CREATE TABLE events(session,seq,received_us,changes);")
            db.execute("INSERT INTO sessions VALUES ('a',?,'recording',1,?,0,'EURUSD','ctrader_fp_depth')",(NOW-10000000,NOW-1000000))
            db.execute("INSERT INTO events VALUES ('a',1,?,'{\"up\":[],\"gone\":[]}')",(NOW-1000000,))
        (self.root/"config/quotas.json").write_text('{"live_providers":{}}')
        self.config=self.root/r.CONFIG
        self.cfg={"version":p.VERSION,"enabled":True,"active":[],"staged":[],"retained":[]}
    def set_config(self,**changes):
        self.config.write_text(json.dumps({**self.cfg,**changes}))
    def report(self,kind):
        name,cap=p.REPORTS[kind];path=self.root/"private"/name
        self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
        return p.read_report(path,cap)
    def test_native_epoch_and_contract(self):
        self.set_config()
        self.assertTrue(r.run_if_configured(self.root,NOW,PROC))
        for kind in p.REPORTS:
            out=self.report(kind);self.assertEqual(out["archive_health_state"],"observed")
            self.assertTrue(out["archive_growth_baseline_reset"]);p.projection_check(kind,out)
        self.assertTrue(r.run_if_configured(self.root,NOW+1000000,PROC))
        for kind in p.REPORTS:
            out=self.report(kind);self.assertFalse(out["archive_growth_baseline_reset"])
    def test_missing_and_disabled_rollback(self):
        self.assertFalse(r.run_if_configured(self.root,NOW,PROC))
        self.set_config(enabled=False)
        self.assertFalse(r.run_if_configured(self.root,NOW,PROC))
        self.assertFalse((self.root/"private"/p.REPORTS["market"][0]).exists())
    def test_wrong_config_preserves_timestamp_and_blocks_extra(self):
        self.set_config();r.run_if_configured(self.root,NOW,PROC)
        prior=self.report("market")
        self.set_config(active=[{"role":"extra"}])
        with self.assertRaises(RuntimeError):r.run_if_configured(self.root,NOW+1000000,PROC)
        out=self.report("market")
        self.assertEqual(out["generated_us"],prior["generated_us"])
        self.assertTrue(all(p.FAULT in out["markets"][name]["flags"] for name in PRIORITY))
        self.assertEqual(self.report("capacity")["generated_us"],NOW)
    def test_malformed_config_and_sqlite_failure(self):
        self.config.write_text("{")
        with self.assertRaises(RuntimeError):r.run_if_configured(self.root,NOW,PROC)
        self.assertEqual(self.report("market")["generated_us"],0)
        self.set_config()
        with patch.object(p.a,"preview",side_effect=sqlite3.OperationalError("locked")):
            with self.assertRaises(RuntimeError):r.run_if_configured(self.root,NOW,PROC)
        self.assertEqual(self.report("market")["archive_health_state"],"unavailable")

if __name__=="__main__":unittest.main()
