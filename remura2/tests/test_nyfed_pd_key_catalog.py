import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from engine.nyfed_pd_key_catalog import definitions, inventory, publish


def catalog(label="Example description", regime="SBN2024"):
    a = json.dumps({"pd": {"timeseries": [
        {"seriesbreak": regime, "keyid": "KEY", "description": label}]}}).encode()
    b = f"Key Id,Label,Series Break\nKEY,{label},{regime}\n".encode()
    return a, b


class KeyCatalog(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.db = self.path / "archive.sqlite"
        with sqlite3.connect(self.db) as c:
            c.executescript("""CREATE TABLE captures(id,received_at);
                INSERT INTO captures VALUES ('hash','2026-12-18T00:00:00Z');
                CREATE TABLE observations(capture_id,regime,keyid,asof_date,value_numeric);
                INSERT INTO observations VALUES
                    ('hash','SBP2001','KEY','1998-01-28','5'),
                    ('hash','SBN2024','KEY','2024-07-03','2'),
                    ('hash','SBN2024','KEY','2024-07-10',NULL),
                    ('hash','SBN2024','UNKNOWN','2024-07-10','7');""")

    def get(self):
        return inventory(self.db, *catalog(), "csv_time", "json_time")

    def test_exact_regime_join_and_nulls(self):
        r = {row["regime"]: row for row in self.get()["regimes"]}
        self.assertEqual(r["SBP2001"]["missing_descriptions"], 1)
        self.assertIsNone(r["SBP2001"]["series"][0]["description"])
        self.assertEqual(r["SBN2024"]["described"], 1)
        self.assertEqual(r["SBN2024"]["keys"], 2)
        self.assertEqual(r["SBN2024"]["observations"], 3)
        self.assertEqual(r["SBN2024"]["series"][0]["numeric_observations"], 1)

    def test_whitespace_normalized_only(self):
        a,b = catalog("Example   description")
        self.assertEqual(len(definitions(a,b.replace(b"   ",b" "))),1)

    def test_mismatch_rejected(self):
        a,b = catalog()
        with self.assertRaises(ValueError):
            definitions(a,b.replace(b"Example",b"Wrong"))

    def test_duplicate_rejected(self):
        a,b = catalog()
        with self.assertRaises(ValueError):
            definitions(a,b + b"KEY,Example description,SBN2024\n")

    def test_missing_regime_definition_not_backfilled(self):
        a,b = catalog(regime="SBN2022")
        out=inventory(self.db,a,b,"csv_time","json_time")
        self.assertEqual(sum(r["described"] for r in out["regimes"]),0)
        self.assertEqual(out["catalog_keys_without_observation"][0]["regime"],"SBN2022")

    def test_multiple_captures_rejected(self):
        with sqlite3.connect(self.db) as c:
            c.execute("insert into captures values ('second','later')")
        with self.assertRaises(ValueError):
            self.get()

    def test_private_atomic_output(self):
        path=self.path/"report.json"
        publish(path,self.get())
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        self.assertEqual(json.loads(path.read_text())["version"],"R2-NEW.080")
