"""F3.1 read-only F2 adapter. CLI is blind only; outcome materialization is
a library method behind validated external-manifest and maturity checks.
No provider access, writing SQLite, production imports, or new services.
"""
import argparse,json,sqlite3,sys,importlib,dataclasses,time
from pathlib import Path
from collections import Counter,defaultdict
from datetime import timedelta,datetime,time as dtime
from hashlib import sha256
import edge001_f31_manifest as m

HERE=Path(__file__).resolve().parent
F2=HERE.parent/"edge001-f2"
DB=Path("/srv/remura2/private/edge001-paper-v1.sqlite")
FIXED={
    F2/"edge001.py":"f98c349e616c53634d011f85f70982bd7c6c9d7cce115c6df3f0a8b0a4a585be",
    F2/"paper_ledger.py":"6ad9491280632a985757c0e49dba24492e7b49eefe4b84a19835002eb60634ed",
    F2/"paper_oracle.py":"47cea4cdda11087e135f72cedbf2285f1bfcfbc1c0da63c5b2205ddc6e4419e0",
    F2/"PROTOCOL-EDGE001-F1-v1.md":"a2e2cd02643f647c0c2d8f080ac0e2541c973bb693a73dd1dc5e048bdae2d71c",
    F2/"AMENDMENT-F1-v1.1.md":"4e01457f3633684e129bb660f1b9243ff82ea759028af7bcbf83c8d9017bf640",
    HERE/"PROTOCOL-EDGE001-F3-v1.md":"5eb7e350224f59cbbe9835e049b034ad92ec417f28c65d29cb6bea06002d871f",
    HERE/"edge001_f3_stats.py":"7bd4704eea324992ac2272a04808f27083c70af1f6d00defe29d3cd1050b9e48"}
HISTORY_CAP=10000
OBS_CAP=40000

def filehash(p):return sha256(p.read_bytes()).hexdigest()

def pins():
    result={}
    for p,want in FIXED.items():
        got=filehash(p)
        if got!=want:raise ValueError("pinned source mismatch: "+p.name)
        result[p.name]=got
    for p in (HERE/"edge001_f31_adapter.py",HERE/"edge001_f31_manifest.py"):
        result[p.name]=filehash(p)
    return result

def modules():
    pins()
    sys.path.insert(0,str(F2))
    result=[]
    try:
        for name,path in (("edge001",F2/"edge001.py"),("paper_ledger",F2/"paper_ledger.py"),
                          ("edge001_f3_stats",HERE/"edge001_f3_stats.py")):
            mod=importlib.import_module(name)
            if Path(mod.__file__).resolve()!=path.resolve():raise ValueError("shadowed module")
            result.append(mod)
    finally:sys.path.pop(0)
    return tuple(result)

def decode(raw,claimed=None):
    if not isinstance(raw,str):raise ValueError("missing JSON payload")
    x=json.loads(raw)
    if m.canon(x)!=raw or (claimed is not None and m.digest(x)!=claimed):
        raise ValueError("noncanonical or digest mismatch")
    return x

ROW="""SELECT p.*,d.prepared_us,d.payload AS decision_payload,d.sha AS decision_sha,
 c.decision_us,z.ack_us,z.status AS final_status,z.reason AS final_reason,
 z.reference_ok,z.reserved_until
 FROM firsts f JOIN packets p ON p.sha=f.sha
 LEFT JOIN decisions d ON d.cohort=f.cohort AND d.close_us=f.close_us
 LEFT JOIN confirmations c ON c.cohort=f.cohort AND c.close_us=f.close_us
 LEFT JOIN finalizations z ON z.cohort=f.cohort AND z.close_us=f.close_us
 WHERE f.cohort=? AND f.close_us>=? AND f.close_us<=? ORDER BY f.close_us"""
HISTORY="""SELECT p.* FROM firsts f JOIN packets p ON p.sha=f.sha
 LEFT JOIN finalizations z ON z.cohort=f.cohort AND z.close_us=f.close_us
 LEFT JOIN seed_final s ON s.cohort=f.cohort AND s.close_us=f.close_us
 WHERE f.cohort=? AND f.close_us>=? AND f.close_us<? AND p.available_us<?
 AND p.bar IS NOT NULL AND ((p.seed=1 AND p.receipt_us<? AND s.accepted=1) OR
 (z.reference_ok=1 AND z.ack_us<?))"""
