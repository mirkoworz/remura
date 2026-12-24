"""R2-NEW.166: staged delayed telemetry protocol; deliberately no HTTP/listener.
Reuse .164 exact raw, FULL commits, availability and temporal comparison.
Only simulated edge receipts accepted; no production credential, scheduler or DB.
"""
import hashlib
import json
import sys
import time
from dataclasses import replace
from pathlib import Path

ROOT=Path("/srv/remura2")
sys.path.insert(0,str(ROOT/"stage-r2-new-164"))
import consumer_164 as C
from consumer_164 import need, epoch

STAGE_ROOT=C.PRIVATE/"delayed-166"
MODE="SIMULATED_DELAYED_166"
LANES=("154B","152")
PACKET_LIMIT=32
BODY_LIMIT=4096
MAX_RECEIPT_DELAY=120000
REPORT=ROOT/"private/tv-qa-165/trace-165-report.json"
REPORT_SHA="cd6a4967dfa909ae88bec5b37bced8d69dc152706c0f5b6e4392783c25aabd22"

def envelope(raw,lane,received_ms,lo,hi):
    C.validate_window(lo,hi)
    need(type(raw) is bytes and 0<len(raw)<=BODY_LIMIT and lane in LANES,"delayed body/lane")
    x=C.late(raw)
    epoch(received_ms)
    need(x.kind==lane and lo<=x.close<hi,"lane/window identity")
    need(x.source_ms<=received_ms<=x.source_ms+MAX_RECEIPT_DELAY
         and received_ms<hi+C.GRACE,"delayed edge clock")
    return {"body":raw.decode("utf-8"),"sha":x.sha,"raw_bytes":len(raw),
            "lane":lane,"received_ms":received_ms}

def validate_packet(p,lo,hi,now):
    need(type(p) is dict and set(p)=={"body","sha","raw_bytes","lane","received_ms"},"packet fields")
    need(type(p["body"]) is str and type(p["raw_bytes"]) is int and
         0<p["raw_bytes"]<=BODY_LIMIT and C.digest_ok(p["sha"]),"packet types")
    raw=p["body"].encode("utf-8")
    need(envelope(raw,p["lane"],p["received_ms"],lo,hi)==p,"edge packet integrity")
    need(p["received_ms"]<=now,"future receipt")
    return replace(C.late(raw),edge_ms=p["received_ms"])

class DelayedArchive(C.Archive):
    """Use exactly the .164 schema and storage implementation, isolated namespace.
    SIM mode only, distinct path must not be used by production .164.
    """
    def __init__(self,path,lo,hi,**kw):
        path=Path(path)
        need(STAGE_ROOT.is_dir() and STAGE_ROOT.resolve()==STAGE_ROOT and
             path.is_absolute() and path.parent.is_relative_to(STAGE_ROOT) and
             path.name.startswith("sim-166-"),"166 isolated namespace")
        super().__init__(path,C.SIM,lo,hi,**kw)
    def scoped(self,item,when):
        if item.kind=="original":
            return super().scoped(item,when)
        need(item.kind in LANES and item.edge_ms is not None,"delayed simulation only")
        need(self.lo<=item.close<self.hi and item.source_ms<=item.edge_ms<=when
             and item.edge_ms-item.source_ms<=MAX_RECEIPT_DELAY and item.edge_ms<self.hi+C.GRACE,
             "delayed scope")
    def append_qa(self,raw):
        raise ValueError("use simulated delayed lane, not QA import")
    def seed_original(self,raw,received_ms):
        """For offline experiment only: simulated original receipt, not live edge."""
        return self._persist([C.original(raw,C.wire_sha(raw),received_ms=received_ms)])
    def temporal(self,closed,as_of):
        out=super().temporal(closed,as_of)
        return {**out,"transport_provenance":MODE,"edge_receipts_simulated":True}

