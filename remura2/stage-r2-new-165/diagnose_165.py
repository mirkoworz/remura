"""Targeted new XAU comparison against archived RC3.3 packets, read-only.
Same feed/different release/runtime, not proof of RC3.5 root cause.
"""
import json
import os
import sqlite3
import time
from collections import Counter
from contextlib import closing
from decimal import Decimal as D
from pathlib import Path
import trace_165 as T
import sys
sys.path.insert(0,str(T.ROOT))
from engine import tv_science_v3_compact_pack as pack

def run():
    t=time.monotonic();symbol="OANDA:XAUUSD"
    p=T.PRIVATE/T.TRACE_INPUTS[symbol][0]
    T.digest_path(p,T.TRACE_INPUTS[symbol][1]);rr,_=T.trace_file(p,symbol);idx=T.moments(rr)
    # Only the exact week that contains the nine previously archived RC3.5 comparisons.
    target=T.strict_json((T.PRIVATE/"trace-165-report.json").read_text())
    matches=[r for r in target["comparisons"] if r["symbol"]==symbol and r["period"]=="week"]
    T.need(len(matches)==9,"target sample")
    first_target=int(matches[0]["event"].split("|")[3]);last_target=int(matches[-1]["event"].split("|")[3])
    anchor=idx[first_target][0]["week"]
    db=T.ROOT/"private/tv-v3-production-real.sqlite";cold=T.ROOT/"private/compact-packs"
    rows=[];skips=Counter();seen=set()
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as c:
        c.execute("PRAGMA query_only=ON");c.execute("BEGIN")
        T.need(c.execute("SELECT synthetic FROM metadata WHERE id=1").fetchone()==(0,),"native catalogue")
        q=c.execute("""SELECT sha256,symbol,close_ms,received_us,identity_conflict,raw_bytes,config_sha256,cold_partition,compressed
           FROM packets WHERE symbol=? AND close_ms>? AND close_ms<=? ORDER BY close_ms,sha256""",(symbol,anchor,last_target))
        for digest,sym,e,recv,conflict,n,config,folder,compressed in q:
            T.need(digest not in seen and len(seen)<1500,"bounded unique targeted scan");seen.add(digest)
            if compressed is None:
                T.need(type(folder) is str and len(folder)==75 and (cold/folder).is_dir(),"pack identity")
                m,raw=pack.get(cold/folder,digest)
                T.need((m[0],m[2],m[3],m[5],m[7],m[11],m[12])==(digest,sym,e,recv,config,conflict,n),"catalogue/pack")
            else:raw=pack.v.restore(compressed,n,digest)
            T.need(T.sha(raw)==digest and len(raw)==n,"raw integrity")
            x=T.strict_json(raw.decode())
            if conflict or "snapshot" not in x or e not in idx:
                skips["conflict_diagnostic_or_trace_missing"]+=1;continue
            s=x["snapshot"];ch=x["chart"];cl=x["clock"];cfg=x["vwap_configuration"];r,v=idx[e]
            T.need(s["symbol"]==symbol and s["bar_close_ms"]==e and s["bar_open_ms"]==r["open"],"identity")
            if s["version"]!="1.0.0-rc3.3" or s["profile"]!="profile-1" or s["timeframe"]!="5" or cl["chart_session"]!="regular" or ch["ticker_standard"]!=symbol or cfg["source"]!="HLC3_CHART_VOLUME" or cfg["effective_anchor_mode"]!="Sessione simbolo":
                skips["scope"]+=1;continue
            w=x["vwap_week"];z=v["week"]
            meta=(w["anchor_ms"]==z["anchor"] and w["first_observed_open_ms"]==z["first"] and w["bars_observed"]==z["n"] and w["gap_transitions_observed"]==z["g"])
            if not meta or not z["start_observed"] or w["valid_observed"] is not True:
                skips["metadata_not_comparable"]+=1;continue
            rows.append({"close_ms":e,"close_rome":T.iso(e),"sha":digest,"config_sha":config,"received_us":recv,
                         "trace_chart_volume":r["volume"],"raw_chart_volume":ch["volume"],
                         "chart_volume_diff":r["volume"]-D(ch["volume"]),
                         "chart_hlc3_exact":r["hlc3"]==ch["hlc3"],
                         "week_volume_diff":z["vol"]-D(w["sum_volume"]),
                         "trace_observed_ms":r["observed"]})
        c.rollback()
    transitions=[];chart_changes=[]
    for i,r in enumerate(rows):
        if r["chart_volume_diff"]!=0 or not r["chart_hlc3_exact"]:chart_changes.append(r)
        if i and r["week_volume_diff"]!=rows[i-1]["week_volume_diff"]:
            prev=rows[i-1];delta=r["week_volume_diff"]-prev["week_volume_diff"]
            transitions.append({"previous":prev,"current":r,"diff_change":delta,
                "same_config_adjacent":r["config_sha"]==prev["config_sha"] and r["close_ms"]-prev["close_ms"]==T.M5,
                "matches_current_chart_volume_change":delta==r["chart_volume_diff"]})
    return {"stage":"R2-NEW.165","symbol":symbol,"scope":"targeted existing RC3.3 snapshots vs later XAU chart trace; not exact RC3.5 runtime or causality",
            "source_selected":len(seen),"comparable":len(rows),"skips":dict(skips),
            "first":rows[0] if rows else None,"last":rows[-1] if rows else None,
            "volume_residual_distribution":dict(Counter(str(r["week_volume_diff"]) for r in rows)),
            "chart_difference_count":len(chart_changes),"chart_differences":chart_changes,"residual_transitions":transitions,
            "raw_sha_verified":len(seen),"target_rc35_first_close":T.iso(first_target),"target_rc35_last_close":T.iso(last_target),
            "runtime_seconds":round(time.monotonic()-t,3)}
if __name__=="__main__":
    r=run();data=(json.dumps(r,default=str,indent=2,sort_keys=True)+"\n").encode()
    fd=os.open(T.PRIVATE/"xau-week-residual-diagnosis.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
    print(json.dumps({**{k:v for k,v in r.items() if k not in ("chart_differences","residual_transitions")},
                       "chart_diff_examples":r["chart_differences"][:4],"transitions":r["residual_transitions"][:4],"report_sha":T.sha(data)},default=str))
