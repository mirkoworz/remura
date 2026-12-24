"""R2-NEW.168 candidate only. No startup, credentials, timers or deployment.
Original RC3.5 .159 and delayed .168 edges share one isolated .164 archive.
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT=Path("/srv/remura2")
for stage in ("164","166"):
    sys.path.insert(0,str(ROOT/("stage-r2-new-"+stage)))
import consumer_164 as C
import delayed_166 as D
from consumer_164 import need,epoch

ROOT_168=C.PRIVATE/"delayed-168"
MODE="XAG_DELAYED_CANARY_168"
PATH="/v3/canary/delayed/xag"
MAX_REPLY=128*1024

class UnifiedArchive(C.Archive):
    """Dedicated sim or candidate edge archive, not .164's existing DB.
    Existing exact original validation, raw/marker durability and temporal tests reused.
    """
    def __init__(self,path,mode,lo,hi,**kw):
        path=Path(path)
        need(mode in (C.SIM,C.EDGE),"candidate archive mode")
        prefix={C.SIM:"sim-168-",C.EDGE:"edge-168-"}[mode]
        need(ROOT_168.is_dir() and ROOT_168.resolve()==ROOT_168 and
             path.is_absolute() and path.parent.is_relative_to(ROOT_168) and
             path.name.startswith(prefix),"isolated 168 namespace")
        super().__init__(path,mode,lo,hi,**kw)
    def scoped(self,item,when):
        if item.kind=="original":return super().scoped(item,when)
        need(item.kind in D.LANES and item.edge_ms is not None and
             self.lo<=item.close<self.hi and item.source_ms<=item.edge_ms<=when and
             item.edge_ms-item.source_ms<=D.MAX_RECEIPT_DELAY and item.edge_ms<self.hi+C.GRACE,
             "delayed edge scope")
    def append_qa(self,raw):
        raise ValueError("QA import is not an edge receipt")
    def temporal(self,closed,as_of):
        out=super().temporal(closed,as_of)
        return {**out,"delayed_transport":MODE,"edge_receipts_simulated":self.mode==C.SIM}

class DelayedTransport:
    """Fixed future candidate path. Explicit 64-hex distinct pull token from caller.
    No redirect/proxy; 4s socket timeout is NOT wall-clock deadline.
    """
    def __init__(self,token):
        need(C.digest_ok(token),"delayed candidate token")
        self._token=token
        self._opener=urllib.request.build_opener(C.NoRedirect(),urllib.request.ProxyHandler({}))
    def _request(self,route,body=None):
        need(route in ("/pull","/ack") and (route=="/pull")== (body is None),"delayed route")
        headers={"Authorization":"Bearer "+self._token,"Accept":"application/json","User-Agent":"REMURA-Delayed-168"}
        payload=None
        if body is not None:
            payload=json.dumps(body,separators=(",",":")).encode()
            headers["Content-Type"]="application/json"
        q=urllib.request.Request(C.BASE+PATH+route,data=payload,headers=headers)
        with self._opener.open(q,timeout=4) as r:
            need(r.status==200 and r.headers.get_content_type()=="application/json"
                 and not r.headers.get("Content-Encoding"),"delayed response")
            raw=r.read(MAX_REPLY+1)
        need(len(raw)<=MAX_REPLY,"delayed reply bound")
        return json.loads(raw.decode("utf-8"),object_pairs_hook=C.old.pairs,
                          parse_constant=C.old.invalid_constant,parse_float=C.old.finite_float)
    def pull(self):return self._request("/pull")
    def ack(self,shas):
        need(type(shas) is list and 1<=len(shas)<=C.BATCH and len(set(shas))==len(shas)
             and all(C.digest_ok(s) for s in shas),"ACK identity")
        return self._request("/ack",{"sha":shas})

def sync_original_once(archive,transport):
    """Reuse the original .164 transport/consumer with the same dedicated DB.
    The original view is exact base Archive; no changed original ACK procedure.
    """
    need(type(archive) is UnifiedArchive,"isolated unified archive")
    base=C.Archive(archive.path,archive.mode,archive.lo,archive.hi,
                   floor=archive.floor,cap=archive.cap,clock=archive.clock)
    return C.sync_once(base,transport)

def sync_delayed_once(archive,transport):
    need(type(archive) is UnifiedArchive and
         (archive.mode==C.EDGE)==(type(transport) is DelayedTransport),"simulation/live separation")
    when=epoch(archive.clock())
    need(archive.lo<=when<archive.hi+C.GRACE,"drain")
    batch=transport.pull()
    need(type(batch) is dict and set(batch)=={"mode","packets"} and batch["mode"]==MODE and
         type(batch["packets"]) is list and len(batch["packets"])<=C.BATCH,"delayed pull contract")
    items=[D.validate_packet(p,archive.lo,archive.hi,when) for p in batch["packets"]]
    if not items:return {"received":0,"deleted":0,"ack_shortfall":False}
    receipts=archive._persist(items)
    need(set(receipts)=={i.sha for i in items},"commit identities")
    need(archive.clock()<archive.hi+C.GRACE,"drain expired; durable, no ACK")
    ack=transport.ack(list(receipts))
    need(type(ack) is dict and set(ack)=={"status","deleted"} and ack["status"]=="acknowledged"
         and type(ack["deleted"]) is int and 0<=ack["deleted"]<=len(items),"delayed ACK response")
    return {"received":len(items),"deleted":ack["deleted"],"ack_shortfall":ack["deleted"]!=len(items),
            "results":receipts}
