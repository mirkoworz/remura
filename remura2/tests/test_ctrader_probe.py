import unittest,json,struct,time
from collectors.ctrader_probe import frame,receive,summarize_accounts,decode_spot,REQUESTS
class Socket:
    def __init__(self,data):self.data=data
    def settimeout(self,t):pass
    def recv(self,n):
        n=min(n,2);v,self.data=self.data[:n],self.data[n:];return v
class TestCTrader(unittest.TestCase):
    def test_fragmented_frame(self):
        m={"payloadType":2101,"payload":{}}
        self.assertEqual(receive(Socket(frame(m)),time.monotonic()+2),m)
    def test_oversize(self):
        with self.assertRaises(ValueError):receive(Socket(struct.pack("!I",999999999)),time.monotonic()+2)
    def test_eof(self):
        with self.assertRaises(ConnectionError):receive(Socket(b""),time.monotonic()+2)
    def test_accounts_only(self):
        d=summarize_accounts({"permissionScope":0,"ctidTraderAccount":[{"ctidTraderAccountId":"1","brokerTitleShort":"Example A"},{"ctidTraderAccountId":2,"isLive":True,"brokerTitleShort":"Example B"}],"accessToken":"fake"})
        self.assertEqual(d["count"],2)
        self.assertEqual(d["accounts"][1]["environment"],"live")
        self.assertNotIn("accessToken",json.dumps(d))
        self.assertNotIn("ctidTraderAccountId",json.dumps(d))
    def test_trade_scope(self):
        with self.assertRaises(ValueError):summarize_accounts({"permissionScope":1})
    def test_missing_scope(self):
        with self.assertRaises(ValueError):summarize_accounts({})
    def test_bid_ask(self):
        d=decode_spot({"symbolId":1,"bid":123456,"ask":123467})
        self.assertEqual((d["bid"],d["ask"]),("1.23456","1.23467"))
    def test_partial(self):
        self.assertIsNone(decode_spot({"symbolId":1,"bid":123456})["ask"])
    def test_crossed(self):
        with self.assertRaises(ValueError):decode_spot({"symbolId":1,"bid":123456,"ask":123455})
    def test_no_order_types(self):self.assertEqual(set(REQUESTS),{2100,2149})
