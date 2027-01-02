"""R2-NEW.183 new persistence/provenance regression tests only."""
import unittest,sqlite3,json,tempfile,hashlib,sys
from pathlib import Path
sys.path.insert(0,"/srv/remura2")
import eia_lanes_183 as m
ENTS=json.loads((Path(__file__).parent/"BINDINGS.json").read_text())["bindings"]
SOURCES=[m.source(x) for x in ENTS];S=next(s for s in SOURCES if s.series=="NG.RNGWHHD.W")
T1="2027-01-02T10:00:00.000000+00:00";T2="2027-01-03T10:00:00.000000+00:00";T3="2027-01-04T10:00:00.000000+00:00";NOW="2027-01-05T10:00:00.000000+00:00"
def rows(s=S,values=("3.10","3.12"),dates=("2026-12-18","2026-12-25")):
    return tuple((d,s.series.split(".")[1],v,s.unit,s.title) for d,v in zip(dates,values))
def receipt(s,raw,t,synthetic=True):
    return dict(url=s.url,received_at=t,raw_bytes=len(raw),sha256=m.digest(raw),content_type="text/html",http_status=200,synthetic=synthetic)
class Cases(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:");m.setup(self.db)
    def tearDown(self):self.db.close()
    def put(self,raw=b"a",t=T1,r=None,s=S,release="2026-12-30",**kw):
        rec=receipt(s,raw,t,**kw);return m.store_public(self.db,s,rec,raw,release,r if r is not None else rows(s),NOW)
    def counts(self):
        return tuple(self.db.execute("select count(*) from "+table).fetchone()[0] for table in ("eia_captures","eia_values","eia_public_snapshot_v1","eia_public_receipt_v1"))
    def test_baseline_raw_rows(self):
        a=self.put();self.assertEqual(a["delta_rows"],2);self.assertEqual(m.reconstruct(self.db,S,a["capture_id"]),rows());self.assertEqual(self.counts(),(1,2,1,1))
    def test_duplicate_same_receipt_idempotent(self):
        self.put();self.assertEqual(self.put()["status"],"idempotent");self.assertEqual(self.counts(),(1,2,1,1))
    def test_duplicate_new_receipt_no_economic_refresh(self):
        a=self.put();q=self.put(t=T2);self.assertEqual(q["status"],"duplicate_raw_receipt");self.assertEqual(self.counts(),(1,2,1,2));self.assertEqual(m.snapshot_meta(self.db,S,a["capture_id"])[10],T1)
    def test_changed_html_same_economics_zero_delta(self):
        a=self.put();b=self.put(raw=b"layout",t=T2);self.assertEqual(b["delta_rows"],0);self.assertEqual(m.snapshot_meta(self.db,S,b["capture_id"])[10],T1);self.assertEqual(m.reconstruct(self.db,S,b["capture_id"]),rows())
    def test_revision_and_new_period_delta(self):
        a=self.put();later=rows(values=("3.11","3.12","3.40"),dates=("2026-12-18","2026-12-25","2027-01-01"));b=self.put(b"rev",T2,later,release="2027-01-02");self.assertEqual(b["delta_rows"],2);self.assertEqual(m.reconstruct(self.db,S,b["capture_id"]),later);self.assertEqual(m.reconstruct(self.db,S,a["capture_id"]),rows());self.assertEqual(m.snapshot_meta(self.db,S,b["capture_id"])[10],T2)
    def test_decimal_format_change_no_economic_refresh(self):
        self.put();b=self.put(b"format",T2,rows(values=("3.100","3.12")));self.assertEqual(b["delta_rows"],1);self.assertFalse(b["economic_changed"]);self.assertEqual(m.snapshot_meta(self.db,S,b["capture_id"])[10],T1)
    def test_explicit_null_is_revision(self):
        self.put();b=self.put(b"null",T2,rows(values=(None,"3.12")));self.assertTrue(b["economic_changed"]);self.assertIsNone(m.reconstruct(self.db,S,b["capture_id"])[0][2])
    def test_withdrawal_fails_no_partial_insert(self):
        self.put();before=self.counts();self.assertRaises(m.Hold,self.put,b"lost",T2,rows(values=("3.12",),dates=("2026-12-25",)));self.assertEqual(before,self.counts())
    def test_same_raw_changed_normalized_rows_rejected(self):
        self.put();self.assertRaises(m.Hold,self.put,b"a",T2,rows(values=("8.00","3.12")));self.assertEqual(self.counts(),(1,2,1,1))
    def test_time_and_release_regressions(self):
        self.put(t=T2);self.assertRaises(m.Hold,self.put,b"old",T1);self.assertRaises(m.Hold,self.put,b"reg",T3,release="2026-12-29")
    def test_digest_and_unit_reject(self):
        r=receipt(S,b"a",T1);r["sha256"]="0"*64;self.assertRaises(m.Hold,m.store_public,self.db,S,r,b"a","2026-12-30",rows(),NOW)
        bad=list(rows());bad[0]=(*bad[0][:3],"BCF",bad[0][4]);self.assertRaises(m.Hold,self.put,b"a",T1,tuple(bad));self.assertEqual(self.counts(),(0,0,0,0))
    def test_api_default_never_public_or_unknown(self):
        self.put()
        for cid,url,val in (("api",m.API_PREFIX+S.series,"9.00"),("unknown","https://example.invalid","42.00")):
            self.db.execute("INSERT INTO eia_captures VALUES (?,?,?,?,?,?,?,?,?,?)",(cid,S.series,T1,"2026-12-25","2026-12-25",url,"x",1,b"x",1))
            self.db.execute("INSERT INTO eia_values VALUES (?,?,?,?,?,?)",(cid,"2026-12-25",S.series.split(".")[1],val,S.unit,S.title))
        self.db.commit();self.assertEqual([x[2] for x in m.api_rows(self.db,S)],["9.00"])
    def test_api_ambiguous_tied_latest_holds(self):
        for cid,val in (("a","3.00"),("b","3.01")):
            self.db.execute("INSERT INTO eia_captures VALUES (?,?,?,?,?,?,?,?,?,?)",(cid,S.series,T1,"2026-12-25","2026-12-25",m.API_PREFIX+S.series,"x",1,b"x",1));self.db.execute("INSERT INTO eia_values VALUES (?,?,?,?,?,?)",(cid,"2026-12-25",S.series.split(".")[1],val,S.unit,S.title))
        self.db.commit();self.assertRaises(m.Hold,m.api_rows,self.db,S)
    def test_roster_missing_blocks_entire_preview(self):
        a=self.put();self.assertRaises(m.Hold,m.public_preview,self.db,SOURCES,{S.series:a["capture_id"]})
    def test_complete_roster_no_science_or_fake_pit(self):
        roster={s.series:self.put(s=s)["capture_id"] for s in SOURCES}
        out=m.public_preview(self.db,SOURCES,roster);self.assertEqual(len(out["series"]),14);self.assertTrue(all(x["available_at"] is None and x["science_status"]=="HOLD" and x["freshness"]=="UNASSESSED" for x in out["series"]))
    def test_mixed_synthetic_real_roster_blocked(self):
        roster={s.series:self.put(s=s,synthetic=(s!=S))["capture_id"] for s in SOURCES};self.assertRaises(m.Hold,m.public_preview,self.db,SOURCES,roster)
    def test_persistent_db_and_attachment_rejected(self):
        # Temporary file is test-only and never receives schema or data.
        with tempfile.TemporaryDirectory() as d:
            other=sqlite3.connect(str(Path(d)/"blank.sqlite"))
            try:self.assertRaises(m.Hold,m.setup,other)
            finally:other.close()
        self.db.execute("ATTACH DATABASE ':memory:' AS extra");self.assertRaises(m.Hold,m.memory,self.db)
    def test_atomic_rollback_on_forced_storage_failure(self):
        self.db.execute("CREATE TRIGGER stop_insert BEFORE INSERT ON eia_values BEGIN SELECT RAISE(ABORT,'test'); END;");self.db.commit()
        self.assertRaises(sqlite3.IntegrityError,self.put);self.assertEqual(self.counts(),(0,0,0,0))
    def test_archive_cap_rollback(self):
        original=m.CAP
        try:
            m.CAP=1;self.assertRaises(m.Hold,self.put);self.assertEqual(self.counts(),(0,0,0,0))
        finally:m.CAP=original
if __name__=="__main__":unittest.main(verbosity=2)
