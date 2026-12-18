import unittest
from collectors.ctrader_demo_discovery import accounts,inventory
from collectors.ctrader_probe import ProbeError
def account(i,name,live):return {"ctidTraderAccountId":i,"brokerTitleShort":name,"isLive":live}
class Demo(unittest.TestCase):
    def test_scope_and_selection(self):
        p={"permissionScope":"SCOPE_VIEW","ctidTraderAccount":[account(9,"FP Trading",True),account(4,"Instant Funding",False),account(3,"Instant Funding",False),account(8,"Instant Funding",True)]}
        self.assertEqual(accounts(p),[3,4])
        p["permissionScope"]="SCOPE_TRADE"
        with self.assertRaises(ProbeError):accounts(p)
    def test_no_demo(self):
        with self.assertRaises(ProbeError):accounts({"permissionScope":"SCOPE_VIEW","ctidTraderAccount":[account(9,"FP Trading",True)]})
    def test_inventory(self):
        p={"ctidTraderAccountId":3,"symbol":[{"symbolId":100,"symbolName":"EURUSD"},{"symbolId":102,"symbolName":"XAUUSD","enabled":False},{"symbolId":103,"symbolName":"GBPUSD"},{"symbolId":104,"symbolName":"GBPUSD"}]}
        r=inventory(p,3);self.assertEqual(r["markets"]["EURUSD"]["status"],"exact_candidate")
        self.assertEqual(r["markets"]["XAUUSD"]["status"],"disabled")
        self.assertEqual(r["markets"]["GBPUSD"]["status"],"ambiguous")
        self.assertEqual(r["markets"]["USDJPY"]["status"],"not_found")
        self.assertNotIn("symbol_id",str(r))
    def test_identity(self):
        with self.assertRaises(ValueError):inventory({"ctidTraderAccountId":4,"symbol":[]},3)
