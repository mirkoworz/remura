from datetime import datetime,timezone
from contextlib import closing
import json,unittest,zlib
from engine import tv_science_v3_compact_rotation as r
from engine import tv_science_v3_compact_projection as w
from engine import tv_science_v3_partitions as p
from test_tradingview_science_v3 import fixture,raw,T
from test_tv_science_v3_rotation_rehearsal import DAY,TODAY

class ProjectionTests(unittest.TestCase):
    def setUp(self):
        ctx=r.sandbox();self.a=ctx.__enter__();self.addCleanup(ctx.__exit__,None,None,None)
        self.body=raw(fixture());self.receipt=p.bounds(DAY)[0]+1
        self.a.accept_many([(self.body,self.receipt)])
        self.now=datetime.combine(TODAY,datetime.min.time(),timezone.utc)
    def publish(self):return w.publish(self.a,floor=0,now=self.now)
    def rotate(self):return self.a.rotate(DAY,today=TODAY)
    def test_hot_to_cold(self):
        hot=self.publish();self.rotate();cold=self.publish()
        self.assertEqual(hot["tv"]["rows"],cold["tv"]["rows"])
        self.assertEqual(hot["tv"]["daily"],cold["tv"]["daily"])
        self.assertEqual(cold["counts"],dict(logical=1,hot=0,cold=1))
        self.assertNotEqual(hot["pack_generation"],cold["pack_generation"])
        self.assertEqual(cold["compact_manifest"]["rows"][0]["created"],None)
        self.assertNotIn("tvPartitions",cold)
    def test_stable_and_late(self):
        self.rotate();before=self.publish();again=self.publish()
        self.assertEqual(before["snapshot_id"],again["snapshot_id"])
        self.a.accept_many([(raw(fixture("FX:GBPUSD")),self.receipt+1)])
        late=self.publish()
        self.assertEqual(late["pack_generation"],before["pack_generation"])
        self.assertNotEqual(late["snapshot_id"],before["snapshot_id"])
        self.assertEqual(late["counts"]["logical"],2)
    def test_orphan(self):
        def fail():raise RuntimeError("before switch")
        with self.assertRaises(RuntimeError):self.a.rotate(DAY,today=TODAY,before_switch=fail)
        out=self.publish()
        self.assertEqual(out["counts"],dict(logical=1,hot=1,cold=0))
        self.assertEqual(out["compact_manifest"]["unreferenced_packs"],1)
        self.assertGreater(out["storage"]["cold_unreferenced"]["apparent_bytes"],0)
    def test_retired(self):
        self.rotate();self.publish()
        with closing(self.a.connect()) as db,db:
            db.execute("UPDATE packets SET compressed=?,cold_partition=NULL",(zlib.compress(self.body),))
        out=self.publish()
        self.assertEqual(out["compact_manifest"]["active_packs"],0)
        self.assertEqual(out["compact_manifest"]["unreferenced_packs"],1)
    def test_failure_retains_prior(self):
        self.rotate();self.publish();target=self.a.root/w.NAME;before=target.read_bytes()
        f=next(self.a.parts.iterdir())/"blocks.bin";data=f.read_bytes();f.write_bytes(bytes([data[0]^1])+data[1:])
        with self.assertRaises(ValueError):self.publish()
        self.assertEqual(target.read_bytes(),before)
    def test_pack_change_after_refresh(self):
        from unittest.mock import patch
        self.rotate();self.publish();target=self.a.root/w.NAME;before=target.read_bytes()
        original=w.g.refresh
        def damaged(*a,**kw):
            out=original(*a,**kw)
            f=next(self.a.parts.iterdir())/"blocks.bin";body=f.read_bytes();f.write_bytes(bytes([body[0]^1])+body[1:])
            return out
        with patch.object(w.g,"refresh",damaged):
            with self.assertRaisesRegex(ValueError,"changed after refresh"):self.publish()
        self.assertEqual(target.read_bytes(),before)
    def test_storage_and_privacy(self):
        self.rotate();out=self.publish()
        self.assertEqual(out["storage"]["scope_total"]["apparent_bytes"],sum(v["apparent_bytes"] for k,v in out["storage"].items() if k!="scope_total"))
        target=self.a.root/w.NAME
        self.assertEqual(target.stat().st_mode&0o777,0o600)
        self.assertEqual(json.loads(target.read_text()),out)
        self.assertNotIn("sha256",target.read_text())
        self.assertNotIn(str(self.a.path),target.read_text())
    def test_conflict(self):
        self.rotate();self.publish();x=fixture();x["configuration"]["lookback"]=31
        self.a.accept_many([(raw(x),self.receipt+1)])
        self.assertEqual(self.publish()["tv"]["rows"][0]["conflicts"],2)
    def test_wrong_ledger(self):
        with self.assertRaises(ValueError):w.publish(object(),floor=0,now=self.now)
if __name__=="__main__":unittest.main()
