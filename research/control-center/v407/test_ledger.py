import datetime as dt
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from ledger import Ledger, Stop

A='a'*64; B='b'*64; V='68f880ac-1111-2222-3333-444444444444'; NOW=dt.datetime(2026,11,29,8,tzinfo=dt.timezone.utc)
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=Path(self.tmp.name)/'synthetic.sqlite'; self.l=Ledger(self.path)
    def tearDown(self): self.l.close(); self.tmp.cleanup()
    def prep(self,key=A,**kw): return self.l.prepare(key,V,**({'mode':'SYNTHETIC_ONLY'}|kw))
    def reserve(self,key=A,**kw):
        return self.l.reserve_monitor(key,**({'day':'2026-11-29','sampled_at':NOW,'now':NOW,'usage':{'http':0,'d1_reads':100,'graphql':12,'quote_get':2},'d1_bound':100,'mode':'SYNTHETIC_ONLY'}|kw))
    def test_reopen(self):
        self.prep(); self.l.transition(A,'ATTEMPTED'); self.l.close(); self.l=Ledger(self.path); self.assertEqual(self.l.state(A),'ATTEMPTED')
        with self.assertRaises(Stop): self.l.transition(A,'ATTEMPTED')
    def test_different_id(self):
        self.prep()
        with self.assertRaises(Stop): self.prep(B)
    def test_terminal(self):
        self.prep(); self.l.transition(A,'ATTEMPTED'); self.l.transition(A,'UNKNOWN')
        with self.assertRaises(Stop): self.l.transition(A,'VERIFIED')
    def test_live(self):
        with self.assertRaises(Stop): self.prep(mode='LIVE')
    def test_scope(self):
        with self.assertRaises(Stop): self.prep(target='other')
    def test_no_prepare(self):
        with self.assertRaises(Stop): self.l.transition(A,'ATTEMPTED')
    def test_reserve(self): self.assertEqual(self.reserve(),{'simulation_reserved':3,'real_reserved':0,'live_authorized':False})
    def test_duplicate(self):
        self.reserve()
        with self.assertRaises(Stop): self.reserve()
    def test_budget_atomic(self):
        self.reserve()
        with self.assertRaises(Stop): self.reserve(B)
        self.assertEqual(self.l.db.execute('SELECT count(*) FROM reservation').fetchone()[0],1)
    def test_stale(self):
        with self.assertRaises(Stop): self.reserve(sampled_at=NOW-dt.timedelta(minutes=31))
    def test_future(self):
        with self.assertRaises(Stop): self.reserve(sampled_at=NOW+dt.timedelta(seconds=1))
    def test_day(self):
        with self.assertRaises(Stop): self.reserve(day='2026-11-28')
    def test_unknown_rows(self):
        with self.assertRaises(Stop): self.reserve(d1_bound=None)
    def test_threshold(self):
        with self.assertRaises(Stop): self.reserve(d1_bound=3999900)
    def test_live_budget(self):
        with self.assertRaises(Stop): self.reserve(mode='LIVE')
    def test_race(self):
        def worker(k):
            l=Ledger(self.path)
            try:
                l.prepare(k,V,mode='SYNTHETIC_ONLY'); return True
            except Stop: return False
            finally: l.close()
        with ThreadPoolExecutor(2) as pool: self.assertEqual(sum(pool.map(worker,[A,B])),1)
    def test_reserve_race(self):
        def worker(k):
            l=Ledger(self.path)
            try:
                l.reserve_monitor(k,day='2026-11-29',sampled_at=NOW,now=NOW,usage={'http':0,'d1_reads':100,'graphql':12,'quote_get':2},d1_bound=100,mode='SYNTHETIC_ONLY'); return True
            except Stop: return False
            finally: l.close()
        with ThreadPoolExecutor(2) as pool: self.assertEqual(sum(pool.map(worker,[A,B])),1)
if __name__=='__main__': unittest.main()
