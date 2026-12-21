"""Private, read-only projections. Never open the primary live database or a session file."""
import json
import math
import re
import sqlite3
import subprocess
import time
from contextlib import contextmanager, closing
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from prepare_public_sync import CATALOG, FIELDS, validate_row, merge_cot, project_fx, read, stamp

WEB = Path(__file__).resolve().parent
ROOT = WEB.parent
PRIVATE = ROOT / "private"
SNAP = ROOT / "backups/pre-074/remura.sqlite"
UNITS = ("ctrader-live", "ctrader-health", "ctrader-backfill", "tv-science-v3-production",
         "cot", "cot-status", "ecb-fx", "bitstamp-m15", "fred-daily", "eia-weekly",
         "nyfed-pd-weekly", "sec13f-discovery", "treasury-daily", "tic-refresh")
UTC = timezone.utc
MARKET_SNAPSHOT = ROOT / "backups/pre-082/remura.sqlite"
MARKET_SYMBOLS = ("EURUSD","GBPUSD","USDJPY","USDCHF","XAUUSD","AUDUSD","NZDUSD","USDCAD")
MARKET_TIMEFRAMES = (1,5,15)


def iso(us):
    return datetime.fromtimestamp(us/1e6, UTC).isoformat(timespec="seconds") if us is not None else None


def subset(obj, keys):
    return {k: obj.get(k) for k in keys.split()}


def flag_codes(obj):
    return [s for s in obj.get("flags", []) if re.fullmatch(r"[a-zA-Z0-9_:.\-]{1,80}", s)][:24]


@contextmanager
def archive(name=None):
    # The only primary snapshot is a known standalone immutable B backup.
    path = SNAP if name is None else PRIVATE / (name + ".sqlite")
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError
    uri = path.as_uri() + "?mode=ro" + ("&immutable=1" if name is None else "")
    with closing(sqlite3.connect(uri, uri=True, timeout=.15)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        deadline = time.monotonic() + 2.5
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 5000)
        db.execute("BEGIN")
        yield db


def health():
    h = read(PRIVATE/"ctrader-market-health-v1.json", 100_000)
    rows = []
    markets = h["markets"]
    if not isinstance(markets,dict) or not 1 <= len(markets) <= 64:
        raise ValueError("market inventory")
    for symbol in sorted(markets,key=lambda name:(name!="EURUSD",name)):
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9._!-]{1,23}",symbol):
            raise ValueError("invalid market identifier")
        m=markets[symbol]
        row = subset(m, "state committed_total sample_count sample_seconds events_per_second bid_updates ask_updates crossed_quotes timestamp_not_plausible sample_truncated")
        row.update(symbol=symbol, flags=flag_codes(m), age=subset(m["age_seconds"], "ask bid event"))
        rows.append(row)
    if not rows:
        raise ValueError
    return dict(at=iso(h["generated_us"]), rows=rows, flags=flag_codes(h),
                storage=subset(h["storage"], "extra_db_bytes extra_total_bytes extra_soft_cap_bytes"),
                history=[subset(s,"at_us db_bytes") for s in h["hourly_samples"][-25:]],
                growth=subset(h["growth"], "bytes_per_day_linear db_bytes_change elapsed_seconds"))


def depth():
    h = read(PRIVATE/"ctrader-depth-health-v1.json", 100_000)
    return dict(at=iso(h["generated_us"]), fresh=h["status_fresh"], complete=h["snapshot_complete"],
                **subset(h["depth"], "state count window_seconds events_per_second gaps_over_5s local_sequence_breaks truncated"))


def capacity():
    h = read(PRIVATE/"remura-capacity-v1.json", 200_000)
    quotas = {k: subset(q, "reserved configured_cap ledger_cap cap_mismatch remaining")
              for k,q in h["quota_reserved"].items() if re.fullmatch("[a-z0-9_]{1,40}", k)}
    return dict(at=iso(h["generated_us"]), flags=flag_codes(h), day=h["quota_utc_day"], quotas=quotas,
                cpu=subset(h["cpu"], "load_average logical_count"),
                ram=subset(h["memory_bytes"], "MemTotal MemAvailable"),
                disk=subset(h["filesystem"], "used_bytes total_bytes available_bytes"),
                storage=subset(h["storage"], "main_db_bytes main_total_bytes main_soft_cap_bytes depth_db_bytes depth_total_bytes depth_soft_cap_bytes"),
                growth=subset(h["growth"], "elapsed_seconds main_db_bytes_change depth_db_bytes_change"),
                history=[subset(s,"at_us main_db_bytes depth_db_bytes") for s in h["hourly_samples"][-25:]])


