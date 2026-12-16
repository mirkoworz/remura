import json,sqlite3,tempfile,unittest,http.client,threading,secrets
from pathlib import Path
from collectors.tradingview_receiver import Archive,Receiver,Reject,validate,SCIENCE,SCIENCE_ERROR,SCIENCE_KEYS,MAX_BODY
def science(extra=0):
    x={k:{} for k in SCIENCE_KEYS-{"schema"}}
    x["schema"]=SCIENCE
    x["snapshot"]={"schema":"remura.tv.flow.science.snapshot.v2","source":"TRADINGVIEW_INTRABAR_ESTIMATE","indicator":"REMURA_ALL_IN_ONE_PREMIUM","version":"0.9.4-science-v2","symbol":"FX:EURUSD","feed":"FX","timeframe":"5","bar_open_ms":1797423300000,"bar_close_ms":1797423600000,"sent_clock_ms":1797423600100,"confirmed":True,"realtime":True,"event_type":"HEARTBEAT"}
    x["footprint_detail"]={"status":"COMPLETE_ARRAY","rows":[[1,2,3,4,5,6,False,True]]*extra}
    return x
def wire(x):return json.dumps(x,separators=(",",":")).encode()
class ScienceArchiveTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.p=Path(t.name)/"test.sqlite";self.a=Archive(self.p,floor=0)
    def test_large_original_bytes(self):
        raw=wire(science(1000));self.assertGreater(len(raw),16384);self.assertLess(len(raw),36000)
        self.assertEqual(self.a.accept(raw,123),"archived")
        with sqlite3.connect(self.p) as c:
            self.assertEqual(c.execute("select received_us,body,synthetic from science_archive").fetchone(),(123,raw,1))
            self.assertEqual(c.execute("select count(*) from alerts").fetchone()[0],0)
    def test_exact_duplicate_distinct_same_bar(self):
        raw=wire(science());self.assertEqual(self.a.accept(raw,1),"archived")
        self.assertEqual(self.a.accept(raw,2),"duplicate")
        x=science();x["snapshot"]["sent_clock_ms"]+=1
        self.assertEqual(self.a.accept(wire(x),3),"archived")
        with sqlite3.connect(self.p) as c:self.assertEqual(c.execute("select count(*),min(received_us) from science_archive").fetchone(),(2,1))
    def test_size_diagnostic(self):
        raw=wire({"schema":SCIENCE_ERROR,"reason":"CORE_SIZE_LIMIT","symbol":"FX:EURUSD","bar_close_ms":1797423600000})
        self.assertEqual(self.a.accept(raw,1),"archived")
        with sqlite3.connect(self.p) as c:self.assertEqual(c.execute("select schema_name,sent_clock_ms from science_archive").fetchone(),(SCIENCE_ERROR,None))
    def test_missing_fields_wrong_symbol_flags(self):
        for edit in ("missing","symbol","flag","time"):
            x=science()
            if edit=="missing":del x["m1"]
            if edit=="symbol":x["snapshot"]["symbol"]="FX:OTHER"
            if edit=="flag":x["snapshot"]["realtime"]=False
            if edit=="time":x["snapshot"]["bar_close_ms"]=True
            with self.assertRaises(Reject):validate(wire(x))
    def test_character_limit(self):
        with self.assertRaises(Reject) as e:validate(wire(science(2000)))
        self.assertEqual(e.exception.status,413)
    def test_native_limit_preserved(self):
        raw=wire({"schema":"remura-tv-2","event_id":"a","alert_id":"b","emitted_at":"2026-12-16T12:00:00Z","payload":{"x":"x"*17000}})
        with self.assertRaises(Reject) as e:validate(raw)
        self.assertEqual(e.exception.status,413)
    def test_http_large(self):
        token=secrets.token_hex(32)
        with Receiver(self.a,token) as srv:
            t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
            try:
                raw=wire(science(1000))
                c=http.client.HTTPConnection("127.0.0.1",srv.server_port,timeout=2)
                try:
                    c.request("POST","/v2/alerts",raw,{"Authorization":"Bearer "+token,"Content-Type":"application/json"})
                    r=c.getresponse();r.read();self.assertEqual(r.status,201)
                finally:c.close()
            finally:srv.shutdown();t.join(2)
