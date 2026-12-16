"""Static contract regressions and independent reference examples, NOT a Pine compiler."""
import json
import re
import unittest
from pathlib import Path

PINE = Path(__file__).resolve().parents[1] / "REMURA-ALL-IN-ONE-v1.0.0-rc1-MULTIMARKET.pine"
SOURCE = PINE.read_text(encoding="utf-8")

def split_plus(expr):
    """Split top-level concatenation; respect Pine quoted strings and call parentheses."""
    parts, start, depth, quote, escape = [], 0, 0, False, False
    for i, ch in enumerate(expr):
        if quote:
            if escape: escape = False
            elif ch == "\\": escape = True
            elif ch == '"': quote = False
        elif ch == '"': quote = True
        elif ch in "([": depth += 1
        elif ch in ")]": depth -= 1
        elif ch == "+" and depth == 0:
            parts.append(expr[start:i].strip())
            start = i + 1
    if depth or quote: raise ValueError(expr)
    return parts + [expr[start:].strip()]

def template(name, values):
    """Check JSON punctuation in actual Pine concatenations with typed placeholders."""
    initial = re.findall(r"^\s*string " + re.escape(name) + r" = (.+)$", SOURCE, re.M)
    if len(initial) != 1: raise ValueError(name)
    append = re.findall(r"^\s*" + re.escape(name) + r" \+= (.+)$", SOURCE, re.M)
    def render(part):
        if part.startswith('"'): return json.loads(part)
        if part.startswith("tvQuote("): return '"fixture"'
        if part.startswith(("tvNum(", "tvInt(")): return "null"
        if part.startswith("str.tostring("): return "false"
        if part.startswith("("): return "null"
        if part in values: return values[part]
        raise ValueError("unhandled expression: " + part)
    return "".join(render(p) for expr in initial + append for p in split_plus(expr))

def envelope_fixture():
    values = {"mRows":"[]", "fpRowsJson":"null"}
    for name in ("payload","config","cvd","ext_clock","ext_chart","ext_delta_qa",
                 "ext_level_state","ext_cvd_quality","ext_vwap_configuration",
                 "ext_vwap_day","ext_vwap_week","core","fpTail"):
        values[name] = template(name, values)
    return json.loads(values["core"] + values["fpTail"])

def classified_delta(rows, previous=None, sign=0):
    """Independent model of the intended price-direction classification."""
    delta, unknown = 0, 0
    for o,c,v in rows:
        direction = 1 if c>o else -1 if c<o else sign if previous is None else 1 if c>previous else -1 if c<previous else sign
        if direction == 0 and v>0: unknown += v
        delta += direction*v
        previous,sign = c,direction
    return (None if unknown else delta), unknown

class PineCandidateTests(unittest.TestCase):
    def test_scope_and_version(self):
        scope = re.search(r"^bool qa_scope = (.+)$", SOURCE, re.M).group(1)
        self.assertIn("chart.is_standard",scope)
        self.assertIn("timeframe.multiplier == 5",scope)
        self.assertNotIn("EURUSD",scope)
        self.assertIn('string lowerTF = "1"',SOURCE)
        self.assertIn("1.0.0-rc1",SOURCE)

    def test_sender_default_and_no_old_schema(self):
        self.assertIn('bool telemetryEnabled = input.bool(false', SOURCE)
        self.assertIn("barstate.isrealtime and barstate.isconfirmed",SOURCE)
        self.assertEqual(len(re.findall(r"^\s+alert\(",SOURCE,re.M)),1)
        self.assertNotIn("remura.tv.flow.science.v2",SOURCE)
        self.assertNotRegex(SOURCE,r"strategy\.(entry|order|exit)\(")

    def test_footprint_and_plot_budget(self):
        self.assertEqual(len(re.findall(r"^[^/\n]*=\s*request\.footprint\(",SOURCE,re.M)),1)
        # This counts calls, not compiler-generated plot counts.
        self.assertLessEqual(len(re.findall(r"^plot\w*\(",SOURCE,re.M)),64)

    def test_template_json_and_sections(self):
        o=envelope_fixture()
        self.assertEqual(o["schema"],"remura.tv.flow.science.v3")
        self.assertEqual(set(o),{"schema","snapshot","configuration","cvd","clock","chart","delta_qa","level_state","cvd_quality","vwap_configuration","vwap_day","vwap_week","m1","footprint_bounds","footprint_detail"})
        self.assertEqual(o["snapshot"]["schema"],"remura.tv.flow.science.snapshot.v3")
        self.assertIn("event_id",o["snapshot"])
        self.assertIn("delta_intrabar_ratio",o["snapshot"])
        self.assertTrue({"hidden_bull","hidden_bear","unknown_direction_volume","pivot_close_ms"}<=set(o["cvd"]))
        self.assertTrue({"ticker_standard","instrument_type","base_currency","quote_currency","pointvalue","volume_type"}<=set(o["chart"]))
        self.assertIn("anchor_open_observed",o["vwap_day"])
        self.assertIn("anchor_open_observed",o["vwap_week"])
        self.assertEqual(len(o["m1"]["columns"]),7)
        self.assertEqual(len(o["footprint_detail"]["columns"]),8)

    def test_size_checks_before_concat(self):
        self.assertIn("str.length(core) + str.length(fpTail) <= 36000", SOURCE)
        self.assertIn("str.length(core) + str.length(omittedTail) <= 36000", SOURCE)
        self.assertIn("CORE_SIZE_LIMIT",SOURCE)
        self.assertIn("ENVELOPE_SIZE_LIMIT",SOURCE)
        self.assertIn("str.length(frText) + 2 > 28000",SOURCE)

    def test_retest_not_visibility_gated(self):
        retest=SOURCE.split("// RETEST:",1)[1].split("// RT appare",1)[0]
        self.assertNotIn("and showDailyLevels",retest)
        self.assertNotIn("if showPrevDay",retest)
        self.assertIn("bar_index > originBar",retest)

    def test_quality_missing_and_repeat_distinct(self):
        self.assertIn("else if not qa_m1OK",SOURCE)
        self.assertIn("cvd_unknownVolume > 0",SOURCE)
        self.assertIn("qa_repeatWarning",SOURCE)
        self.assertIn("qa_ok and not qa_repeatWarning",SOURCE)
        self.assertIn("na(x) ? \"null\"",SOURCE)
        self.assertIn("time_close[cvd_rightBars]",SOURCE)

    def test_reference_delta_known(self):
        self.assertEqual(classified_delta([(1,2,10),(2,2,5),(2,1,7)]),(8,0))

    def test_reference_delta_unknown_not_zero(self):
        self.assertEqual(classified_delta([(1,1,10),(1,2,5)]),(None,10))
        self.assertEqual(classified_delta([(1,1,0),(1,2,5)]),(5,0))

    def test_reference_delta_previous_context(self):
        self.assertEqual(classified_delta([(1,1,10)],previous=2,sign=-1),(-10,0))

    def test_no_actual_provider_identity_in_scope(self):
        should_emit=re.search(r"^bool shouldEmit = (.+)$", SOURCE,re.M).group(1)
        self.assertNotIn("EURUSD",should_emit)
        self.assertIn("qa_scope",should_emit)
        self.assertIn("syminfo.tickerid +",SOURCE)
        self.assertIn("syminfo.session +",SOURCE)