def planner():
    h = read(PRIVATE/"ctrader-backfill-status.json", 100_000)
    return dict(at=iso(h["generated_us"]), **subset(h, "state planned_windows planned_extra_jobs history_cap history_reserved utc_day"))


def science():
    d = read(PRIVATE/"science-outcomes-diagnostic-v2.json", 50_000)
    if (d.get("scope") != "historical_pipeline_diagnostics_only" or d.get("edge_validated") is not False
            or d.get("real_direction_or_pnl_calculated") is not False):
        raise ValueError("unrecognized scientific output")
    return dict(at=iso(d["cutoff_us"]), **subset(d,"version windows common cot_eligible prospective_candidates"),
                horizons={k: subset(d["statuses"][k], "path_invalid path_session_or_break exit_no_valid_quote entry_no_valid_quote exit_pending")
                          for k in ("1","4","24")})


def packets():
    with archive("tv-v3-production-real") as db:
        if db.execute("select synthetic from metadata").fetchall() != [(0,)]:
            raise ValueError("wrong archive")
        marker=db.execute("select version from metadata").fetchall()
        if marker==[("R2-NEW.037",)]:archive_mode="native";pack_bytes=0
        elif marker==[("R2-NEW.128-compact-v1",)]:
            archive_mode="compact"
            pack_bytes=db.execute("SELECT coalesce(sum(pack_bytes),0) FROM pack_catalog").fetchone()[0]
            if type(pack_bytes) is not int or pack_bytes<0:raise ValueError("invalid pack size")
        else:raise ValueError("unrecognized archive version")
        result = []
        for symbol,n,yes,unknown,conflict,miss,end,receipt,first in db.execute("""
                SELECT symbol,count(*),sum(science_claim=1),sum(science_claim IS NULL),
                       sum(identity_conflict=1),sum(missing_rows>0),max(close_ms),max(received_us),min(received_us)
                FROM packets GROUP BY symbol ORDER BY symbol LIMIT 64"""):
            if not symbol or not re.fullmatch(r"[A-Za-z0-9_:.!\-]{1,64}",symbol):
                continue
            result.append(dict(symbol=symbol, count=n, claimed=yes, unknown=unknown, conflicts=conflict,
                               missing=miss, close=iso(end*1000 if end else None), received=iso(receipt), first=iso(first)))
        today=datetime.now(UTC).date()
        start=int(datetime.combine(today-timedelta(days=13),datetime.min.time(),UTC).timestamp()*1e6)
        daily=[dict(day=day,count=n) for day,n in db.execute("""
            SELECT strftime('%Y-%m-%d',received_us/1000000,'unixepoch'),count(*)
            FROM packets WHERE received_us>=? GROUP BY 1 ORDER BY 1""",(start,))]
        path=PRIVATE/"tv-v3-production-real.sqlite"
        size=path.stat().st_size
        sidecars=0
        for suffix in ("-wal","-shm","-journal"):
            p=Path(str(path)+suffix)
            try: sidecars+=p.stat().st_size
            except FileNotFoundError: pass
        # Committed logical bytes (ledger + registered packs); physical usage is
        # a separate timestamped B measurement, including rollback/orphan/scratch.
        physical=None
        try:
            h=read(PRIVATE/"tv-v3-storage-live.json",4096)
            now=int(time.time()*1e6)
            if (h.get("version")=="R2-NEW.130" and h.get("mode")==archive_mode
                and type(h.get("generated_us")) is int and 0<=now-h["generated_us"]<=300_000_000
                and all(type(h.get(k)) is int and h[k]>=0 for k in ("allocated_bytes","rollback_logical_bytes","pack_count","orphan_count"))):
                physical=dict(at=iso(h["generated_us"]),allocated_bytes=h["allocated_bytes"],rollback_bytes=h["rollback_logical_bytes"],
                              packs=h["pack_count"],orphans=h["orphan_count"])
        except (OSError,ValueError,TypeError,KeyError):pass
        return dict(rows=result,size=size,total_bytes=size+sidecars+pack_bytes,daily=daily,utc_day=today.isoformat(),
                    at=datetime.now(UTC).isoformat(),archive_mode=archive_mode,pack_bytes=pack_bytes,physical=physical)


