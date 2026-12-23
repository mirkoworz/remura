"""R2-NEW.161 QA-only clock tests, using existing synthetic .160 fixture generator."""
import json,unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path('/srv/remura2/stage-r2-new-160')))
from test_verify_pine_160 import fixture
from verify_pine_161 import verify_messages,compact

def shift(messages,delta):
    out=[]
    for msg in messages:
        _,k,b=msg.split('|',2)
        if k not in ('META','REF'):
            out.append(msg);continue
        # Preserve numeric lexemes in reference rows: only replace key's clock string.
        stamp=json.loads(b)['observed_ms']
        needle='"observed_ms":'+str(stamp)
        assert b.count(needle)==1
        out.append('R160|'+k+'|'+b.replace(needle,'"observed_ms":'+str(stamp+delta),1))
    return out

class T(unittest.TestCase):
    def setUp(self):self.m=fixture()
    def test_equal(self):self.assertEqual(verify_messages(self.m)[0]['qa_clock_delta_ms'],0)
    def test_observed_later(self):
        for d in (4,15,1000):self.assertEqual(verify_messages(shift(self.m,d))[0]['qa_clock_delta_ms'],d)
    def test_negative(self):
        with self.assertRaises(ValueError):verify_messages(shift(self.m,-1))
    def test_over_bound(self):
        with self.assertRaises(ValueError):verify_messages(shift(self.m,1001))
    def test_ref_identity(self):
        m=shift(self.m,15);m[2]=self.m[2]
        with self.assertRaises(ValueError):verify_messages(m)
    def test_missing_ref(self):
        with self.assertRaises(ValueError):verify_messages(shift(self.m,15)[:-1])
if __name__=='__main__':unittest.main()
