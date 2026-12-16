"""A-R2-NEW.005: point-in-time CFTC positions, no signals."""
import argparse,json,sqlite3
from pathlib import Path
from datetime import datetime,timezone,date,timedelta
from collections import defaultdict
from contextlib import closing

VERSION="A-R2-NEW.005"
MAX_ROWS=50000
MIN_HISTORY=26
SPECS={
 "cot_tff":("gpe5-46if",{
   "asset_manager":("asset_mgr_positions_long","asset_mgr_positions_short"),
   "leveraged_money":("lev_money_positions_long","lev_money_positions_short"),
   "dealer":("dealer_positions_long","dealer_positions_short")}),
 "cot_disagg":("72hh-3qpy",{
   "managed_money":("m_money_positions_long_all","m_money_positions_short_all"),
   "producer_merchant":("prod_merc_positions_long","prod_merc_positions_short"),
   "swap_dealer":("swap_positions_long_all","swap__positions_short_all")})
}
# Only the four currently archived categories are enabled. Future fields must
# be verified against a new collector contract rather than inferred.
ACTIVE={"cot_tff":("asset_manager","leveraged_money"),
        "cot_disagg":("managed_money","producer_merchant")}
EXPECTED={"cot_tff":("asset_manager","leveraged_money","dealer","other_reportables","nonreportable"),
          "cot_disagg":("managed_money","producer_merchant","swap_dealer","other_reportables","nonreportable")}

def utc(v):
    x=datetime.fromisoformat(v.replace("Z","+00:00")) if isinstance(v,str) else v
    if not isinstance(x,datetime) or x.tzinfo is None or x.utcoffset() is None:
        raise ValueError("timezone required")
    return x.astimezone(timezone.utc)

def parse(row):
    instrument,series,event,available,received,rev,raw=row
    event,available,received=map(utc,(event,available,received))
    if type(rev) is not int or rev<0 or not event<=available<=received:
        raise ValueError("revision or chronology")
    p=json.loads(raw)
    if (p["dataset_id"]!=SPECS[series][0] or p["availability_basis"]!="first_observed_public_api"
        or date.fromisoformat(p["report_date"])!=event.date()
        or event.time()!=datetime.min.time()):
        raise ValueError("COT identity/availability")
    oi=p["open_interest"]
    if type(oi) is not int or oi<=0:raise ValueError("OI")
    positions={}
    for category in ACTIVE[series]:
        lkey,skey=SPECS[series][1][category]
        l,s=p["positions"][lkey],p["positions"][skey]
        if any(type(n) is not int or not 0<=n<=oi for n in (l,s)):raise ValueError("position")
        positions[category]={"long":l,"short":s,"net":l-s,"net_oi":(l-s)/oi}
    return dict(instrument=instrument,series=series,event=event,available=available,
                received=received,revision=rev,market_name=p["market_name"],oi=oi,positions=positions)

def select_asof(rows,cutoff):
    cutoff=utc(cutoff);latest={}
    for row in rows:
        # Never inspect a future payload when determining eligible revisions.
        if any(utc(row[i])>cutoff for i in (2,3,4)):continue
        r=parse(row);k=(r["series"],r["instrument"],r["event"])
        prev=latest.get(k)
        if prev is None or r["revision"]>prev["revision"]:latest[k]=r
        elif r["revision"]==prev["revision"] and r!=prev:raise ValueError("duplicate revision")
    grouped=defaultdict(list)
    for (s,i,e),r in sorted(latest.items()):grouped[(s,i)].append(r)
    return grouped

def percentile(values,value,minimum=MIN_HISTORY):
    if len(values)<minimum:return None
    return (sum(v<value for v in values)+.5*sum(v==value for v in values))/len(values)*100

