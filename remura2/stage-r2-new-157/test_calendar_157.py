import unittest
from datetime import datetime
from calendar_policy_157 import *
from vwap_audit_157 import recompute
from collections import Counter
class Tests(unittest.TestCase):
    def setUp(self):
        self.id=('OANDA:XAGUSD','regular','profile-1','abc','America/New_York')
        self.e={'kind':'EXACT_CHART','identity':self.id,'provenance_sha256':'a'*64,'available_ms':0,'start_ms':0,'end_ms':6*M5,'open_intervals':[(M5,3*M5),(4*M5,6*M5)]}
        self.obs=[(M5,2*M5),(2*M5,3*M5),(4*M5,5*M5),(5*M5,6*M5)]
    def check(self,e=None,obs=None,identity=None,asof=6*M5):
        return trace_calendar(identity if identity is not None else self.id,0,6*M5,obs if obs is not None else self.obs,e if e is not None else self.e,asof)
    def test_exact_breaks_and_late_open(self):self.assertEqual(self.check(),'EXACT_TRACE_MATCH_RESEARCH_ONLY')
    def test_candidate(self):self.assertEqual(self.check(dict(self.e,kind='BROKER_CANDIDATE')),'CALENDAR_UNVERIFIED')
    def test_unknown(self):self.assertEqual(self.check({}),'CALENDAR_UNVERIFIED')
    def test_later_evidence(self):self.assertEqual(self.check(dict(self.e,available_ms=7*M5)),'CALENDAR_UNVERIFIED')
    def test_wrong_identity(self):self.assertEqual(self.check(identity=('other',)),'CALENDAR_UNVERIFIED')
    def test_missing_open(self):self.assertEqual(self.check(obs=self.obs[1:]),'TRACE_MISMATCH')
    def test_missing_inside(self):self.assertEqual(self.check(obs=self.obs[:1]+self.obs[2:]),'TRACE_MISMATCH')
    def test_overlap(self):self.assertEqual(self.check(dict(self.e,open_intervals=[(0,3*M5),(2*M5,6*M5)])),'CALENDAR_MALFORMED')
    def test_out_of_scope(self):self.assertEqual(self.check(dict(self.e,start_ms=M5)),'CALENDAR_OUT_OF_SCOPE')
    def test_dst(self):
        a=civil_ms(datetime(2026,3,7,17),'America/New_York')
        b=civil_ms(datetime(2026,3,8,17),'America/New_York')
        self.assertEqual(b-a,23*3600000)
        a=civil_ms(datetime(2026,10,31,17),'America/New_York')
        b=civil_ms(datetime(2026,11,1,17),'America/New_York')
        self.assertEqual(b-a,25*3600000)
    def test_dst_ambiguous(self):
        with self.assertRaises(ValueError):civil_ms(datetime(2026,11,1,1,30),'America/New_York')
        with self.assertRaises(ValueError):civil_ms(datetime(2026,3,8,2,30),'America/New_York')
    def test_classify(self):
        v=dict(anchor_ms=0,first_observed_open_ms=M5,bars_observed=2,gap_transitions_observed=0,valid_observed=True,coverage_contiguous_from_anchor=False,anchor_open_observed=False,vwap=20,sigma=1,sum_volume=10)
        self.assertEqual(classify(v,2*M5,3*M5,0)['reason'],'LATE_FIRST_ONLY')
        self.assertEqual(classify(dict(v,gap_transitions_observed=1),3*M5,4*M5,0)['reason'],'LATE_FIRST_AND_GAPS')
        self.assertEqual(classify(dict(v,coverage_contiguous_from_anchor=True),2*M5,3*M5,0)['reason'],'INCONSISTENT_FLAGS')
        self.assertEqual(classify(v,2*M5,3*M5,M5)['reason'],'INCONSISTENT_METADATA')
    def test_transition(self):
        p=dict(open=0,close=M5,n=1,g=0)
        self.assertEqual(transition(p,dict(open=2*M5,close=3*M5,n=2,g=1)),'SOURCE_GAP_OBSERVED')
        self.assertEqual(transition(p,dict(open=2*M5,close=3*M5,n=3,g=0)),'ARCHIVE_MISSING_SOURCE_BARS')
        self.assertEqual(transition(p,dict(open=2*M5,close=3*M5,n=2,g=0)),'COUNTER_DISCONTINUITY')
    def test_recompute(self):
        a=dict(open=0,close=M5,first=0,n=1,g=0,reset=True,valid=True,conflict=0,price=10,vol=2,vwap=10,sigma=0,sum=2,sha='a',tz='UTC')
        b=dict(a,open=2*M5,close=3*M5,n=2,g=1,reset=False,price=20,vol=2,vwap=15,sigma=5,sum=4,sha='b')
        c=Counter();g=Counter();recompute([a,b],c,g)
        self.assertEqual(c['recompute:MATCH'],2)
        self.assertEqual(c['transition:SOURCE_GAP_OBSERVED'],1)
        c=Counter();recompute([b],c,Counter());self.assertEqual(c['recompute:UNAVAILABLE_FULL_EPOCH'],1)
        c=Counter();recompute([a,dict(b,vwap=16)],c,Counter());self.assertEqual(c['recompute:MISMATCH'],1)
if __name__=='__main__':unittest.main()
