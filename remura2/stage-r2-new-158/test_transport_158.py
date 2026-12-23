import copy,json,sqlite3,tempfile,unittest
from pathlib import Path
from contextlib import closing
from codec_transport_158 import *
from isolated_archive_158 import IsolatedArchive,TEST_ROOT
from fixture_adapter_158 import load_raw,candidate_core,wire,convert
from footprint_codec_156 import encode,legacy
from semantics_158 import MODEL

DIGEST='139bdbc7b82dbf2fca784f4d4e5d1a292529a7a14fd98ff66b1e686d29fa608e'
class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw=load_raw(DIGEST,True);cls.w,cls.rowsha,cls.n=convert(cls.raw,'stream')
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=TEST_ROOT)
        self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'synthetic.sqlite'
    def check(self,raw=None):
        raw=raw or self.w;return verify(raw,wire_sha(raw))
    def bad(self,x):
        raw=wire(x) if type(x) is dict else x
        with self.assertRaises(old.Reject) as r:self.check(raw)
        return r.exception.status
    def test_exact_stream(self):
        v=self.check();self.assertEqual((v.row_sha,v.sent_rows,v.raw_sha,v.encoding),(self.rowsha,self.n,wire_sha(self.w),ENCODING))
        self.assertEqual(v.meta.missing_rows,585)
    def test_legacy_fallback(self):
        x=candidate_core(self.raw);f=x['footprint_detail'];f['rows']=f['rows'][:2];f['sent_rows']=2;f['status']='PARTIAL_SIZE_LIMIT'
        raw=wire(x);v=self.check(raw)
        self.assertEqual(v.encoding,'legacy');self.assertEqual(v.row_sha,wire_sha(legacy(lexical_rows(f['rows'])).encode()))
    def test_full_expansion(self):
        x=candidate_core(self.raw);row=['123456789.123456789','123456789.123456789','-0.00','1e-10','null','123456789.123456789',True,False]
        rows=[row[:] for _ in range(1900)];obj,n=encode(rows);self.assertEqual(n,1900)
        f=x['footprint_detail'];f.update(rows=obj,sent_rows=n,total_rows=n,status='COMPLETE_ARRAY')
        v=self.check(wire(x));self.assertGreater(v.row_bytes,36000);self.assertEqual(v.sent_rows,1900)
        self.assertEqual(v.row_sha,wire_sha(legacy(rows).encode()))
    def test_old_schema_reject(self):self.assertEqual(self.bad(self.raw),400)
    def test_old_validator_reject_candidate(self):
        with self.assertRaises(old.Reject):old.validate(self.w)
    def test_digest(self):
        with self.assertRaises(old.Reject) as c:verify(self.w,'0'*64)
        self.assertEqual(c.exception.status,409)
    def test_oversize(self):self.assertEqual(self.bad(b' '*36001),413)
    def test_duplicate_key(self):self.assertEqual(self.bad(self.w.replace(b'{"schema":',b'{"schema":"bad","schema":',1)),400)
    def change(self,**f):
        x=parse_lex(self.w);x['footprint_detail'].update(f);return x
    def test_count_mismatch(self):self.assertEqual(self.bad(self.change(sent_rows=self.n-1)),400)
    def test_count_excess(self):self.assertEqual(self.bad(self.change(sent_rows=2049,total_rows=3000)),400)
    def test_status(self):self.assertEqual(self.bad(self.change(status='COMPLETE_ARRAY')),400)
    def test_unknown_codec(self):self.assertEqual(self.bad(self.change(rows={'encoding':'unknown','rows':'a'})),400)
    def test_unknown_reference(self):self.assertEqual(self.bad(self.change(rows={'encoding':ENCODING,'rows':'a,a,a,a,a,a,0'},sent_rows=1)),400)
    def test_bad_mask(self):self.assertEqual(self.bad(self.change(rows={'encoding':ENCODING,'rows':'!1,0,0,0,0,0,4'},sent_rows=1)),400)
    def test_nonfinite_token(self):
        self.assertEqual(self.bad(self.change(rows={'encoding':ENCODING,'rows':'!1e999,0,0,0,0,0,0'},sent_rows=1)),400)
    def test_numeric_string(self):
        self.assertEqual(self.bad(self.change(rows=[['1',2,3,4,5,6,True,False]],sent_rows=1)),400)
    def test_null_zero(self):
        x=self.change(rows=None,sent_rows=0,status='PARTIAL_SIZE_LIMIT');v=self.check(wire(x));self.assertIsNone(v.row_sha);self.assertEqual(v.meta.missing_rows,910)
        self.assertEqual(self.bad(self.change(rows={'encoding':ENCODING,'rows':''},sent_rows=0)),400)
    def test_identity(self):
        x=parse_lex(self.w);x['snapshot']['event_id']=x['snapshot']['event_id'].rsplit('|',1)[0]+'|1.0.0-rc3.4';self.assertEqual(self.bad(x),400)
    def test_version(self):
        x=parse_lex(self.w);x['configuration']['indicator_version']='1.0.0-rc3.4';self.assertEqual(self.bad(x),400)
    def test_ticker(self):
        x=parse_lex(self.w);x['chart']['ticker_standard']='OANDA:XAUUSD';self.assertEqual(self.bad(x),400)
    def test_model(self):
        x=parse_lex(self.w);x['cvd']['model']='unknown';self.assertEqual(self.bad(x),400)
    def test_source_error(self):
        s=parse_lex(self.w)['snapshot'];x=dict(schema=ERROR,reason='CORE_SIZE_LIMIT',symbol=s['symbol'],event_id=s['event_id'],bar_close_ms=s['bar_close_ms']);v=self.check(wire(x));self.assertEqual(v.meta.footprint_status,'CORE_SIZE_LIMIT')
    def archive(self,**kw):return IsolatedArchive(self.path,**kw)
    def test_exact_archive_retry(self):
        a=self.archive();d=wire_sha(self.w);self.assertEqual(a.accept_many([(self.w,d,100)])[0][1],'archived')
        self.assertEqual(a.accept_many([(self.w,d,200)])[0][1],'duplicate')
        self.assertEqual(a.restore(d)[0],self.w)
        with closing(a.connect()) as c:self.assertEqual(c.execute('SELECT received_us FROM packets').fetchall(),[(100,)])
    def test_conflict_retained(self):
        a=self.archive();d=wire_sha(self.w);x=parse_lex(self.w);x['snapshot']['sent_clock_ms']=int(x['snapshot']['sent_clock_ms'])+1;w=wire(x);e=wire_sha(w)
        result=a.accept_many([(self.w,d,100),(w,e,101)])
        self.assertEqual([r[1] for r in result],['archived','archived_conflict'])
        with closing(a.connect()) as c:self.assertEqual(c.execute('SELECT identity_conflict FROM packets').fetchall(),[(1,),(1,)])
        self.assertEqual(a.restore(e)[0],w)
    def test_batch_atomic_bad_second(self):
        a=self.archive()
        with self.assertRaises(old.Reject):a.accept_many([(self.w,wire_sha(self.w),100),(self.w,'0'*64,101)])
        with closing(a.connect()) as c:self.assertEqual(c.execute('SELECT count(*) FROM packets').fetchone()[0],0)
    def test_floor(self):
        a=self.archive(floor=10**15)
        with self.assertRaises(old.Reject) as r:a.accept_many([(self.w,wire_sha(self.w),100)])
        self.assertEqual(r.exception.status,507)
        with closing(a.connect()) as c:self.assertEqual(c.execute('SELECT count(*) FROM packets').fetchone()[0],0)
    def test_row_corruption(self):
        a=self.archive();d=wire_sha(self.w);a.accept_many([(self.w,d,100)])
        with closing(a.connect()) as c,c:c.execute('UPDATE packets SET row_sha=?',('0'*64,))
        with self.assertRaises(ValueError):a.restore(d)
    def test_native_production_path_blocked(self):
        with self.assertRaises(PermissionError):IsolatedArchive(ROOT/'private/tv-v3-production-real.sqlite')
    def test_wrong_archive(self):
        with closing(sqlite3.connect(self.path)) as c,c:c.execute('CREATE TABLE other(x)')
        with self.assertRaises(ValueError):self.archive()
    def test_commit_rollback_trigger(self):
        a=self.archive();d=wire_sha(self.w);x=parse_lex(self.w);x['snapshot']['sent_clock_ms']=int(x['snapshot']['sent_clock_ms'])+1;w=wire(x);e=wire_sha(w)
        with closing(a.connect()) as c,c:c.execute("CREATE TRIGGER reject_test BEFORE INSERT ON packets WHEN NEW.received_us=101 BEGIN SELECT RAISE(ABORT,'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):a.accept_many([(self.w,d,100),(w,e,101)])
        with closing(a.connect()) as c:self.assertEqual(c.execute('SELECT count(*) FROM packets').fetchone()[0],0)
if __name__=='__main__':unittest.main()
