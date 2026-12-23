"""R2-NEW.159 regenerated synthetic fixtures pinned to .158 report, read-only originals."""
import gzip,json,os,sys,hashlib,time
from pathlib import Path
ROOT=Path('/srv/remura2');sys.path.insert(0,str(ROOT/'stage-r2-new-158'))
from codec_transport_158 import verify,wire_sha
from fixture_adapter_158 import load_raw,convert
P=ROOT/'private/tv-qa-159'
def run():
    report=ROOT/'private/tv-qa-158/codec-receiver-replay.json'
    assert wire_sha(report.read_bytes())=='e0ec1a17b9af91ece3f6235b4a9ed11ffc7241f5d1b56c00e47f701a4d442f30'
    items=json.loads(report.read_text())['packets']
    selected={i['original_sha'] for i in items if i['original_version']=='1.0.0-rc3.4'}
    # all canary plus all 17 legacy, broad futures/forex and largest payload / expansion.
    selected.update(i['original_sha'] for i in items if i['encoding']=='legacy')
    selected.update(i['original_sha'] for i in sorted(items,key=lambda i:i['row_bytes'],reverse=True)[:3])
    selected.update(i['original_sha'] for i in items if i['symbol'] in ('FX:EURUSD','CME_MINI_DL:NQ1!','BATS:QQQ'))
    selected.update(i['original_sha'] for i in items if i['symbol']=='OANDA:XAUUSD' and i['sent_rows']==max(j['sent_rows'] for j in items if j['symbol']=='OANDA:XAUUSD'))
    files=[P/'full-fixtures.jsonl.gz',P/'selected-fixtures.jsonl.gz']
    fds=[os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600) for p in files]
    count=0;subset=0
    with os.fdopen(fds[0],'wb') as a,os.fdopen(fds[1],'wb') as b:
      with gzip.GzipFile(fileobj=a,mode='wb',mtime=0) as aa,gzip.GzipFile(fileobj=b,mode='wb',mtime=0) as bb:
        for i in items:
          raw=load_raw(i['original_sha'],i['original_version']=='1.0.0-rc3.4')
          w,r,n=convert(raw);v=verify(w,wire_sha(w));m=v.meta
          assert (v.raw_sha,v.row_sha,v.sent_rows)==(i['synthetic_wire_sha'],i['row_sha'],i['sent_rows'])
          p=m.event.split('|')
          expected=dict(raw_sha=v.raw_sha,raw_bytes=v.raw_bytes,row_sha=v.row_sha,row_bytes=v.row_bytes,sent_rows=v.sent_rows,encoding=v.encoding,event=m.event,symbol=m.symbol,raw_symbol=p[0],session=p[1],profile=p[4],close_ms=m.close_ms,sent_ms=m.sent_ms,schema=m.schema,footprint_status=m.footprint_status,missing_rows=m.missing_rows,science_claim=m.science_claim)
          line=(json.dumps({'wire':w.decode('ascii'),'expected':expected},ensure_ascii=True,separators=(',',':'))+'\n').encode()
          aa.write(line);count+=1
          if i['original_sha'] in selected:bb.write(line);subset+=1
      a.flush();b.flush();os.fsync(a.fileno());os.fsync(b.fileno())
    print(json.dumps({'full':count,'subset':subset,'files':[{ 'name':f.name,'bytes':f.stat().st_size,'sha':wire_sha(f.read_bytes())} for f in files]}))
if __name__=='__main__':os.nice(10);run()