def features(rows,cutoff):
    if not rows:return None
    r=rows[-1];prev=rows[-2] if len(rows)>1 else None
    days=(r["event"]-prev["event"]).days if prev else None
    weekly=days==7
    cats={}
    for cat in EXPECTED[r["series"]]:
        if cat not in r["positions"]:
            cats[cat]={"status":"not_collected"}
            continue
        x=r["positions"][cat]
        p=prev["positions"][cat] if prev else None
        # Reference only distinct prior report dates, eligible at the same cutoff.
        hist=[v["positions"][cat]["net_oi"] for v in rows[:-1]]
        # 26 consecutive weekly reports immediately preceding current; missing weeks abstain.
        tail=rows[-(MIN_HISTORY+1):]
        consecutive=len(tail)==MIN_HISTORY+1 and all(
            (b["event"]-a["event"]).days==7 for a,b in zip(tail,tail[1:]))
        cats[cat]=dict(status="observed",**x,
            delta_net=x["net"]-p["net"] if weekly else None,
            delta_net_oi_pp=100*(x["net_oi"]-p["net_oi"]) if weekly else None,
            delta_long=x["long"]-p["long"] if weekly else None,
            delta_short=x["short"]-p["short"] if weekly else None,
            percentile_26=percentile(hist[-MIN_HISTORY:],x["net_oi"]) if consecutive else None,
            prior_reports=len(hist))
    return dict(series=r["series"],instrument=r["instrument"],market_name=r["market_name"],
                report_date=r["event"].date().isoformat(),revision=r["revision"],
                available_at=r["available"].isoformat(),received_at=r["received"].isoformat(),
                report_age_days=(utc(cutoff).date()-r["event"].date()).days,
                reports=len(rows),previous_report_date=prev["event"].date().isoformat() if prev else None,
                previous_gap_days=days,weekly_comparison=weekly,
                open_interest=r["oi"],delta_oi=r["oi"]-prev["oi"] if weekly else None,
                delta_oi_pct=100*(r["oi"]/prev["oi"]-1) if weekly else None,
                categories=cats,legacy_status="not_collected")

def read_rows(path,cutoff):
    cutoff=utc(cutoff)
    # Current storage contract uses canonical UTC strings. Python validates the
    # chronology again; read bounded COT inventory including future rows.
    with closing(sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=3)) as c:
        c.execute("PRAGMA query_only=ON");c.execute("BEGIN")
        rows=c.execute("""SELECT instrument,series,event_at,available_at,received_at,revision,payload
         FROM observations WHERE source='cftc' AND synthetic=0 AND series IN ('cot_tff','cot_disagg')
         LIMIT ?""",(MAX_ROWS+1,)).fetchall()
    if len(rows)>MAX_ROWS:raise ValueError("COT inventory cap")
    return rows

def report(path,cutoff=None):
    cutoff=utc(cutoff or datetime.now(timezone.utc))
    rows=read_rows(path,cutoff)
    groups=select_asof(rows,cutoff)
    markets=[features(v,cutoff) for v in groups.values()]
    return dict(version=VERSION,cutoff=cutoff.isoformat(),markets=markets,
                eligible_market_count=len(markets),stored_rows=len(rows),
                available_basis="first_observed_not_historical_publication",
                legacy_collected=False,dealer_collected=False,
                edge_validated=False,price_divergence_validated=False)

def summary(r):
    markets=r["markets"]
    return {**{k:v for k,v in r.items() if k!="markets"},
            "tff_markets":sum(m["series"]=="cot_tff" for m in markets),
            "disagg_markets":sum(m["series"]=="cot_disagg" for m in markets),
            "weekly_comparisons":sum(m["weekly_comparison"] for m in markets),
            "observed_category_series":sum(c["status"]=="observed" for m in markets for c in m["categories"].values()),
            "percentiles_ready":sum(c.get("percentile_26") is not None for m in markets for c in m["categories"].values()),
            "reports_per_market":sorted(set(m["reports"] for m in markets)),
            "latest_report_dates":sorted(set(m["report_date"] for m in markets))}

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("database");p.add_argument("--as-of")
    a=p.parse_args();print(json.dumps(summary(report(a.database,a.as_of)),indent=2))
