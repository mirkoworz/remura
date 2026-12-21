"""Static and reference-model tests, not a Pine compiler or actual feed replay."""
from itertools import product
from pathlib import Path
import hashlib
import unittest

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "REMURA-ALL-IN-ONE-v1.0.0-rc3.3-MULTIMARKET.pine"
NEW = ROOT / "REMURA-ALL-IN-ONE-v1.0.0-rc3.4-MULTIMARKET.pine"


def section(text, start, end):
    return text[text.index(start):text.index(end, text.index(start))]


class RC34(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = OLD.read_text()
        cls.b = NEW.read_text()

    def test_baseline_pinned(self):
        self.assertEqual(hashlib.sha256(OLD.read_bytes()).hexdigest(),
                         "90decf18e9667b9e22e0e099cb3aa7ae22c118adbfc97b80d7d75617b4eeeef2")

    def test_sender_exact_except_version_and_array_reuse(self):
        a = self.a[self.a.index("bool telemetryEnabled ="):].replace("rc3.3", "rc3.4").replace("RC3.3", "RC3.4").replace("for fr in fp.rows()", "for fr in fpDiagRows")
        b = self.b[self.b.index("bool telemetryEnabled ="):]
        self.assertEqual(a, b)
        self.assertEqual(b.count("alert(envelope, alert.freq_once_per_bar_close)"), 1)
        self.assertIn("telemetryEnabled and qa_scope and barstate.isrealtime and barstate.isconfirmed", b)

    def test_footprint_native_and_math_identical(self):
        a, b = self.a, self.b
        self.assertEqual(section(a, "footprint fp = request.footprint(", "// Bound diagnostic work"),
                         section(b, "footprint fp = request.footprint(", "// Only row diagnostics"))
        self.assertEqual(section(a, "    fpRowsCount := array.size", "// POC come punto"),
                         section(b, "    fpRowsCount := array.size", "// POC come punto"))
        self.assertEqual(b.count("= request.footprint("), 1)
        self.assertEqual(b.count("fp.rows()"), 1)
        self.assertIn("if hasFootprint and fpRowsNeeded\n    fpDiagRows := fp.rows()", b)

    def test_scientific_sections_unchanged(self):
        for start, end in [
            ("// DELTA STIMATO DA TIMEFRAME INFERIORE", "// Ultimi tre eventi"),
            ("// === CVD D0.8 PORT", "plot(deltaBar,"),
            ("int swNyD = swNyDay(time)", "// Break displayed curves"),
            ("float dayAnchorPrice =", "if dayEligible"),
        ]:
            self.assertEqual(section(self.a, start, end), section(self.b, start, end))
        a = section(self.a, "// Retests refer", "// RT appare")
        b = section(self.b, "// Retests refer", "// RT appare")
        self.assertEqual(a, b.replace("if not collectorMode and showDailyLevels", "if showDailyLevels"))

    def test_consumer_gate_exhaustive_reference(self):
        # Independent boolean model of every downstream row-diagnostic consumer.
        checked = 0
        for realtime, confirmed, last, collector, poc, ready, has_delta, nonzero, effort_ok, has_fp in product([False, True], repeat=10):
            delta_ok = has_delta and nonzero
            old_poc_day_can_use = poc and confirmed and ready and delta_ok and effort_ok
            actual_payload_can_use = realtime and confirmed
            panel_can_use = last and not collector
            required = has_fp and (old_poc_day_can_use or actual_payload_can_use or panel_can_use)
            poc_candidate = poc and confirmed and ready and has_delta and nonzero and effort_ok
            new_gate = has_fp and ((realtime and confirmed) or (not collector and last) or poc_candidate)
            self.assertEqual(required, new_gate)
            if actual_payload_can_use and has_fp:
                self.assertTrue(new_gate)
            checked += 1
        self.assertEqual(checked, 1024)
        self.assertIn('bool fpRowsNeeded = (barstate.isrealtime and barstate.isconfirmed) or (not collectorMode and barstate.islast) or fpPocCandidate', self.b)

    def test_display_not_science(self):
        import re
        for name, count in (("plot", 37), ("plotshape", 9)):
            self.assertEqual(len(re.findall(r"^"+name+r"\(", self.a, re.M)), count)
            self.assertEqual(len(re.findall(r"^"+name+r"\(", self.b, re.M)), count)
        self.assertIn("if isPeak\n    lastPeakBar := bar_index\n    if not collectorMode", self.b)
        self.assertIn("bool collectorMode = input.bool(false", self.b)
        self.assertNotIn("collectorMode", self.b[self.b.index("bool telemetryEnabled ="):])
        self.assertNotIn("calc_bars_count=", self.b)


if __name__ == "__main__":
    unittest.main()
