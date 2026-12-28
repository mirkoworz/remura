"""COT-001 v1: independent descriptive point-in-time CFTC adapter, no trades."""
import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path

VERSION = "COT-001-v1"
MAX_ROWS = 60000
N_REFERENCE = 26
UTC = timezone.utc
HOST = "https://publicreporting.cftc.gov/resource/"
IDS = {"tff": "gpe5-46if", "disagg": "72hh-3qpy", "legacy": "6dca-aqww"}
CODES = {
    "tff": ("099741","096742","097741","232741","090741","092741","112741","13874A","209742","124603","098662"),
    "disagg": ("088691","084691","067651"),
}
CODES["legacy"] = CODES["tff"] + CODES["disagg"]
GROUPS = {
    "tff": {
        "dealer": ("dealer_positions_long_all","dealer_positions_short_all","dealer_positions_spread_all"),
        "asset_manager": ("asset_mgr_positions_long","asset_mgr_positions_short","asset_mgr_positions_spread"),
        "leveraged_money": ("lev_money_positions_long","lev_money_positions_short","lev_money_positions_spread"),
        "other_reportables": ("other_rept_positions_long","other_rept_positions_short","other_rept_positions_spread"),
        "nonreportables": ("nonrept_positions_long_all","nonrept_positions_short_all"),
    },
    "disagg": {
        "producer_merchant": ("prod_merc_positions_long","prod_merc_positions_short"),
        "swap_dealer": ("swap_positions_long_all","swap__positions_short_all","swap__positions_spread_all"),
        "managed_money": ("m_money_positions_long_all","m_money_positions_short_all","m_money_positions_spread"),
        "other_reportables": ("other_rept_positions_long","other_rept_positions_short","other_rept_positions_spread"),
        "nonreportables": ("nonrept_positions_long_all","nonrept_positions_short_all"),
    },
    "legacy": {
        "noncommercial": ("noncomm_positions_long_all","noncomm_positions_short_all","noncomm_postions_spread_all"),
        "commercial": ("comm_positions_long_all","comm_positions_short_all"),
        "nonreportables": ("nonrept_positions_long_all","nonrept_positions_short_all"),
    },
}
BASE = {"tff": ("asset_manager","leveraged_money"), "disagg": ("managed_money","producer_merchant")}
SERIES = {f"cot_categories_{k}_v1": (k, True) for k in IDS}
SERIES.update({f"cot_{k}": (k, False) for k in BASE})
ADVANCED = {k: f"cot_categories_{k}_v1" for k in IDS}


def utc(value):
    dt = datetime.fromisoformat(value.replace("Z","+00:00")) if isinstance(value,str) else value
    if not isinstance(dt,datetime) or dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("timezone_required")
    return dt.astimezone(UTC)


def stamp(dt):
    return utc(dt).isoformat(timespec="microseconds")


def canonical(value):
    dt = utc(value)
    if not isinstance(value,str) or value != stamp(dt):
        raise ValueError("noncanonical_storage_timestamp")
    return dt


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def strict_json(raw):
    def pairs(items):
        out = {}
        for k,v in items:
            need(k not in out, "duplicate_json_key")
            out[k] = v
        return out
    def constant(_):
        raise ValueError("nonfinite_json")
    need(isinstance(raw,str) and len(raw)<=16384,"payload_size")
    obj=json.loads(raw,object_pairs_hook=pairs,parse_constant=constant)
    need(isinstance(obj,dict),"payload_not_object")
    return obj


def count(value, upper=None):
    need(type(value) is int and value>=0 and (upper is None or value<=upper),"invalid_count")
    return value


def exact_mapping(actual, expected, reason):
    # JSON bool is not an integer position; plain dictionary equality is not enough.
    need(isinstance(actual,dict) and set(actual)==set(expected),reason)
    for k,v in expected.items():
        need(type(actual[k]) is int and actual[k]==v,reason)