def tv_partitions():
    """Inventory of B manifests, not a second archive audit. Never count copies as new packets."""
    root=PRIVATE/"tv-v3-partitions"
    if root.is_symlink() or not root.is_dir():
        raise ValueError("partition directory unavailable")
    today=datetime.now(UTC).date()
    groups={}
    size=0
    revisions=0
    entries=0
    for folder in root.iterdir():
        entries+=1
        if entries>3660: raise ValueError("partition inventory limit")
        if folder.name.startswith(".stage-"): continue
        if folder.is_symlink() or not folder.is_dir(): raise ValueError("partition path")
        match=re.fullmatch(r"(\d{4}-\d{2}-\d{2})-([0-9a-f]{64})",folder.name)
        if not match: raise ValueError("partition identity")
        day,sha=match.groups()
        p=folder/"packets.sqlite"; mf=folder/"manifest.json"
        if p.is_symlink() or mf.is_symlink() or not p.is_file() or not mf.is_file():
            raise ValueError("partition files")
        m=read(mf,8192); stats=m["stats"]
        created=stamp(m["created_utc"])
        if (m["version"]!="R2-NEW.085" or m["kind"]!="real-copy-only" or m["utc_receipt_day"]!=day
            or date.fromisoformat(day).isoformat()!=day or date.fromisoformat(day)>=today
            or created.date()<=date.fromisoformat(day) or created>datetime.now(UTC)
            or stats["row_sha256"]!=sha or not re.fullmatch(r"[0-9a-f]{64}",m["sqlite_sha256"])
            or type(stats["rows"]) is not int or stats["rows"]<=0):
            raise ValueError("partition manifest")
        n=p.stat().st_size+mf.stat().st_size
        size+=n;revisions+=1
        g=groups.setdefault(day,{"day":day,"revisions":0,"bytes":0,"latest":None})
        g["revisions"]+=1;g["bytes"]+=n
        prev=g["latest"]
        if prev is None or (created,sha)>(stamp(prev["created"]),prev["_sha"]):
            g["latest"]={"created":m["created_utc"],"rows":stats["rows"],"_sha":sha}
    rows=[groups[d] for d in sorted(groups)[-30:]]
    for g in rows: del g["latest"]["_sha"]
    return dict(at=datetime.now(UTC).isoformat(),kind="manifest_inventory",days=len(groups),revisions=revisions,bytes=size,rows=rows)


def decimal_or_none(value):
    if value in ("", None, "."):
        return None
    n = float(value)
    if not math.isfinite(n):
        raise ValueError("nonfinite")
    return str(value)


def sentiment():
    with archive("myfxbook-sentiment") as db:
        n,at=db.execute("select count(*),max(received_us) from snapshots").fetchone()
        total=db.execute("select count(*) from sentiment").fetchone()[0]
        attempts=db.execute("select count(*) from attempts where started_s>=?",(int(time.time())-86400,)).fetchone()[0]
        rows=[]
        for symbol,payload in db.execute("""select symbol,payload from sentiment where snapshot_id=
                (select id from snapshots order by received_us desc,id limit 1) order by symbol limit 1000"""):
            record=json.loads(payload)
            values=[decimal_or_none(record["values"].get(k)) for k in ("longPercentage","shortPercentage")]
            if any(x is not None and not 0<=float(x)<=100 for x in values):
                raise ValueError
            rows.append(dict(symbol=symbol,long=values[0],short=values[1],review=bool(record["quality_flags"])))
        return dict(count=total, snapshots=n, at=iso(at), attempts=attempts, rows=rows)


