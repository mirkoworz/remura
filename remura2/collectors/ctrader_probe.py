"""cTrader read-only discovery probe. Credentials entered locally; no persistence."""
import getpass
import json
import socket
import ssl
import codecs
import sys
import time
import uuid
from decimal import Decimal

ENDPOINTS={"demo":"demo.ctraderapi.com","live":"live.ctraderapi.com"}
MAX_FRAME=4*1024*1024
# Only account discovery/authentication. No trading messages in this probe.
REQUESTS={2100:2101,2149:2150}
ERRORS={50,2142,2147,2148}

class ProbeError(RuntimeError):
    """Fixed diagnostic codes only; no raw server response."""

def frame(message):
    raw=json.dumps(message,separators=(",",":"),allow_nan=False).encode("utf-8")
    if not 0<len(raw)<=MAX_FRAME: raise ValueError("invalid outbound size")
    return raw+b"\n"

class JsonStream:
    """JSON/TLS stream with bounded incremental decoding; retains coalesced objects."""
    def __init__(self,sock):
        self.sock=sock
        self.decoder=json.JSONDecoder()
        self.utf8=codecs.getincrementaldecoder("utf-8")()
        self.pending=""
    def receive(self,deadline):
        while True:
            if time.monotonic()>=deadline:raise TimeoutError("response deadline")
            self.pending=self.pending.lstrip()
            if self.pending and not self.pending.startswith("{"):
                raise ProbeError("invalid_json_envelope")
            if self.pending:
                try:obj,end=self.decoder.raw_decode(self.pending)
                except json.JSONDecodeError:pass
                else:
                    self.pending=self.pending[end:]
                    if not isinstance(obj,dict) or type(obj.get("payloadType")) is not int:
                        raise ProbeError("invalid_message_type")
                    return obj
            self.sock.settimeout(max(0.001,deadline-time.monotonic()))
            part=self.sock.recv(16384)
            if not part:raise ConnectionError("closed stream")
            self.pending+=self.utf8.decode(part)
            if len(self.pending.encode("utf-8"))>MAX_FRAME:
                raise ProbeError("response_too_large")

def request(sock,kind,payload,stream):
    expected=REQUESTS[kind]
    ident=uuid.uuid4().hex
    sock.settimeout(8)
    sock.sendall(frame({"clientMsgId":ident,"payloadType":kind,"payload":payload}))
    deadline=time.monotonic()+8
    for _ in range(100):
        m=stream.receive(deadline)
        k=m["payloadType"]
        if k in ERRORS:
            p=m.get("payload")
            code=p.get("errorCode") if isinstance(p,dict) else None
            # Only known constant codes are printed; never arbitrary provider strings.
            known={"INVALID_REQUEST","INVALID_TOKEN","INVALID_ACCESS_TOKEN","CH_CLIENT_NOT_AUTHENTICATED",
                   "CH_CLIENT_AUTH_FAILURE","CH_ACCESS_TOKEN_INVALID","CH_ACCESS_TOKEN_EXPIRED",
                   "CH_ACCESS_TOKEN_INVALIDATED","CH_ACCOUNT_AUTH_FAILURE","CH_CLIENT_ALREADY_AUTHENTICATED",
                   "REQUEST_FREQUENCY_EXCEEDED","BLOCKED_PAYLOAD_TYPE","TIMEOUT","ACCESS_DENIED",
                   "AUTHENTICATION_ERROR","INVALID_CLIENT_ID","INVALID_CLIENT_SECRET"}
            label=code if isinstance(code,str) and code in known else "not_classified"
            raise ProbeError("api_message_"+str(k)+"_"+label)
        if k==expected and m.get("clientMsgId")==ident:
            p=m.get("payload",{})
            if not isinstance(p,dict):raise ProbeError("invalid_response_payload")
            return p
    raise TimeoutError("response missing")

