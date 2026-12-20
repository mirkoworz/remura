from contextlib import closing
import sqlite3,unittest,zlib
from engine import tv_science_v3_compact_rotation as r
from engine import tv_science_v3_compact_reader as b
from engine import tv_science_v3_compact_generation_cache as c
from engine import tv_science_v3_archive_index as i
from engine import tv_science_v3_partitions as p
from test_tradingview_science_v3 import fixture,raw,T
from test_tv_science_v3_rotation_rehearsal import DAY,TODAY,sha

class CacheTest(unittest.TestCase):
    def setUp(self):
        ctx=r.sandbox();self.a=ctx.__enter__();self.addCleanup(ctx.__exit__,None,None,None)
        self.body=raw(fixture());self.receipt=p.bounds(DAY)[0]+1
        self.a.accept_many([(self.body,self.receipt)])
        self.q=dict(symbol="FX:EURUSD",start_ms=T-1,end_ms=T+1)
    def refresh(self,**kw):return c.refresh(self.a.path,floor=0,query_args=self.q,**kw)
    def rotate(self):return self.a.rotate(DAY,today=TODAY)
    def state(self):
        with closing(sqlite3.connect(self.a.root/c.CACHE_NAME)) as db:
            return tuple(tuple(db.execute("SELECT * FROM "+t+" ORDER BY 1")) for t in ("state","generations","pack_meta","packets"))
    def test_hot_cold_and_reuse(self):
        hot=self.refresh();self.rotate();cold=self.refresh();again=self.refresh()
        self.assertTrue(cold["generation_changed"]);self.assertFalse(again["generation_changed"])
        self.assertEqual((cold["packed_rows_decoded"],again["packed_rows_decoded"],again["partitions_reused"]),(1,0,1))
        with b.index(self.a.path,floor=0) as (db,info):
            self.assertEqual(again["query"]["rows"],i.query(db,**self.q)["rows"])
        self.assertEqual(hot["query"]["rows"][0]["sha256"],cold["query"]["rows"][0]["sha256"])
    def test_rehydrate_and_retire(self):
        self.rotate();before=self.refresh()
        with closing(self.a.connect()) as db,db:
            db.execute("UPDATE packets SET compressed=?,cold_partition=NULL",(zlib.compress(self.body),))
        after=self.refresh()
        self.assertEqual((after["partitions_retired"],after["live_rows"],after["unique_packets"]),(1,1,1))
        self.assertNotEqual(before["generation"],after["generation"])
        self.assertEqual(self.state()[1:3],((),()))
    def test_conflict_after_cache_hit(self):
        self.rotate();self.refresh();x=fixture();x["configuration"]["lookback"]=31
        self.a.accept_many([(raw(x),self.receipt+1)])
        out=self.refresh()
        self.assertEqual((out["partitions_reused"],out["conflicting_events"],out["markets"][0]["conflicting_packets"]),(1,1,2))
    def test_corruption_rollback(self):
        self.rotate();self.refresh();old=self.state()
        f=next(self.a.parts.iterdir())/"blocks.bin"
        data=f.read_bytes();f.write_bytes(bytes([data[0]^1])+data[1:])
        with self.assertRaises(ValueError):self.refresh()
        self.assertEqual(old,self.state())
        f.write_bytes(data);self.assertEqual(self.refresh()["partitions_reused"],1)
    def test_missing_referenced_pack(self):
        self.rotate();self.refresh();old=self.state();f=next(self.a.parts.iterdir());f.rename(f.with_name("hidden"))
        with self.assertRaises(ValueError):self.refresh()
        self.assertEqual(old,self.state())
    def test_disappearing_identity(self):
        self.refresh();old=self.state()
        with closing(self.a.connect()) as db,db:db.execute("DELETE FROM packets")
        with self.assertRaisesRegex(ValueError,"disappeared"):self.refresh()
        self.assertEqual(old,self.state())
    def test_tampered_cached_meta(self):
        self.rotate();self.refresh()
        with closing(sqlite3.connect(self.a.root/c.CACHE_NAME)) as db,db:
            db.execute("UPDATE pack_meta SET meta=replace(meta,'FX:EURUSD','FX:OTHER')")
        with self.assertRaises(ValueError):self.refresh()
        self.assertEqual(self.refresh(full_audit=True)["unique_packets"],1)
    def test_query_failure_rolls_back(self):
        self.refresh();old=self.state();self.rotate()
        with self.assertRaises(ValueError):c.refresh(self.a.path,floor=0,query_args=dict(self.q,limit=0))
        self.assertEqual(old,self.state())
    def test_generation_extended_by_late_pack(self):
        self.rotate();first=self.refresh()
        x=fixture();x["configuration"]["lookback"]=31;self.a.accept_many([(raw(x),self.receipt+1)])
        self.rotate();both=self.refresh()
        self.assertEqual((both["partitions_verified"],both["partitions_reused"],both["unique_packets"]),(1,1,2))
        self.assertNotEqual(both["generation"],first["generation"])
    def test_replace_generation(self):
        self.rotate();before=self.refresh();original=next(self.a.parts.iterdir())
        x=fixture();x["configuration"]["lookback"]=31
        self.a.accept_many([(raw(x),self.receipt+1)])
        with closing(self.a.connect()) as db,db:
            db.execute("UPDATE packets SET compressed=?,cold_partition=NULL WHERE sha256=?",(zlib.compress(self.body),sha(self.body)))
        self.rotate();original.rename(original.with_name("retired"))
        after=self.refresh()
        self.assertEqual((after["partitions_retired"],after["partitions_verified"],after["unique_packets"],after["live_rows"]),(1,1,2,0))
        self.assertNotEqual(before["generation"],after["generation"])
        with b.index(self.a.path,floor=0) as (db,info):
            self.assertEqual(after["query"]["rows"],i.query(db,**self.q)["rows"])
if __name__=="__main__":unittest.main()
