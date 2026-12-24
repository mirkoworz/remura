"""New trace parser/diagnostic tests only. No live reads or calendar promotion."""
import csv
import tempfile
import unittest
from pathlib import Path
import trace_165 as T

SYM="OANDA:XAGUSD"
with (T.PRIVATE/"XAGUSD-157.csv").open(newline="",encoding="utf-8-sig") as f:
    ROWS=list(csv.DictReader(f))

def edit(row,**changes):
    d=dict(x.split("=",1) for x in row["Messaggio"].split("|")[1:]);d.update(changes)
    return {**row,"Messaggio":"R157|"+"|".join(k+"="+str(v) for k,v in d.items())}

class TraceTests(unittest.TestCase):
    def trace(self,rows):
        with tempfile.TemporaryDirectory(dir=T.PRIVATE) as d:
            f=Path(d)/"input.csv"
            with f.open("w",newline="",encoding="utf-8") as s:
                w=csv.DictWriter(s,fieldnames=("Data","Messaggio"));w.writeheader();w.writerows(rows)
            return T.trace_file(f,SYM)
    def test_scope_and_strict_flags(self):
        for row in (edit(ROWS[0],standard="OANDA:XAUUSD"),edit(ROWS[0],market="false"),
                    edit(ROWS[0],first_regular="true"),edit(ROWS[0],realtime="False")):
            with self.assertRaises(ValueError):T.parse_trace(row["Messaggio"],SYM)
    def test_numbers_and_clock(self):
        for row in (edit(ROWS[0],volume="-1"),edit(ROWS[0],hlc3="NaN"),edit(ROWS[0],volume="1e999"),
                    edit(ROWS[0],observed="1797496800000")):
            with self.assertRaises(ValueError):T.parse_trace(row["Messaggio"],SYM)
    def test_duplicate_key(self):
        with self.assertRaises(ValueError):T.parse_trace(ROWS[0]["Messaggio"]+"|volume=1",SYM)
    def test_duplicate_bar(self):
        with self.assertRaises(ValueError):self.trace([ROWS[0],ROWS[0]])
    def test_missing_bar_detected(self):
        with self.assertRaises(ValueError):self.trace([ROWS[0],ROWS[2]])
    def test_unexplained_gap_if_prev_close_adjusted(self):
        r=T.parse_trace(ROWS[0]["Messaggio"],SYM)
        rr,s=self.trace([ROWS[0],edit(ROWS[2],prev_close=str(r["close"]))])
        self.assertEqual(s["internal_unexplained_gaps"],1)
        self.assertTrue(T.moments(rr)[rr[-1]["close"]][1]["day"]["internal_gap"])
    def test_truncated_prefix(self):
        rr,s=self.trace(ROWS[:3])
        self.assertFalse(s["periods"]["day"][0]["start_observed"])
        self.assertFalse(T.moments(rr)[rr[-1]["close"]][1]["week"]["start_observed"])
    def test_actual_first_boundary(self):
        rr,s=self.trace(ROWS[:161])
        self.assertEqual(s["gaps"][0]["classification"],"SOURCE_SESSION_BOUNDARY_OBSERVED")
        self.assertEqual(s["gaps"][0]["duration_minutes"],60)
        self.assertEqual(s["calendar_status"],"CALENDAR_UNVERIFIED")
        self.assertTrue(T.moments(rr)[rr[-1]["close"]][1]["day"]["start_observed"])
if __name__=="__main__":unittest.main(verbosity=2)
