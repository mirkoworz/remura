from datetime import date
import unittest
from contextlib import closing
from engine import tv_science_v3_compact_rotation as r
from engine import tv_science_v3_compact_reader as b
from engine import tv_science_v3_archive_index as i
from engine import tv_science_v3_archive_cache as cache
from engine import tv_science_v3_partitions as p
from test_tradingview_science_v3 import fixture,raw,T
from test_tv_science_v3_rotation_rehearsal import DAY,TODAY,sha

class ReaderTest(unittest.TestCase):
    def setUp(self):
        ctx=r.sandbox();self.a=ctx.__enter__();self.addCleanup(ctx.__exit__,None,None,None)
        self.body=raw(fixture());self.receipt=p.bounds(DAY)[0]+1
        self.a.accept_many([(self.body,self.receipt)])
    def rotate(self):return self.a.rotate(DAY,today=TODAY)
    def test_hot_cold_query_and_payload(self):
        with b.index(self.a.path,floor=0) as (c,info):
            old=i.query(c,symbol="FX:EURUSD",start_ms=T-1,end_ms=T+1)["rows"][0]
        self.rotate()
        with b.index(self.a.path,floor=0) as (c,info):
            new=i.query(c,symbol="FX:EURUSD",start_ms=T-1,end_ms=T+1)["rows"][0]
            self.assertEqual(i.report(c,info)["unique_packets"],1)
            self.assertEqual(info["live_rows"],0)
        self.assertNotEqual(old.pop("source"),new.pop("source"))
        self.assertEqual(old,new)
        self.assertEqual(b.raw_for(self.a.path,sha(self.body))[1],self.body)
    def test_conflict_after_pack(self):
        self.rotate()
        x=fixture();x["configuration"]["lookback"]=31
        other=raw(x);self.a.accept_many([(other,self.receipt+1)])
        with b.index(self.a.path,floor=0) as (c,info):
            out=i.report(c,info)
            self.assertEqual((out["unique_packets"],out["conflicting_events"],out["markets"][0]["conflicting_packets"]),(2,1,2))
        self.assertEqual(b.raw_for(self.a.path,sha(self.body))[0][11],1)
    def test_unreferenced_pack_never_visible(self):
        def stop():raise RuntimeError("stop")
        with self.assertRaises(RuntimeError):self.a.rotate(DAY,today=TODAY,before_switch=stop)
        with b.index(self.a.path,floor=0) as (c,info):
            self.assertEqual((info["live_rows"],info["compact_pack_rows_verified"],i.report(c,info)["unique_packets"]),(1,0,1))
    def test_referenced_pack_missing_or_corrupt(self):
        self.rotate()
        folder=next(self.a.parts.iterdir());data=folder/"blocks.bin"
        with data.open("r+b") as f:
            byte=f.read(1);f.seek(0);f.write(bytes([byte[0]^1]))
        with self.assertRaises(ValueError):
            with b.index(self.a.path,floor=0):pass
        data.unlink()
        with self.assertRaises(ValueError):b.raw_for(self.a.path,sha(self.body))
    def test_legacy_cache_rejects_rehearsal_schema(self):
        self.rotate()
        legacy=self.a.root/"legacy-parts";legacy.mkdir()
        with self.assertRaisesRegex(ValueError,"expected real archive"):
            cache.refresh(self.a.path,legacy,floor=0)
if __name__=="__main__":unittest.main()
