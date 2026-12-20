"""R2-NEW.113 — consumer compatibility, counterfactual SQL only.
No imports/execution of A/C code; no rotation, no provider calls.
"""
import argparse,json,time
from pathlib import Path
from collectors import ctrader_archive_reader as r,ctrader_archive_global_reader as g
from collectors import ctrader_archive_multipack as m
from collectors import ctrader_multisymbol as extra

VERSION="R2-NEW.113"
HOUR=3_600_000_000
WINDOW=300_000_000

def compare(db,role,cutoff,now):
    if role not in ("extra","depth") or type(cutoff) is not int or type(now) is not int or not 0<cutoff<=now:
        raise ValueError("role/receipt")
    _,_,t,_,st,_,pk,countidx=r.spec(role)
    totals=db.execute("SELECT count(*),coalesce(sum(received_us<?),0) FROM "+t,(cutoff,)).fetchone()
    out={"physical_rows":totals[0],"hypothetical_cold_rows":totals[1],"hypothetical_hot_rows":totals[0]-totals[1]}
    if role=="extra":
        markets={}
        for name in extra.PRIORITY:
            row=db.execute("SELECT session,ticks FROM ctrader_sessions WHERE source=? AND instrument=? ORDER BY started_us DESC,session DESC LIMIT 1",(extra.SOURCE,name)).fetchone()
            logical=db.execute("SELECT coalesce(sum(ticks),0) FROM ctrader_sessions WHERE source=? AND instrument=?",(extra.SOURCE,name)).fetchone()[0]
            if row:
                n,cold,recent,removed_recent=db.execute("""SELECT count(*),coalesce(sum(received_us<?),0),
                    coalesce(sum(received_us>? AND received_us<=? AND pre_ack=0),0),
                    coalesce(sum(received_us>? AND received_us<=? AND pre_ack=0 AND received_us<?),0)
                    FROM ctrader_ticks WHERE session=?""",(cutoff,now-WINDOW,now,now-WINDOW,now,cutoff,row[0])).fetchone()
                markets[name]={"logical_count_unchanged":logical,"latest_session_counter":row[1],
                    "latest_physical_rows":n,"latest_hot_rows":n-cold,
                    "recent_nonpreack_rows":recent,"recent_removed":removed_recent}
            else:markets[name]={"missing_session":True,"logical_count_unchanged":logical}
        out["markets"]=markets
    else:
        latest=db.execute("""SELECT max(e.received_us) FROM events e JOIN sessions s ON s.id=e.session
            WHERE s.synthetic=0 AND s.source='ctrader_fp_depth' AND s.instrument='EURUSD' AND e.received_us<?""",(cutoff,)).fetchone()[0]
        if latest is None:out["historical_window"]=None;return out
        # Same completed whole-hour interval as A microstructure.report.
        end=(latest//HOUR+1)*HOUR;start=end-4*HOUR
        n,lost=db.execute("""SELECT count(*),coalesce(sum(e.received_us<?),0) FROM events e JOIN sessions s ON s.id=e.session
           WHERE s.synthetic=0 AND s.source='ctrader_fp_depth' AND s.instrument='EURUSD'
           AND e.received_us>=? AND e.received_us<?""",(cutoff,start,end)).fetchone()
        ss=db.execute("""SELECT id,events,last_received_us FROM sessions WHERE synthetic=0 AND source='ctrader_fp_depth'
        AND instrument='EURUSD' AND started_us<? AND (ended_us IS NULL OR ended_us>=?)""",(end,start)).fetchall()
        prefix=missing=mismatch=affected=0
        for sid,counter,last in ss:
            rows,removed=db.execute("SELECT count(*),coalesce(sum(received_us<?),0) FROM events WHERE session=? AND received_us<?",(cutoff,sid,end)).fetchone()
            prefix+=rows;missing+=removed;affected+=bool(removed)
            if (last is None or last<end) and rows==counter and rows-removed!=counter:mismatch+=1
        out["historical_window"]={"start_us":start,"end_us":end,"microstructure_rows":n,
            "microstructure_rows_hidden":lost,"depth_prefix_rows":prefix,"depth_prefix_hidden":missing,
            "affected_sessions":affected,"would_trigger_count_mismatch":mismatch}
    return out

def report(root):
    root=Path(root);now=time.time_ns()//1000;roles={}
    for role,kind in (("extra","spot"),("depth","depth")):
        name,sha=g.LEGACY[kind];path=root/"private"/name
        if r.sha_file(path)!=sha:raise ValueError("pinned pack digest")
        with r.ro(path) as db:_,_,cutoff,_=m.pack_meta(db,role)
        with r.ro(root/r.spec(role)[1]) as db:roles[role]={"candidate_cutoff_us":cutoff,**compare(db,role,cutoff,now)}
    return {"version":VERSION,"at_us":now,"roles":roles,"cutover_authorized":False,
            "note":"Counterfactual cutoff calculation only; not permission to delete by date. Sequential read-only snapshots, no provider completeness or handle inventory claim."}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True)
    print(json.dumps(report(p.parse_args().root),sort_keys=True),flush=True)