def parse_payload(series, event, raw):
    taxonomy, advanced = SERIES[series]
    p=strict_json(raw)
    need(p.get("dataset_id")==IDS[taxonomy] and p.get("report_date")==event.date().isoformat()
         and p.get("availability_basis")=="first_observed_public_api"
         and p.get("source_url")==HOST+IDS[taxonomy]+".json","payload_identity")
    need(isinstance(p.get("market_name"),str) and bool(p["market_name"].strip()),"market_name")
    need(isinstance(p.get("response_sha256"),str) and bool(re.fullmatch(r"[a-f0-9]{64}",p["response_sha256"])),"response_digest")
    oi=count(p.get("open_interest"))
    need(oi>0,"zero_open_interest")
    if advanced:
        need(p.get("schema")=="remura-cot-categories-v1" and p.get("report_type")=="futures_only","advanced_schema")
        group_keys=GROUPS[taxonomy]
    else:
        need(p.get("event_precision")=="day","base_schema")
        group_keys={k:GROUPS[taxonomy][k][:2] for k in BASE[taxonomy]}
    expected_fields={f for fields in group_keys.values() for f in fields}
    raw_positions=p.get("positions")
    need(isinstance(raw_positions,dict) and set(raw_positions)==expected_fields,"position_fields")
    positions={f:count(raw_positions[f],oi) for f in expected_fields}
    cats={k:dict(zip(("long","short","spreading"),(positions[f] for f in fs))) for k,fs in group_keys.items()}
    if advanced:
        actual=p.get("categories")
        need(isinstance(actual,dict) and set(actual)==set(cats),"category_fields")
        for k,v in cats.items():
            exact_mapping(actual[k],v,"category_reconstruction_mismatch")
        reportable=[v for k,v in cats.items() if k!="nonreportables"]
        totals={side:sum(v[side]+v.get("spreading",0) for v in reportable) for side in ("long","short")}
        exact_mapping(p.get("computed_reportable_totals"),totals,"reportable_totals_mismatch")
        need(isinstance(p.get("quality_flags"),list),"quality_flags_schema")
        for side in ("long","short"):
            need(totals[side]+cats["nonreportables"][side]==oi,"open_interest_balance")
        need(not p["quality_flags"],"collector_quality_flag")
    return {"oi":oi,"cats":cats,"market_name":p["market_name"]}


def finish(key, chain, chain_error):
    if chain is None:
        return None
    s,i,e = key
    rev,available,received,raw,first_received=chain
    result={"series":s,"instrument":i,"event":e,"revision":rev,"available":available,
            "received":received,"first_received":first_received,"valid":False}
    if chain_error:
        return dict(result,error=chain_error)
    try:
        return dict(result,**parse_payload(s,e,raw),valid=True)
    except (ValueError,TypeError,KeyError,OverflowError,RecursionError) as exc:
        # Never echo payload, raw values or exceptions containing field contents.
        reason=str(exc)
        safe={"duplicate_json_key","nonfinite_json","payload_size","payload_not_object","payload_identity",
              "market_name","response_digest","invalid_count","zero_open_interest","advanced_schema",
              "base_schema","position_fields","category_fields","category_reconstruction_mismatch",
              "reportable_totals_mismatch","quality_flags_schema","open_interest_balance","collector_quality_flag"}
        return dict(result,error=reason if reason in safe else "malformed_payload")


def select_ordered(rows, cutoff):
    """SQL ordering by the canonical key and revision. Future payloads never parsed."""
    cutoff=utc(cutoff)
    grouped=defaultdict(list)
    last=None
    chain=None
    error=None
    scanned=0
    for s,i,event,available,received,rev,raw in rows:
        e,a,r=map(canonical,(event,available,received))
        # STRICTLY earlier than cutoff. Equal timestamp has no proven ordering.
        if max(e,a,r)>=cutoff:
            continue
        scanned+=1
        need(scanned<=MAX_ROWS,"eligible_inventory_cap")
        need(s in SERIES and i in CODES[SERIES[s][0]],"unexpected_market_identity")
        need(e.time()==datetime.min.time() and e<=a<=r,"metadata_chronology")
        need(type(rev) is int and rev>=0,"invalid_revision")
        key=(s,i,e)
        if last is not None and key<last:
            raise ValueError("unordered_rows")
        if key!=last:
            if last is not None:
                grouped[last[:2]].append(finish(last,chain,error))
            chain=(rev,a,r,raw,r)
            error=None if rev==0 else "revision_origin_missing"
            last=key
        else:
            prev,pa,pr,_,first=chain
            if rev!=prev+1 or r<=pr or a<pa:
                error=error or "revision_chain_conflict"
            chain=(rev,a,r,raw,first)
    if last is not None:
        grouped[last[:2]].append(finish(last,chain,error))
    return dict(grouped),scanned


