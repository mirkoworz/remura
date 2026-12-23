"""R2-NEW.158 candidate semantic validator, adapted from dual .146.
No byte gate here: caller MUST validate original wire before bounded decoding.
Versioned RC3.5 transport, method/model identical to RC3.4. No production import.
"""
import hashlib,json,re
from collectors.tradingview_science_v3_dual_146 import (require,epoch,string,count,number,
    archive_symbol,Envelope,WATCHLIST_IDENTITIES,ROOTS,SECTIONS,M1_COLS,FP_COLS)
from collectors.tv_watchlist_131 import PRODUCTION_COHORT
VERSION="1.0.0-rc3.5"
SCHEMA="remura.tv.flow.science.v3.codec1"
ERROR=SCHEMA+".error"
MODEL="D08_SEGMENT_MULTIMARKET_RC3.4"

def identity(s,close,event):
    string(s);string(event,1500)
    parts=event.split("|")
    require(len(parts)==6 and parts[0]==s and parts[2]=="5" and parts[3]==str(close) and parts[5]==VERSION)
    string(parts[1],128)
    require(re.fullmatch(r"profile-[1-9][0-9]{0,6}",parts[4]) is not None and int(parts[4][8:])<=1000000)
    return parts

def validate_object(x):
    require(isinstance(x,dict))
    if x.get("schema")==ERROR:
        require(set(x)=={"schema","reason","symbol","event_id","bar_close_ms"} and x["reason"]=="CORE_SIZE_LIMIT")
        close=epoch(x["bar_close_ms"])
        identity(x["symbol"],close,x["event_id"])
        require(x["symbol"] in WATCHLIST_IDENTITIES or x["symbol"] in PRODUCTION_COHORT)
        return Envelope(x["event_id"],archive_symbol(x["symbol"]),close,None,ERROR,None,"CORE_SIZE_LIMIT",None,None)
    require(x.get("schema")==SCHEMA and set(x)==SECTIONS|{"schema"})
    require(all(isinstance(x[k],dict) for k in SECTIONS))
    s,c,ch,clock,q=(x[k] for k in ("snapshot","configuration","chart","clock","delta_qa"))
    version=string(s["version"],32)
    require(version==VERSION)
    require((s["schema"],s["source"],s["indicator"])==("remura.tv.flow.science.snapshot.v3","TRADINGVIEW_INTRABAR_ESTIMATE","REMURA_ALL_IN_ONE_PREMIUM"))
    require(x["cvd"]["model"]==MODEL)
    require(s["confirmed"] is True and s["realtime"] is True and s["event_type"] in ("BAR_EVENT","HEARTBEAT") and s["timeframe"]=="5")
    symbol=string(s["symbol"]);string(s["feed"],128)
    require(symbol in WATCHLIST_IDENTITIES or symbol in PRODUCTION_COHORT)
    close=epoch(s["bar_close_ms"]);opened=epoch(s["bar_open_ms"]);sent=epoch(s["sent_clock_ms"])
    # Session-ending bars can be shorter than 5 minutes. Preserve them.
    require(0<close-opened<=300000 and clock["bar_duration_ms"]==close-opened)
    parts=identity(symbol,close,s["event_id"])
    require(parts[1]==clock["chart_session"] and parts[4]==s["profile"] and parts[5]==version)
    require((c["symbol"],c["timeframe"],c["indicator_version"],c["profile"],c["lower_tf"])==(symbol,"5",version,s["profile"],"1"))
    require(c["telemetry_enabled"] is True and c["telemetry_heartbeat"] is True)
    standard=string(ch["ticker_standard"])
    require(standard.startswith(s["feed"]+":"))
    require(standard==archive_symbol(symbol) and s["feed"]==archive_symbol(symbol).split(":")[0])
    require(ch["instrument_type"] in PRODUCTION_COHORT[standard])
    if ch["instrument_type"]=="futures":
        require(ch["futures_continuous"] is True and ch["futures_root"] in ROOTS and standard.rsplit(":",1)[-1]==ch["futures_root"]+"1!")
    else:
        require(ch["futures_continuous"] is False)
    require(ch["futures_roll_history_verified"] is False)
    require(type(q["science_eligible"]) is bool)
    require(isinstance(s["ohlc"],dict) and set(s["ohlc"])=={"open","high","low","close","prev_close","atr14"})
    require(all(number(v) for v in s["ohlc"].values()))
    for k in ("footprint","levels","level_scores","level_origin_ms","events","quality"):
        require(isinstance(s[k],dict))
    # Capture reported quality; do not reject economically abnormal data.
    m=x["m1"]; n=count(q["m1_count"])
    require(set(m)=={"status","columns","rows"} and m["columns"]==M1_COLS and isinstance(m["rows"],list))
    require(m["status"] in ("SHAPE_MISMATCH","COUNT_LIMIT","EMPTY","COMPLETE_ARRAY"))
    require(len(m["rows"])<=16)
    if m["status"]=="COMPLETE_ARRAY":
        require(0<n<=16 and len(m["rows"])==n)
    else:
        require(not m["rows"])
        if m["status"]=="EMPTY": require(n==0)
        if m["status"]=="COUNT_LIMIT": require(n>16)
    for row in m["rows"]:
        require(isinstance(row,list) and len(row)==7)
        require(all(number(v) for v in row))
        require(all(v is None or type(v) is int for v in row[:2]))
    f=x["footprint_detail"];status=f["status"];total=count(f["total_rows"]);sent_rows=count(f["sent_rows"])
    require(sent_rows<=min(total,2048))
    if status=="ENVELOPE_SIZE_LIMIT":
        require(set(f)=={"status","total_rows","sent_rows","rows"} and sent_rows==0 and f["rows"] is None)
    else:
        require(set(f)=={"status","total_rows","sent_rows","rows","columns"} and f["columns"]==FP_COLS)
        if status=="COMPLETE_ARRAY":
            require(total==sent_rows and sent_rows>0)
        elif status in ("PARTIAL_COUNT_LIMIT","PARTIAL_SIZE_LIMIT"):
            require(sent_rows<total)
            if status=="PARTIAL_COUNT_LIMIT": require(sent_rows==2048)
        elif status in ("EMPTY","UNAVAILABLE","DISABLED"):
            require(sent_rows==0)
            if status!="DISABLED": require(total==0)
        else: raise ValueError("footprint status")
        if sent_rows:
            require(isinstance(f["rows"],list) and len(f["rows"])==sent_rows)
            for row in f["rows"]:
                require(isinstance(row,list) and len(row)==8 and all(number(v) for v in row[:6]) and all(type(v) is bool for v in row[6:]))
        else: require(f["rows"] is None)
    # Full configuration includes VWAP mode; never mix different parameter sets.
    config=json.dumps([c,x["vwap_configuration"]],sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode()
    return Envelope(s["event_id"],archive_symbol(symbol),close,sent,SCHEMA,hashlib.sha256(config).hexdigest(),status,total-sent_rows,q["science_eligible"])
