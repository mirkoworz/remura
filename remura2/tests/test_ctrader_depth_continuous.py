import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock
from collectors.ctrader_depth_journal import Journal
from collectors.ctrader_depth_pilot import Pilot
class Continuous(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.j=Journal(Path(self.tmp.name)/"depth.sqlite",floor=0)
        self.q=Mock();self.q.reserve.return_value="granted";self.clock=Mock(return_value=100);self.wall=Mock(return_value=1000)
        self.p=Pilot(self.j,self.q,1,2,0,continuous=True,clock=self.clock,wall=self.wall);self.sock=Mock()
    def ack(self):
        self.p.start(self.sock)
        self.p.handle({"payloadType":2157,"clientMsgId":self.p.sub,"payload":{"ctidTraderAccountId":1}},1000)
    def test_no_time_limit(self):
        self.ack();self.clock.return_value=1000;self.p.poll(self.sock)
        self.assertEqual(self.p.state,"active");self.assertIsNone(self.p.end_at)
        self.assertTrue(self.p.status()["subscribe_ack"])
    def test_storage_stops_only_depth_even_idle(self):
        self.ack();self.j.cap=1;self.clock.return_value=106;self.p.poll(self.sock)
        self.assertEqual(self.p.state,"unsubscribing");self.assertFalse(self.p.handle({"payloadType":2131},1000))
        self.p.handle({"payloadType":2159,"clientMsgId":self.p.unsub,"payload":{"ctidTraderAccountId":1}},1000)
        self.assertTrue(self.p.status()["unsubscribe_ack"]);self.assertEqual(self.p.state,"done")
    def test_socket_close_preserves_truth(self):
        self.ack();self.p.close()
        self.assertEqual(self.p.state,"done");self.assertFalse(self.p.status()["unsubscribe_ack"])
    def test_history_passthrough(self):
        self.ack();self.assertFalse(self.p.handle({"payloadType":2138},1000))
        self.assertFalse(self.p.handle({"payloadType":2146},1000))
    def test_status_omits_prices(self):
        self.ack();self.assertNotIn("bid",self.p.status());self.assertNotIn("ask",self.p.status())
    def test_invalid_mode(self):
        with self.assertRaises(ValueError):Pilot(self.j,self.q,1,2,1,continuous=True)
