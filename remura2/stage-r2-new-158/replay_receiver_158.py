"""Replay the exact .156 selection as synthetic codec1 candidates.
Original source archives read-only, temporary isolated DB, report contains paired digests/metrics only.
"""
import collections,json,os,sqlite3,tempfile,time
from pathlib import Path
from contextlib import closing
from codec_transport_158 import ROOT,verify,wire_sha,old
from fixture_adapter_158 import load_raw,convert
from isolated_archive_158 import IsolatedArchive,TEST_ROOT

def run():
    t=time.monotonic();prior=json.loads((ROOT/'private/tv-qa-156/codec-benchmark.json').read_text());items=[];expect={};batch=[];counts=collections.Counter()
    with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
        a=IsolatedArchive(Path(tmp)/'synthetic.sqlite')
        def flush():
            if not batch:return
            r=a.accept_many(batch);assert len(r)==len(batch) and all(status=='archived' for _,status in r)
            # Replay same batch: exact duplicate without new receipt or new rows.
            r2=a.accept_many([(raw,digest,received+1) for raw,digest,received in batch]);assert all(status=='duplicate' for _,status in r2)
            batch.clear()
        for item in prior['packets']:
            digest=item['sha'];raw=load_raw(digest,item['selection']=='canary_all');m=old.validate(raw)
            w,ref_sha,n=convert(raw);d=wire_sha(w);v=verify(w,d)
            assert v.row_sha==ref_sha and n==item['stored_rows']==v.sent_rows
            assert v.meta.missing_rows==m.missing_rows==item['total_rows']-n and v.meta.footprint_status==m.footprint_status
            assert (v.meta.symbol,v.meta.close_ms,v.meta.science_claim,v.meta.sent_ms)==(m.symbol,m.close_ms,m.science_claim,m.sent_ms)
            assert v.meta.event.rsplit('|',1)[0]==m.event.rsplit('|',1)[0] and v.meta.config_sha!=m.config_sha
            assert d!=digest and d not in expect
            rec=time.time_ns()//1000
            expect[d]=(w,ref_sha,rec);batch.append((w,d,rec))
            items.append(dict(original_sha=digest,synthetic_wire_sha=d,row_sha=ref_sha,symbol=m.symbol,original_version=item['version'],
                              encoding=v.encoding,sent_rows=n,missing_rows=v.meta.missing_rows,original_bytes=len(raw),wire_bytes=len(w),row_bytes=v.row_bytes,status=v.meta.footprint_status))
            if len(batch)==8:flush()
        flush()
        for d,(w,h,_) in expect.items():
            raw,v=a.restore(d);assert raw==w and v.row_sha==h
        with closing(a.connect()) as c:
            assert c.execute('PRAGMA quick_check').fetchone()==('ok',)
            assert c.execute('SELECT count(*),sum(identity_conflict) FROM packets').fetchone()==(len(expect),0)
            for d,recv in c.execute('SELECT raw_sha,received_us FROM packets'):assert expect[d][2]==recv
            db_bytes=a.path.stat().st_size
    for item in items:counts[item['encoding']]+=1
    return {'version':'R2-NEW.158','scope':'synthetic replay using explicit candidate version and schema from previous stored observations; not live delivery or new rows; original archives unchanged',
          'count':len(items),'sent_rows':sum(i['sent_rows'] for i in items),'missing_rows':sum(i['missing_rows'] for i in items),
          'original_bytes':sum(i['original_bytes'] for i in items),'candidate_wire_bytes':sum(i['wire_bytes'] for i in items),
          'encoding_counts':dict(counts),'raw_restore_exact':len(expect),'duplicate_replay_exact':len(expect),'rows_sha_exact':len(expect),
          'simulated_isolated_db_bytes':db_bytes,'duration_seconds':round(time.monotonic()-t,3),'packets':items}

if __name__=='__main__':
    os.nice(10);out=run();data=(json.dumps(out,indent=2,sort_keys=True)+'\n').encode()
    fd=os.open(TEST_ROOT/'codec-receiver-replay.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    print(json.dumps({**{k:v for k,v in out.items() if k!='packets'},'report_sha':wire_sha(data)}))