def macro(source):
    # Deduplicate overlapping downloads per series and period, retaining latest receipt.
    if source=="fred":
        name,obs,extras="fred-macro","observation_date","c.vintage_date,NULL,NULL"
    elif source=="eia":
        name,obs,extras="eia-energy","period","NULL,v.units,v.description"
    else:
        raise ValueError
    with archive(name) as db:
        sql=f"""WITH versions AS (
            SELECT c.series_id AS sid,v.{obs} AS period,v.value_text,c.received_at,{extras},
                   row_number() OVER(PARTITION BY c.series_id,v.{obs} ORDER BY c.received_at DESC,c.id DESC) AS rev
            FROM {source}_values v JOIN {source}_captures c ON v.capture_id=c.id
            ), latest AS (
            SELECT *,count(*) OVER(PARTITION BY sid) AS n,
                     row_number() OVER(PARTITION BY sid ORDER BY period DESC) AS pos
            FROM versions WHERE rev=1
            ) SELECT * FROM latest WHERE pos<=120 ORDER BY sid,period"""
        rows={}
        for sid,day,val,receipt,vintage,units,description,_,n,_ in db.execute(sql):
            s=rows.setdefault(sid,dict(id=sid,count=n,points=[]))
            s.update(received=receipt, vintage=vintage, unit=units, description=description)
            s["points"].append([day,decimal_or_none(val)])
        return list(rows.values())


OTHERS={
    "nyfed":("nyfed-primary-dealers","SELECT count(*),max(asof_date),(select max(received_at) from pd_captures) FROM pd_values"),
    "auctions":("treasury-auctions-updated","SELECT count(*),max(auction_date),(select max(received_at) from auction_captures) FROM auction_rows"),
    "auctionsV1":("treasury-auctions","SELECT count(*),max(auction_date),(select max(received_at) from auction_captures) FROM auction_rows"),
    "tic":("treasury-tic","SELECT count(*),max(period),(select max(first_received_at) from tic_snapshots) FROM tic_rows"),
    "sec":("sec13f","SELECT (SELECT count(*) FROM sec13f_holdings),max(report_period),max(received_at) FROM sec13f_filings"),
    "discovery":("sec13f-discovery","SELECT count(*),max(filing_date),(select max(received_at) from sec_discovery_captures) FROM sec_discovery_filings")
}


def nyfed_history():
    # Version .080 supersedes the expensive scan. Keep each reporting regime independent.
    d=read(PRIVATE/"nyfed-pd-key-catalog-v1.json",4_000_000)
    rows=[]
    if not d["regimes"] or len(set(g["regime"] for g in d["regimes"]))!=len(d["regimes"]):
        raise ValueError("regime identifiers")
    for group in d["regimes"]:
        r=subset(group,"regime keys described missing_descriptions observations")
        if (len(group["series"])!=r["keys"] or r["described"]+r["missing_descriptions"]!=r["keys"]
                or sum(s["observations"] for s in group["series"])!=r["observations"]):
            raise ValueError("catalog totals")
        r["last"]=max(s["last_asof"] for s in group["series"])
        rows.append(r)
    return dict(count=sum(r["observations"] for r in rows),last=max(r["last"] for r in rows),
                received=d["historical_capture"]["received_at"], at=d["generated_at"], regimes=rows,
                bytes=(PRIVATE/"nyfed-pd-history.sqlite").stat().st_size)


def inventory(key):
    name,sql=OTHERS[key]
    with archive(name) as db:
        n,end,received=db.execute(sql).fetchone()
        item=dict(count=n, last=end, received=received, bytes=(PRIVATE/(name+".sqlite")).stat().st_size)
        if key=="sec":
            item["filings"]=[dict(period=d,filing=f,form=t,rows=n) for d,f,t,n in db.execute(
                "SELECT report_period,filing_date,form,declared_rows FROM sec13f_filings ORDER BY filing_date DESC LIMIT 10")]
        return item


