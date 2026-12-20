from datetime import datetime,timezone
from contextlib import closing
from unittest.mock import patch
import sqlite3,unittest,time
from engine import tv_science_v3_compact_rotation as r
from engine import tv_science_v3_compact_projection as p
from engine import tv_science_v3_projection_admission as a
from engine import tv_science_v3_archive_cache as legacy
from test_tradingview_science_v3 import fixture,raw,T
from test_tv_science_v3_rotation_rehearsal import TODAY

class AdmissionTests(unittest.TestCase):
    def setUp(self):
        ctx=r.sandbox();self.ledger=ctx.__enter__();self.addCleanup(ctx.__exit__,None,None,None)
        self.ledger.accept_many([(raw(fixture()),(T+1000)*1000)])
        self.now=datetime.combine(TODAY,datetime.min.time(),timezone.utc)
        self.sample=lambda root:(20*1024**3,512*1024**2)
    def run_policy(self,**kw):
        opts=dict(deadline=time.monotonic()+10,floor=0,sample=self.sample,now=self.now);opts.update(kw)
        return a.attempt(self.ledger,**opts)
    def test_writer_pending(self):
        with patch.object(p,"publish",side_effect=AssertionError("not admitted")):
            out=self.run_policy(writer_pending=lambda:True)
        self.assertEqual(out["flags"],["writer_pending"]);self.assertEqual(out["attempts"],0);self.assertNotIn("projection",out)
    def test_deadline(self):
        out=self.run_policy(deadline=time.monotonic()+1)
        self.assertEqual(out["flags"],["deadline_headroom"]);self.assertFalse(out["fresh_for_consumer"])
    def test_resources(self):
        out=self.run_policy(sample=lambda root:(3*legacy.CAP-1,a.RAM_FLOOR-1))
        self.assertEqual(out["flags"],["disk_headroom","ram_headroom"])
    def test_success_and_stale_preserved(self):
        out=self.run_policy();before=(self.ledger.root/p.NAME).read_bytes()
        self.assertTrue(out["fresh_for_consumer"])
        self.assertEqual(out["projection"]["counts"]["logical"],1)
        stop=self.run_policy(writer_pending=lambda:True)
        self.assertEqual((self.ledger.root/p.NAME).read_bytes(),before)
        self.assertFalse(stop["fresh_for_consumer"]);self.assertNotIn("projection",stop)
    def test_transient_retry(self):
        expected={"sandbox":True}
        with patch.object(p,"publish",side_effect=[ValueError("storage inventory changed"),expected]):
            out=self.run_policy(sleep=lambda _:None)
        self.assertEqual((out["attempts"],out["transient"],out["projection"]),(2,["inventory_changed"],expected))
    def test_integrity_propagates(self):
        with patch.object(p,"publish",side_effect=ValueError("pack changed after refresh")):
            with self.assertRaisesRegex(ValueError,"pack changed"):self.run_policy()
    def test_late_no_projection_return(self):
        tick=[0]
        def work(*args,**kw):tick[0]=4;return {"sandbox":True}
        with patch.object(p,"publish",side_effect=work):
            out=self.run_policy(deadline=5,clock=lambda:tick[0])
        self.assertEqual(out["status"],"completed_late");self.assertNotIn("projection",out)
    def test_busy_actual(self):
        with closing(self.ledger.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            out=self.run_policy(max_attempts=1)
            self.assertEqual(out["transient"],["sqlite_busy"]);self.assertFalse(out["fresh_for_consumer"])
            db.rollback()
        self.assertEqual(self.run_policy()["status"],"published")
    def test_invalid_budget(self):
        with self.assertRaises(ValueError):self.run_policy(max_attempts=3)
if __name__=="__main__":unittest.main()