def load(path, cutoff):
    """Read only one SQLite snapshot, only CFTC and strict as-of eligible rows.
    Canonical storage timestamps are mandated by the existing collector contract.
    Metadata format audit avoids silent lexical exclusion of noncanonical times.
    """
    cutoff=utc(cutoff)
    params=tuple(SERIES)
    slots=",".join("?" for _ in params)
    pred=f"source='cftc' AND synthetic=0 AND series IN ({slots})"
    with closing(sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=3)) as c:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        # No payload is selected for format audit, even for future revisions.
        # Canonical UTC shape in store; parse all shapes and real date/time validity.
        # This is integrity guard, not a feature or historical observation.
        for n,row in enumerate(c.execute(f"SELECT event_at,available_at,received_at FROM observations WHERE {pred} LIMIT ?",(*params,MAX_ROWS+1)),1):
            need(n<=MAX_ROWS,"physical_inventory_cap")
            for value in row:
                canonical(value)
        t=stamp(cutoff)
        sql=(f"SELECT series,instrument,event_at,available_at,received_at,revision,payload FROM observations WHERE {pred}"
             " AND event_at<? AND available_at<? AND received_at<?"
             " ORDER BY series,instrument,event_at,revision LIMIT ?")
        return select_ordered(c.execute(sql,(*params,t,t,t,MAX_ROWS+1)),cutoff)


def cadence(previous,current):
    """A.007 documented nominal patterns only; unknown/holiday gap abstains.
    Not a complete release calendar and never a freshness certification.
    """
    days=(current-previous).days
    transition=date(2026,12,14)
    if (previous,current)==(date(2026,12,8),transition):
        return "documented_transition"
    if current<transition and current.weekday()==1 and previous.weekday()==1 and days==7:
        return "nominal_weekly"
    if previous>=transition and ((previous.weekday(),current.weekday(),days) in ((0,2,2),(2,0,5))):
        return "nominal_twice_weekly"
    return None


def ratio(row,cat):
    p=row["cats"][cat]
    return Fraction(p["long"]-p["short"],row["oi"])


def rank26(rows,current,cat):
    tail=rows[-(N_REFERENCE+1):]
    if len(tail)!=N_REFERENCE+1 or not all(r["valid"] for r in tail):
        return None
    if not all(cadence(a["event"].date(),b["event"].date()) for a,b in zip(tail,tail[1:])):
        return None
    v=ratio(current,cat)
    ref=[ratio(r,cat) for r in tail[:-1]]
    return float(Fraction(100*(2*sum(x<v for x in ref)+sum(x==v for x in ref)),2*N_REFERENCE))


def peer_for(taxonomy,instrument):
    return ("cot_"+taxonomy if taxonomy!="legacy" else
            "cot_"+("tff" if instrument in CODES["tff"] else "disagg"))


def observation_freshness(taxonomy, instrument, latest, groups):
    peer=groups.get((peer_for(taxonomy,instrument),instrument),[])
    # Compare dates only for legacy vs TFF/disagg. Never merge taxonomy positions.
    if not peer:
        return {"peer_status":"peer_missing","peer_latest_date":None,"peer_reports_ahead":None}
    b=peer[-1]
    result={"peer_latest_date":b["event"].date().isoformat(),"peer_taxonomy_comparable":taxonomy!="legacy"}
    if latest is None:
        return dict(result,peer_status="advanced_missing",peer_reports_ahead=None)
    ahead=[r["event"].date().isoformat() for r in peer if r["event"]>latest["event"]]
    state=("peer_latest_invalid" if not b["valid"] else
           "lagging_observed_peer" if ahead else
           "same_date_peer" if b["event"]==latest["event"] else "advanced_ahead_of_peer")
    if not latest["valid"]:
        state="advanced_latest_invalid"
    return dict(result,peer_status=state,peer_reports_ahead=len(ahead),peer_dates_ahead=ahead)


