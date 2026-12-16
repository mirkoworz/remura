import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from collectors.ctrader_m1 import decode,persist,window,MINUTE,SOURCE,SERIES
from engine.storage import Store
A=1797343200000
B=A+2*MINUTE
class M1(unittest.TestCase):
    def bar(self,**kw):
        return {"utcTimestampInMinutes":A//MINUTE,"low":"110000","deltaOpen":"2","deltaHigh":"5","deltaClose":"3","volume":"20",**kw}
    def payload(self,rows,**kw):return {"ctidTraderAccountId":"1","symbolId":"2","period":1,"trendbar":rows,**kw}
    def dec(self,p):return decode(p,1,2,A,B,B+1000)
    def test_decode(self):
        bars,more=self.dec(self.payload([self.bar()],hasMore=False))
        self.assertEqual(bars[A]["ohlc"],["1.10002","1.10005","1.1","1.10003"])
        self.assertEqual(bars[A]["volume_kind"],"tick_count");self.assertIsNone(bars[A]["delta"])
    def test_zero_deltas(self):
        row=self.bar();del row["deltaOpen"]
        self.assertEqual(self.dec(self.payload([row]))[0][A]["ohlc"][0],"1.1")
    def test_identity(self):
        with self.assertRaises(ValueError):self.dec(self.payload([],symbolId=3))
    def test_truncation(self):
        with self.assertRaises(ValueError):self.dec(self.payload([],hasMore=True))
    def test_duplicate(self):
        with self.assertRaises(ValueError):self.dec(self.payload([self.bar(),self.bar()]))
    def test_outside(self):
        with self.assertRaises(ValueError):self.dec(self.payload([self.bar(utcTimestampInMinutes=B//MINUTE)]))
    def test_invalid_ohlc(self):
        with self.assertRaises(ValueError):self.dec(self.payload([self.bar(deltaHigh=1)]))
    def test_volume(self):
        with self.assertRaises(ValueError):self.dec(self.payload([self.bar(volume=-1)]))
    def test_closed(self):
        with self.assertRaises(ValueError):window(A,B,B-1)
    def test_empty(self):self.assertEqual(self.dec(self.payload([]))[0],{})
    def test_revisions(self):
        with tempfile.TemporaryDirectory() as td:
            s=Store(Path(td)/"test.sqlite");s.init()
            bars,_=self.dec(self.payload([self.bar()]))
            with patch("collectors.ctrader_m1.disk_guard"):
                self.assertEqual(persist(s,bars,B+1000)["new"],1)
                self.assertEqual(persist(s,bars,B+2000)["duplicates"],1)
                bars2,_=self.dec(self.payload([self.bar(volume=21)]))
                self.assertEqual(persist(s,bars2,B+3000)["revised"],1)
            with s.connect() as c:
                rows=c.execute("select revision,synthetic,available_at from observations where source=? and series=? order by revision",(SOURCE,SERIES)).fetchall()
                self.assertEqual([r[:2] for r in rows],[(0,0),(1,0)])
                self.assertLess(rows[0][2],rows[1][2])

    def test_request_has_no_count_limit(self):
        import json
        from unittest.mock import Mock,patch
        from collectors.ctrader_m1 import fetch
        sock=Mock();stream=Mock()
        stream.receive.return_value={"payloadType":2138,"clientMsgId":"fixed","payload":{}}
        with patch("collectors.ctrader_m1.uuid.uuid4") as u:
            u.return_value.hex="fixed"
            fetch(sock,stream,1,2,A,B)
        sent=json.loads(sock.sendall.call_args.args[0])
        self.assertNotIn("count",sent["payload"])
        self.assertEqual(sent["payload"]["toTimestamp"],B-1)
