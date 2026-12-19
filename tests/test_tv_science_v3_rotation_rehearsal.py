"""Synthetic isolated tests of cold pointer switching and ACK durability."""
from datetime import datetime,timezone,date
import hashlib
from pathlib import Path
import sqlite3
import unittest
from contextlib import closing
from collectors import tradingview_science_v3_production_pull as pull
from engine import tv_science_v3_rotation_rehearsal as r
from test_tradingview_science_v3 import fixture,raw,T

DAY=datetime.fromtimestamp(T/1000,timezone.utc).date().isoformat()
TODAY=date(2026,12,31)
def sha(b):return hashlib.sha256(b).hexdigest()

class FakeTransport:
    def __init__(self,a,bodies,fail=False):
        self.a=a;self.bodies=bodies;self.fail=fail;self.acks=[]
    def pull(self):
        return {"mode":"PRODUCTION_INTERCLASS","packets":[dict(sha=sha(b),received_ms=T+1000,body=b.decode(),raw_bytes=len(b)) for b in self.bodies]}
    def ack(self,digests):
        for d in digests:self.a.get(d)
        if self.fail:raise RuntimeError("simulated ACK loss")
        self.acks.extend(digests)
        return {"status":"acknowledged","deleted":len(digests)}

class RotationTests(unittest.TestCase):
    def setUp(self):
        self.ctx=r.sandbox();self.a=self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__,None,None,None)
        self.body=raw(fixture())
        self.receipt=(T+1000)*1000
    def add(self,b=None):
        return self.a.accept_many([(b or self.body,self.receipt)])
    def rotate(self,**kw):
        return self.a.rotate(DAY,today=TODAY,**kw)
    def test_move_read_retry_and_conflict(self):
        self.add();self.assertEqual(self.rotate(),1)
        self.assertEqual(self.rotate(),0)
        self.assertEqual(self.a.get(sha(self.body)),self.body)
        self.assertEqual(self.add(),["duplicate"])
        x=fixture();x["configuration"]["lookback"]=31
        other=raw(x)
        self.assertEqual(self.add(other),["archived_conflict"])
        self.assertEqual(self.a.stats(),dict(total=2,hot=1,cold=1,conflicts=2))
        self.assertEqual(self.rotate(),1)
        self.assertEqual(self.a.get(sha(other)),other)
        self.a.compact()
        self.assertEqual(self.a.get(sha(self.body)),self.body)
    def test_failure_after_publish_and_during_switch(self):
        self.add()
        def fail():raise RuntimeError("injected crash boundary")
        for key in ("before_switch","inside_switch"):
            with self.assertRaises(RuntimeError):self.rotate(**{key:fail})
            self.assertEqual(self.a.stats()["hot"],1)
            self.assertEqual(self.a.get(sha(self.body)),self.body)
        self.assertEqual(self.rotate(),1)
        self.assertEqual(len(list(self.a.parts.iterdir())),1)
    def test_late_arrival_between_copy_and_switch(self):
        self.add()
        x=fixture();x["configuration"]["lookback"]=31
        other=raw(x)
        self.assertEqual(self.rotate(before_switch=lambda:self.add(other)),1)
        self.assertEqual(self.a.stats(),dict(total=2,hot=1,cold=1,conflicts=2))
        self.assertEqual(self.rotate(),1)
        self.assertEqual(self.a.stats()["cold"],2)
    def test_ack_loss_then_cold_retry(self):
        with self.assertRaises(RuntimeError):pull.sync_once(self.a,FakeTransport(self.a,[self.body],True))
        self.rotate()
        fake=FakeTransport(self.a,[self.body])
        result=pull.sync_once(self.a,fake)
        self.assertEqual(result["results"],["duplicate"])
        self.assertEqual(fake.acks,[sha(self.body)])
        self.assertEqual(self.a.stats()["total"],1)
    def test_cold_missing_prevents_batch_ack_and_rolls_back(self):
        self.add();self.rotate()
        folder=next(self.a.parts.iterdir())
        (folder/"packets.sqlite").rename(folder/"hidden.sqlite")
        other=raw(fixture("FX:GBPUSD"))
        fake=FakeTransport(self.a,[other,self.body])
        with self.assertRaises(sqlite3.OperationalError):pull.sync_once(self.a,fake)
        self.assertEqual(fake.acks,[])
        self.assertEqual(self.a.stats()["total"],1)
    def test_cold_corrupt_prevents_ack(self):
        self.add();self.rotate()
        folder=next(self.a.parts.iterdir())
        with closing(sqlite3.connect(folder/"packets.sqlite")) as c,c:
            c.execute("UPDATE packets SET compressed=?",(b"bad",))
        fake=FakeTransport(self.a,[self.body])
        with self.assertRaises((ValueError,RuntimeError,r.zlib.error)):pull.sync_once(self.a,fake)
        self.assertEqual(fake.acks,[])
    def test_open_day_rejected(self):
        self.add()
        with self.assertRaises(ValueError):self.a.rotate(DAY,today=date.fromisoformat(DAY))
        self.assertEqual(self.a.stats()["hot"],1)
