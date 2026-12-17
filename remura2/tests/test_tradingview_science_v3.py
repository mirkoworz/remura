"""Synthetic fixtures only, not TradingView captured traffic."""
import hashlib
import json
import secrets
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from collectors import tradingview_science_v3 as v

T=1797494400000
def fixture(symbol="FX:EURUSD",kind="forex",root=None,profile="profile-1"):
    session="regular";feed=symbol.split(":")[0]
    x={k:{} for k in v.SECTIONS}
    x["schema"]=v.SCHEMA
    x["snapshot"]={"schema":"remura.tv.flow.science.snapshot.v3","source":"TRADINGVIEW_INTRABAR_ESTIMATE","indicator":"REMURA_ALL_IN_ONE_PREMIUM","version":v.PINE,"event_id":f"{symbol}|{session}|5|{T}|{profile}|{v.PINE}","symbol":symbol,"feed":feed,"profile":profile,"event_type":"HEARTBEAT","timeframe":"5","bar_open_ms":T-300000,"bar_close_ms":T,"sent_clock_ms":T+150,"confirmed":True,"realtime":True,"ohlc":{"open":1,"high":2,"low":0.5,"close":1.5,"prev_close":None,"atr14":None}}
    for k in ("footprint","levels","level_scores","level_origin_ms","events","quality"):x["snapshot"][k]={}
    x["configuration"]={"symbol":symbol,"timeframe":"5","indicator_version":v.PINE,"profile":profile,"lower_tf":"1","telemetry_enabled":True,"telemetry_heartbeat":True,"lookback":30}
    x["chart"]={"ticker_standard":symbol,"instrument_type":kind,"futures_continuous":kind=="futures","futures_root":root,"futures_roll_history_verified":False}
    x["clock"]={"chart_session":session,"bar_duration_ms":300000}
    x["delta_qa"]={"science_eligible":False,"m1_count":5}
    x["m1"]={"status":"COMPLETE_ARRAY","columns":v.M1_COLS,"rows":[[T-300000+i*60000,T-240000+i*60000,1,2,.5,1.5,10] for i in range(5)]}
    x["footprint_detail"]={"status":"COMPLETE_ARRAY","columns":v.FP_COLS,"total_rows":2,"sent_rows":2,"rows":[[1,2,10,5,5,15,True,False],[2,3,7,5,2,12,False,False]]}
    x["vwap_configuration"]={"anchor_mode":"AUTO"}
    return x

def raw(x):return json.dumps(x,separators=(",",":"),ensure_ascii=False).encode()

class Contract(unittest.TestCase):
    def bad(self,x):
        with self.assertRaises(v.Reject) as cm:v.validate(raw(x))
        self.assertEqual(cm.exception.status,400)
    def test_multi(self):
        for s,k,r in [("FX:EURUSD","forex",None),("NASDAQ:QQQ","fund",None),("CME_MINI:NQ1!","futures","NQ"),("CME_MINI:MNQ1!","futures","MNQ")]:
            self.assertEqual(v.validate(raw(fixture(s,k,r))).symbol,s)
    def test_future_excluded(self):
        for s,r in [("CME_MINI:RTY1!","RTY"),("CME_MINI:M2K1!","M2K"),("CME_MINI:MNQ2!","MNQ"),("CME_MINI:MNQH2027","MNQ")]:self.bad(fixture(s,"futures",r))
    def test_identity(self):
        x=fixture();x["snapshot"]["event_id"]+="x";self.bad(x)
    def test_config(self):
        x=fixture();x["configuration"]["profile"]="profile-2";self.bad(x)
    def test_config_hash(self):
        x=fixture();a=v.validate(raw(x));x["vwap_configuration"]["anchor_mode"]="Sessione simbolo";self.assertNotEqual(a.config_sha,v.validate(raw(x)).config_sha)
    def test_partial(self):
        x=fixture();x["footprint_detail"].update(status="PARTIAL_SIZE_LIMIT",total_rows=30)
        self.assertEqual(v.validate(raw(x)).missing_rows,28)
    def test_fake_complete(self):
        x=fixture();x["footprint_detail"]["total_rows"]=30;self.bad(x)
    def test_omitted(self):
        x=fixture();x["footprint_detail"]={"status":"ENVELOPE_SIZE_LIMIT","total_rows":30,"sent_rows":0,"rows":None}
        self.assertEqual(v.validate(raw(x)).missing_rows,30)
    def test_unavailable(self):
        x=fixture();x["footprint_detail"].update(status="UNAVAILABLE",total_rows=0,sent_rows=0,rows=None)
        self.assertEqual(v.validate(raw(x)).footprint_status,"UNAVAILABLE")
    def test_missing_m1(self):
        x=fixture();x["m1"].update(status="EMPTY",rows=[]);x["delta_qa"]["m1_count"]=0
        self.assertFalse(v.validate(raw(x)).science_claim)
    def test_short_bar(self):
        x=fixture();x["snapshot"]["bar_open_ms"]=T-120000;x["clock"]["bar_duration_ms"]=120000
        self.assertEqual(v.validate(raw(x)).close_ms,T)
    def test_bad_rows(self):
        x=fixture();x["footprint_detail"]["rows"][0][6]=1;self.bad(x)
    def test_diagnostic(self):
        s=fixture()["snapshot"];x={"schema":v.ERROR,"reason":"CORE_SIZE_LIMIT","symbol":s["symbol"],"event_id":s["event_id"],"bar_close_ms":T}
        self.assertIsNone(v.validate(raw(x)).config_sha)
    def test_nonfinite_duplicate_json(self):
        for body in [b'{"schema":1,"schema":2}',b'{"x":1e999}',b'{"x":NaN}',b'\xff']:
            with self.assertRaises(v.Reject):v.validate(body)
    def test_size(self):
        for body in [b"",b"x"*(v.MAX_BODY+1),b"x"*(v.MAX_CHARS+1)]:
            with self.assertRaises(v.Reject) as cm:v.validate(body)
            self.assertEqual(cm.exception.status,413)