def match_overlap(taxonomy,instrument,latest,groups):
    if taxonomy=="legacy":
        return "not_comparable_taxonomy"
    if latest is None or not latest["valid"]:
        return "advanced_invalid_or_missing"
    peer=groups.get((peer_for(taxonomy,instrument),instrument),[])
    b=next((x for x in reversed(peer) if x["event"]==latest["event"]),None)
    if b is None:
        return "peer_same_date_missing"
    if not b["valid"]:
        return "peer_same_date_invalid"
    if b["oi"]!=latest["oi"]:
        return "overlap_mismatch"
    for cat in BASE[taxonomy]:
        for side in ("long","short"):
            if b["cats"][cat][side]!=latest["cats"][cat][side]:
                return "overlap_mismatch"
    return "same_date_overlap_match"


def coverage(taxonomy,instrument,rows,groups):
    """Observed-date evidence only. A nonstandard gap is not proof of missing data."""
    if not rows:
        return {"same_taxonomy_peer_dates_absent_in_span":None,"nonstandard_intervals":0,
                "nominal_intervals":0}
    own={r["event"] for r in rows}
    union={r["event"] for i in CODES[taxonomy] for r in groups.get((ADVANCED[taxonomy],i),[])}
    first,last=rows[0]["event"],rows[-1]["event"]
    nominal=sum(cadence(a["event"].date(),b["event"].date()) is not None
                for a,b in zip(rows,rows[1:]))
    return {"same_taxonomy_peer_dates_absent_in_span":len({d for d in union if first<=d<=last}-own),
            "nonstandard_intervals":len(rows)-1-nominal,"nominal_intervals":nominal}


def overlap_history(taxonomy,instrument,rows,groups):
    """Taxonomy-matched overlap only; differing vintages remain explicit."""
    peer=groups.get((peer_for(taxonomy,instrument),instrument),[])
    a={r["event"]:r for r in rows}
    b={r["event"]:r for r in peer}
    dates=set(a)&set(b)
    result={"shared_report_dates":len(dates),"comparable":taxonomy!="legacy",
            "matched":0,"mismatched":0,"invalid_pair":0}
    if taxonomy=="legacy":
        return result
    for d in dates:
        x,y=a[d],b[d]
        if not x["valid"] or not y["valid"]:
            result["invalid_pair"]+=1
        elif x["oi"]!=y["oi"] or any(x["cats"][c][side]!=y["cats"][c][side]
                                      for c in BASE[taxonomy] for side in ("long","short")):
            result["mismatched"]+=1
        else:
            result["matched"]+=1
    return result


def features(taxonomy,instrument,rows,groups,cutoff):
    r=rows[-1] if rows else None
    invalid=Counter(x["error"] for x in rows if not x["valid"])
    out={"taxonomy":taxonomy,"instrument":instrument,"reports":len(rows),
         "valid_reports":sum(x["valid"] for x in rows),"invalid_reasons":dict(invalid),
         "first_report_date":rows[0]["event"].date().isoformat() if rows else None,
         "latest_report_date":r["event"].date().isoformat() if r else None,
         "freshness":observation_freshness(taxonomy,instrument,r,groups),
         "same_date_overlap":match_overlap(taxonomy,instrument,r,groups),
         "coverage":coverage(taxonomy,instrument,rows,groups),
         "overlap_history":overlap_history(taxonomy,instrument,rows,groups),
         "calendar_status":"not_certified", "prospective_eligible":False,
         "vintage":"as_of_cutoff_observed_archive_not_historical_publication",
         "categories":{}}
    if r is None or not r["valid"]:
        return dict(out,status="missing" if r is None else "invalid_latest")
    out.update(status="descriptive_only",market_name=r["market_name"],open_interest=r["oi"],
               revision=r["revision"],available_at=stamp(r["available"]),received_at=stamp(r["received"]),
               first_observed_at=stamp(r["first_received"]),
               report_age_days=(utc(cutoff).date()-r["event"].date()).days)
    p=rows[-2] if len(rows)>1 else None
    mode=cadence(p["event"].date(),r["event"].date()) if p and p["valid"] else None
    days=(r["event"]-p["event"]).days if p else None
    out.update(previous_report_date=p["event"].date().isoformat() if p else None,interval_days=days,
               cadence=mode,delta_status="nominal_adjacent" if mode else "abstain_missing_invalid_or_uncertified_interval",
               delta_oi_pct_per_day=(100*(r["oi"]/p["oi"]-1)/days) if mode else None)
    for cat,v in r["cats"].items():
        net=v["long"]-v["short"]
        rat=ratio(r,cat)
        prior=p["cats"][cat] if mode else None
        out["categories"][cat]=dict(v,net=net,net_oi=float(rat),
            delta_long=(v["long"]-prior["long"]) if mode else None,
            delta_short=(v["short"]-prior["short"]) if mode else None,
            delta_net=(net-(prior["long"]-prior["short"])) if mode else None,
            delta_net_oi_pp_per_day=float(100*(rat-ratio(p,cat))/days) if mode else None,
            percentile_26_prior_reports=rank26(rows,r,cat))
    return out


