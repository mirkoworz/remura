"""Prepare public CFTC/ECB snapshots from the agreed B exports; no DB/network.
Default dry run; --apply updates local snapshots only, NOT Cloudflare.
A latest-only COT export cannot repair gaps: reject ambiguous or missing history.
"""
import argparse, json, os, re, tempfile, hashlib, fcntl
from pathlib import Path
from datetime import date, datetime, timezone
from prepare_public_fx import project as project_fx, stamp
ROOT=Path(__file__).resolve().parent
EXPORTS=ROOT.parent/"exports"
FIELDS={
 "tff":("asset_mgr_positions_long","asset_mgr_positions_short","lev_money_positions_long","lev_money_positions_short"),
 "disagg":("m_money_positions_long_all","m_money_positions_short_all","prod_merc_positions_long","prod_merc_positions_short")}
CATALOG={"tff":set("099741 096742 097741 232741 090741 092741 112741 13874A 209742 124603 098662".split()),"disagg":set("088691 084691 067651".split())}
STATES={"up_to_expected","late_or_missing","missing","schedule_uncertain"}
MAXINT=9007199254740991
def require(ok,msg):
    if not ok: raise ValueError(msg)
def day(s):
    d=date.fromisoformat(s)
    require(d.isoformat()==s,"invalid date")
    return d
def integer(n,lo=0,hi=MAXINT):
    return type(n) is int and lo<=n<=hi
def key(r):
    return r["series"][4:],r["instrument"],r["report_date"]
def validate_row(r,generated):
    ds,code,dt=key(r)
    require(r["series"]=="cot_"+ds and ds in CATALOG and code in CATALOG[ds],"contract")
    require(r["source"]=="cftc" and r["synthetic"] is False,"source")
    require(isinstance(r["market_name"],str) and 0<len(r["market_name"])<=200,"market")
    d=day(dt)
    require(day(dt)<=stamp(r["available_at"]).astimezone(timezone.utc).date(),"chronology")
    require(stamp(r["available_at"])<=stamp(r["received_at"])<=generated,"availability")
    oi=r["open_interest"]
    require(integer(oi,1) and integer(r["revision"]),"oi/revision")
    require(set(r["positions"])==set(FIELDS[ds]) and all(integer(v,0,oi) for v in r["positions"].values()),"positions")
    return r
def clean_row(r):
    return {k:r[k] for k in ("source","synthetic","instrument","series","report_date","market_name","open_interest","positions","available_at","received_at","revision")}
def merge_cot(old,status):
    require((old.get("schema"),old.get("kind"))==("remura.cot.snapshot.v1","historical_real"),"old schema")
    require((status.get("schema"),status.get("data_kind"))==("remura-cot-status-v1","official_cftc_real"),"status schema")
    gen=stamp(status["generated_at"]);old_gen=stamp(old["generated_at"])
    require(gen>=stamp(old["status"]["generated_at"]) and gen<=datetime.now(timezone.utc),"status chronology")
    require(old_gen<=gen and len(old["rows"])<=10000,"old generation")
    rows={}
    for r in old["rows"]:
        validate_row(r,old_gen);k=key(r)
        require(k not in rows,"duplicate history")
        rows[k]=clean_row(r)
    seen=set();pub=[];changes=0
    expected={(ds,c) for ds,codes in CATALOG.items() for c in codes}
    for m in status["markets"]:
        ds,c=m["dataset"],m["contract_code"]; pair=(ds,c)
        require(pair in expected and pair not in seen and m["state"] in STATES,"market status")
        seen.add(pair)
        history=sorted((r for k,r in rows.items() if k[:2]==pair),key=lambda r:r["report_date"])
        # Preserve known history rather than mark it missing based on a contradictory status.
        require(m["state"]!="missing" and history,"missing history; review full export")
        prev=history[-1]
        dt=m["report_date"];day(dt)
        require(dt>=prev["report_date"],"regressed report")
        require(m["market_name"]==prev["market_name"],"market rename; review")
        # B contract defines first_observed_at as actual first observation, not release time.
        r={"source":"cftc","synthetic":False,"instrument":c,"series":"cot_"+ds,"report_date":dt,
           "market_name":prev["market_name"],"open_interest":m["open_interest"],"positions":{k:m["positions"][k] for k in FIELDS[ds]},
           "available_at":m["first_observed_at"],"received_at":m["first_observed_at"],"revision":m["revision"]}
        validate_row(r,gen)
        if dt==prev["report_date"]:
            require(r["revision"]>=prev["revision"],"regressed revision")
            if r["revision"]==prev["revision"]:
                require(r==prev,"same revision differs")
            else:
                require(stamp(r["available_at"])>=stamp(prev["available_at"]),"revision chronology")
                rows[key(r)]=r;changes+=1
        else:
            require(m.get("previous_report_date")==prev["report_date"],"history gap; full export required")
            rows[key(r)]=r;changes+=1
        pub.append({"dataset":ds,"contract_code":c,"state":m["state"],"report_date":dt})
    require(seen==expected and len(rows)<=10000,"incomplete catalog or size")
    expected_date=status.get("expected_report_date")
    if expected_date is not None: day(expected_date)
    # No free-text status fields are copied from provider or operational notes.
    result={"schema":old["schema"],"kind":old["kind"],"generated_at":status["generated_at"] if changes else old["generated_at"],
            "rows":sorted(rows.values(),key=key),"status":{"schema":status["schema"],"generated_at":status["generated_at"],
            "expected_report_date":expected_date,"markets":pub}}
    return result,changes
