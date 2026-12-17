import unittest
from collectors.ctrader_symbol_inventory import inventory
from collectors.ctrader_probe import ProbeError

def accounts():
    return {"permissionScope":"SCOPE_VIEW","ctidTraderAccount":[{"ctidTraderAccountId":7,"brokerTitleShort":"FP Trading","isLive":True},{"ctidTraderAccountId":8,"brokerTitleShort":"Other","isLive":False}]}
def payload():
    return {"ctidTraderAccountId":7,"symbol":[{"symbolId":1,"symbolName":"EURUSD"},{"symbolId":2,"symbolName":"XAUUSD","enabled":True},{"symbolId":3,"symbolName":"GBPUSD","enabled":False},{"symbolId":4,"symbolName":"USDJPY.a"},{"symbolId":5,"symbolName":"NAS100"},{"symbolId":6,"symbolName":"NAS100"}]}
class Inventory(unittest.TestCase):
    def test_exact_candidates(self):
        r=inventory(payload(),7,accounts());m={x["canonical"]:x for x in r["markets"]}
        self.assertEqual(len(m),38)
        self.assertEqual(m["EURUSD"]["status"],"existing_pilot_candidate")
        self.assertFalse(m["EURUSD"]["quotes_verified"])
        self.assertEqual(m["XAUUSD"]["status"],"exact_name_candidate")
        self.assertFalse(m["XAUUSD"]["quotes_verified"])
        self.assertEqual(m["GBPUSD"]["status"],"disabled")
        self.assertEqual(m["USDJPY"]["status"],"not_found")
        self.assertEqual(m["NAS100"]["status"],"ambiguous")
        self.assertNotIn("ctidTraderAccountId",str(r))
    def test_wrong_account(self):
        with self.assertRaises(ProbeError):inventory(payload(),9,accounts())
    def test_duplicate_id(self):
        p=payload();p["symbol"][1]["symbolId"]=1
        with self.assertRaises(ValueError):inventory(p,7,accounts())
    def test_wrong_scope(self):
        a=accounts();a["permissionScope"]="SCOPE_TRADE"
        with self.assertRaises(ProbeError):inventory(payload(),7,a)
    def test_enabled_type(self):
        p=payload();p["symbol"][0]["enabled"]="true"
        with self.assertRaises(ValueError):inventory(p,7,accounts())