class Storage(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"test.sqlite"
        self.a=v.Archive(self.path,floor=0)
    def test_bytes_duplicate_conflict(self):
        x=fixture();b=raw(x);self.assertEqual(self.a.accept(b,1),"archived")
        self.assertEqual(self.a.accept(b,2),"duplicate")
        x["configuration"]["lookback"]=31;b2=raw(x)
        self.assertEqual(self.a.accept(b2,3),"archived_conflict")
        with closing(self.a.connect()) as c:
            rows=c.execute("SELECT compressed,raw_bytes,sha256,identity_conflict FROM packets").fetchall()
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0],"ok")
        self.assertEqual({v.restore(p,s,d) for p,s,d,_ in rows},{b,b2})
        self.assertTrue(all(f==1 for _,_,_,f in rows))
    def test_mode(self):
        with self.assertRaises(ValueError):v.Archive(self.path,synthetic=False,floor=0)
    def test_floor(self):
        a=v.Archive(self.path,floor=10**18)
        with self.assertRaises(v.Reject) as cm:a.accept(raw(fixture()),1)
        self.assertEqual(cm.exception.status,507)
    def test_restore_corruption(self):
        b=raw(fixture());p=v.zlib.compress(b)
        for q in (p+b"x",p[:-1],v.zlib.compress(b+b"x")):
            with self.assertRaises((ValueError,v.zlib.error)):v.restore(q,len(b),hashlib.sha256(b).hexdigest())
    def test_concurrent_duplicate(self):
        b=raw(fixture())
        with ThreadPoolExecutor(max_workers=8) as pool:
            result=list(pool.map(lambda i:self.a.accept(b,i+1),range(16)))
        self.assertEqual(result.count("archived"),1)
        self.assertEqual(result.count("duplicate"),15)
    def test_http(self):
        token=secrets.token_hex(32)
        with v.Receiver(self.a,token) as srv:
            th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
            try:
                url=f"http://127.0.0.1:{srv.server_port}/v3/alerts";b=raw(fixture())
                def post(auth):
                    req=urllib.request.Request(url,b,headers={"Content-Type":"application/json","Authorization":"Bearer "+auth})
                    try:
                        with urllib.request.urlopen(req,timeout=3) as r:return r.status
                    except urllib.error.HTTPError as e:return e.code
                self.assertEqual(post("invalid"),401)
                self.assertEqual(post(token),201)
                self.assertEqual(post(token),200)
            finally:srv.shutdown();th.join(2)
    def test_other_database_unchanged(self):
        other=Path(self.temp.name)/"other.sqlite"
        with sqlite3.connect(other) as c:c.execute("CREATE TABLE unrelated(a)")
        other.chmod(0o600);before=other.read_bytes()
        with self.assertRaises(ValueError):v.Archive(other,floor=0)
        self.assertEqual(other.read_bytes(),before)
