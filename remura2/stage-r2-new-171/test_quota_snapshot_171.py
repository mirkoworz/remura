import tempfile,unittest,copy,json,datetime
from pathlib import Path
import quota_snapshot_171 as q
c=q.c
NOW=int(datetime.datetime(2026,12,24,12,0,tzinfo=datetime.timezone.utc).timestamp()*1000)
def doc():
    metric=lambda base:{k:{"value":base if k in q.COUNTERS else 25000000,"uncertainty":0} for k in q.KEYS}
    return {"scope":"REMURA MAIN","account_suffix":q.SUFFIX,"previous":{"captured_ms":NOW-600000,"metrics":metric(100),"database_count":7},
            "latest":{"captured_ms":NOW,"metrics":metric(110),"database_count":7},
            "peak_per_min":dict.fromkeys(q.KEYS,5),"buffer":dict.fromkeys(q.KEYS,10),
            "source_evidence":"synthetic dashboard evidence","peak_evidence":"synthetic normal-session rate","buffer_evidence":"synthetic reporting lag"}
def resource(_):return 20*c.GIB,500*c.MIB,0
class Tests(unittest.TestCase):
    def test_rounding_conservative(self):
        d=doc();d["latest"]["metrics"]["writes"]={"value":110,"uncertainty":10}
        d["previous"]["metrics"]["writes"]={"value":100,"uncertainty":10}
        d["peak_per_min"]["writes"]=1
        x,m=q.build(d,NOW)
        self.assertEqual(x["used"]["writes"],120)
        self.assertEqual(m["rate_upper_per_min"]["writes"],6)
        self.assertEqual(x["projected_remaining"]["writes"],6*720+10)
    def test_peak_larger_than_recent(self):
        d=doc();d["peak_per_min"]["requests"]=15
        x,m=q.build(d,NOW);self.assertEqual(m["rate_upper_per_min"]["requests"],15);self.assertEqual(x["projected_remaining"]["requests"],15*720+10)
    def test_reject_lab_and_wrong_suffix(self):
        for k,v in [("scope","REMURA LAB"),("account_suffix","000000")]:
            d=doc();d[k]=v
            with self.assertRaises(c.Stop):q.build(d,NOW)
    def test_reject_stale_future_or_cross_day(self):
        for a,b in [(NOW-1800000,NOW-2400000),(NOW+1000,NOW-600000),(NOW,NOW-13*3600000)]:
            d=doc();d["latest"]["captured_ms"]=a;d["previous"]["captured_ms"]=b
            with self.assertRaises(c.Stop):q.build(d,NOW)
    def test_reject_counter_regression(self):
        d=doc();d["latest"]["metrics"]["reads"]["value"]=5
        with self.assertRaisesRegex(c.Stop,"counter_regression"):q.build(d,NOW)
    def test_storage_decrease_not_negative_projection(self):
        d=doc();d["latest"]["metrics"]["d1_bytes"]["value"]=10000
        x,m=q.build(d,NOW);self.assertGreaterEqual(x["projected_d1_bytes"],0)
    def test_no_default_zero_or_fake_evidence(self):
        for k in ("peak_per_min","buffer"):
            d=doc();d[k]["requests"]=0
            with self.assertRaises(c.Stop):q.build(d,NOW)
        d=doc();d["peak_evidence"]="PENDING"
        with self.assertRaises(c.Stop):q.build(d,NOW)
    def test_quota_gate_refuses_future_projection(self):
        d=doc();d["peak_per_min"]["writes"]=200
        x,m=q.build(d,NOW)
        with self.assertRaisesRegex(c.Stop,"quota_writes"):q.evaluate(x,NOW,resource(None))
    def test_atomic_publish_and_no_replay(self):
        with tempfile.TemporaryDirectory(prefix="sim-171-quota-",dir=c.ROOT) as p:
            root=Path(p);x,m=q.build(doc(),NOW)
            q.publish(root,x,now=lambda:NOW,resource_fn=resource)
            self.assertEqual(c.read_json(root/c.SNAP),x)
            self.assertEqual((root/c.SNAP).stat().st_mode&0o777,0o600)
            with self.assertRaises(c.Stop):q.publish(root,x,now=lambda:NOW,resource_fn=resource)
    def test_no_file_on_insufficient_gate(self):
        with tempfile.TemporaryDirectory(prefix="sim-171-quota-",dir=c.ROOT) as p:
            root=Path(p);x,m=q.build(doc(),NOW)
            with self.assertRaises(c.Stop):q.publish(root,x,now=lambda:NOW,resource_fn=lambda _: (1,1,1))
            self.assertFalse((root/c.SNAP).exists())
if __name__=="__main__":unittest.main(verbosity=2)
