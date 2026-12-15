import tempfile,unittest
from pathlib import Path
from collectors.ctrader_enroll import save_private,FIELDS
from collectors.ctrader_refresh import rotate,load_private,ProbeError
class Quota:
    def __init__(self,status="granted"):self.status=status;self.used=0
    def reserve(self,*args,units=1):self.used+=units;return self.status
class TestRefresh(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.p=Path(self.tmp.name)/"private"
        self.v={k:"synthetic-"+k for k in FIELDS};save_private(self.p,self.v)
        self.q=Quota()
    def tearDown(self):self.tmp.cleanup()
    def fetch(self,v):return {"accessToken":"new-access","refreshToken":"new-refresh","tokenType":"bearer","expiresIn":2628000}
    def probe(self,*a):
        self.assertEqual(load_private(self.p)["refresh_token"],"new-refresh")
        return {"scope":"accounts","accounts":[{"broker":"FP Trading","environment":"live"}]}
    def test_rotate(self):
        self.assertEqual(rotate(self.p,self.q,self.fetch,self.probe)["status"],"refreshed_verified")
        self.assertEqual(self.q.used,3)
        self.assertEqual(load_private(self.p)["access_token"],"new-access")
    def test_invalid_result(self):
        with self.assertRaises(ProbeError):rotate(self.p,self.q,lambda v:{},self.probe)
        self.assertEqual(load_private(self.p),self.v)
    def test_no_retry(self):
        calls=[]
        def fail(v):calls.append(1);raise ProbeError("failed")
        with self.assertRaises(ProbeError):rotate(self.p,self.q,fail,self.probe)
        self.assertEqual(len(calls),1)
    def test_save_before_verify(self):
        def fail(*a):raise ProbeError("verification_failed")
        with self.assertRaises(ProbeError):rotate(self.p,self.q,self.fetch,fail)
        self.assertEqual(load_private(self.p)["refresh_token"],"new-refresh")
    def test_denied(self):
        with self.assertRaises(ProbeError):rotate(self.p,Quota("denied"),lambda v:self.fail("network"),self.probe)
        self.assertEqual(load_private(self.p),self.v)
    def test_bad_metadata_keeps_pair(self):
        def fetch(v):return {**self.fetch(v),"expiresIn":0}
        with self.assertRaises(ProbeError):rotate(self.p,self.q,fetch,self.probe)
        self.assertEqual(load_private(self.p)["refresh_token"],"new-refresh")