class MemoryEdge:
    """Reference queue for protocol tests; memory-only, NOT a durable Worker.
    Exact duplicates keep first receipt; conflicts kept, full queue rejects.
    """
    def __init__(self,lo,hi):
        C.validate_window(lo,hi)
        self.lo,self.hi=lo,hi;self.pending={};self.acks=0
    def receive(self,raw,lane,received_ms):
        p=envelope(raw,lane,received_ms,self.lo,self.hi)
        if p["sha"] in self.pending:
            need(self.pending[p["sha"]]["body"]==p["body"],"duplicate integrity")
            return "duplicate"
        need(len(self.pending)<PACKET_LIMIT,"queue_full_review")
        self.pending[p["sha"]]=p
        return "queued"
    def pull(self):
        return {"mode":MODE,"packets":[dict(x) for x in list(self.pending.values())[:C.BATCH]]}
    def ack(self,shas):
        need(type(shas) is list and 1<=len(shas)<=C.BATCH and len(set(shas))==len(shas)
             and all(C.digest_ok(x) for x in shas),"ACK identity")
        self.acks+=1
        n=0
        for s in shas:
            if s in self.pending:del self.pending[s];n+=1
        return {"status":"acknowledged","deleted":n}

def sync_delayed_once(archive,edge):
    need(type(archive) is DelayedArchive and type(edge) is MemoryEdge and
         (edge.lo,edge.hi)==(archive.lo,archive.hi),"simulation/window")
    when=epoch(archive.clock())
    need(archive.lo<=when<archive.hi+C.GRACE,"drain")
    batch=edge.pull()
    need(type(batch) is dict and set(batch)=={"mode","packets"} and batch["mode"]==MODE
         and type(batch["packets"]) is list and len(batch["packets"])<=C.BATCH,"batch")
    items=[validate_packet(p,archive.lo,archive.hi,when) for p in batch["packets"]]
    if not items:return {"received":0,"deleted":0,"ack_shortfall":False}
    receipts=archive._persist(items)
    need(set(receipts)=={i.sha for i in items},"commit identities")
    need(archive.clock()<archive.hi+C.GRACE,"drain expired, no ACK")
    ack=edge.ack(list(receipts))
    need(type(ack) is dict and set(ack)=={"status","deleted"} and ack["status"]=="acknowledged"
         and type(ack["deleted"]) is int and 0<=ack["deleted"]<=len(items),"ACK response")
    return {"received":len(items),"deleted":ack["deleted"],"ack_shortfall":ack["deleted"]!=len(items),
            "results":receipts}

class BoundaryEvidence:
    """Pinned .165 report only, exact observed chart boundaries, never calendar.
    Availability is the actual load clock, not the trace's historical source time.
    No midnight recurrence, future holiday inference or scientific promotion.
    """
    def __init__(self,*,clock=C.now_ms):
        with REPORT.open("rb") as f:raw=f.read(131073)
        need(len(raw)<=131072 and hashlib.sha256(raw).hexdigest()==REPORT_SHA,"boundary report integrity")
        d=json.loads(raw)
        self.available_ms=epoch(clock())
        self.gaps={}
        for symbol in ("OANDA:XAGUSD","OANDA:XAUUSD"):
            for g in d["trace"][symbol]["gaps"]:
                a,b=g["last_close_ms"],g["next_open_ms"]
                epoch(a);epoch(b)
                if (b>a and g["prev_last"] is True and g["next_first"] is True and g["day_changed"] is True
                    and g["classification"]=="SOURCE_SESSION_BOUNDARY_OBSERVED"):
                    self.gaps[(symbol,a)]=b
    def classify(self,symbol,closed,as_of,temporal_state):
        epoch(closed);epoch(as_of)
        need(symbol in ("OANDA:XAGUSD","OANDA:XAUUSD"),"exact source scope")
        base={"classification":"NO_BOUNDARY_EVIDENCE_AS_OF","calendar_status":"CALENDAR_UNVERIFIED",
              "science_promoted":False,"original_state":temporal_state,"evidence_sha":REPORT_SHA}
        if temporal_state!="PENDING_OR_MISSING_LATE":
            return {**base,"classification":"NOT_A_MISSING_LATE_CASE"}
        if as_of<self.available_ms:return base
        next_open=self.gaps.get((symbol,closed))
        if next_open is None:return base
        return {**base,"classification":"OBSERVED_SESSION_BOUNDARY_RESEARCH_ONLY",
                "last_close_ms":closed,"next_open_ms":next_open,"evidence_available_ms":self.available_ms,
                "reason":"154B/152 require a consecutive next M5/M1; source trace shows a gap, not provider calendar proof"}
