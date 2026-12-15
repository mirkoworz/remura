"""FP Trading live, read-only quote smoke test. No quote values are printed or stored."""
import argparse,getpass,json,socket,ssl,sys,time,uuid
from collectors.ctrader_probe import ENDPOINTS,JsonStream,frame,request,integer,summarize_accounts,decode_spot,ProbeError,ERRORS

def select_account(payload):
    summarize_accounts(payload)
    matches=[a for a in payload.get("ctidTraderAccount",[]) if a.get("brokerTitleShort")=="FP Trading" and a.get("isLive") is True]
    if len(matches)!=1:raise ProbeError("fp_live_account_missing_or_ambiguous")
    return integer(matches[0]["ctidTraderAccountId"])

def select_symbol(payload,aid):
    if integer(payload["ctidTraderAccountId"])!=aid:raise ProbeError("account_mismatch")
    matches=[s for s in payload["symbol"] if s.get("symbolName")=="EURUSD" and s.get("enabled",True) is True]
    if len(matches)!=1:raise ProbeError("eurusd_missing_or_ambiguous")
    return integer(matches[0]["symbolId"])

def market_request(sock,stream,kind,payload,early=None):
    expected={2102:2103,2114:2115,2127:2128}[kind]
    ident=uuid.uuid4().hex
    sock.settimeout(8)
    sock.sendall(frame({"clientMsgId":ident,"payloadType":kind,"payload":payload}))
    deadline=time.monotonic()+8
    for _ in range(500):
        m=stream.receive(deadline);k=m["payloadType"]
        if k in ERRORS or k==2164:raise ProbeError("market_request_error_"+str(k))
        if k==2131 and early is not None:
            if len(early)>=500:raise ProbeError("too_many_early_events")
            early.append(m)
        if k==expected and m.get("clientMsgId")==ident:
            if not isinstance(m.get("payload"),dict):raise ProbeError("invalid_market_response")
            return m["payload"]
    raise ProbeError("response_missing")

def sample(sock,stream,aid,sid,early=(),duration=45,clock=time.monotonic):
    deadline=clock()+duration
    heartbeat=clock()+8
    counts={"events":0,"bid_events":0,"ask_events":0,"timestamp_events":0,
            "early_events":0,"post_ack_events":0,"heartbeats_sent":0}
    def record(m,before_ack=False):
        k=m["payloadType"]
        if k in ERRORS or k==2164:raise ProbeError("spot_stream_error_"+str(k))
        if k!=2131:return
        p=m["payload"]
        if integer(p["ctidTraderAccountId"])!=aid or integer(p["symbolId"])!=sid:return
        if p.get("bid") is None and p.get("ask") is None:return
        q=decode_spot(p)
        counts["events"]+=1
        counts["bid_events"]+=int(q["bid"] is not None)
        counts["ask_events"]+=int(q["ask"] is not None)
        counts["timestamp_events"]+=int(q["source_timestamp_raw"] is not None)
        counts["early_events" if before_ack else "post_ack_events"]+=1
    for m in early:record(m,True)
    while clock()<deadline and counts["events"]<10000:
        if clock()>=heartbeat:
            sock.settimeout(3)
            sock.sendall(frame({"payloadType":51,"payload":{}}))
            counts["heartbeats_sent"]+=1
            heartbeat=clock()+8
        try:m=stream.receive(min(deadline,heartbeat))
        except TimeoutError:continue
        record(m)
    return counts

def main():
    if not sys.stdin.isatty() or not sys.stderr.isatty():return 2
    try:
        cid=getpass.getpass("Client ID: ").strip()
        secret=getpass.getpass("Client Secret aggiornato: ").strip()
        token=getpass.getpass("Access token (Account info): ").strip()
        if not all(0<len(x)<=4096 and not any(c.isspace() for c in x) for x in (cid,secret,token)):
            raise ProbeError("invalid_credential_input")
        host=ENDPOINTS["live"]
        with socket.create_connection((host,5036),timeout=8) as raw:
            with ssl.create_default_context().wrap_socket(raw,server_hostname=host) as sock:
                stream=JsonStream(sock)
                request(sock,2100,{"clientId":cid,"clientSecret":secret},stream)
                print("Applicazione autenticata (live)",flush=True)
                aid=select_account(request(sock,2149,{"accessToken":token},stream))
                p=market_request(sock,stream,2102,{"ctidTraderAccountId":aid,"accessToken":token})
                if integer(p["ctidTraderAccountId"])!=aid:raise ProbeError("account_mismatch")
                print("Conto FP Trading autenticato",flush=True)
                sid=select_symbol(market_request(sock,stream,2114,{"ctidTraderAccountId":aid,"includeArchivedSymbols":False}),aid)
                print("EURUSD identificato",flush=True)
                early=[]
                p=market_request(sock,stream,2127,{"ctidTraderAccountId":aid,"symbolId":[sid],"subscribeToSpotTimestamp":True},early=early)
                if integer(p["ctidTraderAccountId"])!=aid:raise ProbeError("account_mismatch")
                print("Sottoscrizione accettata: osservazione fino a 45 secondi",flush=True)
                counts=sample(sock,stream,aid,sid,early=early)
                print(json.dumps({"broker":"FP Trading","environment":"live","symbol":"EURUSD","scope":"accounts","subscription_ack":True,**counts,"multiple_post_ack_events":counts["post_ack_events"]>1,"status":"bid_ask_observed" if counts["bid_events"] and counts["ask_events"] else "incomplete_sample"},indent=2))
                return 0 if counts["bid_events"] and counts["ask_events"] else 1
    except ProbeError as e:
        print("Test non completato:",str(e),file=sys.stderr);return 1
    except (OSError,ValueError,TypeError,KeyError,RuntimeError) as e:
        print("Test non completato:",type(e).__name__,file=sys.stderr);return 1
if __name__=="__main__":raise SystemExit(main())
