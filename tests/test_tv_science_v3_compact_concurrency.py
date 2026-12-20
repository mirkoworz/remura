from datetime import datetime,timezone
from contextlib import closing
import json,unittest,sqlite3
from engine import tv_science_v3_compact_rotation as r
from engine import tv_science_v3_compact_writer_rehearsal as w
from engine import tv_science_v3_compact_projection as p
from engine import tv_science_v3_compact_reader as b
from engine import tv_science_v3_compact_concurrency as h
from test_tradingview_science_v3 import fixture,raw,T
from test_tv_science_v3_rotation_rehearsal import DAY,TODAY,sha

class CrashTests(unittest.TestCase):
    def setUp(self):
        ctx=r.sandbox();self.a=ctx.__enter__();self.addCleanup(ctx.__exit__,None,None,None)
        self.body=raw(fixture());self.other=raw(fixture("FX:GBPUSD"));self.now=datetime.combine(TODAY,datetime.min.time(),timezone.utc)
        self.receipt=T+1000
    def add(self,body):
        return w.rehearse_once(self.a,w.LocalSpool(h.envelope([(body,self.receipt)])),floor=0)
    def fault(self,stage,**kw):
        return h.crash(self.a,stage,floor=0,now=self.now,day=DAY,today=TODAY,**kw)
    def view(self):return p.publish(self.a,floor=0,now=self.now)
    def test_writer_precommit(self):
        self.add(self.body)
        self.assertEqual(self.fault("writer_precommit",packets=[(self.other,self.receipt)])["exitcode"],-9)
        self.assertEqual(self.a.stats()["total"],1)
        self.assertEqual(self.add(self.other)["results"],["archived"])
    def test_writer_postcommit(self):
        self.assertEqual(self.fault("writer_postcommit_preack",packets=[(self.body,self.receipt)])["exitcode"],-9)
        self.a.rotate(DAY,today=TODAY)
        self.assertEqual(self.add(self.body)["results"],["duplicate"])
        self.assertEqual(self.a.stats()["total"],1)
    def test_rotation_published(self):
        self.add(self.body)
        self.fault("rotation_published")
        self.assertEqual(self.view()["counts"],dict(logical=1,hot=1,cold=0))
        self.assertEqual(self.view()["compact_manifest"]["unreferenced_packs"],1)
        self.a.rotate(DAY,today=TODAY)
        self.assertEqual(self.view()["counts"]["cold"],1)
    def test_rotation_transaction(self):
        self.add(self.body);self.fault("rotation_in_transaction")
        self.assertEqual(self.a.stats()["hot"],1)
        self.a.rotate(DAY,today=TODAY)
        self.assertEqual(self.a.get(sha(self.body)),self.body)
    def test_rotation_postcommit(self):
        self.add(self.body);self.fault("rotation_postcommit")
        self.assertEqual(self.view()["counts"]["cold"],1)
        self.assertEqual(self.add(self.body)["results"],["duplicate"])
    def projection_case(self,stage,new_visible):
        self.add(self.body);old=self.view();self.add(self.other)
        self.fault(stage)
        actual=json.loads((self.a.root/p.NAME).read_text())
        self.assertEqual(actual["counts"]["logical"],2 if new_visible else 1)
        if not new_visible:self.assertEqual(actual,old)
        self.assertEqual(self.view()["counts"]["logical"],2)
    def test_projection_pre_replace(self):self.projection_case("projection_pre_replace",False)
    def test_projection_post_replace(self):self.projection_case("projection_post_replace",True)
    def test_projection_post_dirsync(self):self.projection_case("projection_post_dirsync",True)
    def test_busy_no_ack(self):
        self.add(self.body);s=w.LocalSpool(h.envelope([(self.other,self.receipt)]))
        with closing(self.a.connect()) as c:
            c.execute("BEGIN IMMEDIATE")
            with self.assertRaises(sqlite3.OperationalError) as err:w.rehearse_once(self.a,s,floor=0)
            self.assertTrue(h.busy(err.exception));self.assertEqual(s.acks,[])
            c.rollback()
        self.assertEqual(self.add(self.other)["results"],["archived"])
    def test_concurrent_late(self):
        self.add(self.body)
        bodies=[raw(fixture(profile="profile-"+str(12300+i))) for i in range(12)]
        batches=[[(b,self.receipt) for b in bodies[n:n+3]] for n in range(0,len(bodies),3)]
        out=h.concurrent(self.a,batches,day=DAY,today=TODAY,now=self.now,floor=0)
        self.assertEqual(out["final"]["logical"],13)
        self.assertEqual(out["writer_acked"],12)
        self.assertGreaterEqual(out["final"]["hot"],3)
        for body in bodies:self.assertEqual(b.raw_for(self.a.path,sha(body))[1],body)
    def test_invalid_budget(self):
        with self.assertRaises(ValueError):h.concurrent(self.a,[],day=DAY,today=TODAY,floor=0)
if __name__=="__main__":unittest.main()
