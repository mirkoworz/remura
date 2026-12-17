"""R2-NEW.044 audit fixtures, never write to the real archive."""
import unittest
from engine.tv_science_v3_pilot_audit import audit_payload
from test_tradingview_science_v3 import fixture

def sample():
    x=fixture();s=x["snapshot"];s["ohlc"].update(open=1,high=2,low=.5,close=1.5)
    x["chart"].update(mintick=.01,volume=50)
    s["footprint"].update(buy=17,sell=10,delta=7,total=27)
    x["delta_qa"].update(m1_m5_ohlc_match=True,m1_m5_volume_match=True,reason="OK")
    x["cvd"].update(eligible=False,trusted_delta=None)
    w={"valid_observed":True,"vwap":1.5,"sigma":.1,"coverage_contiguous_from_anchor":True}
    for i in (1,2,3):w["upper"+str(i)]=1.5+i*.1;w["lower"+str(i)]=1.5-i*.1
    x["vwap_day"]=dict(w);x["vwap_week"]=dict(w)
    return x

class Audit(unittest.TestCase):
    def test_consistent(self):
        q=audit_payload(sample())
        for k in ("m1_complete","m1_ohlc_match","m1_volume_match","ohlc_flag_agrees","volume_flag_agrees","footprint_totals_match","vwap_day_bands_match","cvd_eligible_consistent"):
            self.assertTrue(q[k],k)
    def test_price_disagreement(self):
        x=sample();x["snapshot"]["ohlc"]["close"]=1.6
        q=audit_payload(x);self.assertFalse(q["m1_ohlc_match"]);self.assertFalse(q["ohlc_flag_agrees"])
    def test_volume_disagreement(self):
        x=sample();x["chart"]["volume"]=60
        self.assertFalse(audit_payload(x)["m1_volume_match"])
    def test_footprint_disagreement(self):
        x=sample();x["footprint_detail"]["rows"][0][4]=0
        self.assertFalse(audit_payload(x)["footprint_totals_match"])
    def test_gap(self):
        x=sample();x["m1"]["rows"][1][0]+=1
        self.assertFalse(audit_payload(x)["m1_complete"])
    def test_vwap_and_cvd(self):
        x=sample();x["vwap_week"]["upper2"]=5;x["cvd"]["eligible"]=True
        q=audit_payload(x);self.assertFalse(q["vwap_week_bands_match"]);self.assertFalse(q["cvd_eligible_consistent"])