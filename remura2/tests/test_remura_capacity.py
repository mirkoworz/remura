import unittest,tempfile,sqlite3
from pathlib import Path
from engine.remura_capacity import memory,history,quota,HOUR,DAY,VERSION
class Capacity(unittest.TestCase):
    def test_memory(self):
        self.assertEqual(memory("MemTotal: 100 kB\nMemAvailable: 70 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB")["MemAvailable"],71680)
    def test_bad_memory(self):
        with self.assertRaises(ValueError):memory("MemTotal: 100 kB")
    def test_first_sample(self):
        h,d=history(DAY,{"main_db_bytes":10,"depth_db_bytes":20},None)
        self.assertEqual(len(h),1);self.assertIsNone(d)
    def test_hourly_growth(self):
        now=DAY*2;prev={"version":VERSION,"hourly_samples":[{"at_us":now-HOUR,"main_db_bytes":10,"depth_db_bytes":20}]}
        h,d=history(now,{"main_db_bytes":110,"depth_db_bytes":10},prev)
        self.assertEqual(d["main_db_bytes_per_day_linear"],2400);self.assertIsNone(d["depth_db_bytes_per_day_linear"]);self.assertEqual(len(h),2)
    def test_bounded_samples(self):
        now=DAY*3;prev={"version":VERSION,"hourly_samples":[{"at_us":now-i*HOUR,"main_db_bytes":1,"depth_db_bytes":1} for i in range(1,100)]}
        h,d=history(now,{"main_db_bytes":2,"depth_db_bytes":2},prev);self.assertLessEqual(len(h),25);self.assertEqual(d["elapsed_seconds"],86400)
    def test_future_sample_ignored(self):
        now=DAY;prev={"version":VERSION,"hourly_samples":[{"at_us":now+1,"main_db_bytes":1,"depth_db_bytes":1}]}
        self.assertIsNone(history(now,{"main_db_bytes":2,"depth_db_bytes":2},prev)[1])
    def test_quota_mismatch_and_absent(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"db"
            with sqlite3.connect(p) as c:
                c.execute("CREATE TABLE budgets(provider,day,used,cap)")
                c.execute("INSERT INTO budgets VALUES('a','1970-01-02',8,10)")
            day,q=quota(p,{"live_providers":{"a":{"daily_units":12},"b":{"daily_units":5}}},DAY)
            self.assertEqual(day,"1970-01-02");self.assertTrue(q["a"]["cap_mismatch"]);self.assertEqual(q["a"]["remaining"],2);self.assertEqual(q["b"]["reserved"],0)
