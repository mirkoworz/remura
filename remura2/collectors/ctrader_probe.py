"""cTrader read-only discovery probe. Credentials entered locally; no persistence."""
import getpass
import json
import socket
import ssl
import struct
import sys
import time
import uuid
from decimal import Decimal

ENDPOINTS={"demo":"demo.ctraderapi.com","live":"live.ctraderapi.com"}
MAX_FRAME=4*1024*1024
# Only account discovery/authentication. No trading messages in this probe.
REQUESTS={2100:2101,2149:2150}
ERRORS={50,2142,2147,2148}

def frame(message):
    raw=json.dumps(message,separators=(",",":"),allow_nan=False).encode("utf-8")
    if not 0<len(raw)<=MAX_FRAME: raise ValueError("invalid frame length")
    return struct.pack("!I",len(raw))+raw

def read_exact(sock,size,deadline):
    chunks=bytearray()
    while len(chunks)<size:
        remaining=deadline-time.monotonic()
        if remaining<=0:raise TimeoutError("response deadline")
        sock.settimeout(remaining)
        part=sock.recv(size-len(chunks))
        if not part:raise ConnectionError("closed stream")
        chunks.extend(part)
    return bytes(chunks)

def receive(sock,deadline):
    n=struct.unpack("!I",read_exact(sock,4,deadline))[0]
    if not 0<n<=MAX_FRAME:raise ValueError("invalid inbound frame")
    obj=json.loads(read_exact(sock,n,deadline))
    if not isinstance(obj,dict) or type(obj.get("payloadType")) is not int:
        raise ValueError("invalid envelope")
    return obj

def request(sock,kind,payload):
    expected=REQUESTS[kind]
    ident=uuid.uuid4().hex
    sock.settimeout(8)
    sock.sendall(frame({"clientMsgId":ident,"payloadType":kind,"payload":payload}))
    deadline=time.monotonic()+8
    for _ in range(100):
        m=receive(sock,deadline)
        k=m["payloadType"]
        if k in ERRORS:
            # Never log server payload: it may contain account info or credentials.
            raise RuntimeError("API error message type "+str(k))
        if k==expected and m.get("clientMsgId")==ident:
            p=m.get("payload",{})
            if not isinstance(p,dict):raise ValueError("invalid response payload")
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
        raise ValueError("view-only scope not confirmed")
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
            request(sock,2100,{"clientId":client_id,"clientSecret":secret})
            time.sleep(1)
            return summarize_accounts(request(sock,2149,{"accessToken":token}))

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
        if not all(0<len(x)<=4096 for x in (client_id,secret,token)):raise ValueError("missing credential")
        print(json.dumps(discover(a.environment,client_id,secret,token),ensure_ascii=False,indent=2))
    except (OSError,ValueError,TypeError,KeyError,RuntimeError) as e:
        print("Discovery not completed:",type(e).__name__,file=sys.stderr)
        return 1
    return 0
if __name__=="__main__":raise SystemExit(main())
