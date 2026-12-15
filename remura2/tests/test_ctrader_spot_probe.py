import unittest,time
from collectors.ctrader_spot_probe import select_account,select_symbol,sample,market_request,ProbeError
class FakeStream:
    def __init__(self,messages,clock=None):self.messages=iter(messages);self.clock=clock
    def receive(self,deadline):
        try:return next(self.messages)
        except StopIteration:
            if self.clock is not None:self.clock.t=deadline
            raise TimeoutError()
class FakeClock:
    def __init__(self):self.t=0
    def __call__(self):return self.t
class FakeSocket:
    def __init__(self):self.sent=[]
    def settimeout(self,t):pass
    def sendall(self,b):self.sent.append(b)
class TestSpotProbe(unittest.TestCase):
    def account(self,broker="FP Trading",live=True,scope=0):
        return {"permissionScope":scope,"ctidTraderAccount":[{"ctidTraderAccountId":"1","brokerTitleShort":broker,"isLive":live}]}
    def test_select_live(self):self.assertEqual(select_account(self.account()),1)
    def test_demo_rejected(self):
        with self.assertRaises(ProbeError):select_account(self.account(live=False))
    def test_other_broker(self):
        with self.assertRaises(ProbeError):select_account(self.account(broker="Instant Funding"))
    def test_trade_scope(self):
        with self.assertRaises(ProbeError):select_account(self.account(scope=1))
    def test_symbol(self):
        self.assertEqual(select_symbol({"ctidTraderAccountId":1,"symbol":[{"symbolName":"EURUSD","symbolId":"9","enabled":True}]},1),9)
    def test_wrong_account(self):
        with self.assertRaises(ProbeError):select_symbol({"ctidTraderAccountId":2,"symbol":[]},1)
    def test_sample(self):
        m=lambda aid,sid,**p:{"payloadType":2131,"payload":{"ctidTraderAccountId":aid,"symbolId":sid,**p}}
        clock=FakeClock()
        out=sample(FakeSocket(),FakeStream([m(2,9,bid=100),m(1,9,bid=123456,timestamp=1234),m(1,9,ask=123457)],clock),1,9,duration=6,clock=clock)
        self.assertEqual(out,{"events":2,"bid_events":1,"ask_events":1,"timestamp_events":1,"early_events":0,"post_ack_events":2,"heartbeats_sent":0})
    def test_invalidation(self):
        with self.assertRaises(ProbeError):sample(None,FakeStream([{"payloadType":2147}]),1,9)
    def test_early_events_retained(self):
        clock=FakeClock()
        m={"payloadType":2131,"payload":{"ctidTraderAccountId":1,"symbolId":9,"ask":123457}}
        out=sample(FakeSocket(),FakeStream([],clock),1,9,early=[m],duration=1,clock=clock)
        self.assertEqual((out["ask_events"],out["early_events"],out["post_ack_events"]),(1,1,0))
    def test_heartbeat(self):
        import json
        clock=FakeClock();sock=FakeSocket()
        out=sample(sock,FakeStream([],clock),1,9,duration=45,clock=clock)
        self.assertEqual(out["heartbeats_sent"],5)
        self.assertTrue(all(json.loads(b)["payloadType"]==51 for b in sock.sent))
    def test_capture_before_ack(self):
        import json
        sock=FakeSocket()
        early=[]
        event={"payloadType":2131,"payload":{"ctidTraderAccountId":1,"symbolId":9,"bid":123456}}
        class Stream:
            def __init__(self):self.first=True
            def receive(self,deadline):
                if self.first:self.first=False;return event
                return {"payloadType":2128,"clientMsgId":json.loads(sock.sent[-1])["clientMsgId"],"payload":{"ctidTraderAccountId":1}}
        self.assertEqual(market_request(sock,Stream(),2127,{"ctidTraderAccountId":1,"symbolId":[9]},early),{"ctidTraderAccountId":1})
        self.assertEqual(early,[event])
