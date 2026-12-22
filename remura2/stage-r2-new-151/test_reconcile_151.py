"""Offline tests; synthetic delayed observation built from read-only real seed.
The resulting candidate is NEVER stored as an actual observation.
"""
import hashlib, json, sqlite3, zlib, unittest
from pathlib import Path
import reconcile_151 as q
ROOT=Path("/srv/remura2")
class Test(unittest.TestCase):
    def setUp(self):
        with sqlite3.connect("file:"+str(ROOT/"private/tv-rc34-xag-canary-146.sqlite")+"?mode=ro",uri=True) as db:
            sha,b=db.execute("select sha256,compressed from packets order by close_ms limit 1 offset 1").fetchone()
        self.raw=zlib.decompress(b);self.sha=sha;z=json.loads(self.raw);s=z["snapshot"];o=s["ohlc"];end=s["bar_close_ms"]
        self.later={"schema":"remura.qa.m1.reconcile.v1","symbol":z["chart"]["ticker_standard"],"session":z["clock"]["chart_session"],"bar_open_ms":s["bar_open_ms"],"bar_close_ms":end,"observed_ms":end+62000,"capture_close_ms":end+60000,"mintick":z["chart"]["mintick"],"contiguous":True,"m5":[o["open"],o["high"],o["low"],o["close"],z["chart"]["volume"]],"m1":z["m1"]["rows"]}
        self.ingest=end+120000
    def compare(self):
        return q.compare(self.raw,self.sha,json.dumps(self.later).encode(),self.ingest,synthetic=True)
    def test_baseline(self):
        z,a=q.original_state(self.raw,self.sha);self.assertEqual(a["diff"][-1],"-49")
        self.assertFalse(a["m1_m5_ohlc_match"]);self.assertFalse(a["m1_m5_volume_match"])
    def test_delayed_mock_reconciled(self):
        # Synthetic last M1 is changed, do not infer actual revised provider values.
        self.later["m1"][-1][5]=self.later["m5"][3]
        self.later["m1"][-1][4]=min(self.later["m1"][-1][4],self.later["m5"][3])
        self.later["m1"][-1][6]+=49
        r=self.compare();self.assertTrue(r["later"]["m1_m5_ohlc_match"]);self.assertTrue(r["later"]["m1_m5_volume_match"])
        self.assertFalse(r["original"]["m1_m5_volume_match"]);self.assertTrue(r["synthetic"])
        self.assertEqual(r["available_to_remura_ms"],self.ingest)
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(),self.sha)
    def test_late_still_mismatch(self):self.assertFalse(self.compare()["later"]["m1_m5_volume_match"])
    def test_wrong_symbol(self):
        self.later["symbol"]="OANDA:XAUUSD"
        with self.assertRaises(ValueError):self.compare()
    def test_wrong_session(self):
        self.later["session"]="extended"
        with self.assertRaises(ValueError):self.compare()
    def test_clock(self):
        self.later["observed_ms"]=self.later["bar_close_ms"]
        with self.assertRaises(ValueError):self.compare()
    def test_bad_rows(self):
        self.later["m1"][0][0]+=1
        with self.assertRaises(ValueError):self.compare()
    def test_raw_digest(self):
        with self.assertRaises(ValueError):q.original_state(self.raw,"0"*64)
if __name__=="__main__":unittest.main()
