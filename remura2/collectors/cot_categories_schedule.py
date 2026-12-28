"""Scheduled refresh of existing CFTC category collector, no second timer."""
import argparse,json,shutil
from datetime import datetime,timedelta
from pathlib import Path
from urllib.error import HTTPError
from engine.storage import Store,stamp
from engine.quota import QuotaManager
from collectors import cot_categories as cat

def identities(store,series,start):
    with store.connect() as c:
        return set(c.execute("SELECT DISTINCT instrument,event_at FROM observations WHERE source='cftc' AND synthetic=0 AND series=? AND event_at>=?",(series,start)))

def refresh(store,quota,*,clock=cat.now_utc,transport=cat.fetch):
    now=datetime.fromisoformat(stamp(clock()))
    start=(now.date()-timedelta(days=60)).isoformat()
    end=(now.date()+timedelta(days=1)).isoformat()
    floor=stamp(start+'T00:00:00Z')
    with store.connect() as c:
        b=c.execute("SELECT cap,used FROM budgets WHERE provider='cftc' AND day=?",(now.date().isoformat(),)).fetchone()
        config=json.loads(quota.config.read_text())
        cap=config['live_providers']['cftc']['daily_units']
        if b and b[0]!=cap: raise ValueError('active quota cap differs')
        if config['mode']!='configured_live' or cap-(b[1] if b else 0)<3:
            return {'status':'quota_hold','results':{}}
        for d in cat.IDS:
            seen=dict(c.execute("SELECT instrument,MAX(event_at) FROM observations WHERE source='cftc' AND synthetic=0 AND series=? GROUP BY instrument",('cot_categories_'+d+'_v1',)))
            if any(seen.get(k,'')<floor for k in cat.SCOPE[d]):
                return {'status':'gap_hold','dataset':d,'results':{}}
    output={}
    for d in cat.IDS:
        try:
            r=cat.collect(store,quota,d,start,end,transport=transport,clock=clock)
        except HTTPError as e:
            r={'status':'http_error','http_status':e.code}
        except (OSError,ValueError,TypeError,KeyError) as e:
            r={'status':'error','type':type(e).__name__,'detail':str(e)[:160]}
        output[d]=r
        if r['status']!='ok': break
        if r['flagged_rows']: r['status']='quality_hold';break
        wanted=set()
        for base in (('tff','disagg') if d=='legacy' else (d,)):
            wanted.update(identities(store,'cot_'+base,floor))
        missing=wanted-identities(store,'cot_categories_'+d+'_v1',floor)
        r['missing_base_identities']=len(missing)
        if missing: r['status']='freshness_hold';break
    return {'status':'ok' if len(output)==3 and all(r['status']=='ok' for r in output.values()) else 'hold','start':start,'end':end,'results':output}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    a=p.parse_args()
    db=a.root/'data/remura.sqlite'
    if not db.is_file() or shutil.disk_usage(db.parent).free<12*1024**3:
        raise SystemExit('storage review')
    r=refresh(Store(db),QuotaManager(Store(db),a.root/'config/quotas.json'))
    print(json.dumps(r,sort_keys=True))
    return 0 if r['status']=='ok' else 1

if __name__=='__main__': raise SystemExit(main())
