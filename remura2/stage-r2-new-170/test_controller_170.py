"""Targeted regression for the new aggregate ACK cap and unchanged selection behavior."""
import tempfile,unittest,sqlite3
from pathlib import Path
import tv_combined_canary_170 as c
LO=1798106400000
HI=LO+3600000
NOW=LO+1000
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="sim-170-",dir=c.ROOT)
        self.root=Path(self.tmp.name)
        c.initialize(self.root,LO,HI)
    def tearDown(self): self.tmp.cleanup()
    def set_acks(self,a,b):
        with c.txn(self.root) as db:
            db.execute("UPDATE lanes SET acks=? WHERE lane='original'",(a,))
            db.execute("UPDATE lanes SET acks=? WHERE lane='delayed'",(b,))
    def test_shared_ack_cap_selection(self):
        self.set_acks(28,28)
        self.assertEqual(c.select(self.root,LO,HI,NOW),(None,"ack_budget"))
    def test_shared_ack_cap_durable_charge(self):
        self.set_acks(27,28)
        lane,reason=c.select(self.root,LO,HI,NOW)
        self.assertEqual(lane,"original")
        c.charge(self.root,lane,"pull",LO,HI,NOW//60000,NOW)
        c.charge(self.root,lane,"ack",LO,HI,NOW//60000,NOW)
        with self.assertRaisesRegex(c.Stop,"ack_budget"):
            c.charge(self.root,lane,"ack",LO,HI,NOW//60000,NOW)
        with sqlite3.connect(self.root/c.STATE) as db:
            self.assertEqual(db.execute("SELECT SUM(acks) FROM lanes").fetchone()[0],56)
        self.assertEqual(c.select(self.root,LO,HI,NOW+60000),(None,"ack_budget"))
    def test_per_lane_ack_cap_still_enforced(self):
        self.set_acks(40,0)
        self.assertEqual(c.select(self.root,LO,HI,NOW)[0],"delayed")
    def test_combined_pull_cap_still_enforced(self):
        with c.txn(self.root) as db:db.execute("UPDATE lanes SET polls=60")
        self.assertEqual(c.select(self.root,LO,HI,NOW),(None,"poll_budget"))
if __name__=="__main__":unittest.main(verbosity=2)
