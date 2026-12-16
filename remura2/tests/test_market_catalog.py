import unittest
from engine.market_catalog import catalog, canonical, mappings, resolve, capacity_scenario, export

class MarketCatalogTests(unittest.TestCase):
    def test_universe(self):
        rows = list(catalog().values())
        self.assertEqual(len(rows), 38)
        self.assertEqual(sum(m.priority == "core" for m in rows), 34)
        self.assertEqual(sum(m.group == "forex" for m in rows), 28)
        self.assertEqual(len({m.canonical for m in rows}), 38)

    def test_alias(self):
        self.assertEqual(canonical("GER30"), "DAX40")
        self.assertEqual(canonical("DAX40"), "DAX40")
        for s in ("FX:EURUSD", "NQ1!", "GER40", None):
            with self.assertRaises(ValueError): canonical(s)

    def test_observed_only(self):
        self.assertEqual(resolve("ctrader", "ctrader_fp_live", "EURUSD"), "EURUSD")
        for key in (("tradingview", "FX", "FX:EURUSD"), ("ctrader", "FP Trading LIVE", "EURUSD"),
                    ("ctrader", "ctrader_fp_live", "GBPUSD")):
            with self.assertRaises(ValueError): resolve(*key)

    def test_mappings(self):
        rows = mappings()
        self.assertEqual(len(rows), 77)
        self.assertEqual(sum(m.status == "observed_local" for m in rows), 1)
        self.assertTrue(all(m.canonical in catalog() for m in rows))
        self.assertTrue(all(m.instrument_type == "unknown" for m in rows if m.status == "candidate"))
        self.assertFalse(export()["production_enabled"])

    def test_capacity(self):
        self.assertEqual(capacity_scenario(34, 5, 36000)["messages_per_day"], 9792)
        self.assertEqual(capacity_scenario(38, 5, 36000), {"messages_per_day": 10944, "raw_bytes_per_day": 393984000})
        for args in ((39,5,1),(34,7,1),(34,5,0),(True,5,1)):
            with self.assertRaises(ValueError): capacity_scenario(*args)
