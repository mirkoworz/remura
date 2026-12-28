"""F3.1 real F2 ledger code on synthetic temporary files only."""
import dataclasses,sqlite3,tempfile,unittest
from datetime import date,datetime,time,timedelta
from pathlib import Path
import edge001_f31_manifest as m
from edge001_f31_adapter import Snapshot,modules,pins
from edge001_f31_manifest import digest,canon

e,l,s=modules()
CONFIG="F31-fixture-only"
K=l.cohort(l.SCHEMA,CONFIG)
RD=date(2027,1,20)

def ts(d,h=10,mi=5):
    return int(datetime.combine(d,time(h,mi),m.TZ).timestamp()*m.SEC)

def bar(cl,seed,avail,*,breakout=False,volume=100.):
    receipt=cl+m.SEC
    sha=digest([cl,CONFIG,breakout,volume])
    return e.Bar(cl,receipt if seed else avail,receipt,CONFIG,sha,
        1.1,1.1004 if breakout else 1.1002,1.0998,1.1001,volume)

def ingest(lg,b,seed,avail):
    lg.ingest(sha=b.digest,schema=l.SCHEMA,config=CONFIG,close_us=b.close_us,
        receipt_us=b.receipt_us,available_us=avail,seed=seed,bar=b,reason="verified")

def live(lg,cl,*,breakout=False,volume=100.):
    b=bar(cl,False,cl+2*m.SEC,breakout=breakout,volume=volume)
    ingest(lg,b,False,b.seen_us)
    return lg.decide(K,cl,now=lambda:cl+3*m.SEC,monotonic=lambda:0)

