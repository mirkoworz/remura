"""Fixture/reference tests. The RC3.4 side is SYNTHETIC, not a live Pine sample."""
import copy,json,tempfile,unittest,sys,hashlib
from pathlib import Path
from compare_parity_137 import *
from engine import tv_science_v3_storage_view as sv
from engine import tv_science_v3_live_compact as a
DB=ROOT/'private/tv-v3-production-real.sqlite'
PINNED_SHA=["358cfb5e7a29e9772682bd97d868349d18ef5fe3927db0e6833fb3d2f77b3245","37652314bcc720ed6bc453067e0ff075115c8388a35b41adaae8e7e01a2d0cf8","339492be7fc4e50e7192cd6d9b56afbddb9fb8556778ba70d6964d2b576749d6"]
def convert(old):
    x=copy.deepcopy(old)
    s=x['snapshot'];s['version']=NEW;s['event_id']=s['event_id'].rsplit('|',1)[0]+'|'+NEW
    x['configuration']['indicator_version']=NEW;x['cvd']['model']=v.PINE_MODELS[NEW]
    s['sent_clock_ms']+=177;s['quality']['freshness_ms']+=177
    x['chart']['bar_index_runtime']+=30
    if x['delta_qa']['last_peak_bar_runtime'] is not None:x['delta_qa']['last_peak_bar_runtime']+=30
    return x
def wire(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False)
def lines(x,version):
    s=x['snapshot'] if x['schema']==v.SCHEMA else x
    body=wire(x);n=(len(body)+CHUNK-1)//CHUNK
    return [f'[2026-12-21T16:00:00]: {MARKER}{version}|{s["bar_close_ms"]}|{i+1}|{n}|{len(body)}|'+body[i*CHUNK:(i+1)*CHUNK] for i in range(n)]
