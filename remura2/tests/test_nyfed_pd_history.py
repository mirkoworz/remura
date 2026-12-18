import io,tempfile,unittest,sqlite3
from pathlib import Path
from collectors.nyfed_pd_history import rows,regime,import_csv
T="2026-12-18T07:51:00Z"
HEADER='"As Of Date","Time Series","Value (millions)"\n'
class History(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(regime("2024-07-02",T),"SBN2022")
        self.assertEqual(regime("2024-07-03",T),"SBN2024")
    def test_values(self):
        r=list(rows(io.StringIO(HEADER+"2024-07-03,PDX,-1\n2024-07-03,PDY,*\n"),T))
        self.assertEqual(r[0][-1],"-1");self.assertIsNone(r[1][-1])
    def test_bad(self):
        for v in ("2027-01-01,PDX,1","2024-07-03,PDX,NaN","2024-02-31,PDX,1"):
            with self.assertRaises(ValueError):list(rows(io.StringIO(HEADER+v),T))
    def test_import(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);raw=p/"raw.csv";raw.write_text(HEADER+"2024-07-03,PDX,2\n");db=p/"history.sqlite"
            self.assertEqual(import_csv(raw,db,T,require_all=False)["rows"],1)
            with sqlite3.connect(db) as c:self.assertEqual(c.execute("SELECT value_numeric FROM observations").fetchone()[0],"2")
            with self.assertRaises(FileExistsError):import_csv(raw,db,T,require_all=False)
    def test_duplicates(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);raw=p/"raw.csv";raw.write_text(HEADER+"2024-07-03,PDX,2\n"*2);db=p/"history.sqlite"
            with self.assertRaises(sqlite3.IntegrityError):import_csv(raw,db,T,require_all=False)
            self.assertFalse(db.exists())
