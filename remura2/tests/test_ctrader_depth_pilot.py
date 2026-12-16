import tempfile,unittest,json
from pathlib import Path
from unittest.mock import Mock
from collectors.ctrader_depth_journal import Journal
from collectors.ctrader_depth_pilot import Pilot
class DepthPilot(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.j=Journal(Path(self.tmp.name)/"depth.sqlite",floor=0)
        self.q=Mock();self.q.reserve.return_value="granted";self.clock=Mock(return_value=100);self.wall=Mock(return_value=1000)
        self.p=Pilot(self.j,self.q,1,2,5,clock=self.clock,wall=self.wall);self.sock=Mock()
    def ack(self):
        self.p.start(self.sock)
        self.p.handle({"payloadType":2157,"clientMsgId":self.p.sub,"payload":{"ctidTraderAccountId":1}},1000)
    def event(self):
        return {"payloadType":2155,"payload":{"ctidTraderAccountId":1,"symbolId":2,"newQuotes":[{"id":1,"bid":110000,"size":100}]}}
    def test_roundtrip(self):
        self.ack();self.p.handle(self.event(),1000);self.clock.return_value=102;self.p.poll(self.sock)
        self.assertEqual(self.j.replay(self.p.rec.id,1000)["sequence"],1)
        self.clock.return_value=106;self.p.poll(self.sock);self.assertEqual(self.p.state,"unsubscribing")
        self.p.handle({"payloadType":2159,"clientMsgId":self.p.unsub,"payload":{"ctidTraderAccountId":1}},1000)
        self.assertEqual(self.p.state,"done")
        self.assertEqual([json.loads(x.args[0])["payloadType"] for x in self.sock.sendall.call_args_list],[2156,2158])
        self.assertEqual(self.q.reserve.call_args.kwargs["units"],2)
    def test_no_quota(self):
        self.q.reserve.return_value="denied";self.p.start(self.sock);self.sock.sendall.assert_not_called();self.assertEqual(self.p.state,"done")
    def test_early_event(self):
        self.p.start(self.sock);self.p.handle(self.event(),1000);self.p.close()
        self.assertEqual(self.j.replay(self.p.rec.id,1000)["sequence"],1)
    def test_bad_event_isolated(self):
        self.ack();self.p.handle({"payloadType":2155,"payload":{}},1000);self.assertEqual(self.p.state,"stopping");self.assertFalse(self.p.handle({"payloadType":2131},1000))
    def test_timeout_unsubscribes(self):
        self.p.start(self.sock);self.clock.return_value=109;self.p.poll(self.sock);self.assertEqual(self.p.state,"unsubscribing")
        self.clock.return_value=118;self.p.poll(self.sock);self.assertEqual(self.p.reason,"unsubscribe_unconfirmed")
    def test_unrelated_error(self):
        self.ack();self.assertFalse(self.p.handle({"payloadType":2142,"clientMsgId":"other"},1000))
    def test_rejected(self):
        self.p.start(self.sock);self.assertTrue(self.p.handle({"payloadType":2142,"clientMsgId":self.p.sub},1000));self.assertEqual(self.p.state,"stopping")
    def test_storage_error(self):
        self.ack();self.p.handle(self.event(),1000);self.j.cap=1;self.clock.return_value=102;self.p.poll(self.sock);self.assertEqual(self.p.state,"unsubscribing")
    def test_abandoned(self):
        self.p.start(self.sock);Pilot(self.j,self.q,1,2,5,clock=self.clock,wall=self.wall)
        with self.j.connect(readonly=True) as c:self.assertEqual(c.execute("select state,ended_us from sessions").fetchone(),("interrupted",None))
    def test_uncorrelated_ack(self):
        self.p.start(self.sock);self.p.handle({"payloadType":2157,"clientMsgId":"other","payload":{"ctidTraderAccountId":1}},1000);self.assertEqual(self.p.state,"subscribing")
