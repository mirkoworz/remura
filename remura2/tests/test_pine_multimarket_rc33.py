"""Static contract regressions and independent reference examples, NOT a Pine compiler."""
import json
import re
import unittest
from pathlib import Path

PINE = Path(__file__).resolve().parents[1] / "REMURA-ALL-IN-ONE-v1.0.0-rc3.3-MULTIMARKET.pine"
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

class PineRC33Tests(unittest.TestCase):
    def test_scope_and_version(self):
        scope = re.search(r"^bool qa_scope = (.+)$", SOURCE, re.M).group(1)
        self.assertIn("chart.is_standard",scope)
        self.assertIn("timeframe.multiplier == 5",scope)
        self.assertNotIn("EURUSD",scope)
        self.assertIn('string lowerTF = "1"',SOURCE)
        self.assertIn("1.0.0-rc3.3",SOURCE)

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
        self.assertIn("usedChars + addChars > fpBudget",SOURCE)

    def test_retest_not_visibility_gated(self):
        retest=SOURCE.split("// RETEST:",1)[1].split("// RT appare",1)[0]
        self.assertNotIn("and showDailyLevels",retest)
        self.assertNotIn("if showPrevDay",retest)
        self.assertIn("bar_index > originBar",retest)

    def test_quality_missing_and_repeat_distinct(self):
        self.assertIn("else if not qa_m1OK",SOURCE)
        self.assertIn("cvd_unknownVolume > 0",SOURCE)
        self.assertIn("qa_repeatWarning",SOURCE)
        self.assertIn("qa_ok and qa_volumeMatch and not qa_repeatWarning",SOURCE)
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

    def test_futures_identity_and_no_roll_claim(self):
        c=envelope_fixture()["chart"]
        self.assertTrue({"futures_root","futures_expiration_ms","futures_continuous","futures_current_contract","futures_roll_history_verified"}<=set(c))
        self.assertFalse(c["futures_roll_history_verified"])
        self.assertIn("syminfo.current_contract",SOURCE)
        self.assertIn("syminfo.expiration_date",SOURCE)

    def test_confirmed_pivot_no_early_mode(self):
        self.assertIn('input.int(2, "Pivot: barre destre conferma"',SOURCE)
        self.assertIn("cvd_configOK and barstate.isconfirmed",SOURCE)
        self.assertNotRegex(SOURCE,r"offset\s*=\s*-")
        q=envelope_fixture()["cvd_quality"]
        self.assertTrue({"low_old_close_ms","low_old_price","low_new_price","low_old_cvd","low_new_cvd","high_old_close_ms","high_new_cvd","hidden_count_today"}<=set(q))

    def test_reconcile_and_clean_lookback(self):
        q=envelope_fixture()["delta_qa"]
        self.assertTrue({"m1_m5_ohlc_match","m1_m5_volume_match","m1_minus_m5_volume","science_eligible","footprint_totals_consistent"}<=set(q))
        self.assertIn("ta.lowest(qa_scienceOK[1]",SOURCE)
        self.assertIn("if barstate.isconfirmed and qa_scienceOK",SOURCE)
        self.assertIn("else if not qa_volumeMatch or qa_vol <= 0",SOURCE)

    def test_retest_pre_insertion(self):
        self.assertLess(SOURCE.index("// RETEST:"),SOURCE.index("if dayEligible"))
        self.assertIn("array.set(dayRetestOrigin, i, array.get(dayOriginCloseMs, i))",SOURCE)
        q=envelope_fixture()["level_state"]
        self.assertEqual(q["retest_rank_basis"],"PRE_INSERTION")
        self.assertIn("retest_day3_origin_ms",q)

    def test_vwap_coverage_distinct_from_observed(self):
        o=envelope_fixture()
        for k in ("vwap_day","vwap_week"):
            self.assertIn("coverage_contiguous_from_anchor",o[k])
            self.assertIn("valid_observed",o[k])
        self.assertIn("swGapD == 0",SOURCE)
        self.assertIn("swGapW == 0",SOURCE)

    def test_graphics_retained(self):
        self.assertEqual(len(re.findall(r"table\.new\(",SOURCE)),4)
        self.assertEqual(len(re.findall(r"^plot\(",SOURCE,re.M)),37)
        self.assertEqual(len(re.findall(r"^plotshape\(",SOURCE,re.M)),9)
        self.assertEqual(len(re.findall(r"table\.cell\(",SOURCE)),148)
        self.assertIn('options=["COMPLETO", "FOOTPRINT", "RADAR"]',SOURCE)

    def test_owner_continuous_only_scope(self):
        self.assertIn('str.endswith(syminfo.ticker, "1!")',SOURCE)
        line=re.search(r"^bool tvApprovedFutureRoot = (.+)$",SOURCE,re.M).group(1)
        self.assertEqual(set(re.findall(r'syminfo.root == "([^"]+)"',line)),{"NQ","ES","YM","GC","SI","CL","6E","6B","6J","MNQ","MES","MYM","MGC","SIL","MCL","M6E","M6B","MJY"})
        self.assertIn("and tvFutureScope",re.search(r"^bool qa_scope = (.+)$",SOURCE,re.M).group(1))
        self.assertIn('syminfo.ticker == "QQQ" and syminfo.prefix == "NASDAQ"',SOURCE)

    def test_roll_boundary_resets(self):
        self.assertIn("barstate.isrealtime and barstate.isconfirmed and tvContractKnown",SOURCE)
        self.assertIn("tvCurrentContract != tvLastLiveContract",SOURCE)
        self.assertIn("qa_volumeMatch and not qa_repeatWarning and not tvRollObserved",SOURCE)
        self.assertIn('reason := "ROLLOVER_LIVE_OSSERVATO"',SOURCE)
        self.assertIn('if timeframe.change("1W") or tvRollObserved',SOURCE)
        self.assertIn("tvRollObserved or tvRollObserved[1]",SOURCE)
        self.assertIn("swScope and not tvRollObserved and swNoStraddle",SOURCE)
        self.assertIn("futures_roll_observed_live",envelope_fixture()["chart"])

    def test_footprint_rows_and_partial_contract(self):
        o=envelope_fixture()
        self.assertIn("sent_rows",o["footprint_detail"])
        self.assertIn("footprint_rows_consistent",o["delta_qa"])
        self.assertIn("footprint_buy_stack_max",o["delta_qa"])
        self.assertIn("PARTIAL_COUNT_LIMIT",SOURCE)
        self.assertIn("PARTIAL_SIZE_LIMIT",SOURCE)
        self.assertIn("fpSentCount >= 2048",SOURCE)
        self.assertIn("array.join(encodedRows",SOURCE)
        self.assertIn("36000 - str.length(core) - 512",SOURCE)
        self.assertNotIn("fpCount > 512",SOURCE)

    def test_reference_prefix_budget(self):
        # Independent reference, not execution of Pine.
        def pack(rows, budget, limit=2048):
            out=[]; used=2; status="COMPLETE_ARRAY"
            for row in rows:
                if len(out)>=limit:
                    status="PARTIAL_COUNT_LIMIT";break
                extra=len(row)+bool(out)
                if used+extra>budget:
                    status="PARTIAL_SIZE_LIMIT";break
                out.append(row);used+=extra
            return out,status,used
        rows=["[1,2]","[3,4]","[5,6]"]
        self.assertEqual(pack(rows,19),(rows,"COMPLETE_ARRAY",19))
        self.assertEqual(pack(rows,18),(rows[:2],"PARTIAL_SIZE_LIMIT",13))
        self.assertEqual(pack(rows,6),([],"PARTIAL_SIZE_LIMIT",2))
        self.assertEqual(pack(rows,100,2),(rows[:2],"PARTIAL_COUNT_LIMIT",13))
        self.assertEqual(pack(rows,7),(rows[:1],"PARTIAL_SIZE_LIMIT",7))

    def test_reference_adjacent_stack(self):
        def stack(rows,tick):
            last=None;run=best=0
            for lo,hi,flag in rows:
                adjacent=last is not None and abs(lo-last)<=tick*0.5
                run=(run+1 if adjacent else 1) if flag else 0
                best=max(best,run);last=hi
            return best
        self.assertEqual(stack([(0,1,True),(1,2,True),(3,4,True)],0.1),2)
        self.assertEqual(stack([(0,1,True),(1,2,False),(2,3,True)],0.1),1)
        self.assertEqual(stack([],0.1),0)

    def test_quality_display_consistency(self):
        self.assertIn("qa_lastOK := qa_scienceOK",SOURCE)
        self.assertIn("showDailyLevels and dailyRetest and qa_scope",SOURCE)
        self.assertIn("imbPair = fpRowsConsistent ?",SOURCE)
        self.assertIn("imbSummary = not fpRowsConsistent",SOURCE)

    def test_roll_atr_isolation(self):
        self.assertIn("atrSeedCount := 0",SOURCE)
        self.assertIn("atrSeedCount == 0 ? high-low",SOURCE)
        self.assertIn("atrSeedSum/14.0",SOURCE)
        self.assertIn("(13.0*atrPostRoll+trPostRoll)/14.0",SOURCE)
        self.assertIn("tvRollEpoch > 0 ? atrPostRoll : atrNative",SOURCE)
        self.assertIn("not swResetD and swKeyD == swKeyD[1]",SOURCE)
        self.assertIn("not swResetW and swKeyW == swKeyW[1]",SOURCE)
        # Independent arithmetic check: synthetic constant range 2, then TR 16.
        ranges=[2.0]*14
        a=sum(ranges)/14
        self.assertEqual(a,2)
        self.assertEqual((13*a+16)/14,3)
        # No sample from previous contract or transition is used in seed.
        self.assertEqual(sum(ranges)/14,2)

    def test_missing_string_serialization_guard(self):
        self.assertIn('tvQuote(string x) =>\n    if na(x)\n        "null"\n    else',SOURCE)

    def test_four_divergence_reference_truth_table(self):
        # Independent reference, not execution of Pine.
        def classify(low,old_p,new_p,old_c,new_c,pmin=5,cmin=10):
            pd=new_p-old_p;cd=new_c-old_c
            if low:
                return "regular_bull" if pd<-pmin and cd>cmin else "hidden_bull" if pd>pmin and cd<-cmin else None
            return "regular_bear" if pd>pmin and cd<-cmin else "hidden_bear" if pd<-pmin and cd>cmin else None
        self.assertEqual(classify(True,100,94,0,11),"regular_bull")
        self.assertEqual(classify(True,100,106,0,-11),"hidden_bull")
        self.assertEqual(classify(False,100,106,0,-11),"regular_bear")
        self.assertEqual(classify(False,100,94,0,11),"hidden_bear")
        self.assertIsNone(classify(True,100,95,0,11))
        self.assertIsNone(classify(False,100,106,0,-10))
        self.assertIsNone(classify(True,100,94,0,-11))

    def test_lexical_delimiters(self):
        # Check balanced delimiters outside strings/comments, not full Pine grammar.
        stack=[]
        for line in SOURCE.splitlines():
            quote=False;esc=False
            for i,ch in enumerate(line):
                if quote:
                    if esc:esc=False
                    elif ch=="\\":esc=True
                    elif ch=='"':quote=False
                elif line[i:i+2]=="//":break
                elif ch=='"':quote=True
                elif ch in "([{":stack.append(ch)
                elif ch in ")]}":
                    self.assertTrue(stack)
                    self.assertEqual(stack.pop(),{")":"(","]":"[","}":"{"}[ch])
            self.assertFalse(quote,line)
        self.assertFalse(stack)

    def test_micro_patch_only(self):
        old=(PINE.parent/"REMURA-ALL-IN-ONE-v1.0.0-rc3.2-MULTIMARKET.pine").read_text()
        roots=("MNQ","MES","MYM","MGC","SIL","MCL","M6E","M6B","MJY")
        extension="".join(' or syminfo.root == "'+root+'"' for root in roots)
        self.assertEqual(SOURCE.count(extension),1)
        restored=SOURCE.replace(extension,"").replace("1.0.0-rc3.3","1.0.0-rc3.2").replace("RC3.3","RC3.2").replace("R2-NEW.036","R2-NEW.035").replace("| .036","| .035").replace("16/12/2026 22:56 CET","16/12/2026 19:27 CET")
        self.assertEqual(restored,old)
        self.assertEqual(len(re.findall(r"^plot\(",SOURCE,re.M)),37)
        self.assertEqual(len(re.findall(r"^plotshape\(",SOURCE,re.M)),9)
        for key in ("price_bull","price_bear","cvd_bull","cvd_bear","hidden_bull","hidden_bear"):
            self.assertIn(key,envelope_fixture()["cvd"])

    def test_continuous_reference(self):
        # Independent scope model, not an actual TradingView runtime test.
        line=re.search(r"^bool tvApprovedFutureRoot = (.+)$",SOURCE,re.M).group(1)
        roots=set(re.findall(r'syminfo.root == "([^"]+)"',line))
        def eligible(root,ticker):
            return root in roots and ticker.endswith("1!")
        for root in ("MNQ","MES","MYM","MGC","SIL","MCL","M6E","M6B","MJY"):
            self.assertTrue(eligible(root,root+"1!"))
            self.assertFalse(eligible(root,root+"2!"))
            self.assertFalse(eligible(root,root+"H2027"))
        self.assertFalse(eligible("M2K","M2K1!"))
        self.assertFalse(eligible("RTY","RTY1!"))