def backup_info():
    with archive() as db:
        rows=db.execute("""SELECT source,series,count(*),max(event_at),max(received_at) FROM observations
            WHERE synthetic=0 AND source IN ('cftc','ctrader_fp_history','bitstamp')
            GROUP BY source,series""")
        result=dict(at=iso(SNAP.stat().st_mtime*1e6),rows=[dict(series=k,source=s,count=n,last=t,received=r)
                    for s,k,n,t,r in rows])
    try:
        p=MARKET_SNAPSHOT
        if not p.is_file() or p.is_symlink() or (p.with_name(p.name+"-wal").exists() and p.with_name(p.name+"-wal").stat().st_size):
            raise ValueError("backup unavailable")
        with closing(sqlite3.connect(p.as_uri()+"?mode=ro&immutable=1",uri=True,timeout=.15)) as db:
            db.execute("PRAGMA query_only=ON")
            deadline=time.monotonic()+2
            db.set_progress_handler(lambda:int(time.monotonic()>deadline),5000)
            rows=db.execute("""SELECT instrument,count(DISTINCT event_at),max(event_at),max(received_at),min(event_at)
                           FROM observations WHERE synthetic=0 AND series='ohlcv_m1'
                           AND source IN ('ctrader_fp_history','ctrader_fp_extra_history') GROUP BY instrument""")
            m={sym:dict(symbol=sym,count=n,last=t,received=r,first=first) for sym,n,t,r,first in rows if sym in MARKET_SYMBOLS}
            result["markets"]=[m.get(sym,dict(symbol=sym,count=0,last=None,received=None,first=None)) for sym in MARKET_SYMBOLS]
            result["market_snapshot"]="pre-082"
    except (OSError,ValueError,sqlite3.Error):
        result["markets"]=None
    return result


def units():
    names=["remura2-"+k+suffix for k in UNITS for suffix in (".service",".timer")
           if suffix==".service" or k!="ctrader-live"]
    raw=subprocess.run(["systemctl","show","--no-pager","-p",
        "Id,LoadState,ActiveState,SubState,Result,ExecMainExitTimestamp,LastTriggerUSec",*names],
        capture_output=True,text=True,timeout=2,env={"LANG":"C","TZ":"UTC","PATH":"/usr/bin:/bin"}).stdout
    out={}
    for block in raw.strip().split("\n\n"):
        p=dict(s.split("=",1) for s in block.splitlines() if "=" in s)
        if p.get("Id") not in names or p.get("LoadState")!="loaded":
            continue
        key,kind=p["Id"][8:].rsplit(".",1)
        item=out.setdefault(key,{})
        if kind=="service":
            item.update(state=p.get("ActiveState"),sub=p.get("SubState"),
                        result=p.get("Result") if p.get("ExecMainExitTimestamp") else None,
                        last=p.get("ExecMainExitTimestamp") or None)
        else:
            item.update(timer=p.get("ActiveState"),trigger=p.get("LastTriggerUSec") or None)
    if not out:
        raise ValueError("unit status unavailable")
    return out


def public_cot():
    old=read(WEB/"cot-public.json",5_000_000)
    return merge_cot(old, read(ROOT/"exports/cot-status-v1.json",1_000_000))[0]


def public_fx():
    return project_fx(read(ROOT/"exports/fx-reference-v1.json",1_000_000))


def contract_history(code):
    ds=next(k for k in CATALOG if code in CATALOG[k])
    series="cot_"+ds
    result=[]
    with archive() as db:
        query="""SELECT event_at,available_at,received_at,revision,payload FROM observations
            WHERE source='cftc' AND synthetic=0 AND instrument=? AND series=?
            ORDER BY event_at,revision DESC LIMIT 5000"""
        seen=set()
        for event,first,received,rev,payload in db.execute(query,(code,series)):
            if event[:10] in seen:
                continue
            seen.add(event[:10])
            p=json.loads(payload)
            if p["report_date"]!=event[:10] or p["availability_basis"]!="first_observed_public_api":
                raise ValueError
            row=dict(source="cftc",synthetic=False,series=series,instrument=code,market_name=p["market_name"],
                     report_date=event[:10],open_interest=p["open_interest"],revision=rev,available_at=first,
                     received_at=received,positions={k:p["positions"][k] for k in FIELDS[ds]})
            validate_row(row,datetime.now(UTC))
            result.append(row)
    if not result:
        raise ValueError
    return dict(schema="remura.cot.snapshot.v1",kind="historical_real",generated_at=iso(SNAP.stat().st_mtime*1e6),rows=result)