class Parity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with sv.view(DB) as (c,obj):
            rows=[c.execute(a.FULL+' WHERE sha256=? AND identity_conflict=0',(digest,)).fetchone() for digest in PINNED_SHA]
            assert all(row is not None for row in rows)
            goods=[]
            for row in rows:
                body=obj.raw(c,row);x=json.loads(body)
                if x['snapshot']['version']!=OLD:continue
                xx=model_payload(body,OLD,x['snapshot']['bar_close_ms'])
                cov=coverage(xx)
                if not all(cov[k] for k in ('science_eligible','m1_complete','footprint_complete')):goods=[];continue
                if goods and x['snapshot']['bar_close_ms']-goods[-1]['snapshot']['bar_close_ms']!=300000:goods=[]
                goods.append(x)
                if len(goods)==3:break
            if len(goods)!=3:raise AssertionError('no bounded contiguous 3 quality/footprint historical fixtures')
            cls.real_baselines=goods;cls.real_candidates=[convert(x) for x in goods]
            # Controlled fixture branch only: set ready flag to exercise full-match classification.
            cls.baselines=copy.deepcopy(goods)
            for x in cls.baselines:x['delta_qa']['lookback_ready']=True
            cls.candidates=[convert(x) for x in cls.baselines]
    def parsed(self,xs,version,mutate=None):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'capture.txt';rows=[r for x in xs for r in lines(x,version)]
            if mutate is not None:rows=mutate(rows)
            path.write_text('\n'.join(rows)+'\n')
            return parse_logs(path,version)
    def base(self):return self.parsed(self.baselines,OLD)
    def compare_new(self,xs):return compare(self.base(),self.parsed(xs,NEW))
    def test_exact_except_version_timing_runtime(self):
        r=self.compare_new(self.candidates)
        self.assertEqual(r['status'],'EQUAL_OBSERVED_FULL');self.assertEqual(r['full_quality_pairs'],3)
        self.assertEqual(r['pairs'][0]['timing_runtime_metadata']['new']['bar_index_runtime']-r['pairs'][0]['timing_runtime_metadata']['old']['bar_index_runtime'],30)
    def test_archive_baseline_no_write(self):
        new=self.parsed(self.real_candidates,NEW)
        old=archive_packets(DB,new)
        expected='EQUAL_OBSERVED_FULL' if all(x['delta_qa']['lookback_ready'] for x in self.real_baselines) else 'EQUAL_OBSERVED_PARTIAL'
        self.assertEqual(compare(old,new)['status'],expected)
    def test_field_difference(self):
        xs=copy.deepcopy(self.candidates);xs[0]['snapshot']['ohlc']['close']+=0.00001
        r=self.compare_new(xs);self.assertEqual(r['status'],'MISMATCH');self.assertIn('snapshot.ohlc.close',r['pairs'][0]['difference_paths'])
    def test_runtime_age_diff(self):
        xs=copy.deepcopy(self.candidates);q=xs[0]['delta_qa'];i=xs[0]['chart']['bar_index_runtime']
        q['last_peak_bar_runtime']=i if q['last_peak_bar_runtime']!=i else i-1
        self.assertIn('delta_qa.last_peak_age_bars',self.compare_new(xs)['pairs'][0]['difference_paths'])
    def test_footprint_row_difference(self):
        xs=copy.deepcopy(self.candidates);xs[0]['footprint_detail']['rows'][0][2]+=1
        self.assertIn('footprint_detail.rows[0][2]',self.compare_new(xs)['pairs'][0]['difference_paths'])
    def test_missing_bar(self):
        self.assertEqual(self.compare_new(self.candidates[:2])['status'],'INCOMPLETE')
    def test_truncated_chunk(self):
        with self.assertRaises(ValueError):self.parsed(self.candidates,NEW,lambda rows:[rows[0][:-1],*rows[1:]])
    def test_missing_chunk(self):
        with self.assertRaises(ValueError):self.parsed(self.candidates,NEW,lambda rows:rows[1:])
    def test_duplicate_chunk(self):
        with self.assertRaises(ValueError):self.parsed(self.candidates,NEW,lambda rows:[*rows,rows[0]])
    def test_missing_field(self):
        xs=copy.deepcopy(self.candidates);del xs[0]['delta_qa']['lookback_ready']
        with self.assertRaises(ValueError):self.parsed(xs,NEW)
    def test_wrong_version_header(self):
        with self.assertRaises(ValueError):self.parsed(self.candidates,NEW,lambda rows:[rows[0].replace(NEW,OLD,1),*rows[1:]])
    def test_false_version_rejected(self):
        xs=copy.deepcopy(self.candidates);xs[0]['cvd']['model']=v.PINE_MODELS[OLD]
        with self.assertRaises(v.Reject):self.parsed(xs,NEW)
    def test_config_shift(self):
        xs=copy.deepcopy(self.candidates);xs[0]['configuration']['lookback']+=1
        with self.assertRaises(ValueError):self.parsed(xs,NEW)
    def test_partial_same_not_certified(self):
        oo=copy.deepcopy(self.baselines);nn=copy.deepcopy(self.candidates)
        for x in oo+nn:
            x['delta_qa']['science_eligible']=False
        self.assertEqual(compare(self.parsed(oo,OLD),self.parsed(nn,NEW))['status'],'EQUAL_OBSERVED_PARTIAL')
    def test_diagnostics_incomplete(self):
        oo=copy.deepcopy(self.baselines);nn=copy.deepcopy(self.candidates)
        for seq in (oo,nn):
            s=seq[0]['snapshot'];seq[0]=dict(schema=v.ERROR,reason='CORE_SIZE_LIMIT',symbol=s['symbol'],event_id=s['event_id'],bar_close_ms=s['bar_close_ms'])
        self.assertEqual(compare(self.parsed(oo,OLD),self.parsed(nn,NEW))['status'],'INCOMPLETE')
    def test_equal_null_not_numeric_zero(self):
        self.assertEqual(differences(None,0),[''])
        self.assertEqual(differences(True,1),[''])
        self.assertEqual(differences(Decimal('1.00000000000000001'),Decimal('1.00000000000000002')),[''])
    def test_chunk_reorder(self):
        old=self.parsed(self.baselines,OLD,lambda rows:rows[::-1]);new=self.parsed(self.candidates,NEW)
        self.assertEqual(compare(old,new)['status'],'EQUAL_OBSERVED_FULL')
if __name__=='__main__':unittest.main(verbosity=2)