ENTRY={"ok","no_fill","entry_unknown"}
EXIT={"ok","exit_unknown"}

class Snapshot:
    def __init__(self,path=DB,*,blind=True,cohort=m.COHORT,fixture_asof=None):
        self.e,self.l,self.s=modules()
        self.pin=pins();self.cohort=cohort;self.blind=blind;self._allowed_outcomes=set()
        # The production CLI supplies no clock override. Fixture time is for synthetic DBs only.
        if fixture_asof is not None and Path(path).resolve()==DB.resolve():
            raise ValueError("fixture clock on real database")
        self.asof=time.time_ns()//1000 if fixture_asof is None else fixture_asof
        self.c=sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=3)
        self.c.row_factory=sqlite3.Row
        self.c.execute("PRAGMA query_only=ON")
        self.c.execute("PRAGMA cache_size=-4096")
        self.c.execute("BEGIN")
        if blind:self.c.set_authorizer(self._authorize)
        try:
            meta=dict(self.c.execute("SELECT k,v FROM meta"))
            if meta.get("version")!=self.l.VERSION or meta.get("seed_done")!="1":
                raise ValueError("ledger version or seed not frozen")
            self.start=int(meta["start_us"])
            if self.start>self.asof:raise ValueError("snapshot before ledger start")
        except Exception:
            self.close();raise
    @staticmethod
    def _authorize(action,tab,col,db,trigger):
        if action==sqlite3.SQLITE_READ and (tab=="window_observations" or
           (tab=="windows" and col in ("payload","sha"))):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    def close(self):self.c.close()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()

    def bars(self,d):
        ts=m.scheduled(d)
        rows=self.c.execute(ROW,(self.cohort,ts[0],ts[-1])).fetchall()
        out={}
        for r in rows:
            cl=r["close_us"]
            if cl not in ts or cl in out:raise ValueError("unexpected/duplicate close")
            if r["available_us"]<=self.asof:out[cl]=r
        return out

    def bar(self,r):
        b=self.e.Bar(**decode(r["bar"]))
        if (b.digest!=r["sha"] or b.close_us!=r["close_us"] or
            b.receipt_us!=r["receipt_us"] or b.seen_us!=(r["receipt_us"] if r["seed"] else r["available_us"]) or
            self.l.cohort(self.l.SCHEMA,b.config)!=self.cohort or not b.price_ok()):
            raise ValueError("bar identity/clock/config")
        return b

    def confirmed(self,r):
        z=r["final_status"]
        if z is None or r["ack_us"] is None or r["ack_us"]>self.asof:return False
        if r["final_reason"]!="confirmed":return False
        p,t,a=r["prepared_us"],r["decision_us"],r["ack_us"]
        if not (not r["seed"] and all(type(x) is int for x in (p,t,a)) and
           r["available_us"]<=p<=t<=a<t+self.e.LATENCY and
           r["close_us"]<=p and a<=r["close_us"]+self.e.MAX_LATE):
            raise ValueError("confirmed clock inconsistency")
        return True

    def history(self,r,closes=None):
        at=r["prepared_us"];cl=r["close_us"]
        args=[self.cohort,cl-31*86400*self.e.SEC,cl,at,self.start,at]
        q=HISTORY
        if closes is not None:
            v=sorted(set(closes))
            if not v:return []
            q+=" AND f.close_us IN ("+",".join("?" for _ in v)+")";args.extend(v)
        q+=" ORDER BY f.close_us LIMIT ?";args.append(HISTORY_CAP+1)
        rs=self.c.execute(q,args).fetchall()
        if len(rs)>HISTORY_CAP:raise ValueError("history cap; no truncation")
        return [self.bar(x) for x in rs]

    def verify_decision(self,r,*,deep=False):
        if not self.confirmed(r):raise ValueError("decision not confirmed")
        x=decode(r["decision_payload"],r["decision_sha"])
        for k,w in (("version",self.l.VERSION),("cohort",self.cohort),("close_us",r["close_us"]),
                    ("first_sha",r["sha"]),("receipt_us",r["receipt_us"]),
                    ("available_us",r["available_us"]),("evaluation_us",r["prepared_us"])):
            if x.get(k)!=w:raise ValueError("decision identity: "+k)
        if not m.is_sha(x.get("input_sha")) or type(x.get("input_history_count")) is not int or x["input_history_count"]<0:
            raise ValueError("invalid input digest metadata")
        b=self.bar(r) if r["bar"] is not None else None
        result=x["result"];status=r["final_status"]
        if result.get("status")!=("opportunity" if status=="armed" else status):
            raise ValueError("decision/finalization status mismatch")
        if status=="armed":
            if not b or not b.volume_ok() or not self.e.eligible_clock(b) or r["reference_ok"]!=1:
                raise ValueError("armed input invalid")
            if (type(result.get("activity_high")) is not bool or type(result.get("direction")) is not int or
                result["direction"] not in (-1,1) or result.get("reference_days")!=10 or
                not self.e.number(result.get("volume_ratio")) or result["volume_ratio"]<=0 or
                result["activity_high"]!=(result["volume_ratio"]>=self.e.VOLUME_RATIO)):
                raise ValueError("armed result fields")
            if r["reserved_until"]!=r["decision_us"]+self.e.COOLDOWN or type(x.get("prior_reservation_until")) is not int or x["prior_reservation_until"]>r["prepared_us"]:
                raise ValueError("reservation identity")
            # Do not silently drop a distinct late duplicate on an armed close.
            dup=self.c.execute("SELECT count(*) FROM packets WHERE cohort=? AND close_us=?",
                (self.cohort,r["close_us"])).fetchone()[0]
            if dup!=1:raise ValueError("armed packet conflict")
        if deep:
            hist=self.history(r)
            inputs=[dataclasses.asdict(h) for h in hist]+([dataclasses.asdict(b)] if b else [])
            if len(hist)!=x["input_history_count"] or m.digest(inputs)!=x["input_sha"]:
                raise ValueError("frozen input digest mismatch")
            # Independently validate the reservation metadata without reselecting arms.
            prev=self.c.execute("""SELECT coalesce(max(reserved_until),0) FROM finalizations
                WHERE cohort=? AND close_us!=? AND ack_us<?""",
                (self.cohort,r["close_us"],r["prepared_us"])).fetchone()[0]
            if prev!=x.get("prior_reservation_until"):raise ValueError("reservation history mismatch")
        return b,result

    def probe(self,r):
        if not self.confirmed(r):return False,0
        if r["bar"] is None:return False,0
        b=self.bar(r)
        if not b.volume_ok() or not self.e.eligible_clock(b):return False,0
        cl=b.close_us;at=r["prepared_us"]
        if r["ack_us"]<m.ANCHOR:return False,0
        # Exact possible timestamps for this hour / prior 30 weekdays plus 12 price bars.
        loc=self.e.dt(cl-self.e.WIDTH)
        wanted={cl-i*self.e.WIDTH for i in range(1,13)}
        for age in range(1,31):
            d=loc.date()-timedelta(days=age)
            if d.weekday()>=5:continue
            base=datetime.combine(d,dtime(loc.hour,5),m.TZ)
            wanted.update(int((base+timedelta(minutes=5*i)).timestamp()*m.SEC) for i in range(12))
        hist=self.history(r,wanted);idx=self.e.index_bars(hist+[b])
        ref,n=self.e.activity_reference(b,idx,at)
        price=all((x:=idx.get(cl-i*self.e.WIDTH)) is not None and x.seen_us<at
                  and x.config==b.config for i in range(1,13))
        ready=bool(price and ref is not None and n==10 and ref>0)
        if ready:self.verify_decision(r,deep=True)
        return ready,n

    def first_readiness(self):
        day0=m.local(m.ANCHOR).date();today=m.local(self.asof).date()
        deadline=m.readiness_deadline()
        d=day0;max_ref=0;checked=0
        # No documented full closure in this initial readiness calendar.
        while d<=min(today,deadline):
            if d.weekday()<5:
                rows=self.bars(d)
                for cl,r in rows.items():
                    if r["ack_us"] is None or r["ack_us"]<m.ANCHOR:continue
                    ok,n=self.probe(r);checked+=1;max_ref=max(max_ref,n)
                    if ok:
                        return dict(status="READY",first=dict(day=d.isoformat(),close_us=cl,ack_us=r["ack_us"]),
                                    checked=checked,max_reference_dates=max_ref,deadline=deadline.isoformat())
            d+=timedelta(days=1)
        status="HOLD_WARMUP" if today>deadline else "WARMUP"
        return dict(status=status,first=None,checked=checked,max_reference_dates=max_ref,deadline=deadline.isoformat())

    def window_states(self,r):
        rows=self.c.execute("SELECT phase,status FROM windows WHERE cohort=? AND close_us=?",
                            (self.cohort,r["close_us"])).fetchall()
        x=dict(rows)
        if len(x)!=len(rows) or set(x)-{"entry","exit"}:raise ValueError("window identity")
        en=x.get("entry","pending");ex=x.get("exit","pending")
        if en not in ENTRY|{"pending"} or ex not in EXIT|{"pending"} or (en!="ok" and "exit" in x):
            raise ValueError("window state impossible")
        return en,ex

    def census_day(self,d):
        rows=self.bars(d);counts=Counter();hour=defaultdict(Counter)
        armed=[];confirmed=0;volume_ok=0
        for cl in m.scheduled(d):
            r=rows.get(cl);h=self.e.dt(cl-self.e.WIDTH).hour
            if cl+self.e.MAX_LATE>self.asof:status="not_due"
            elif r is None:status="never_seen"
            elif r["seed"]:status="seed"
            elif r["final_status"] is None or r["ack_us"]>self.asof:status="not_final"
            else:status=r["final_status"]
            counts[status]+=1;hour[str(h)][status]+=1
            if status in ("not_due","never_seen","seed","not_final"):continue
            if self.confirmed(r):
                confirmed+=1;hour[str(h)]["technical_confirmed"]+=1
                b,res=self.verify_decision(r)
                if b and b.volume_ok():
                    volume_ok+=1;hour[str(h)]["volume_ok"]+=1
                if status=="armed":
                    en,ex=self.window_states(r)
                    outcome=en if en!="ok" else ("ok" if ex=="ok" else ex)
                    arm="high" if res["activity_high"] else "low"
                    for key in ("arm_"+arm,"entry_"+en,"exit_"+(ex if en=="ok" else "not_applicable"),"outcome_"+outcome):
                        counts[key]+=1;hour[str(h)][key]+=1
                    armed.append(r)
            elif status=="armed":raise ValueError("armed without confirmation")
        due=148-counts["not_due"]
        # Clock alarms in the study session are evidence warnings, not rewritten decisions.
        # The caller treats them as integrity HOLD for outcome analysis.
        alarms=self.c.execute("SELECT count(*) FROM audit WHERE kind='clock_alarm' AND wall_us>=? AND wall_us<?",
                              (m.scheduled(d)[0]-300*m.SEC,m.midnight(d+timedelta(days=1)))).fetchone()[0]
        audit_duplicates=self.c.execute("""SELECT count(*) FROM audit WHERE kind='duplicate_after_final'
            AND wall_us>=? AND wall_us<?""",(m.midnight(d),m.midnight(d+timedelta(days=1)))).fetchone()[0]
        return dict(day=d.isoformat(),scheduled=148,due=due,confirmed=confirmed,volume_ok=volume_ok,
                    full_day_mature=self.asof>=m.midnight(d+timedelta(days=1)),counts=dict(counts),
                    by_hour={k:dict(v) for k,v in hour.items()},clock_alarms=alarms,
                    late_duplicate_audit_receipt_day=audit_duplicates),armed

    def development_manifest(self,closures=None):
        if not self.blind:raise ValueError("create development manifest in blind snapshot")
        r=self.first_readiness()
        if r["status"]!="READY":raise ValueError("readiness not achieved")
        return m.seal(m.dev_payload(r["first"],self.asof,self.pin,self.cohort,closures))

    def window(self,r,phase,target,ttl,session,high):
        if self.blind or r["close_us"] not in self._allowed_outcomes:raise ValueError("window payload not released by mature manifest")
        w=self.c.execute("SELECT status,payload,sha FROM windows WHERE cohort=? AND close_us=? AND phase=?",
                         (self.cohort,r["close_us"],phase)).fetchone()
        if w is None:return "pending",None
        x=decode(w["payload"],w["sha"]);status=w["status"]
        if status!=x.get("status") or status not in (ENTRY if phase=="entry" else EXIT):
            raise ValueError("window status mismatch")
        if x.get("target_us")!=target or x.get("end_us")!=target+ttl:
            raise ValueError("window target mismatch")
        if status!="ok":
            if x.get("selected") is not None or x.get("known_values")!=self.l.paired_placeholder(status,high):
                raise ValueError("unknown/no-fill placeholder mismatch")
        if status in ("ok","no_fill"):
            if x.get("phase")!=phase or x.get("clock_alarm") is not False:
                raise ValueError("invalid final window phase/clock")
            obs=self.c.execute("""SELECT session,seq,payload FROM window_observations
              WHERE cohort=? AND close_us=? AND phase=? LIMIT ?""",
              (self.cohort,r["close_us"],phase,OBS_CAP+1)).fetchall()
            if len(obs)>OBS_CAP:raise ValueError("observation cap; no truncation")
            records=[]
            for o in obs:
                obj=decode(o["payload"])
                q=self.e.Quote(**obj["quote"])
                if (q.session,q.seq)!=(o["session"],o["seq"]) or (obj["raw"]["session"],obj["raw"]["seq"])!=(q.session,q.seq):
                    raise ValueError("observation identity")
                records.append((q,obj["raw"]))
            before=[q.received_us for q,_ in records if q.received_us<=target]
            after=[q.received_us for q,_ in records if q.received_us>target+ttl]
            lo=max(before) if before else target+1;hi=min(after) if after else target+ttl
            records=sorted(((q,raw) for q,raw in records if lo<=q.received_us<=hi),
                           key=lambda v:(v[0].received_us,v[0].session,v[0].seq))
            qs=[q for q,_ in records];raw=[v for _,v in records]
            now=max([target+ttl+self.l.MAX_WAIT+1]+[q.received_us for q in qs])
            reconstructed=self.l.window_result(qs,target,ttl,phase=phase,session=session,now_us=now)
            reconstructed["raw_fields"]=raw
            if status!="ok":reconstructed["known_values"]=self.l.paired_placeholder(status,high)
            if m.canon(reconstructed)!=m.canon(x):raise ValueError("frozen selected/evidence mismatch")
            if status=="ok":return status,self.e.Quote(**x["selected"])
        elif x.get("selected") is not None:
            raise ValueError("unknown execution selected")
        # UNKNOWN stays unknown; never promote via retrospective replay.
        return status,None

    def outcome(self,r):
        if self.blind or r["close_us"] not in self._allowed_outcomes:raise ValueError("outcome not released by mature manifest")
        _,z=self.verify_decision(r,deep=True)
        high=z["activity_high"];direction=z["direction"]
        en,ex=self.window_states(r)
        a,q=self.window(r,"entry",r["decision_us"]+self.e.LATENCY,self.e.ENTRY_TTL,None,high)
        if a!=en:raise ValueError("entry state conflict")
        if a!="ok":return self.s.Opportunity(high,a)
        b,w=self.window(r,"exit",q.received_us+self.e.HORIZON,self.e.EXIT_TTL,q.session,high)
        if b!=ex:raise ValueError("exit state conflict")
        if b!="ok":return self.s.Opportunity(high,b)
        return self.s.Opportunity(high,"ok",*(self.e.net_pips(q,w,direction,s) for s in ("base","stress")))

    def materialize(self,env,expected,*,dev_env=None,dev_expected=None):
        if self.blind:raise ValueError("blind outcome forbidden")
        kind=env.get("payload",{}).get("kind")
        if kind=="development":
            p=m.validate_dev(env,expected,self.pin,self.cohort)
            # Verify first readiness from actual immutable ledger, not caller assertion.
            if self.first_readiness()["first"]!=p["readiness"]:raise ValueError("first readiness mismatch")
        elif kind=="holdout":
            p=m.validate_holdout(env,expected,dev_env,dev_expected,self.pin,self.cohort)
            if self.first_readiness()["first"]!=dev_env["payload"]["readiness"]:raise ValueError("first readiness mismatch")
        else:raise ValueError("manifest kind")
        m.ensure_mature(p,self.asof)
        out=[];previous_until=0
        # First pass exclusively metadata/decision census. Fail before any price access
        # if a study day has a clock alarm, incompatible arm or overlap.
        packed=[]
        for ds in p["dates"]:
            report,arms=self.census_day(m.day(ds))
            if report["clock_alarms"]:raise ValueError("study clock alarm")
            for r in arms:
                if r["decision_us"]<previous_until:raise ValueError("overlapping arms")
                previous_until=r["reserved_until"]
                self.verify_decision(r,deep=True)
            packed.append((ds,report,arms))
        this=set(r["close_us"] for _,_,arms in packed)
        self._allowed_outcomes=this
        try:
            for ds,report,arms in packed:
                out.append(self.s.Day(ds,report["confirmed"],tuple(self.outcome(r) for r in arms)))
            return tuple(out)
        finally:self._allowed_outcomes.clear()

    def plan_development(self,env,expected):
        if env.get("payload",{}).get("kind")!="development":raise ValueError("development only")
        data=self.materialize(env,expected)
        return self.s.planning(data,env["payload"]["dates"],integrity_ok=True)

    def holdout_manifest(self,dev_env,dev_expected,evidence_files,closures=None):
        # File hashes bind independently documented mapping/cost/clock evidence.
        # Human review of economic applicability remains required before committing.
        if set(evidence_files)!={"mapping_sha256","cost_sha256","clock_sha256"}:
            raise ValueError("evidence documents required")
        evidence={k:filehash(Path(v).resolve(strict=True)) for k,v in evidence_files.items()}
        p=m.validate_dev(dev_env,dev_expected,self.pin,self.cohort)
        plan=self.plan_development(dev_env,dev_expected)
        if plan["status"]!="READY_FREEZE":return {"planning":plan,"manifest":None}
        return {"planning":plan,"manifest":m.seal(m.holdout_payload(p,dev_expected,plan,self.asof,self.pin,self.cohort,closures,evidence))}

    def progress(self,env,expected,*,dev_env=None,dev_expected=None):
        if not self.blind:raise ValueError("progress only in blind snapshot")
        if env.get("payload",{}).get("kind")=="development":
            p=m.validate_dev(env,expected,self.pin,self.cohort)
        else:p=m.validate_holdout(env,expected,dev_env,dev_expected,self.pin,self.cohort)
        if p["issued_us"]>self.asof:raise ValueError("manifest from future")
        dates=p["dates"];today=m.local(self.asof).date();days=[];tot=Counter()
        for ds in dates:
            d=m.day(ds)
            if d>today:break
            report,_=self.census_day(d);days.append(report)
            tot.update({k:v for k,v in report["counts"].items() if k.startswith(("arm_","outcome_"))})
        complete=[d for d in days if d["full_day_mature"]]
        confirmed=sum(d["confirmed"] for d in complete)
        return dict(kind=p["kind"],calendar_days=len(dates),mature_days=len(complete),
                    remaining_days=len(dates)-len(complete),counts=dict(tot),
                    matured_coverage=confirmed/(148*len(complete)) if complete else None,days=days,
                    outcome_payload_read=False)

