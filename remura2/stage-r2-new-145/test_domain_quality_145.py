import unittest, copy
from domain_quality_145 import assess, READY, PARTIAL, BLOCKED, MISSING, ZERO
def fixture():
    w={"sum_volume":10,"vwap":1,"sigma":0,"valid_observed":True,"coverage_contiguous_from_anchor":True,"anchor_open_observed":True}
    return {"snapshot":{"confirmed":True,"quality":{"bar_closed":True},"ohlc":{"open":1,"high":2,"low":0,"close":1},"delta_intrabar":0,"effort":1,"signed_result_atr":0,"efficiency":0,"footprint":{"available":True,"total":10,"buy":5,"sell":5,"delta":0}},
    "delta_qa":{"science_eligible":True,"valid":True,"m1_count":5,"m1_valid":True,"m1_m5_ohlc_match":True,"m1_m5_volume_match":True,"bound_ok":True,"lookback_ready":True,"footprint_totals_consistent":True,"footprint_rows_scanned":True,"footprint_rows_consistent":True},
    "chart":{"volume":10},"cvd":{"continuous":True,"complete":True,"eligible":True,"day_valid":True,"trusted_delta":0,"segment_cvd":0,"daily_cvd":0},
    "footprint_detail":{"status":"COMPLETE_ARRAY","total_rows":1,"sent_rows":1,"rows":[[]]},"vwap_day":copy.deepcopy(w),"vwap_week":copy.deepcopy(w)}
class DomainTest(unittest.TestCase):
    def test_all_ready_even_zero_delta(self):self.assertEqual(set(assess(fixture()).values()),{READY})
    def test_invalid_delta_independent(self):
        z=fixture();z["delta_qa"]["science_eligible"]=False
        q=assess(z);self.assertEqual((q["PRICE"],q["DELTA"],q["ER"],q["FP_DETAIL"]),(READY,BLOCKED,BLOCKED,READY))
    def test_zero_and_missing_volume(self):
        z=fixture();z["chart"]["volume"]=0;z["snapshot"]["footprint"]["total"]=0
        q=assess(z);self.assertEqual((q["PRICE"],q["CHART_VOLUME"],q["DELTA"],q["FP_SUMMARY"]),(READY,ZERO,ZERO,ZERO))
        z["chart"]["volume"]=None;self.assertEqual(assess(z)["CHART_VOLUME"],MISSING)
    def test_lookback(self):
        z=fixture();z["delta_qa"]["lookback_ready"]=False;self.assertEqual(assess(z)["ER"],BLOCKED)
    def test_efficiency_null(self):
        z=fixture();z["snapshot"]["efficiency"]=None;self.assertEqual(assess(z)["ER"],BLOCKED)
    def test_partial_fp_distinct(self):
        z=fixture();z["footprint_detail"].update(status="PARTIAL_SIZE_LIMIT",total_rows=2)
        q=assess(z);self.assertEqual((q["FP_SUMMARY"],q["FP_DETAIL"]),(READY,PARTIAL))
    def test_fp_rows_bad(self):
        z=fixture();z["delta_qa"]["footprint_rows_consistent"]=False;self.assertEqual(assess(z)["FP_DETAIL"],BLOCKED)
    def test_fp_chart_numeric_difference_not_gate(self):
        z=fixture();z["chart"]["volume"]=9;self.assertEqual(assess(z)["FP_SUMMARY"],READY)
    def test_daily_partial(self):
        z=fixture();z["cvd"]["day_valid"]=False;z["cvd"]["daily_cvd"]=None
        q=assess(z);self.assertEqual((q["CVD_SEGMENT"],q["CVD_DAY"]),(READY,PARTIAL))
    def test_divergence_separate(self):
        z=fixture();z["cvd"]["eligible"]=False;self.assertEqual(assess(z)["CVD_DIVERGENCE_GATE"],BLOCKED)
    def test_anchors_independent(self):
        z=fixture();z["vwap_week"]["coverage_contiguous_from_anchor"]=False
        q=assess(z);self.assertEqual((q["VWAP_DAY"],q["VWAP_WEEK"]),(READY,PARTIAL))
    def test_no_price_if_unclosed_or_invalid(self):
        z=fixture();z["snapshot"]["confirmed"]=False;self.assertEqual(assess(z)["PRICE"],BLOCKED)
        z=fixture();z["snapshot"]["ohlc"]["close"]=3;self.assertEqual(assess(z)["PRICE"],BLOCKED)
    def test_cvd_missing_trusted_delta(self):
        z=fixture();z["cvd"]["trusted_delta"]=None;self.assertEqual(assess(z)["CVD_SEGMENT"],BLOCKED)
if __name__=="__main__":unittest.main()
