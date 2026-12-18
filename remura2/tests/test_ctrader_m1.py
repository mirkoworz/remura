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

    def test_adaptive_split(self):
        from collectors.ctrader_m1 import process_windows,Truncated
        seen=[]
        def fetch(a,b):
            if b-a>MINUTE:raise Truncated()
            return {},False,B+1000
        r=process_windows([(A,B)],fetch,lambda bars,acquired,a,b:seen.append((a,b)) or {},lambda *a:True)
        self.assertEqual(seen,[(A,A+MINUTE),(A+MINUTE,B)])
        self.assertEqual(r["attempts"],3);self.assertEqual(r["splits"],1);self.assertFalse(r["unresolved"])
    def test_single_minute_truncation(self):
        from collectors.ctrader_m1 import process_windows,Truncated
        def fetch(*a):raise Truncated()
        r=process_windows([(A,A+MINUTE)],fetch,lambda *a:self.fail(),lambda *a:True)
        self.assertEqual(r["failure"],"single_minute_truncated")
    def test_split_budget(self):
        from collectors.ctrader_m1 import process_windows,Truncated
        def fetch(*a):raise Truncated()
        r=process_windows([(A,B)],fetch,lambda *a:self.fail(),lambda *a:True,limit=1)
        self.assertEqual(r["unresolved"],[[A,A+MINUTE],[A+MINUTE,B]])
    def test_no_retry_nontruncation(self):
        from collectors.ctrader_m1 import process_windows
        def fetch(*a):raise TimeoutError()
        r=process_windows([(A,B)],fetch,lambda *a:self.fail(),lambda *a:True)
        self.assertEqual(r["failure"],"TimeoutError");self.assertEqual(r["attempts"],1)

    def test_three_new_histories_keep_exact_instrument_and_source(self):
        with tempfile.TemporaryDirectory() as td:
            s=Store(Path(td)/"test.sqlite");s.init()
            bars,_=self.dec(self.payload([self.bar()]))
            for n in ("AUDUSD","NZDUSD","USDCAD"):
                with patch("collectors.ctrader_m1.disk_guard"):
                    self.assertEqual(persist(s,bars,B+1000,instrument=n)["new"],1)
                    self.assertEqual(persist(s,bars,B+2000,instrument=n)["duplicates"],1)
            with s.connect() as c:
                self.assertEqual(c.execute("SELECT source,instrument,synthetic FROM observations ORDER BY instrument").fetchall(),
                    [("ctrader_fp_extra_history",n,0) for n in ("AUDUSD","NZDUSD","USDCAD")])
