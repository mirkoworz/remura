import tempfile,unittest
from pathlib import Path
from collectors.ctrader_live import reconcile_abandoned,setup,SOURCE,SYMBOL,flush,normalize
from engine.storage import Store
class Recovery(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.s=Store(Path(t.name)/"db");self.s.init();setup(self.s)
    def row(self,id,outcome,ended=None,source=SOURCE,symbol=SYMBOL):
        with self.s.connect() as c:c.execute("INSERT INTO ctrader_sessions(session,source,instrument,started_us,ended_us,outcome) VALUES(?,?,?,?,?,?)",(id,source,symbol,1,ended,outcome))
    def test_interrupted_no_invented_end(self):
        self.row("a","streaming");self.row("b","connecting")
        self.assertEqual(reconcile_abandoned(self.s),2)
        with self.s.connect() as c:self.assertEqual(c.execute("SELECT outcome,ended_us FROM ctrader_sessions").fetchall(),[("interrupted",None),("interrupted",None)])
    def test_terminal_untouched(self):
        self.row("a","stopped",2);self.row("b","interrupted")
        self.assertEqual(reconcile_abandoned(self.s),0)
    def test_other_sources_untouched(self):
        self.row("a","streaming",source="other");self.row("b","streaming",symbol="OTHER")
        self.assertEqual(reconcile_abandoned(self.s),0)
    def test_committed_prefix_preserved(self):
        self.row("a","streaming")
        row=normalize({"payloadType":2131,"payload":{"ctidTraderAccountId":1,"symbolId":2,"bid":123456}},1,2,1797420000000000,1,"a")
        flush(self.s,"a",[row]);reconcile_abandoned(self.s)
        with self.s.connect() as c:
            self.assertEqual(c.execute("SELECT ticks,outcome FROM ctrader_sessions").fetchone(),(1,"interrupted"))
            self.assertEqual(c.execute("SELECT count(*) FROM ctrader_ticks").fetchone()[0],1)
        self.assertEqual(reconcile_abandoned(self.s),0)
