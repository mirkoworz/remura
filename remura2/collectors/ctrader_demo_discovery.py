"""R2-NEW.075: bounded demo account inventory and transient quote probe."""
import argparse,json,os,socket,ssl,time,uuid
from pathlib import Path
from datetime import datetime,timezone
from collectors.ctrader_probe import ENDPOINTS,JsonStream,frame,request,integer,summarize_accounts,ProbeError,ERRORS
from collectors.ctrader_spot_probe import market_request,select_symbol,sample
from collectors.ctrader_extra_pilot import metadata
from collectors.ctrader_refresh import load_private
from collectors.ctrader_live import file_generation
from engine.storage import Store
from engine.quota import QuotaManager
from engine.ctrader_health import write_atomic
VERSION="R2-NEW.075"
BROKER="Instant Funding"
NAMES=("EURUSD","XAUUSD","GBPUSD","USDJPY","USDCHF")
def accounts(payload):
    summarize_accounts(payload)
    result=sorted(integer(a["ctidTraderAccountId"]) for a in payload.get("ctidTraderAccount",[]) if a.get("brokerTitleShort")==BROKER and a.get("isLive",False) is False)
    if not 1<=len(result)<=2:raise ProbeError("demo_scope_missing_or_changed")
    return result
def inventory(payload,aid):
    if integer(payload["ctidTraderAccountId"])!=aid:raise ValueError("account mismatch")
    rows=payload["symbol"]
    if not isinstance(rows,list) or not 1<=len(rows)<=20000:raise ValueError("symbol list")
    seen=set();names={}
    for row in rows:
        sid=integer(row["symbolId"]);name=row.get("symbolName");enabled=row.get("enabled",True)
        if sid in seen or not isinstance(name,str) or not name or len(name)>128 or type(enabled) is not bool:raise ValueError("symbol identity")
        seen.add(sid)
        names.setdefault(name,[]).append((sid,enabled))
    result={}
    for name in NAMES:
        matches=names.get(name,[])
        result[name]={"status":"exact_candidate" if len(matches)==1 and matches[0][1] else "not_found" if not matches else "disabled" if len(matches)==1 else "ambiguous"}
    return {"symbol_count":len(rows),"markets":result}
def detail(sock,stream,aid,sid):
    ident=uuid.uuid4().hex;sock.settimeout(8)
    sock.sendall(frame({"payloadType":2116,"clientMsgId":ident,"payload":{"ctidTraderAccountId":aid,"symbolId":[sid]}}))
    deadline=time.monotonic()+8
    for _ in range(500):
        m=stream.receive(deadline)
        if m["payloadType"] in ERRORS or m["payloadType"]==2164:raise ProbeError("metadata_response_error")
        if m["payloadType"]==2117 and m.get("clientMsgId")==ident:return metadata(m["payload"],aid,sid)
    raise ProbeError("metadata_response_missing")
def run(root,quota,*,probe_quotes=False,connect=socket.create_connection):
    private=root/"private";generation=file_generation(private);v=load_private(private)
    if generation!=file_generation(private):raise ProbeError("credential_changed")
    host=ENDPOINTS["demo"];ident=uuid.uuid4().hex;calls=0
    def charge():
        nonlocal calls
        if generation!=file_generation(private):raise ProbeError("credential_changed")
        if quota.reserve("ctrader_spot","demo-probe-"+ident+"-"+str(calls),units=1)!="granted":raise ProbeError("quota_unavailable")
        calls+=1
    summaries=[];quote=None
    with connect((host,5036),timeout=8) as raw:
        with ssl.create_default_context().wrap_socket(raw,server_hostname=host) as sock:
            stream=JsonStream(sock)
            charge();request(sock,2100,{"clientId":v["client_id"],"clientSecret":v["client_secret"]},stream)
            charge();ids=accounts(request(sock,2149,{"accessToken":v["access_token"]},stream))
            for i,aid in enumerate(ids,1):
                charge();p=market_request(sock,stream,2102,{"ctidTraderAccountId":aid,"accessToken":v["access_token"]})
                if integer(p["ctidTraderAccountId"])!=aid:raise ProbeError("account_mismatch")
                charge();symbols=market_request(sock,stream,2114,{"ctidTraderAccountId":aid,"includeArchivedSymbols":False})
                summary=inventory(symbols,aid);summaries.append({"probe_slot":i,**summary})
                if probe_quotes and quote is None and summary["markets"]["EURUSD"]["status"]=="exact_candidate":
                    sid=select_symbol(symbols,aid)
                    charge();meta=detail(sock,stream,aid,sid)
                    charge();early=[];ack=market_request(sock,stream,2127,{"ctidTraderAccountId":aid,"symbolId":[sid],"subscribeToSpotTimestamp":True},early=early)
                    if integer(ack["ctidTraderAccountId"])!=aid:raise ProbeError("account_mismatch")
                    counts=sample(sock,stream,aid,sid,early=early,duration=15)
                    quote={"probe_slot":i,"symbol":"EURUSD","metadata":meta,"subscription_ack":True,**counts,"status":"bid_ask_observed" if counts["bid_events"] and counts["ask_events"] and counts["post_ack_events"]>1 else "incomplete_sample"}
                    # Connection closes at end; no order messages and no persistent subscription.
    return {"version":VERSION,"generated_at":datetime.now(timezone.utc).isoformat(),"broker":BROKER,"environment":"demo","scope":"accounts","accounts":summaries,"quote_probe":quote,"request_units":calls,"market_values_archived":False,"note":"Probe slots are temporary order within this discovery, not stable account IDs. Demo quotes are simulated. No trading, no prices stored, no live collector restart."}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);p.add_argument("--probe-quotes",action="store_true");a=p.parse_args()
    os.umask(0o077)
    try:
        r=run(a.root,QuotaManager(Store(a.root/"data/remura.sqlite"),a.root/"config/quotas.json"),probe_quotes=a.probe_quotes)
        write_atomic(a.root/"private/ctrader-demo-discovery-v1.json",r);print(json.dumps(r,sort_keys=True));return 0
    except Exception as e:print(json.dumps({"status":"error","type":type(e).__name__}));return 1
if __name__=="__main__":raise SystemExit(main())
