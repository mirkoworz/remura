import unittest,tempfile,json
from pathlib import Path
from unittest.mock import Mock,patch
from engine.storage import Store
from collectors.ctrader_shared_ticks import SharedTicks,SharedHistory,enqueue,status,cancel,split
from collectors.ctrader_shared_m1 import enqueue as m1_enqueue
A=1797292800000;B=A+59999
class Ticks(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Store(Path(self.tmp.name)/"test.sqlite");self.s.init()
        self.q=Mock();self.q.reserve.return_value="granted";self.clock=Mock(return_value=100)
        self.h=SharedTicks(self.s,self.q,1,2,clock=self.clock);self.sock=Mock()
    def send(self):
        i=enqueue(self.s,A,B);self.h.poll(self.sock);return i
    def reply(self,more=False):
        msg=self.h.pending['msg']
        return self.h.handle({"payloadType":2146,"clientMsgId":msg,"payload":{"ctidTraderAccountId":1,"hasMore":more,"tickData":[{"timestamp":B,"tick":110000},{"timestamp":0,"tick":1}]}})
    def test_pair_atomic(self):
        self.send();self.assertTrue(self.reply())
        with self.s.connect() as c:self.assertEqual(c.execute("select count(*) from ctrader_history_pages").fetchone()[0],0)
        self.clock.return_value=101;self.h.poll(self.sock);self.reply()
        self.assertEqual(status(self.s)[0][3],"done")
        with self.s.connect() as c:self.assertEqual(c.execute("select count(*) from ctrader_history_ticks").fetchone()[0],4)
        self.assertEqual(self.q.reserve.call_count,1)
    def test_truncation(self):
        self.send();self.reply(True)
        r=status(self.s)[0];self.assertEqual(r[3],"failed");self.assertEqual(json.loads(r[4])["split_windows"],split(A,B))
        with self.s.connect() as c:self.assertEqual(c.execute("select count(*) from ctrader_history_pages").fetchone()[0],0)
    def test_ask_truncation_no_partial(self):
        self.send();self.reply();self.clock.return_value=101;self.h.poll(self.sock);self.reply(True)
        with self.s.connect() as c:self.assertEqual(c.execute("select count(*) from ctrader_history_pages").fetchone()[0],0)
    def test_timeout(self):
        self.send();self.clock.return_value=109;self.h.poll(self.sock);self.assertEqual(status(self.s)[0][3],"uncertain")
    def test_disconnect_between_sides(self):
        self.send();self.reply();self.h.close();self.assertEqual(status(self.s)[0][3],"uncertain")
    def test_denial(self):
        self.q.reserve.return_value="denied";self.send();self.sock.sendall.assert_not_called()
    def test_cancel_overlap(self):
        i=enqueue(self.s,A,B);self.assertEqual(i,enqueue(self.s,A,B))
        with self.assertRaises(ValueError):enqueue(self.s,A+1,B+1)
        self.assertTrue(cancel(self.s,i));self.h.poll(self.sock);self.sock.sendall.assert_not_called()
    def test_split_boundaries(self):
        self.assertEqual(split(1,2),[[1,1],[2,2]]);self.assertEqual(split(1,1),[])
    def test_spot_passthrough(self):
        self.send();self.assertFalse(self.h.handle({"payloadType":2131}))
    def test_arbitration(self):
        h=SharedHistory(self.s,self.q,1,2);m1_enqueue(self.s,A,A+60000);enqueue(self.s,A,B)
        h.poll(self.sock);h.poll(self.sock);self.assertEqual(self.sock.sendall.call_count,1)
        self.assertTrue(h.m1.pending);self.assertIsNone(h.ticks.pending)
        h.close()
