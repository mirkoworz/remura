from datetime import date
import unittest
from contextlib import closing
from engine import tv_science_v3_compact_rotation as r
from engine import tv_science_v3_compact_audit as b
from engine import tv_science_v3_pilot_audit as audit
from test_tradingview_science_v3 import fixture,raw
from test_tv_science_v3_rotation_rehearsal import DAY,TODAY
from engine import tv_science_v3_partitions as p
from collectors import tradingview_science_v3 as v

class CompactAuditTest(unittest.TestCase):
    def setUp(self):
        ctx=r.sandbox();self.a=ctx.__enter__();self.addCleanup(ctx.__exit__,None,None,None)
        self.body=raw(fixture());self.receipt=p.bounds(DAY)[0]+1
        self.a.accept_many([(self.body,self.receipt)])
        self.native=self.a.root/"native.sqlite"
        self.ref=v.Archive(self.native,synthetic=False,floor=0)
        self.ref.accept(self.body,self.receipt)
    def compare(self,limit=288):
        original=audit.report(self.native,limit)
        compact=b.report(self.a.path,limit=limit)
        for key in original:
            if key not in ("generated_italy","compressed_bytes"):
                self.assertEqual(original[key],compact[key],key)
        self.assertIsNone(compact["compressed_bytes"])
        return compact
    def test_hot_then_cold_parity(self):
        self.assertEqual(self.compare()["sample_hot"],1)
        self.a.rotate(DAY,today=TODAY)
        self.assertEqual(self.compare()["sample_cold"],1)
        storage=b.storage(self.a.path)
        self.assertGreater(storage["referenced_pack_apparent_bytes"],0)
        self.assertEqual(storage["referenced_total_apparent_bytes"],storage["ledger_apparent_bytes"]+storage["referenced_pack_apparent_bytes"])
    def test_late_conflict_and_limit(self):
        self.a.rotate(DAY,today=TODAY)
        x=fixture();x["configuration"]["lookback"]=31
        other=raw(x)
        self.a.accept_many([(other,self.receipt+1)]);self.ref.accept(other,self.receipt+1)
        q=self.compare()
        self.assertEqual((q["sample_identity_conflicts"],q["sample_hot"],q["sample_cold"]),(2,1,1))
        self.assertEqual(self.compare(1)["sample_count"],1)
    def test_missing_and_corrupt_pack_flagged(self):
        self.a.rotate(DAY,today=TODAY)
        folder=next(self.a.parts.iterdir());data=folder/"blocks.bin"
        with data.open("r+b") as f:
            byte=f.read(1);f.seek(0);f.write(bytes([byte[0]^1]))
        q=b.report(self.a.path);self.assertEqual((q["sample_integrity_or_audit_failures"],q["sample_status"]),(1,"review"))
        data.unlink();q=b.report(self.a.path)
        self.assertEqual((q["sample_integrity_or_audit_failures"],q["sample_status"]),(1,"review"))
    def test_empty_and_mode_guard(self):
        q=b.report(self.a.path,"FX:GBPUSD")
        self.assertEqual((q["sample_count"],q["sample_status"]),(0,"empty"))
        with self.assertRaises(ValueError):b.report(self.native)
        with self.assertRaises(ValueError):b.report(self.a.path,limit=2017)
if __name__=="__main__":unittest.main()