def report(path,cutoff=None):
    cutoff=utc(cutoff or datetime.now(UTC))
    groups,n=load(path,cutoff)
    markets=[features(t,i,groups.get((ADVANCED[t],i),[]),groups,cutoff)
             for t in IDS for i in CODES[t]]
    base_integrity={s:{"reports":sum(len(v) for (a,_),v in groups.items() if a==s),
                       "invalid":sum(not r["valid"] for (a,_),v in groups.items() if a==s for r in v)}
                    for s in ("cot_tff","cot_disagg")}
    return {"version":VERSION,"cutoff":stamp(cutoff),"eligible_rows":n,
            "vintage":"first_observed_archive_as_of_cutoff_no_publication_reconstruction",
            "calendar_certified":False,"prospective_eligible":False,
            "edge_validated":False,"prices_or_outcomes_read":False,"markets":markets,"base_integrity":base_integrity}


def summary(r):
    markets=r["markets"]
    return {**{k:v for k,v in r.items() if k!="markets"},
            "taxonomies":{t:{"markets":sum(m["taxonomy"]==t for m in markets),
                             "valid_latest":sum(m["taxonomy"]==t and m["status"]=="descriptive_only" for m in markets),
                             "reports":sum(m["reports"] for m in markets if m["taxonomy"]==t),
                             "invalid_reports":sum(m["reports"]-m["valid_reports"] for m in markets if m["taxonomy"]==t)}
                          for t in IDS},
            "latest_dates":sorted({m["latest_report_date"] for m in markets if m["latest_report_date"]}),
            "peer_status":dict(Counter(m["freshness"]["peer_status"] for m in markets)),
            "peer_reports_ahead":dict(Counter(str(m["freshness"]["peer_reports_ahead"]) for m in markets)),
            "overlap":dict(Counter(m["same_date_overlap"] for m in markets)),
            "historical_overlap_comparable":{k:sum(m["overlap_history"][k] for m in markets
                                                  if m["overlap_history"]["comparable"])
                                             for k in ("shared_report_dates","matched","mismatched","invalid_pair")},
            "same_taxonomy_peer_dates_absent_in_span":sum(m["coverage"]["same_taxonomy_peer_dates_absent_in_span"] or 0 for m in markets),
            "nonstandard_intervals":sum(m["coverage"]["nonstandard_intervals"] for m in markets),
            "valid_latest":sum(m["status"]=="descriptive_only" for m in markets),
            "delta_ready_descriptive":sum(m.get("cadence") is not None for m in markets),
            "category_series":sum(len(m["categories"]) for m in markets),
            "percentiles_ready_descriptive":sum(v["percentile_26_prior_reports"] is not None
                     for m in markets for v in m["categories"].values())}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("database",type=Path)
    p.add_argument("--as-of")
    a=p.parse_args()
    print(json.dumps(summary(report(a.database,a.as_of)),sort_keys=True,allow_nan=False))
