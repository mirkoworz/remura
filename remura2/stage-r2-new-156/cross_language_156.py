"""Build portable bounded QA fixtures from immutable real archive.
Node is not required on Oracle. Decode exact lexemes and compare canonical SHA
on the development executor; never send raw webhook bodies.
"""
import json,zlib,sqlite3,sys,hashlib,gzip,os
from pathlib import Path
from contextlib import closing
ROOT=Path('/srv/remura2');sys.path.insert(0,str(ROOT))
from engine.tv_science_v3_compact_pack import get
from footprint_codec_156 import encode,compact
p=ROOT/'private';report=json.loads((p/'tv-qa-156/codec-benchmark.json').read_text())
all_items=report['packets'];canary=[x for x in all_items if x['selection']=='canary_all']
prod=[x for x in all_items if x['selection']!='canary_all']
partial=[x for x in prod if x['status']!='COMPLETE_ARRAY']
complete=[x for x in prod if x['status']=='COMPLETE_ARRAY']
sample=canary+[max(partial,key=lambda x:x['stored_rows']),max(complete,key=lambda x:x['stored_rows']),min(complete,key=lambda x:x['stored_rows']),max(complete,key=lambda x:x['legacy_bytes'])]
selected={x['sha']:x for x in sample};lines=[];total=0
with closing(sqlite3.connect((p/'tv-rc34-xag-canary-146.sqlite').as_uri()+'?mode=ro',uri=True)) as can, closing(sqlite3.connect((p/'tv-v3-production-real.sqlite').as_uri()+'?mode=ro',uri=True)) as prod:
    for digest,x in selected.items():
        if x['selection']=='canary_all':raw=zlib.decompress(can.execute('SELECT compressed FROM packets WHERE sha256=?',(digest,)).fetchone()[0])
        else:
            compressed,folder=prod.execute('SELECT compressed,cold_partition FROM packets WHERE sha256=?',(digest,)).fetchone()
            raw=zlib.decompress(compressed) if compressed is not None else get(p/'compact-packs'/folder,digest)[1]
        assert hashlib.sha256(raw).hexdigest()==digest
        r=json.loads(raw,parse_int=str,parse_float=str)['footprint_detail']['rows']
        rows=[[('null' if t is None else t) for t in one[:6]]+one[6:] for one in r]
        o,n=encode(rows);assert n==x['stored_rows']==len(rows)
        lines.append(compact({'obj':o,'expected_count':n,'expected_sha':hashlib.sha256(compact(rows).encode()).hexdigest()}))
        total+=n
data=gzip.compress(('\n'.join(lines)+'\n').encode(),mtime=0)
path=p/'tv-qa-156/cross-language-fixtures.jsonl.gz'
fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
print(json.dumps({'packets':len(lines),'rows':total,'fixture_bytes':len(data),'fixture_sha':hashlib.sha256(data).hexdigest()}))
