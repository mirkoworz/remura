import unittest,tempfile,sqlite3
from pathlib import Path
from collectors.ctrader_depth_journal import Journal,Recorder,MAX_BATCH
from collectors.ctrader_depth import Quote
def event(i,side="bid",gone=()):
    return {"payloadType":2155,"payload":{"ctidTraderAccountId":1,"symbolId":2,"newQuotes":[{"id":str(i),side:110000 if side=="bid" else 110002,"size":str(2**64-1)}],"deletedQuotes":list(gone)}}
class DepthJournal(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.j=Journal(Path(self.tmp.name)/"depth.sqlite",floor=0);self.j.init()
    def rec(self):return Recorder(self.j,1,2,synthetic=True,started_us=100)
    def test_roundtrip(self):
        r=self.rec();r.record(event(2**64-1),101);r.record(event(2,"ask"),102);r.flush()
        self.assertEqual(self.j.replay(r.id,102,allow_synthetic=True)["bid"],[(110000,2**64-1)])
        self.assertEqual(self.j.replay(r.id,101,allow_synthetic=True)["state"],"one_sided")
    def test_synthetic_excluded(self):
        r=self.rec()
        with self.assertRaises(ValueError):self.j.replay(r.id,100)
    def test_atomic_gap(self):
        r=self.rec()
        with self.assertRaises(ValueError):self.j.append(r.id,[(1,101,(),()),(3,103,(),())])
        self.assertEqual(self.j.replay(r.id,103,allow_synthetic=True)["sequence"],0)
    def test_batch_and_end(self):
        r=self.rec()
        for i in range(1,MAX_BATCH+2):r.record(event(i),100+i)
        self.assertEqual(self.j.replay(r.id,100+MAX_BATCH+1,allow_synthetic=True)["sequence"],MAX_BATCH)
        r.close(ended_us=100+MAX_BATCH+1)
        self.assertEqual(self.j.replay(r.id,100+MAX_BATCH+1,allow_synthetic=True)["state"],"session_ended_complete")
    def test_invalid_end(self):
        r=self.rec();r.record(event(1),101)
        with self.assertRaises(ValueError):r.close(ended_us=99)
    def test_cap(self):
        r=self.rec();self.j.cap=1;r.record(event(1),101)
        with self.assertRaises(RuntimeError):r.flush()
        self.assertEqual(self.j.replay(r.id,101,allow_synthetic=True)["sequence"],0)
    def test_receipt_reversal(self):
        r=self.rec();r.record(event(1),101)
        with self.assertRaises(ValueError):r.record(event(2),100)
    def test_private_mode(self):
        self.assertEqual(self.j.path.stat().st_mode&0o777,0o600)
    def test_session_isolation(self):
        a=self.rec();a.record(event(1),101);a.close(ended_us=102)
        b=self.rec();b.record(event(2,"ask"),101);b.flush()
        self.assertEqual(self.j.replay(b.id,102,allow_synthetic=True)["bid"],[])
    def test_no_write_replay(self):
        r=self.rec();r.record(event(1),101);r.flush()
        before=self.j.path.stat().st_mtime_ns
        self.j.replay(r.id,101,allow_synthetic=True)
        self.assertEqual(before,self.j.path.stat().st_mtime_ns)