def cot_overview():
    """Compact current-vintage comparison built with the same validated history and public export."""
    public=public_cot()
    reports=[]
    for ds,codes in CATALOG.items():
        for code in sorted(codes):
            rows=[r for r in public["rows"] if r["instrument"]==code and r["series"]=="cot_"+ds]
            rows.sort(key=lambda r:r["report_date"])
            if not rows:
                continue
            historical=contract_history(code)["rows"]
            if any(r["report_date"]==rows[0]["report_date"] for r in historical):
                rows=[r for r in historical if r["report_date"]<rows[0]["report_date"]]+rows
            rows=rows[-260:]
            k=FIELDS[ds]
            points=[[r["report_date"],100*(r["positions"][k[0]]-r["positions"][k[1]])/r["open_interest"],
                     100*(r["positions"][k[2]]-r["positions"][k[3]])/r["open_interest"]] for r in rows]
            latest=rows[-1]
            status=next(m["state"] for m in public["status"]["markets"] if m["dataset"]==ds and m["contract_code"]==code)
            reports.append(dict(code=code,series="cot_"+ds,name=latest["market_name"],
                                observed=latest["available_at"],state=status,points=points))
    return dict(schema="remura.cot-overview.v1",generated_at=public["status"]["generated_at"],reports=reports)


def bars():
    # Historical closed M1 only. No raw tick, gap filling, synthesized timeframe or CVD.
    with archive() as db:
        rows=[]
        for end,payload in db.execute("""SELECT event_at,payload FROM observations WHERE source='ctrader_fp_history'
                AND series='ohlcv_m1' AND instrument='EURUSD' AND synthetic=0 ORDER BY event_at DESC,revision DESC LIMIT 240"""):
            if rows and rows[-1][0]==end:
                continue
            p=json.loads(payload)
            o,h,l,c=map(float,p["ohlc"])
            if (p["interval_seconds"]!=60 or p["volume_kind"]!="tick_count" or stamp(p["end"])!=stamp(end)
                or not all(math.isfinite(x) and x>0 for x in (o,h,l,c)) or
                l>min(o,c) or h<max(o,c) or int(p["volume"])<0):
                raise ValueError
            if rows and (stamp(rows[-1][0])-stamp(end)).total_seconds()!=60:
                break
            rows.append([end,o,h,l,c,int(p["volume"])])
            if len(rows)>=90:
                break
        return dict(symbol="EURUSD",timeframe="M1",kind="tick_count",rows=rows[::-1])


