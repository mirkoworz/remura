import unittest
from collectors.ctrader_history_batch import split,validate,batch
class Batch(unittest.TestCase):
    def pair(self,more=False):return [("bid",1,more,[]),("ask",1,False,[])]
    def test_split(self):self.assertEqual(split(10,11),((10,10),(11,11)))
    def test_split_preserves_boundary(self):self.assertEqual(split(10,14),((10,12),(13,14)))
    def test_truncated(self):
        commits=[]
        r=batch([(0,3)],lambda a,b:self.pair(b-a>1),lambda p,a,b:commits.append((a,b)),lambda a,b:True)
        self.assertEqual(commits,[(0,1),(2,3)]);self.assertEqual(r["splits"],1);self.assertFalse(r["unresolved"])
    def test_single_ms_truncation(self):
        r=batch([(1,1)],lambda a,b:self.pair(True),lambda *a:self.fail(),lambda *a:True)
        self.assertEqual(r["unresolved"],[(1,1)])
    def test_budget(self):
        r=batch([(0,3)],lambda a,b:self.pair(True),lambda *a:self.fail(),lambda *a:True,limit=1)
        self.assertEqual(r["unresolved"],[(0,1),(2,3)])
    def test_denial(self):
        r=batch([(0,3),(4,5)],lambda *a:self.fail(),lambda *a:self.fail(),lambda *a:False)
        self.assertEqual(r["unresolved"],[(0,3),(4,5)])
    def test_validate(self):
        a=1797360000000
        self.assertEqual(validate([(a+2,a+3),(a,a+1)],a+4),[(a,a+1),(a+2,a+3)])
        with self.assertRaises(ValueError):validate([(a,a+2),(a+2,a+3)],a+4)
    def test_future(self):
        with self.assertRaises(ValueError):validate([(1797360000000,1797360000001)],1797360000001)

    def test_partial_failure_explicit(self):
        def get(a,b):
            if a==2:raise TimeoutError()
            return self.pair()
        r=batch([(0,1),(2,3),(4,5)],get,lambda *a:None,lambda *a:True)
        self.assertEqual(len(r["completed"]),1)
        self.assertEqual(r["unresolved"],[(2,3),(4,5)])
        self.assertEqual(r["failure"],"TimeoutError")
    def test_commit_failure_explicit(self):
        def commit(*a):raise OSError()
        r=batch([(0,1)],lambda *a:self.pair(),commit,lambda *a:True)
        self.assertEqual(r["unresolved"],[(0,1)])
        self.assertEqual(r["failure"],"OSError")
