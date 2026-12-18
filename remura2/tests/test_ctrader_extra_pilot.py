import json,tempfile,unittest
from pathlib import Path
from collectors.ctrader_extra_pilot import Extra,metadata
class Q:
    def __init__(self):self.used=0
    def reserve(self,*a,units=1):self.used+=units;return "granted"
class Sock:
    def __init__(self):self.sent=[]
    def settimeout(self,*a):pass
    def sendall(self,b):self.sent.append(json.loads(b))
class Pilot(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name)
        for d in ("config","private"):(self.root/d).mkdir()
        self.q=Q();self.s=Sock();self.now=0
        self.report={"provider":"FP Trading LIVE","markets":[{"canonical":"XAUUSD","provider_symbol":"XAUUSD","status":"exact_name_candidate","symbol_id":12}]}
        self.light={"symbol":[{"symbolId":12,"symbolName":"XAUUSD","description":"Gold"}]}
        self.mode("metadata")
        self.x=Extra(self.root,self.q,7,9,self.report,self.light,clock=lambda:self.now,wall=lambda:1797526500000000)
    def mode(self,m):(self.root/"config/ctrader-extra-pilot.json").write_text(json.dumps({"version":1,"symbol":"XAUUSD","mode":m}))
    def response(self,kind,payload):return {"payloadType":kind,"clientMsgId":self.s.sent[-1]["clientMsgId"],"payload":payload}
    def meta(self):return {"ctidTraderAccountId":7,"symbol":[{"symbolId":12,"digits":2,"pipPosition":1,"measurementUnits":"OZ","lotSize":10000}]}
    def test_metadata_only(self):
        self.x.poll(self.s);self.assertEqual(self.s.sent[-1]["payloadType"],2116)
        self.x.handle(self.response(2117,self.meta()),1797526500000000)
        self.x.poll(self.s);self.assertEqual(self.x.state,"metadata_ready");self.assertEqual(self.q.used,1)
    def test_wrong_metadata(self):
        with self.assertRaises(ValueError):metadata(self.meta(),8,12)
    def test_activate_and_unsubscribe(self):
        self.x.poll(self.s);self.x.handle(self.response(2117,self.meta()),1797526500000000)
        self.mode("pilot");self.now=6;self.x.poll(self.s);self.assertEqual(self.s.sent[-1]["payloadType"],2127)
        ev={"payloadType":2131,"payload":{"ctidTraderAccountId":7,"symbolId":12,"bid":123}}
        self.x.handle(ev,1797526500000000)
        self.x.handle(self.response(2128,{"ctidTraderAccountId":7}),1797526500000000)
        self.assertEqual(self.x.state,"active");self.assertEqual(self.q.used,3)
        self.assertFalse(self.x.handle({"payloadType":2131,"payload":{"ctidTraderAccountId":7,"symbolId":9,"bid":123}},1797526500000000))
        self.now=12;self.mode("disabled");self.x.poll(self.s);self.assertEqual(self.s.sent[-1]["payloadType"],2129)
        self.x.handle(self.response(2130,{"ctidTraderAccountId":7}),1797526500000000)
        self.assertTrue(self.x.unsub_ack)
    def test_correlated_error(self):
        self.x.poll(self.s)
        self.assertFalse(self.x.handle({"payloadType":2142,"clientMsgId":"other"},0))
        self.assertTrue(self.x.handle(self.response(2142,{}),0));self.assertEqual(self.x.state,"done")
    def test_timeout(self):
        self.x.poll(self.s);self.now=9;self.x.poll(self.s)
        self.assertEqual(self.x.state,"done");self.assertEqual(self.q.used,1)
    def configure_batch(self):
        names=("XAUUSD","GBPUSD","USDJPY","USDCHF");ids=(12,13,14,15)
        self.report["markets"]=[{"canonical":n,"provider_symbol":n,"status":"exact_name_candidate","symbol_id":i} for n,i in zip(names,ids)]
        self.light={"symbol":[{"symbolId":i,"symbolName":n} for n,i in zip(names,ids)]}
        (self.root/"config/ctrader-extra-pilot.json").write_text(json.dumps({"version":2,"symbols":list(names),"mode":"pilot"}))
        self.x=Extra(self.root,self.q,7,9,self.report,self.light,clock=lambda:self.now,wall=lambda:1797526500000000)
        return {"ctidTraderAccountId":7,"symbol":[{"symbolId":i,"digits":3 if i==14 else 5 if i!=12 else 2,"pipPosition":2 if i==14 else 4 if i!=12 else 1} for i in ids]}
    def test_batch_route(self):
        meta=self.configure_batch();self.x.poll(self.s)
        self.assertEqual(self.s.sent[-1]["payload"]["symbolId"],[12,13,14,15])
        self.x.handle(self.response(2117,meta),1797526500000000);self.x.poll(self.s)
        self.assertEqual(self.s.sent[-1]["payload"]["symbolId"],[12,13,14,15])
        self.x.handle(self.response(2128,{"ctidTraderAccountId":7}),1797526500000000)
        for i in (12,13,14,15):
            self.assertTrue(self.x.handle({"payloadType":2131,"payload":{"ctidTraderAccountId":7,"symbolId":i,"bid":123}},1797526500000000))
        self.x.router.flush()
        self.assertEqual(self.x.status()["total_events_seen"],4)
        self.assertEqual(self.x.status()["events_seen"],1)
        self.assertEqual(self.q.used,3)
        with self.x.router.store.connect() as c:self.assertEqual(c.execute("SELECT count(DISTINCT instrument),sum(ticks) FROM ctrader_sessions").fetchone(),(4,4))
        self.x.close()
    def test_batch_missing_metadata(self):
        meta=self.configure_batch();meta["symbol"].pop();self.x.poll(self.s)
        self.x.handle(self.response(2117,meta),1797526500000000)
        self.assertEqual(self.x.state,"done");self.assertEqual(self.q.used,1)
    def test_batch_wrong_metadata_identity(self):
        meta=self.configure_batch();meta["symbol"][-1]["symbolId"]=13;self.x.poll(self.s)
        self.x.handle(self.response(2117,meta),1797526500000000)
        self.assertEqual(self.x.state,"done")
    def test_batch_changed_config_requires_restart(self):
        self.configure_batch();self.x.poll(self.s)
        self.x.handle(self.response(2117,{"ctidTraderAccountId":7,"symbol":[{"symbolId":i,"digits":5,"pipPosition":4} for i in (12,13,14,15)]}),1797526500000000)
        self.x.poll(self.s);self.x.handle(self.response(2128,{"ctidTraderAccountId":7}),1797526500000000)
        self.mode("pilot");self.now=6;self.x.poll(self.s)
        self.assertEqual(self.x.state,"unsubscribing")
        self.assertEqual(self.s.sent[-1]["payload"]["symbolId"],[12,13,14,15])
        self.x.handle(self.response(2130,{"ctidTraderAccountId":7}),1797526500000000)
        self.assertEqual(self.x.state,"done")

    def test_seven_auxiliary_markets_single_subscription(self):
        names=("XAUUSD","GBPUSD","USDJPY","USDCHF","AUDUSD","NZDUSD","USDCAD")
        ids=tuple(range(12,19))
        self.report["markets"]=[{"canonical":n,"provider_symbol":n,"status":"exact_name_candidate","symbol_id":i} for i,n in zip(ids,names)]
        self.light={"symbol":[{"symbolId":i,"symbolName":n} for i,n in zip(ids,names)]}
        (self.root/"config/ctrader-extra-pilot.json").write_text(json.dumps({"version":2,"symbols":list(names),"mode":"pilot"}))
        self.x=Extra(self.root,self.q,7,9,self.report,self.light,clock=lambda:self.now,wall=lambda:1797526500000000)
        self.x.poll(self.s)
        self.assertEqual(self.s.sent[-1]["payload"]["symbolId"],list(ids))
        self.x.handle(self.response(2117,{"ctidTraderAccountId":7,"symbol":[{"symbolId":i,"digits":5,"pipPosition":4} for i in ids]}),1797526500000000)
        self.x.poll(self.s)
        self.assertEqual(self.s.sent[-1]["payload"]["symbolId"],list(ids))
        self.x.handle(self.response(2128,{"ctidTraderAccountId":7}),1797526500000000)
        for i in ids:
            self.assertTrue(self.x.handle({"payloadType":2131,"payload":{"ctidTraderAccountId":7,"symbolId":i,"bid":123}},1797526500000000))
        self.x.router.flush()
        self.assertEqual(self.x.status()["total_events_seen"],7)
        self.assertEqual(self.q.used,3)
        with self.x.router.store.connect() as c:
            self.assertEqual(c.execute("SELECT count(DISTINCT instrument),sum(ticks) FROM ctrader_sessions").fetchone(),(7,7))
        self.x.close()