def aggregate_market_bars(rows, minutes):
    """Only UTC aligned complete buckets. Input is a contiguous M1 suffix."""
    step=minutes*60
    buckets={}
    for row in rows:
        t=int(stamp(row[0]).timestamp())
        end=((t-1)//step+1)*step
        buckets.setdefault(end,[]).append(row)
    result=[]
    for end,group in sorted(buckets.items()):
        if [int(stamp(r[0]).timestamp()) for r in group]!=list(range(end-step+60,end+1,60)):
            continue
        result.append([datetime.fromtimestamp(end,UTC).isoformat(timespec="seconds"),
                       group[0][1],max(r[2] for r in group),min(r[3] for r in group),
                       group[-1][4],sum(r[5] for r in group)])
    return result[-120:]


def market_bars(symbol):
    if symbol not in MARKET_SYMBOLS:
        raise ValueError("unknown market")
    p=MARKET_SNAPSHOT
    if not p.is_file() or p.is_symlink() or (p.with_name(p.name+"-wal").exists() and p.with_name(p.name+"-wal").stat().st_size):
        raise ValueError("standalone backup unavailable")
    source="ctrader_fp_history" if symbol=="EURUSD" else "ctrader_fp_extra_history"
    rows=[]
    receipts=[]
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro&immutable=1",uri=True,timeout=.15)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        deadline=time.monotonic()+2
        db.set_progress_handler(lambda:int(time.monotonic()>deadline),5000)
        query="""SELECT event_at,available_at,received_at,payload FROM observations
                 WHERE source=? AND instrument=? AND series='ohlcv_m1' AND synthetic=0
                 ORDER BY event_at DESC,revision DESC LIMIT 2000"""
        for end,available,received,payload in db.execute(query,(source,symbol)):
            if rows and rows[-1][0]==end:
                continue
            t=stamp(end)
            if rows and (stamp(rows[-1][0])-t).total_seconds()!=60:
                break
            v=json.loads(payload)
            o,h,l,c=map(float,v["ohlc"])
            volume=int(v["volume"])
            if (t.timestamp()%60 or stamp(v["end"])!=t or
                (t-stamp(v["start"])).total_seconds()!=60 or not t<=stamp(available)<=stamp(received) or
                v["interval_seconds"]!=60 or v["volume_kind"]!="tick_count" or
                v["provider_basis"]!="trendbar_unspecified_quote_side" or
                v["availability_basis"]!="first_observed" or
                not all(math.isfinite(x) and x>0 for x in (o,h,l,c)) or
                l>min(o,c) or h<max(o,c) or not 0<=volume<=9007199254740991):
                raise ValueError("invalid historical bar")
            rows.append([end,o,h,l,c,volume])
            receipts.append(received)
            if len(rows)>=1800:break
    rows.reverse()
    return dict(schema="remura.market-bars.v1",symbol=symbol,source=source,
                snapshot="pre-082",kind="tick_count",basis="trendbar_unspecified_quote_side",
                received=max(receipts,key=stamp) if receipts else None,
                first=rows[0][0] if rows else None,last=rows[-1][0] if rows else None,
                contiguous_m1=len(rows),frames={f"M{m}":aggregate_market_bars(rows,m) for m in MARKET_TIMEFRAMES})


def cloud():
    # A dated account reading already measured by B. Never return checkpoint text.
    cp=(ROOT/"CHECKPOINT-R2-NEW.084.md").read_text()
    m=re.search(r"MAIN GraphQL day UTC account aggregate Workers(\d+) requests/(\d+) errors, D1 (\d+) rows read/(\d+) written",cp)
    if not m or "18 dicembre 2026" not in cp:
        raise ValueError
    return dict(at="2026-12-18T22:42:39+01:00", **dict(zip(
        ("requests","errors","reads","writes"),map(int,m.groups()))))


SOURCES={"nyfedHistory":nyfed_history,"cloud":cloud,"health":health, "depth":depth, "capacity":capacity, "planner":planner,
         "science":science, "tv":packets, "tvPartitions":tv_partitions, "retail":sentiment, "services":units,
         "fred":lambda:macro("fred"), "eia":lambda:macro("eia"), "backup":backup_info,
         **{k:lambda k=k:inventory(k) for k in OTHERS}}


# Refresh slow projections only on database change, including committed WAL data.
DB_FILES={**{k: PRIVATE/(name+".sqlite") for k,(name,_) in OTHERS.items()},
          "nyfedHistory":PRIVATE/"nyfed-pd-key-catalog-v1.json", "backup":SNAP, "fred":PRIVATE/"fred-macro.sqlite", "eia":PRIVATE/"eia-energy.sqlite"}


def fingerprint(path):
    sig=[]
    for p in (path,Path(str(path)+"-wal")):
        try:
            st=p.stat()
            sig.append((st.st_ino,st.st_size,st.st_mtime_ns))
        except FileNotFoundError:
            sig.append(None)
    return tuple(sig)


@lru_cache(maxsize=24)
def cached(key,signature):
    return SOURCES[key]()


def dashboard():
    response={"schema":"remura.desk.v1", "errors":[]}
    for key,load in SOURCES.items():
        try:
            obj=cached(key,fingerprint(DB_FILES[key])) if key in DB_FILES else load()
            json.dumps(obj,allow_nan=False)
            response[key]=obj
        except (OSError,ValueError,TypeError,KeyError,IndexError,sqlite3.Error,subprocess.SubprocessError,OverflowError):
            response[key]=None
            response["errors"].append(key)
    response["at"]=datetime.now(UTC).isoformat(timespec="seconds")
    return response