def read(p,max_bytes):
    with p.open("rb") as f: b=f.read(max_bytes+1)
    require(len(b)<=max_bytes,"oversize snapshot")
    return json.loads(b)
def encode(d):
    return json.dumps(d,ensure_ascii=False,separators=(",",":")).encode()
def atomic(p,b):
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
        name=f.name
        try:
            f.write(b);f.flush();os.fsync(f.fileno());os.replace(name,p)
        finally:
            if os.path.exists(name): os.unlink(name)
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--apply",action="store_true");args=parser.parse_args()
    with (ROOT/".public-sync.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        cp=ROOT/"cot-public.json";fp=ROOT/"fx-public.json"
        oldcot=read(cp,5000000);oldfx=read(fp,1000000)
        cot,changes=merge_cot(oldcot,read(EXPORTS/"cot-status-v1.json",1000000))
        fx=project_fx(read(EXPORTS/"fx-reference-v1.json",1000000))
        require(stamp(oldfx["generated_at"])<=stamp(fx["generated_at"])<=datetime.now(timezone.utc),"FX generation")
        if stamp(oldfx["generated_at"])==stamp(fx["generated_at"]): require(oldfx==fx,"same FX generation differs")
        for p in fx["pairs"]:
            prev=next(x for x in oldfx["pairs"] if x["pair"]==p["pair"])
            if prev["history"]:
                require(p["history"] and p["history"][-1]["date"]>=prev["history"][-1]["date"],"FX regressed or missing")
                before={r["date"]:r for r in prev["history"]}
                for r in p["history"]:
                    q=before.get(r["date"])
                    if q:
                        require(r["revision"]>=q["revision"],"FX regressed revision")
                        if r["revision"]==q["revision"]: require(r==q,"same FX revision differs")
        # Validate both first. Each file replace is atomic; the pair is not a DB transaction.
        # Publish as one Worker deployment only after both are verified.
        updates=[]
        for p,old,new in ((cp,oldcot,cot),(fp,oldfx,fx)):
            if old!=new:
                updates.append(p.name)
                if args.apply:
                    backup=p.with_name(p.name+".previous")
                    atomic(backup,p.read_bytes());atomic(p,encode(new))
        print(json.dumps({"applied":args.apply,"changed":updates,"cot_rows":len(cot["rows"]),"cot_new_or_revised":changes,
              "cot_report_snapshot":cot["generated_at"],"cot_status_snapshot":cot["status"]["generated_at"],
              "fx_rows":sum(len(p["history"]) for p in fx["pairs"]),"fx_snapshot":fx["generated_at"]}))
if __name__=="__main__":main()
