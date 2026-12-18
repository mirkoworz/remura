import unittest,tempfile
from pathlib import Path
from engine.storage import Store
from collectors.ctrader_shared_ticks import setup as ticks_setup
from collectors.ctrader_shared_m1 import setup as m1_setup,enqueue
from collectors.ctrader_backfill_plan import schedule,plan_id
A=1796688000000;B=A+60000;NOW=1797410000000000
class Plan(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.s=Store(Path(self.t.name)/"test.sqlite");self.s.init();m1_setup(self.s);ticks_setup(self.s)
        self.p={"version":1,"enabled":True,"max_jobs_per_utc_day":8,"reserve_history_units":4,"windows_ms":[[A,B],[B,B+60000]]}
        self.q={"mode":"configured_live","live_providers":{"ctrader_history":{"daily_units":20,"window":"UTC calendar day"}}}
        self.h={"generated_us":NOW,"flags":[],"diagnostics":{"session_outcome":"streaming"}}
        self.proc={"ActiveState":"active","SubState":"running"};self.free=20*1024**3;self.total=1000
    def runplan(self):return schedule(self.s,self.p,self.q,self.h,self.proc,self.free,self.total,NOW)
    def test_queue_and_no_duplicate(self):
        self.assertEqual(self.runplan()["state"],"queued");self.assertEqual(self.runplan()["state"],"paused_queue_busy")
    def test_quota(self):
        self.s.reserve("ctrader_history","manual",16,20,now="2026-12-16T00:00:00Z")
        self.assertEqual(self.runplan()["state"],"paused_quota")
    def test_health(self):
        self.h["flags"]=["receive_gap_review"];self.assertEqual(self.runplan()["state"],"paused_health")
    def test_quota_flag_not_stale_budget(self):
        self.h["flags"]=["quota_headroom_review"];self.assertEqual(self.runplan()["state"],"queued")
    def test_stale(self):
        self.h["generated_us"]=NOW-361000000;self.assertEqual(self.runplan()["state"],"paused_health")
    def test_storage(self):
        self.free=1;self.assertEqual(self.runplan()["state"],"paused_storage")
    def test_disabled(self):
        self.p["enabled"]=False;self.assertEqual(self.runplan()["state"],"disabled")
    def test_failed_not_retried(self):
        self.runplan()
        with self.s.connect() as c:c.execute("UPDATE ctrader_m1_jobs SET state='uncertain'")
        self.assertEqual(self.runplan()["job_id"],plan_id(B,B+60000))
    def test_manual_overlap(self):
        i=enqueue(self.s,A,B)
        with self.s.connect() as c:c.execute("UPDATE ctrader_m1_jobs SET state='done' WHERE id=?",(i,))
        self.assertEqual(self.runplan()["job_id"],plan_id(B,B+60000))
    def test_daily_limit(self):
        self.p["max_jobs_per_utc_day"]=1
        self.s.reserve("ctrader_history","shared-m1-auto-m1-old",1,20,now="2026-12-16T00:00:00Z")
        self.assertEqual(self.runplan()["state"],"paused_daily_plan_limit")
    def test_live_not_running(self):
        self.proc["ActiveState"]="inactive";self.assertEqual(self.runplan()["state"],"paused_live")

    def test_extra_completed_window_does_not_block_primary(self):
        i=enqueue(self.s,A,B,instrument="GBPUSD")
        with self.s.connect() as c:c.execute("UPDATE ctrader_m1_jobs SET state='done' WHERE id=?",(i,))
        self.assertEqual(self.runplan()["job_id"],plan_id(A,B))

    def extra(self):
        self.p["extra"]={"enabled":True,"max_jobs_per_utc_day":4,"windows_ms":[[A,B]]}
        self.mh={"generated_us":NOW,"markets":{n:{"state":"streaming","flags":[]} for n in ("XAUUSD","GBPUSD","USDJPY","USDCHF")}}
    def multi(self):return schedule(self.s,self.p,self.q,self.h,self.proc,self.free,self.total,NOW,self.mh)
    def test_extra_after_primary_cap(self):
        self.extra();self.p["max_jobs_per_utc_day"]=1
        self.s.reserve("ctrader_history","shared-m1-auto-m1-old",1,20,now="2026-12-16T00:00:00Z")
        r=self.multi();self.assertEqual(r["market"],"XAUUSD")
        with self.s.connect() as c:self.assertEqual(c.execute("SELECT instrument FROM ctrader_m1_job_markets").fetchone()[0],"XAUUSD")
    def test_extra_health_blocks_only_extra(self):
        self.extra();self.mh["generated_us"]=NOW-361000000
        self.assertEqual(self.multi()["market"],"EURUSD")
    def test_extra_missing_health(self):
        self.extra();self.p["windows_ms"]=[];self.mh={}
        self.assertEqual(self.multi()["state"],"paused_extra_health")
    def test_extra_manual_overlap_next_market(self):
        self.extra();self.p["windows_ms"]=[]
        i=enqueue(self.s,A,B,instrument="XAUUSD")
        with self.s.connect() as c:c.execute("UPDATE ctrader_m1_jobs SET state='done' WHERE id=?",(i,))
        self.assertEqual(self.multi()["market"],"GBPUSD")
    def test_extra_cap(self):
        self.extra();self.p["windows_ms"]=[];self.p["extra"]["max_jobs_per_utc_day"]=1
        self.s.reserve("ctrader_history","shared-m1-auto-extra-m1-old",1,20,now="2026-12-16T00:00:00Z")
        self.assertEqual(self.multi()["state"],"paused_daily_plan_limit")
    def test_extra_reserve(self):
        self.extra();self.s.reserve("ctrader_history","manual",16,20,now="2026-12-16T00:00:00Z")
        self.assertEqual(self.multi()["state"],"paused_quota")
    def test_extra_plan_overlap(self):
        self.extra();self.p["extra"]["windows_ms"].append([A,B+60000])
        with self.assertRaises(ValueError):self.multi()

    def test_new_markets_follow_existing_window_and_keep_caps(self):
        self.extra();self.p["windows_ms"]=[]
        self.mh["markets"].update({n:{"state":"streaming","flags":[]} for n in ("AUDUSD","NZDUSD","USDCAD")})
        for n in ("XAUUSD","GBPUSD","USDJPY","USDCHF"):
            i=enqueue(self.s,A,B,instrument=n)
            with self.s.connect() as c:c.execute("UPDATE ctrader_m1_jobs SET state='done' WHERE id=?",(i,))
        for n in ("AUDUSD","NZDUSD","USDCAD"):
            r=self.multi()
            self.assertEqual((r["market"],r["planned_extra_jobs"],r["version"]),(n,7,"R2-NEW.082"))
            self.assertEqual(r["job_id"],plan_id(A,B,n))
            with self.s.connect() as c:c.execute("UPDATE ctrader_m1_jobs SET state='done' WHERE id=?",(r["job_id"],))
        self.assertEqual(self.multi()["state"],"plan_exhausted")
