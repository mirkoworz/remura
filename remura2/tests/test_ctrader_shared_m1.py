import unittest,tempfile,json
from pathlib import Path
from unittest.mock import Mock,patch
from engine.storage import Store
from collectors.ctrader_shared_m1 import SharedM1,enqueue,cancel,status
A=1797292800000;B=A+60000
class Shared(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Store(Path(self.tmp.name)/"test.sqlite");self.s.init()
        self.q=Mock();self.q.reserve.return_value="granted";self.clock=Mock(return_value=100)
        self.h=SharedM1(self.s,self.q,1,2,clock=self.clock);self.sock=Mock()
    def send(self):
        i=enqueue(self.s,A,B);self.h.poll(self.sock);return i
    def test_one_request_and_spot_passthrough(self):
        i=self.send()
        self.assertEqual(json.loads(self.sock.sendall.call_args.args[0])["clientMsgId"],i)
        self.assertFalse(self.h.handle({"payloadType":2131}))
        self.h.poll(self.sock);self.assertEqual(self.sock.sendall.call_count,1)
    def test_done(self):
        i=self.send()
        with patch("collectors.ctrader_shared_m1.persist",return_value={"new":0}):
            self.assertTrue(self.h.handle({"payloadType":2138,"clientMsgId":i,"payload":{"ctidTraderAccountId":1,"symbolId":2,"period":1,"trendbar":[],"hasMore":False}}))
        self.assertEqual(status(self.s)[0][3],"done")
    def test_uncertain_timeout(self):
        i=self.send();self.clock.return_value=109;self.h.poll(self.sock)
        self.assertEqual(status(self.s)[0][3],"uncertain");self.assertTrue(self.h.handle({"payloadType":2138,"clientMsgId":i}))
    def test_disconnect(self):
        self.send();self.h.close();self.assertEqual(status(self.s)[0][3],"uncertain")
    def test_recovery(self):
        self.send();SharedM1(self.s,self.q,1,2,clock=self.clock)
        self.assertEqual(status(self.s)[0][3],"uncertain")
    def test_quota(self):
        self.q.reserve.return_value="denied";self.send();self.sock.sendall.assert_not_called()
        self.assertEqual(status(self.s)[0][3],"failed")
    def test_correlated_error(self):
        i=self.send();self.assertTrue(self.h.handle({"payloadType":2142,"clientMsgId":i}))
        self.assertEqual(status(self.s)[0][3],"failed")
    def test_unrelated_error(self):
        self.send();self.assertFalse(self.h.handle({"payloadType":2142,"clientMsgId":"other"}))
    def test_cancel_and_dedup(self):
        i=enqueue(self.s,A,B);self.assertEqual(i,enqueue(self.s,A,B))
        self.assertTrue(cancel(self.s,i));self.h.poll(self.sock);self.sock.sendall.assert_not_called()
    def test_truncated(self):
        i=self.send()
        self.h.handle({"payloadType":2138,"clientMsgId":i,"payload":{"ctidTraderAccountId":1,"period":1,"hasMore":True}})
        self.assertEqual(status(self.s)[0][4],"truncated_split_manually")
