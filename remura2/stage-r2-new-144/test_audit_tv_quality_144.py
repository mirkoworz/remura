import unittest
from audit_tv_quality_144 import selected,residual_fpc,event_group,stats_meta,stats_raw
from decimal import Decimal
def row(t,claim=1,status='COMPLETE_ARRAY',flag=0):
    return ('a'*64,f'FX:EURUSD|regular|5|{t}|profile-1|1.0.0-rc3.3','FX:EURUSD',t,t+100,t*1000+120000,'schema','cfg',status,0,claim,flag,100)
class T(unittest.TestCase):
    def test_select_endpoints(self):self.assertEqual(selected(list(range(10)),4),[0,3,6,9])
    def test_select_small(self):self.assertEqual(selected([1,2],32),[1,2])
    def test_select_one(self):self.assertEqual(selected([1,2],1),[2])
    def test_select_invalid(self):
        with self.assertRaises(ValueError):selected([1],0)
    def test_relation(self):
        self.assertEqual(residual_fpc(10,Decimal('10.0')),'EQUAL_NUMERIC')
        self.assertEqual(residual_fpc(9,10),'FP_LT_CHART')
        self.assertEqual(residual_fpc(11,10),'FP_GT_CHART')
        self.assertEqual(residual_fpc(None,0),'NOT_COMPARABLE_NUMERIC')
        self.assertEqual(residual_fpc(True,1),'NOT_COMPARABLE_NUMERIC')
    def test_event(self):self.assertEqual(event_group(row(300000)),('FX:EURUSD','regular','profile-1','1.0.0-rc3.3','cfg'))
    def test_event_mismatch(self):
        z=list(row(300000));z[3]=0
        with self.assertRaises(ValueError):event_group(z)
    def test_meta(self):
        z=stats_meta([row(300000),row(900000,0),row(900000,None,'PARTIAL_SIZE_LIMIT',1)])
        self.assertEqual((z['packets'],z['science_claim_true'],z['science_claim_false'],z['science_claim_unknown'],z['identity_conflicts']), (3,1,1,1,1))
        self.assertEqual((z['gap_transitions_observed_no_calendar'],z['nominal_m5_slots_between_observed_closes_not_missing_claim']), (1,1))
    def test_raw_no_gate(self):
        z=stats_raw([{'quality':{'science_eligible':True,'fp_chart_numeric_relation':'FP_LT_CHART','reason':'OK','volume_type':'n/a'}}])
        self.assertEqual(z['science_eligible'],1)
        self.assertEqual(z['science_true_fp_numeric_different'],1)
if __name__=='__main__':unittest.main()
