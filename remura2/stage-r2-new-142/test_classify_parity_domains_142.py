import unittest
from classify_parity_domains_142 import classify_paths

def flags(m1=False,footprint=False,m5=False,configuration=False):
    return dict(m1=m1,footprint=footprint,m5=m5,configuration=configuration)

class TestDomains(unittest.TestCase):
    def test_exact(self):self.assertEqual(classify_paths([],flags())['classification'],'MATCH')
    def test_fp_raw(self):
        r=classify_paths(['footprint_detail.rows[0][3]','snapshot.footprint.delta_pct'],flags(footprint=True))
        self.assertEqual(r['classification'],'OBSERVED_INPUT_ASSOCIATED_DIFFERENCES')
        self.assertEqual(len(r['associated_paths']['footprint']),2)
    def test_m1_raw(self):
        r=classify_paths(['m1.rows[4][5]','delta_qa.reason','snapshot.delta_intrabar'],flags(m1=True))
        self.assertEqual(r['residual_paths'],[])
    def test_no_input_evidence(self):
        r=classify_paths(['snapshot.footprint.delta_pct'],flags())
        self.assertEqual(r['classification'],'UNEXPLAINED_RESIDUAL')
    def test_never_mask_levels(self):
        r=classify_paths(['footprint_detail.rows[0][3]','snapshot.levels.day1'],flags(footprint=True))
        self.assertEqual(r['residual_paths'],['snapshot.levels.day1'])
    def test_never_mask_config(self):
        r=classify_paths(['configuration.lookback'],flags(configuration=True))
        self.assertEqual(r['classification'],'UNEXPLAINED_RESIDUAL')
    def test_never_mask_lookback(self):
        r=classify_paths(['delta_qa.lookback_ready'],flags(m1=True))
        self.assertEqual(r['residual_paths'],['delta_qa.lookback_ready'])
    def test_both_inputs(self):
        r=classify_paths(['m1.rows[4][6]','footprint_detail.rows[1][2]'],flags(m1=True,footprint=True))
        self.assertEqual(r['difference_count'],2)
        self.assertEqual(r['residual_paths'],[])

if __name__=='__main__':unittest.main()