def quotes(target,ttl,sid,seq,bid,ask,mode):
    if mode=="no_fill":times=[target-m.SEC,target+m.SEC,target+3*m.SEC,target+5*m.SEC,target+ttl+m.SEC]
    elif mode=="unknown":times=[target-m.SEC,target+m.SEC]
    else:times=[target-m.SEC,target+m.SEC,target+ttl+m.SEC]
    out=[];raw=[];prev=times[0]-m.SEC
    for i,t in enumerate(times):
        q=e.Quote(sid,seq+i,t,t//1000,"plausible_ms",None if mode=="no_fill" and target<t<=target+ttl else bid,
                  ask,0,prev,prev//1000,0)
        out.append(q);raw.append(dict(session=sid,seq=seq+i,source_timestamp_raw=str(t//1000),spread_1e5=2))
        prev=t
    return out,raw

def write_window(lg,cl,phase,target,ttl,seq,bid,ask,mode):
    sid="synthetic-fp"
    qs,raw=quotes(target,ttl,sid,seq,bid,ask,mode)
    lg.record_observations(K,cl,phase,qs,raw)
    result=l.window_result(qs,target,ttl,phase=phase,session=None if phase=="entry" else sid,
                           now_us=target+ttl+l.MAX_WAIT+1)
    result["raw_fields"]=raw
    if result["status"]!="ok":result["known_values"]=l.paired_placeholder(result["status"],True)
    self_status=result["status"]
    assert self_status!="pending"
    lg.record_window(K,cl,phase,result)
    return result

def fixture(path,mode="ok"):
    ready=ts(RD);start=ready-30*m.SEC
    lg=l.Ledger(path,now=lambda:start)
    prior=[];d=RD-timedelta(days=1)
    while len(prior)<10:
        if d.weekday()<5:prior.append(d)
        d-=timedelta(days=1)
    for d in prior:
        for i in range(6):
            cl=ts(d)+i*e.WIDTH
            ingest(lg,bar(cl,True,start+1),True,start+1)
    for i in range(12,0,-1):
        cl=ready-i*e.WIDTH
        ingest(lg,bar(cl,True,start+1),True,start+1)
    lg.freeze_seed()
    assert live(lg,ready)=="ambiguous_or_no_break"
    future=ts(RD+timedelta(days=1))
    for i in range(12,0,-1):live(lg,future-i*e.WIDTH)
    assert live(lg,future,breakout=True,volume=200.)=="armed"
    target=future+3*m.SEC+e.LATENCY
    if mode!="pending":
        a=write_window(lg,future,"entry",target,e.ENTRY_TTL,100,100000,100002,
                       mode if mode in ("no_fill","unknown") else "ok")
        if a["status"]=="ok" and mode!="exit_pending":
            write_window(lg,future,"exit",a["selected"]["received_us"]+e.HORIZON,e.EXIT_TTL,2000,99980,99982,
                         "unknown" if mode=="exit_unknown" else "ok")
    lg.close()
    with Snapshot(path,blind=True,cohort=K,fixture_asof=ready+10*m.SEC) as sn:
        env=sn.development_manifest()
    end=m.midnight(m.day(env["payload"]["dates"][-1])+timedelta(days=1))
    return env,end,future

def mutate(path,sql,args=()):
    with sqlite3.connect(path) as c:c.execute(sql,args)

class TestF31(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"synthetic.sqlite"
    def tearDown(self):self.tmp.cleanup()
    def f(self,mode="ok"):return fixture(self.path,mode)
    def snap(self,asof,blind=True):return Snapshot(self.path,blind=blind,cohort=K,fixture_asof=asof)
    def get(self,env,end):
        with self.snap(end,False) as q:return q.materialize(env,env["sha256"])
    def test_calendar_dst(self):
        for d in (date(2027,3,26),date(2027,3,29),date(2027,10,29),date(2027,11,1)):
            a=m.scheduled(d)
            self.assertEqual(len(a),148);self.assertEqual(m.local(a[0]).strftime("%H:%M"),"07:05")
            self.assertEqual(m.local(a[-1]).strftime("%H:%M"),"19:20")
            self.assertTrue(all(b-a==300*m.SEC for a,b in zip(a,a[1:])))
    def test_nonbreak_readiness(self):
        env,end,cl=self.f()
        with self.snap(ts(RD)+10*m.SEC) as q:
            r=q.first_readiness()
            self.assertEqual(r["status"],"READY")
            self.assertEqual(r["first"]["day"],RD.isoformat())
            self.assertEqual(r["max_reference_dates"],10)
            self.assertEqual(env["payload"]["dates"][0],"2027-01-21")
            self.assertEqual(len(env["payload"]["dates"]),20)
    def test_blind_sql_and_write_denied(self):
        env,end,cl=self.f()
        with self.snap(end) as q:
            for sql in ("SELECT payload FROM windows","SELECT sha FROM windows","SELECT payload FROM window_observations",
                        "DELETE FROM windows"):
                with self.assertRaises(sqlite3.DatabaseError):q.c.execute(sql).fetchall()
            r=q.progress(env,env["sha256"])
            self.assertEqual(r["mature_days"],20)
            self.assertEqual(r["counts"]["outcome_ok"],1)
            self.assertEqual(len(r["days"]),20)
            self.assertFalse(r["outcome_payload_read"])
    def test_weekday_calendar_integral(self):
        env,end,cl=self.f()
        a=self.get(env,end)
        self.assertEqual(len(a),20);self.assertEqual(sum(len(x.opps) for x in a),1)
        self.assertEqual(sum(x.confirmed for x in a),13)
        self.assertEqual(a[0].opps[0].status,"ok")
        self.assertAlmostEqual(a[0].opps[0].base,.7)
        self.assertAlmostEqual(a[0].opps[0].stress,-.7)
        self.assertTrue(a[0].opps[0].high)
        self.assertTrue(all(not x.opps for x in a[1:]))
    def test_early_unblind(self):
        env,end,cl=self.f()
        with self.snap(end-1,False) as q:
            with self.assertRaisesRegex(ValueError,"UNBLIND_TOO_EARLY"):q.materialize(env,env["sha256"])
            r=q.bars(RD+timedelta(days=1))[cl]
            with self.assertRaises(ValueError):q.outcome(r)
    def test_external_digest(self):
        env,end,cl=self.f()
        with self.snap(end,False) as q:
            with self.assertRaises(ValueError):q.materialize(env,"0"*64)
    def test_tampered_calendar_resealed(self):
        env,end,cl=self.f();p=env["payload"].copy()
        p["dates"]=p["dates"][:-1]+["2027-03-01"]
        bad=m.seal(p)
        with self.snap(end,False) as q:
            with self.assertRaises(ValueError):q.materialize(bad,bad["sha256"])
    def test_late_dev_manifest(self):
        env,end,cl=self.f()
        with self.snap(ts(RD+timedelta(days=1))+m.SEC) as q:
            with self.assertRaisesRegex(ValueError,"freeze late"):q.development_manifest()
    def test_no_fill_proven(self):
        env,end,cl=self.f("no_fill")
        a=self.get(env,end)[0].opps[0]
        self.assertEqual(a.status,"no_fill");self.assertEqual(a.values("base"),(0,0,0))
    def test_missing_unknown(self):
        env,end,cl=self.f("unknown")
        a=self.get(env,end)[0].opps[0]
        self.assertEqual(a.status,"entry_unknown");self.assertEqual(a.values("base"),(None,None,None))
    def test_exit_unknown(self):
        env,end,cl=self.f("exit_unknown")
        a=self.get(env,end)[0].opps[0];self.assertEqual(a.status,"exit_unknown")
    def test_pending(self):
        env,end,cl=self.f("pending")
        a=self.get(env,end)[0].opps[0];self.assertEqual(a.status,"pending")
    def test_exit_pending(self):
        env,end,cl=self.f("exit_pending")
        a=self.get(env,end)[0].opps[0];self.assertEqual(a.status,"pending")
    def test_forged_decision_digest(self):
        env,end,cl=self.f()
        mutate(self.path,"UPDATE decisions SET sha=? WHERE cohort=? AND close_us=?",("0"*64,K,cl))
        with self.assertRaisesRegex(ValueError,"digest mismatch"):self.get(env,end)
    def test_forged_input_digest_resealed(self):
        env,end,cl=self.f()
        with sqlite3.connect(self.path) as c:
            p=__import__("json").loads(c.execute("SELECT payload FROM decisions WHERE cohort=? AND close_us=?",(K,cl)).fetchone()[0])
            p["input_sha"]="0"*64
            c.execute("UPDATE decisions SET payload=?,sha=? WHERE cohort=? AND close_us=?",(canon(p),digest(p),K,cl))
        with self.assertRaisesRegex(ValueError,"input digest mismatch"):self.get(env,end)
    def test_forged_selected_resealed(self):
        env,end,cl=self.f()
        with sqlite3.connect(self.path) as c:
            p=__import__("json").loads(c.execute("SELECT payload FROM windows WHERE cohort=? AND close_us=? AND phase='entry'",(K,cl)).fetchone()[0])
            p["selected"]["bid"]-=20
            c.execute("UPDATE windows SET payload=?,sha=? WHERE cohort=? AND close_us=? AND phase='entry'",(canon(p),digest(p),K,cl))
        with self.assertRaisesRegex(ValueError,"selected/evidence mismatch"):self.get(env,end)
    def test_no_fill_forged_on_silent_window(self):
        env,end,cl=self.f("no_fill")
        mutate(self.path,"DELETE FROM window_observations WHERE cohort=? AND close_us=?",(K,cl))
        with self.assertRaisesRegex(ValueError,"selected/evidence mismatch"):self.get(env,end)
    def test_conflicting_arm(self):
        env,end,cl=self.f()
        with sqlite3.connect(self.path) as c:
            r=c.execute("SELECT * FROM packets WHERE cohort=? AND close_us=?",(K,cl)).fetchone()
            c.execute("INSERT INTO packets VALUES(?,?,?,?,?,?,?,?)",("f"*64,*r[1:]))
        with self.assertRaisesRegex(ValueError,"packet conflict"):self.get(env,end)
    def test_clock_alarm(self):
        env,end,cl=self.f()
        mutate(self.path,"INSERT INTO audit(event_key,kind,wall_us,payload) VALUES(?,?,?,?)",("synthetic-alarm","clock_alarm",cl,"{}"))
        with self.assertRaisesRegex(ValueError,"study clock alarm"):self.get(env,end)
    def test_plan_insufficient(self):
        env,end,cl=self.f()
        with self.snap(end,False) as q:
            p=q.plan_development(env,env["sha256"]);self.assertEqual(p["status"],"HOLD_QUALITY")
    def test_holdout_floor_and_targets(self):
        env,end,cl=self.f();dev=env["payload"]
        dates=dev["dates"]
        # independent fake development observations to exercise manifest mechanics only.
        data=tuple(s.Day(d,148,(s.Opportunity(True,"ok",1+(i%3)*.03,.8+(i%3)*.03),)*2+
                      (s.Opportunity(False,"ok",-1+(i%3)*.03,-1.2+(i%3)*.03),)*3) for i,d in enumerate(dates))
        plan=s.planning(data,dates,integrity_ok=True)
        self.assertEqual(plan["status"],"READY_FREEZE")
        evid=dict(mapping_sha256="1"*64,cost_sha256="2"*64,clock_sha256="3"*64)
        p=m.holdout_payload(dev,env["sha256"],plan,end,pins(),K,cost_evidence=evid)
        self.assertGreaterEqual(p["dates"][0],"2027-02-04")
        self.assertEqual(len(p["dates"]),plan["D"])
        h=m.seal(p)
        self.assertEqual(m.validate_holdout(h,h["sha256"],env,env["sha256"],pins(),K)["dates"],p["dates"])
        bad=plan.copy();bad["D"]+=1
        with self.assertRaises(ValueError):m.holdout_payload(dev,env["sha256"],bad,end,pins(),K,cost_evidence=evid)
        with self.assertRaises(ValueError):m.holdout_payload(dev,env["sha256"],plan,end-1,pins(),K,cost_evidence=evid)
    def test_closure_predeclared_only(self):
        c=dict(date="2027-01-22",official_source="synthetic",document_sha256="a"*64,documented_us=ts(RD))
        self.assertEqual(m.calendar(date(2027,1,21),2,m.closure_days([c],ts(RD)+m.SEC)),["2027-01-21","2027-01-25"])
        c["documented_us"]=ts(date(2027,1,22))
        with self.assertRaises(ValueError):m.closure_days([c],ts(date(2027,1,23)))
    def test_real_clock_override_blocked(self):
        from edge001_f31_adapter import DB
        with self.assertRaises(ValueError):Snapshot(DB,fixture_asof=0)

if __name__=="__main__":unittest.main()
