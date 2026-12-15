import unittest,tempfile,json
from pathlib import Path
from engine.storage import Store
from engine.quota import QuotaManager
class TestQuotaManager(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)
        self.store=Store(self.path/"test.sqlite"); self.store.init()
        self.conf=self.path/"config.json"
        self.conf.write_text(json.dumps({"mode":"synthetic_only","providers":{"synthetic":{"daily_units":2,"window":"UTC calendar day"}}}))
        self.q=QuotaManager(self.store,self.conf)
    def tearDown(self): self.tmp.cleanup()
    def test_shared_budget(self):
        self.assertEqual(self.q.reserve("synthetic","one",2),"granted")
        self.assertEqual(QuotaManager(self.store,self.conf).reserve("synthetic","two"),"denied")
    def test_unknown_provider(self):
        with self.assertRaises(ValueError): self.q.reserve("cloudflare","one")
    def test_duplicate(self):
        self.assertEqual(self.q.reserve("synthetic","one"),"granted")
        self.assertEqual(self.q.reserve("synthetic","one"),"duplicate")