def integer(value):
    if type(value) is int:n=value
    elif isinstance(value,str) and value.isascii() and value.isdigit() and len(value)<=20:n=int(value)
    else:raise ValueError("invalid integer")
    if not 0<n<2**64:raise ValueError("invalid integer range")
    return n

def summarize_accounts(payload):
    scope=payload.get("permissionScope")
    if type(scope) is bool or scope not in (0,"0","SCOPE_VIEW"):
        raise ProbeError("view_scope_missing" if scope is None else "view_scope_not_confirmed")
    accounts=payload.get("ctidTraderAccount",[])
    if not isinstance(accounts,list) or len(accounts)>1000:raise ValueError("invalid account list")
    result=[];seen=set()
    for a in accounts:
        aid=integer(a["ctidTraderAccountId"])
        if aid in seen:raise ValueError("duplicate account")
        seen.add(aid)
        live=a.get("isLive",False)
        if type(live) is not bool:raise ValueError("invalid environment")
        name=a.get("brokerTitleShort") or "broker not supplied"
        if not isinstance(name,str):raise ValueError("invalid broker name")
        name="".join(ch for ch in name if ch.isprintable())[:100]
        result.append({"broker":name,"environment":"live" if live else "demo"})
    return {"scope":"accounts","accounts":result,"count":len(result)}

def decode_spot(payload):
    """Normalize partial quote events without inventing the missing side.
    Initial snapshots vs continuous events and stale side checks belong to stream layer.
    """
    result={"symbol_id":integer(payload["symbolId"])}
    for side in ("bid","ask"):
        n=payload.get(side)
        result[side]=None if n is None else format(Decimal(integer(n))/Decimal(100000),"f")
    if result["bid"] is None and result["ask"] is None:raise ValueError("no price update")
    if result["bid"] is not None and result["ask"] is not None and Decimal(result["ask"])<Decimal(result["bid"]):
        raise ValueError("crossed quote")
    # Keep raw source timestamp; do not infer units or freshness before live validation.
    result["source_timestamp_raw"]=integer(payload["timestamp"]) if payload.get("timestamp") is not None else None
    return result

def discover(env,client_id,secret,token):
    host=ENDPOINTS[env]
    with socket.create_connection((host,5036),timeout=8) as raw:
        with ssl.create_default_context().wrap_socket(raw,server_hostname=host) as sock:
            stream=JsonStream(sock)
            print("TLS OK",flush=True)
            print("Fase: autenticazione applicazione",flush=True)
            request(sock,2100,{"clientId":client_id,"clientSecret":secret},stream)
            print("Applicazione autenticata",flush=True)
            time.sleep(1)
            print("Fase: elenco account autorizzati",flush=True)
            payload=request(sock,2149,{"accessToken":token},stream)
            print("Risposta account ricevuta",flush=True)
            return summarize_accounts(payload)

def main():
    import argparse
    p=argparse.ArgumentParser(description="cTrader local view-only account discovery")
    p.add_argument("--environment",choices=ENDPOINTS,default="demo")
    a=p.parse_args()
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("Run in your own interactive SSH terminal.",file=sys.stderr);return 2
    try:
        client_id=getpass.getpass("Client ID: ").strip()
        secret=getpass.getpass("New Client Secret: ").strip()
        token=getpass.getpass("Access token (Account info): ").strip()
        if not all(0<len(x)<=4096 for x in (client_id,secret,token)):raise ProbeError("missing_or_invalid_length_credential")
        if any(any(c.isspace() for c in x) for x in (client_id,secret,token)):raise ProbeError("credential_contains_internal_whitespace")
        print(json.dumps(discover(a.environment,client_id,secret,token),ensure_ascii=False,indent=2))
    except ProbeError as e:
        print("Discovery not completed:",str(e),file=sys.stderr)
        return 1
    except (OSError,ValueError,TypeError,KeyError,RuntimeError) as e:
        print("Discovery not completed:",type(e).__name__,file=sys.stderr)
        return 1
    return 0
if __name__=="__main__":raise SystemExit(main())
