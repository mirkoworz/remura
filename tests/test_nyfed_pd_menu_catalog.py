import unittest
from engine.nyfed_pd_menu_catalog import menu_paths,classify,enrich,read_menu
from collectors.nyfed_pd_history import REGIMES
class TestMenuCatalog(unittest.TestCase):
 def test_leaf(self):
  p=menu_paths({"GROUP":{"label":"Positions","type":"menu","submenu":{"PDX":{"label":"T-Bills","type":"table"}}}})
  self.assertEqual(p["PDX"][0]["labels"],["Positions","T-Bills"])
  self.assertEqual(classify(p["PDX"]),"official_menu_exact_leaf")
  self.assertEqual(classify(p["GROUP"]),"nonleaf_menu_only")
 def test_conflict(self):
  p=menu_paths({"PDX":{"label":"Parent","type":"menu","submenu":{"PDX":{"label":"Leaf","type":"table"}}}})
  self.assertEqual(classify(p["PDX"]),"ambiguous_menu_paths")
 def test_unavailable(self):
  self.assertEqual(classify([]),"unavailable")
 def test_no_inference(self):
  with self.assertRaises(ValueError):menu_paths({"PDX":{"label":"","type":"table"}})
 def test_regime(self):
  base={"regimes":[{"regime":k,"regime_start":a,"regime_end":b,"keys":1,"series":[{"keyid":"PDX","description":None,"description_status":"unavailable"}]} for k,a,b in REGIMES]}
  menus={k:{"startdate":a,"enddate":b,"label":k,"jsonMenu":{"PDX":{"label":k,"type":"table"}}} for k,a,b in REGIMES}
  result=enrich(base,menus,{},"hash")
  for r in result["regimes"]:
   s=r["series"][0];self.assertIsNone(s["description"]);self.assertEqual(s["menu_paths"][0]["labels"],[r["regime"]])
  menus[REGIMES[0][0]]["startdate"]="2020-01-01"
  with self.assertRaises(ValueError):enrich(base,menus,{},"hash")
 def test_envelope(self):
  with self.assertRaises(ValueError):read_menu(b'{"data":[]}')
