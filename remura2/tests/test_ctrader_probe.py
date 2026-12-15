import unittest,json,time
from collectors.ctrader_probe import frame,JsonStream,ProbeError,summarize_accounts,decode_spot,REQUESTS,MAX_FRAME
class Socket:
    def __init__(self,data):self.data=data
    def settimeout(self,t):pass
    def recv(self,n):
        n=min(n,2);v,self.data=self.data[:n],self.data[n:];return v
class TestCTrader(unittest.TestCase):
    def test_fragmented_frame(self):
        m={"payloadType":2101,"payload":{}}
        self.assertEqual(JsonStream(Socket(frame(m))).receive(time.monotonic()+2),m)
    def test_oversize(self):
        class BigSocket(Socket):
            def recv(self,n):return b'{"a":"'+b"x"*MAX_FRAME
        with self.assertRaisesRegex(ProbeError,"response_too_large"):JsonStream(BigSocket(b"")).receive(time.monotonic()+2)
    def test_eof(self):
        with self.assertRaises(ConnectionError):JsonStream(Socket(b"")).receive(time.monotonic()+2)
    def test_accounts_only(self):
        d=summarize_accounts({"permissionScope":0,"ctidTraderAccount":[{"ctidTraderAccountId":"1","brokerTitleShort":"Example A"},{"ctidTraderAccountId":2,"isLive":True,"brokerTitleShort":"Example B"}],"accessToken":"fake"})
        self.assertEqual(d["count"],2)
        self.assertEqual(d["accounts"][1]["environment"],"live")
        self.assertNotIn("accessToken",json.dumps(d))
        self.assertNotIn("ctidTraderAccountId",json.dumps(d))
    def test_trade_scope(self):
        with self.assertRaisesRegex(ProbeError,"view_scope_not_confirmed"):summarize_accounts({"permissionScope":1})
    def test_missing_scope(self):
        with self.assertRaisesRegex(ProbeError,"view_scope_missing"):summarize_accounts({})
    def test_bid_ask(self):
        d=decode_spot({"symbolId":1,"bid":123456,"ask":123467})
        self.assertEqual((d["bid"],d["ask"]),("1.23456","1.23467"))
    def test_partial(self):
        self.assertIsNone(decode_spot({"symbolId":1,"bid":123456})["ask"])
    def test_crossed(self):
        with self.assertRaises(ValueError):decode_spot({"symbolId":1,"bid":123456,"ask":123455})
    def test_no_order_types(self):self.assertEqual(set(REQUESTS),{2100,2149})
    def test_coalesced_messages(self):
        a={"payloadType":2101,"payload":{}}
        b={"payloadType":2150,"payload":{"name":"è"}}
        class Combined(Socket):
            def recv(self,n):
                v,self.data=self.data,b""
                return v
        stream=JsonStream(Combined(frame(a).rstrip()+frame(b).rstrip()))
        self.assertEqual(stream.receive(time.monotonic()+2),a)
        self.assertEqual(stream.receive(time.monotonic()+2),b)
    def test_fragmented_unicode(self):
        m={"payloadType":2150,"payload":{"name":"èuro"}}
        stream=JsonStream(Socket(json.dumps(m,ensure_ascii=False).encode()))
        self.assertEqual(stream.receive(time.monotonic()+2),m)
    def test_no_binary_prefix(self):
        self.assertTrue(frame({"payloadType":2100}).startswith(b"{"))
    def test_non_object(self):
        with self.assertRaisesRegex(ProbeError,"invalid_json_envelope"):JsonStream(Socket(b"[]")).receive(time.monotonic()+2)
