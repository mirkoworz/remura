import unittest,tempfile,json
from pathlib import Path
from unittest.mock import Mock,patch
from engine.storage import Store
from collectors.ctrader_shared_m1 import SharedM1,enqueue,cancel,status,market_status
A=1797292800000;B=A+60000
class Shared(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Store(Path(self.tmp.name)/"test.sqlite");self.s.init()
        self.q=Mock();self.q.reserve.return_value="granted";self.clock=Mock(return_value=100)
        self.h=SharedM1(self.s,self.q,1,2,clock=self.clock);self.sock=Mock()
    def send(self):
        i=enqueue(self.s,A,B);self.h.poll(self.sock);return i
    def test_one_request_and_spot_passthrough(self):
        i=self.send()
        self.assertEqual(json.loads(self.sock.sendall.call_args.args[0])["clientMsgId"],i)
        self.assertFalse(self.h.handle({"payloadType":2131}))
        self.h.poll(self.sock);self.assertEqual(self.sock.sendall.call_count,1)
    def test_done(self):
        i=self.send()
        with patch("collectors.ctrader_shared_m1.persist",return_value={"new":0}):
            self.assertTrue(self.h.handle({"payloadType":2138,"clientMsgId":i,"payload":{"ctidTraderAccountId":1,"symbolId":2,"period":1,"trendbar":[],"hasMore":False}}))
        self.assertEqual(status(self.s)[0][3],"done")
    def test_uncertain_timeout(self):
        i=self.send();self.clock.return_value=109;self.h.poll(self.sock)
        self.assertEqual(status(self.s)[0][3],"uncertain");self.assertTrue(self.h.handle({"payloadType":2138,"clientMsgId":i}))
    def test_disconnect(self):
        self.send();self.h.close();self.assertEqual(status(self.s)[0][3],"uncertain")
    def test_recovery(self):
        self.send();SharedM1(self.s,self.q,1,2,clock=self.clock)
        self.assertEqual(status(self.s)[0][3],"uncertain")
    def test_quota(self):
        self.q.reserve.return_value="denied";self.send();self.sock.sendall.assert_not_called()
        self.assertEqual(status(self.s)[0][3],"failed")
    def test_correlated_error(self):
        i=self.send();self.assertTrue(self.h.handle({"payloadType":2142,"clientMsgId":i}))
        self.assertEqual(status(self.s)[0][3],"failed")
    def test_unrelated_error(self):
        self.send();self.assertFalse(self.h.handle({"payloadType":2142,"clientMsgId":"other"}))
    def test_cancel_and_dedup(self):
        i=enqueue(self.s,A,B);self.assertEqual(i,enqueue(self.s,A,B))
        self.assertTrue(cancel(self.s,i));self.h.poll(self.sock);self.sock.sendall.assert_not_called()
    def test_truncated(self):
        i=self.send()
        self.h.handle({"payloadType":2138,"clientMsgId":i,"payload":{"ctidTraderAccountId":1,"period":1,"hasMore":True}})
        self.assertEqual(status(self.s)[0][4],"truncated_split_manually")

    def test_extra_waits_for_confirmed_mapping(self):
        i=enqueue(self.s,A,B,instrument="USDJPY")
        self.h.poll(self.sock);self.sock.sendall.assert_not_called()
        self.assertEqual(market_status(self.s)[0][4],"queued")
        self.h.set_markets({4:"USDJPY"});self.clock.return_value=103;self.h.poll(self.sock)
        p=json.loads(self.sock.sendall.call_args.args[0])
        self.assertEqual((p["clientMsgId"],p["payload"]["symbolId"]),(i,4))
    def test_extra_persist_and_identity(self):
        self.h.set_markets({4:"USDJPY"})
        i=enqueue(self.s,A,B,instrument="USDJPY");self.h.poll(self.sock)
        p={"ctidTraderAccountId":1,"symbolId":4,"period":1,"trendbar":[{"utcTimestampInMinutes":A//60000,"low":"15000000","volume":"3"}],"hasMore":False}
        self.h.handle({"payloadType":2138,"clientMsgId":i,"payload":p})
        with self.s.connect() as c:
            self.assertEqual(c.execute("SELECT source,instrument,series,synthetic FROM observations").fetchall(),[("ctrader_fp_extra_history","USDJPY","ohlcv_m1",0)])
        self.assertEqual(market_status(self.s)[0][4],"done")
        self.assertEqual(status(self.s),[])
    def test_cross_market_same_window(self):
        a=enqueue(self.s,A,B);b=enqueue(self.s,A,B,instrument="GBPUSD")
        self.assertNotEqual(a,b);self.assertEqual(enqueue(self.s,A,B,instrument="GBPUSD"),b)
        with self.assertRaises(ValueError):enqueue(self.s,A,B+60000,instrument="GBPUSD")
    def test_wrong_extra_response(self):
        self.h.set_markets({4:"USDJPY"});i=enqueue(self.s,A,B,instrument="USDJPY");self.h.poll(self.sock)
        self.h.handle({"payloadType":2138,"clientMsgId":i,"payload":{"ctidTraderAccountId":1,"symbolId":5,"period":1,"trendbar":[]}})
        self.assertEqual(market_status(self.s)[0][4],"failed")
    def test_extra_mapping_rejects_primary(self):
        with self.assertRaises(ValueError):self.h.set_markets({2:"USDJPY"})

    def test_spot_roster_routes_all_eight_m1_markets(self):
        mapping={41:"XAUUSD",12:"GBPUSD",4:"USDJPY",6:"USDCHF",5:"AUDUSD",13:"NZDUSD",8:"USDCAD"}
        self.h.set_spot_markets(mapping)
        self.assertEqual(self.h.markets,{"EURUSD":2,"XAUUSD":41,"GBPUSD":12,"USDJPY":4,"USDCHF":6,"AUDUSD":5,"NZDUSD":13,"USDCAD":8})
        i=enqueue(self.s,A,B,instrument="USDJPY")
        self.h.poll(self.sock)
        self.assertEqual(json.loads(self.sock.sendall.call_args.args[0])["clientMsgId"],i)
        j=enqueue(self.s,A,B,instrument="AUDUSD")
        self.assertNotEqual(i,j)
        self.h.handle({"payloadType":2138,"clientMsgId":i,"payload":{"ctidTraderAccountId":1,"symbolId":4,"period":1,"trendbar":[]}})
        self.clock.return_value=103
        self.h.poll(self.sock)
        sent=json.loads(self.sock.sendall.call_args.args[0])
        self.assertEqual((sent["clientMsgId"],sent["payload"]["symbolId"]),(j,5))
        self.h.handle({"payloadType":2138,"clientMsgId":j,"payload":{"ctidTraderAccountId":1,"symbolId":5,"period":1,
          "trendbar":[{"utcTimestampInMinutes":A//60000,"low":"65000","volume":"3"}],"hasMore":False}})
        with self.s.connect() as c:
            self.assertEqual(c.execute("SELECT source,instrument,series,synthetic FROM observations").fetchall(),
                             [("ctrader_fp_extra_history","AUDUSD","ohlcv_m1",0)])
    def test_spot_roster_rejects_bad_identity(self):
        for mapping in ({2:"AUDUSD"},{5:"NOT_A_MARKET"},{5:"AUDUSD",7:"AUDUSD"}):
            with self.assertRaises(ValueError):
                self.h.set_spot_markets(mapping)

    def legacy_table(self):
        from collectors.ctrader_shared_m1 import _V1_SQL
        old=enqueue(self.s,A,B,instrument="GBPUSD")
        with self.s.connect() as c:
            c.execute("UPDATE ctrader_m1_jobs SET state='done' WHERE id=?",(old,))
            c.execute("DROP TABLE ctrader_m1_job_markets")
            c.execute(_V1_SQL)
            c.execute("INSERT INTO ctrader_m1_job_markets VALUES (?,?)",(old,"GBPUSD"))
        return old
    def test_migration_preserves_rows_and_is_idempotent(self):
        from collectors.ctrader_shared_m1 import setup
        old=self.legacy_table()
        setup(self.s);setup(self.s)
        new=[enqueue(self.s,A,B,instrument=n) for n in ("AUDUSD","NZDUSD","USDCAD")]
        with self.s.connect() as c:
            self.assertEqual(c.execute("SELECT instrument FROM ctrader_m1_job_markets WHERE job_id=?",(old,)).fetchone(),("GBPUSD",))
            self.assertEqual(c.execute("SELECT state FROM ctrader_m1_jobs WHERE id=?",(old,)).fetchone(),("done",))
            self.assertEqual({c.execute("SELECT instrument FROM ctrader_m1_job_markets WHERE job_id=?",(i,)).fetchone()[0] for i in new},{"AUDUSD","NZDUSD","USDCAD"})
            self.assertFalse(c.execute("PRAGMA foreign_key_check").fetchall())
    def test_migration_unexpected_dependency_is_preserved(self):
        from collectors.ctrader_shared_m1 import setup
        self.legacy_table()
        with self.s.connect() as c:
            c.execute("CREATE VIEW dependent_market_view AS SELECT * FROM ctrader_m1_job_markets")
        with self.assertRaises(ValueError):setup(self.s)
        with self.s.connect() as c:
            self.assertEqual(c.execute("SELECT instrument FROM dependent_market_view").fetchone(),("GBPUSD",))
    def test_migration_defers_inflight_work(self):
        from collectors.ctrader_shared_m1 import setup
        old=self.legacy_table()
        with self.s.connect() as c:c.execute("UPDATE ctrader_m1_jobs SET state='inflight' WHERE id=?",(old,))
        with self.assertRaises(ValueError):setup(self.s)
        with self.s.connect() as c:self.assertEqual(c.execute("SELECT state FROM ctrader_m1_jobs WHERE id=?",(old,)).fetchone(),("inflight",))
