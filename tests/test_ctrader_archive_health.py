import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from collectors import ctrader_archive_period_catalog as c,ctrader_archive_reader as r
from collectors import ctrader_spot_pack as spot
from engine import ctrader_archive_health as a

class AccountingTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        for role in r.ROLES:
            p=self.root/r.spec(role)[1];p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b"x"*100)
        self.backup=self.root/"backups";self.backup.mkdir()
        self.staged=self.root/"private/staged.sqlite";self.staged.write_bytes(b"a"*200)
        self.retained=self.root/"private/retained.sqlite";self.retained.write_bytes(b"b"*300)
    def tearDown(self):self.temp.cleanup()
    def test_inventory_and_hardlink_dedup(self):
        os.link(self.retained,self.backup/"alias.sqlite")
        (self.backup/"normal.sqlite").write_bytes(b"z"*400)
        (self.backup/"skip").symlink_to(self.staged)
        inv=a.inventory(self.root,staged=(self.staged,),retained=(self.retained,))
        self.assertEqual(inv["unique_apparent_bytes"],1200)
        self.assertEqual(inv["hardlink_aliases"],1)
        self.assertEqual(inv["backup_symlinks_skipped"],1)
        self.assertEqual(inv["categories"]["retained"]["apparent_bytes"],300)
    def test_shared_pack_role_and_sidecar(self):
        p=self.root/"data/remura.sqlite-wal";p.write_bytes(b"1"*10)
        ref=c.describe(self.staged);cat=c.decode_manifest(c.encode_manifest("spot",[c.Period(0,spot.DAY,(ref,))]))
        inv=a.inventory(self.root,active=((cat,self.staged.parent,("main","extra")),),staged=(self.staged,))
        self.assertEqual(inv["categories"]["catalogued"]["apparent_bytes"],200)
        self.assertEqual(inv["categories"]["staged"]["files"],0)
        self.assertEqual(inv["categories"]["hot"]["apparent_bytes"],310)
        self.assertEqual(inv["cold_cutoffs_us"]["extra"],spot.DAY)
    def test_independent_epoch_and_growth(self):
        inv=a.inventory(self.root)
        prior,key,reset=a.previous_for(None,inv,("extra",))
        self.assertTrue(reset)
        old={"archive_epoch":key}
        self.assertIs(a.previous_for(old,inv,("extra",))[0],old)
        p=self.root/r.spec("main")[1]
        q=p.with_name("new");q.write_bytes(b"new");q.replace(p)
        inv2=a.inventory(self.root)
        self.assertFalse(a.previous_for(old,inv2,("extra",))[2])
        p=self.root/r.spec("extra")[1];q=p.with_name("new");q.write_bytes(b"new");q.replace(p)
        self.assertTrue(a.previous_for(old,a.inventory(self.root),("extra",))[2])
    def test_same_scope_usage_delta(self):
        inv=a.inventory(self.root)
        old={"generated_us":1,"archive_storage":inv}
        (self.backup/"new").write_bytes(b"x"*4096)
        nextinv=a.inventory(self.root)
        self.assertGreater(a.usage_delta(1000001,old,nextinv)["allocated_bytes_change"],0)
        self.assertIsNone(a.usage_delta(1000001,old,a.inventory(self.root,staged=(self.staged,))))
    def test_preview_keeps_flags_and_resets_legacy(self):
        inv=a.inventory(self.root)
        original={"version":"legacy","flags":["old"],"markets":{x:{"flags":["old_market"]} for x in a.markets.PRIORITY},"growth":None}
        with patch.object(a.markets,"report",return_value=original) as report:
            result=a.preview("market",self.root,100,{"version":"legacy"},{},inv)
        self.assertIsNone(report.call_args.args[2])
        self.assertTrue(result["archive_growth_baseline_reset"])
        self.assertEqual(result["flags"],["old"])
        self.assertEqual(result["version"],"legacy")
        self.assertTrue(all(v is None for v in result["growth"].values()))
    def test_crossing_window_flag_and_catalog_change(self):
        ref=c.describe(self.staged);cat=c.decode_manifest(c.encode_manifest("spot",[c.Period(0,spot.DAY,(ref,))]))
        inv=a.inventory(self.root,active=((cat,self.staged.parent,("extra",)),))
        result={"flags":[],"growth":None,"markets":{x:{"flags":[]} for x in a.markets.PRIORITY}}
        with patch.object(a.markets,"report",return_value=result):
            out=a.preview("market",self.root,spot.DAY+1,None,{},inv)
        self.assertIn("market_review",out["flags"])
        self.assertIn("archive_window_review",out["markets"]["XAUUSD"]["flags"])
    def test_unsafe_and_size(self):
        link=self.root/"private/link.sqlite";link.symlink_to(self.staged)
        with self.assertRaises(ValueError):a.inventory(self.root,staged=(link,))
        ref=c.describe(self.staged);cat=c.decode_manifest(c.encode_manifest("spot",[c.Period(0,spot.DAY,(ref,))]))
        self.staged.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"pack size"):a.inventory(self.root,active=((cat,self.staged.parent,("extra",)),))
if __name__=="__main__":unittest.main()
