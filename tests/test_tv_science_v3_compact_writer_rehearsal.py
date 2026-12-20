from contextlib import closing
import hashlib,unittest
from engine import tv_science_v3_compact_rotation as r
from engine import tv_science_v3_compact_writer_rehearsal as w
from collectors import tradingview_science_v3 as v
from test_tradingview_science_v3 import fixture,raw,T
from test_tv_science_v3_rotation_rehearsal import DAY,TODAY

def spool(*bodies,stamp=T+1000,**kw):
    return w.LocalSpool(dict(mode="PRODUCTION_INTERCLASS",packets=[dict(sha=hashlib.sha256(b).hexdigest(),body=b.decode(),received_ms=stamp,raw_bytes=len(b)) for b in bodies]),**kw)

class WriterTests(unittest.TestCase):
    def setUp(self):
        ctx=r.sandbox();self.a=ctx.__enter__();self.addCleanup(ctx.__exit__,None,None,None)
        self.body=raw(fixture());self.other=raw(fixture("FX:GBPUSD"))
    def run_spool(self,s,**kw):return w.rehearse_once(self.a,s,floor=0,**kw)
    def rotate(self):return self.a.rotate(DAY,today=TODAY)
    def test_hot_retry_receipt(self):
        self.assertEqual(self.run_spool(spool(self.body))["results"],["archived"])
        self.assertEqual(self.run_spool(spool(self.body,stamp=T+2000))["results"],["duplicate"])
        with closing(self.a.connect()) as c:self.assertEqual(c.execute("SELECT received_us FROM packets").fetchone()[0],(T+1000)*1000)
    def test_ack_loss_then_cold_retry(self):
        lost=spool(self.body,lose_ack=True)
        with self.assertRaises(RuntimeError):self.run_spool(lost)
        self.assertEqual(lost.acks,[]);self.rotate()
        retry=spool(self.body);self.assertEqual(self.run_spool(retry)["results"],["duplicate"])
        self.assertEqual(len(retry.acks),1);self.assertEqual(self.a.stats()["total"],1)
    def test_mixed_conflict_atomic(self):
        self.run_spool(spool(self.body));self.rotate()
        x=fixture();x["configuration"]["lookback"]=31
        out=self.run_spool(spool(self.body,raw(x),self.other))
        self.assertEqual(out["results"],["duplicate","archived_conflict","archived"])
        self.assertEqual(self.a.stats(),dict(total=3,hot=2,cold=1,conflicts=2))
    def test_corrupt_cold_no_ack_and_rollback(self):
        self.run_spool(spool(self.body));self.rotate()
        f=next(self.a.parts.iterdir())/"blocks.bin";data=f.read_bytes();f.write_bytes(bytes([data[0]^1])+data[1:])
        s=spool(self.other,self.body)
        with self.assertRaises(ValueError):self.run_spool(s)
        self.assertEqual(s.acks,[]);self.assertEqual(self.a.stats()["total"],1)
    def test_missing_cold(self):
        self.run_spool(spool(self.body));self.rotate()
        (next(self.a.parts.iterdir())/"index.sqlite").unlink()
        s=spool(self.other,self.body)
        with self.assertRaises((ValueError,FileNotFoundError)):self.run_spool(s)
        self.assertEqual(s.acks,[]);self.assertEqual(self.a.stats()["total"],1)
    def test_immutable_metadata_mismatch(self):
        self.run_spool(spool(self.body));self.rotate()
        with closing(self.a.connect()) as c,c:c.execute("UPDATE packets SET received_us=received_us+1")
        s=spool(self.body)
        with self.assertRaisesRegex(ValueError,"metadata mismatch"):self.run_spool(s)
        self.assertEqual(s.acks,[])
    def test_failure_before_commit(self):
        def fail():raise RuntimeError("fault")
        s=spool(self.body,self.other)
        with self.assertRaises(RuntimeError):self.run_spool(s,before_commit=fail)
        self.assertEqual(s.acks,[]);self.assertEqual(self.a.stats()["total"],0)
    def test_transport_validation_prewrite(self):
        s=spool(self.body,self.other);s.envelope["packets"][1]["raw_bytes"]+=1
        with self.assertRaisesRegex(ValueError,"transport integrity"):self.run_spool(s)
        self.assertEqual(s.acks,[]);self.assertEqual(self.a.stats()["total"],0)
    def test_floor(self):
        s=spool(self.body)
        with self.assertRaises(v.Reject):w.rehearse_once(self.a,s,floor=10**15)
        self.assertEqual(s.acks,[]);self.assertEqual(self.a.stats()["total"],0)
    def test_combined_cap_counts_pack(self):
        from unittest.mock import patch
        self.run_spool(spool(self.body));self.rotate()
        a=w._Adapter(self.a,floor=0)
        pack=a.physical_packs()
        with closing(self.a.connect()) as db:
            page=db.execute("PRAGMA page_size").fetchone()[0]
            size=db.execute("PRAGMA page_count").fetchone()[0]*page
        import zlib
        cap=size+page+2*len(zlib.compress(self.other,6))+pack-1
        s=spool(self.other)
        with patch.object(v,"RESERVE",page):
            with self.assertRaises(v.Reject):self.run_spool(s,cap=cap)
        self.assertEqual(s.acks,[]);self.assertEqual(self.a.stats()["total"],1)
    def test_partial_ack_retry(self):
        s=spool(self.body,self.other,ack_deleted=1);out=self.run_spool(s)
        self.assertEqual(out["acknowledged"],1);self.assertEqual(self.a.stats()["total"],2)
        self.assertEqual(self.run_spool(spool(self.other))["results"],["duplicate"])
    def test_transport_not_local(self):
        with self.assertRaisesRegex(ValueError,"local spool"):self.run_spool(object())
if __name__=="__main__":unittest.main()
