import unittest,time
from collectors.ctrader_spot_probe import select_account,select_symbol,sample,ProbeError
class FakeStream:
    def __init__(self,messages):self.messages=iter(messages)
    def receive(self,deadline):
        try:return next(self.messages)
        except StopIteration:raise TimeoutError()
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
        out=sample(None,FakeStream([m(2,9,bid=100),m(1,9,bid=123456,timestamp=1234),m(1,9,ask=123457)]),1,9)
        self.assertEqual(out,{"events":2,"bid_events":1,"ask_events":1,"timestamp_events":1})
    def test_invalidation(self):
        with self.assertRaises(ProbeError):sample(None,FakeStream([{"payloadType":2147}]),1,9)