def blind_report(path=DB):
    with Snapshot(path,blind=True) as q:
        d=m.local(q.asof).date()
        readiness=q.first_readiness()
        current=q.census_day(d)[0] if d.weekday()<5 else None
        if readiness["first"]:
            start=m.calendar(m.day(readiness["first"]["day"])+timedelta(days=1),20)
            readiness["proposed_development_dates"]=start
            readiness["manifest_late"]=q.asof>=m.midnight(m.day(start[0]))
        counts=dict(q.c.execute("SELECT final_status,count(*) FROM (SELECT status AS final_status FROM finalizations WHERE cohort=? AND ack_us<=?) GROUP BY final_status",
                               (q.cohort,q.asof)).fetchall())
        return dict(version="EDGE-001-F3.1",asof=m.local(q.asof).isoformat(),cohort=q.cohort,
                    readiness=readiness,today=current,finalization_counts=counts,
                    selected_quote_payload_read=False,real_returns_calculated=False,mode="blind_readonly")

if __name__=="__main__":
    p=argparse.ArgumentParser(description="Blind F2 readiness/census only")
    p.add_argument("--blind",action="store_true",required=True)
    p.parse_args()
    try:print(json.dumps(blind_report(),sort_keys=True,allow_nan=False))
    except (ValueError,sqlite3.Error,OSError,KeyError,TypeError) as exc:
        # No exception payload/quote data printed; fail closed.
        print(json.dumps({"status":"HOLD_INTEGRITY","error_type":type(exc).__name__}))
        sys.exit(2)
