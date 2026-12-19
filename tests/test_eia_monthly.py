import json,unittest
from collectors.eia_monthly import normalize,prior,month
from collectors.eia_energy import Reject
S="NG.N9070US2.M"
AT="2026-12-19T12:00:00+00:00"
def make(rows=None,**kw):
 rows=rows if rows is not None else [{"period":"2026-11","series":"N9070US2","units":"MMCF","series-description":"Dry gas","value":"123"},{"period":"2026-12","series":"N9070US2","units":"MMCF","series-description":"Dry gas","value":None}]
 return json.dumps({"response":{"frequency":"monthly","dateFormat":"YYYY-MM","data":rows,"total":len(rows),**kw}}).encode()
class TestMonthly(unittest.TestCase):
 def test_select_closed(self):
  self.assertEqual(normalize(make(),S,AT),[("2026-11","N9070US2","123","MMCF","Dry gas")])
 def test_prior(self):
  self.assertEqual(prior("2026-01"),"2025-12")
  with self.assertRaises(Reject):month("2026-13")
 def test_frequency(self):
  with self.assertRaises(Reject):normalize(make(frequency="weekly"),S,AT)
 def test_truncation(self):
  with self.assertRaises(Reject):normalize(make(total=3),S,AT)
 def test_identity_units_future_duplicate(self):
  original={"period":"2026-11","series":"N9070US2","units":"MMCF","series-description":"Dry gas","value":"123"}
  for changes in ({"units":"BCF"},{"series":"OTHER"},{"period":"2027-01"}):
   with self.assertRaises(Reject):normalize(make([{**original,**changes}]),S,AT)
  with self.assertRaises(Reject):normalize(make([original,original]),S,AT)
 def test_null(self):
  r={"period":"2026-11","series":"N9070US2","units":"MMCF","series-description":"Dry gas","value":"W"}
  self.assertIsNone(normalize(make([r]),S,AT)[0][2])
