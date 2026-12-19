"""Isolated compact rotation, ACK and legacy-shape restore tests."""
from datetime import date
import unittest
from contextlib import closing
from collectors import tradingview_science_v3 as v
from collectors import tradingview_science_v3_production_pull as pull
from engine import tv_science_v3_partitions as p
from engine import tv_science_v3_compact_rotation as r
from test_tradingview_science_v3 import fixture,raw,T
from test_tv_science_v3_rotation_rehearsal import FakeTransport,DAY,TODAY,sha

class CompactRotationTests(unittest.TestCase):
    def setUp(self):
        self.ctx=r.sandbox();self.a=self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__,None,None,None)
        self.body=raw(fixture());self.receipt=(T+1000)*1000
    def add(self,b=None):
        return self.a.accept_many([(b or self.body,self.receipt)])
    def rotate(self,**kw):
        return self.a.rotate(DAY,today=TODAY,**kw)
    def test_restore_with_conflict_and_hot(self):
        self.add();self.rotate()
        x=fixture();x["configuration"]["lookback"]=31
        other=raw(x);self.add(other)
        self.assertEqual(self.a.stats(),dict(total=2,hot=1,cold=1,conflicts=2))
        path=self.a.restore_all()
        self.assertEqual(v.Archive(path,synthetic=True,floor=0).accept(self.body,self.receipt), "duplicate")
        with closing(p.opened(path)) as c,closing(self.a.connect()) as ledger:
            for row in c.execute(p.SELECT):
                expected=ledger.execute(r.FULL_SELECT+" WHERE sha256=?",(row[0],)).fetchone()
                self.assertEqual(row[:13],expected[:13])
                self.assertEqual(v.restore(row[13],row[12],row[0]),self.a.get(row[0]))
            self.assertEqual(c.execute("select sum(identity_conflict) from packets").fetchone()[0],2)
        with self.assertRaises(FileExistsError):self.a.restore_all()
    def test_retry_after_ack_loss(self):
        with self.assertRaises(RuntimeError):pull.sync_once(self.a,FakeTransport(self.a,[self.body],True))
        self.assertEqual(self.rotate(),1)
        fake=FakeTransport(self.a,[self.body])
        result=pull.sync_once(self.a,fake)
        self.assertEqual(result["results"],["duplicate"])
        self.assertEqual(fake.acks,[sha(self.body)])
        self.assertEqual(self.a.stats()["total"],1)
    def test_fail_boundaries_idempotence(self):
        self.add()
        def fail():raise RuntimeError("injected boundary")
        for hook in ("before_switch","inside_switch"):
            with self.assertRaises(RuntimeError):self.rotate(**{hook:fail})
            self.assertEqual(self.a.stats()["hot"],1)
        self.assertEqual(self.rotate(),1)
        self.assertEqual(self.rotate(),0)
        self.assertEqual(len(list(self.a.parts.iterdir())),1)
    def test_late_arrival(self):
        self.add()
        x=fixture();x["configuration"]["lookback"]=31
        other=raw(x)
        self.assertEqual(self.rotate(before_switch=lambda:self.add(other)),1)
        self.assertEqual(self.a.stats()["conflicts"],2)
        self.assertEqual(self.rotate(),1)
        self.assertEqual(self.a.stats()["cold"],2)
        path=self.a.restore_all()
        with closing(p.opened(path)) as c:self.assertEqual(c.execute("select count(*) from packets").fetchone()[0],2)
    def test_corrupt_pack_no_ack_or_restore(self):
        self.add();self.rotate()
        folder=next(self.a.parts.iterdir())
        with (folder/"blocks.bin").open("r+b") as f:
            first=f.read(1);f.seek(0);f.write(bytes([first[0]^1]))
        fake=FakeTransport(self.a,[raw(fixture("FX:GBPUSD")),self.body])
        with self.assertRaises((ValueError,r.zlib.error)):pull.sync_once(self.a,fake)
        self.assertEqual(fake.acks,[])
        self.assertEqual(self.a.stats()["total"],1)
        with self.assertRaises(ValueError):self.a.restore_all()
        self.assertFalse((self.a.root/"restored.sqlite").exists())
    def test_missing_pack_no_ack(self):
        self.add();self.rotate()
        folder=next(self.a.parts.iterdir())
        (folder/"blocks.bin").rename(folder/"hidden.bin")
        fake=FakeTransport(self.a,[self.body])
        with self.assertRaises(FileNotFoundError):pull.sync_once(self.a,fake)
        self.assertEqual(fake.acks,[])
    def test_open_day_rejected(self):
        self.add()
        with self.assertRaises(ValueError):self.a.rotate(DAY,today=date.fromisoformat(DAY))
        self.assertEqual(self.a.stats()["hot"],1)
