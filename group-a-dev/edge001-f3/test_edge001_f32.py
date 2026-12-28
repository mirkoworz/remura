"""F3.2 synthetic recovery/chronology/publisher tests. No real network/ledger."""
import tempfile,unittest,copy,json
from pathlib import Path
from datetime import datetime,date,time as dtime,timedelta
from edge001_f32_monitor import *
import edge001_f31_manifest as m

PINS={"fixture":"a"*64}
K="f32-test-cohort"
D=date(2027,1,20)
def ts(d,h=12,mi=0):return int(datetime.combine(d,dtime(h,mi),m.TZ).timestamp()*m.SEC)

class Clock:
    def __init__(self):self.t=ts(D,18)
    def __call__(self):return self.t

class FakeSnapshot:
    def __init__(self,clock,ready):
        self.asof=clock();self.pin=PINS;self.ready=ready
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def first_readiness(self):
        if self.ready=="deadline":return {"status":"HOLD_WARMUP","first":None}
        if not self.ready:return {"status":"WARMUP","first":None,"checked":15,"max_reference_dates":6}
        cl=ts(D,10,5)
        return {"status":"READY","first":dict(day=D.isoformat(),close_us=cl,ack_us=cl+3*m.SEC)}
    def progress(self,env,ex):
        p=m.validate_dev(env,ex,PINS,K)
        n=sum(m.day(x)<m.local(self.asof).date() for x in p["dates"])
        return dict(kind="development",calendar_days=20,mature_days=n,remaining_days=20-n,
                    counts={},matured_coverage=None,days=[],outcome_payload_read=False)

class FakePublisher:
    def __init__(self,clock):
        self.clock=clock;self.calls=0;self.pushes=0;self.data=None;self.mode="ok"
    def configured(self):return self.mode!="no_key"
    def publish(self,e,limit):
        self.calls+=1
        data=bytes_json(e)
        if self.mode in ("no_key","pending"):raise Pending("synthetic transport")
        if self.mode=="conflict":raise Conflict("different remote")
        if self.data is None:self.data=data;self.pushes+=1
        elif self.data!=data:raise Conflict("different bytes")
        if self.mode=="crash_after_push":raise Pending("synthetic lost receipt")
        t=self.clock()
        return dict(manifest_sha256=e["sha256"],file_sha256=sha_bytes(data),branch=BRANCH,path=GIT_PATH,
                    commit_sha="c"*40,blob_sha=git_blob(data),observed_us=t,
                    server_date_us=t+(300*m.SEC if self.mode=="skew" else 0))

class TestMonitor(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)/"state";self.clock=Clock();self.ready=False
        self.pub=FakePublisher(self.clock)
    def tearDown(self):self.tmp.cleanup()
    def monitor(self):
        return Monitor(self.root,clock=self.clock,snapshot=lambda **kwargs:FakeSnapshot(self.clock,self.ready),
                       publisher=self.pub,expected_pins=PINS,cohort=K)
    def run_monitor(self):return self.monitor().run()
    def test_warmup_no_publication(self):
        r=self.run_monitor()
        self.assertEqual(r["status"],"WARMUP");self.assertEqual(self.pub.calls,0)
        self.assertFalse((self.root/"development-manifest.json").exists())
    def test_success_and_idempotence(self):
        self.ready=True;r=self.run_monitor()
        self.assertEqual(r["status"],"FROZEN");self.assertEqual(r["development_start"],"2027-01-21")
        self.assertEqual(self.pub.calls,1);self.assertEqual(self.pub.pushes,1)
        self.clock.t+=m.SEC
        r=self.run_monitor();self.assertEqual(r["status"],"FROZEN");self.assertEqual(self.pub.calls,1)
        self.assertEqual(r["progress"]["mature_days"],0)
    def test_pending_retry_exact_bytes(self):
        self.ready=True;self.pub.mode="no_key"
        r=self.run_monitor();self.assertEqual(r["status"],"READY_LOCAL_PENDING_GIT")
        a=read_bytes(self.root/"development-manifest.json")
        self.clock.t+=60*m.SEC;self.pub.mode="ok"
        r=self.run_monitor();self.assertEqual(r["status"],"FROZEN")
        self.assertEqual(read_bytes(self.root/"development-manifest.json"),a);self.assertEqual(self.pub.data,a)
    def test_crash_after_push_recovers(self):
        self.ready=True;self.pub.mode="crash_after_push"
        self.assertEqual(self.run_monitor()["status"],"READY_LOCAL_PENDING_GIT")
        self.assertEqual(self.pub.pushes,1);self.assertFalse((self.root/"github-receipt.json").exists())
        self.clock.t+=m.SEC;self.pub.mode="ok"
        self.assertEqual(self.run_monitor()["status"],"FROZEN");self.assertEqual(self.pub.pushes,1)
    def test_crash_after_local_manifest(self):
        self.ready=True;self.root.mkdir(mode=0o700)
        sn=FakeSnapshot(self.clock,True)
        e=m.seal(m.dev_payload(sn.first_readiness()["first"],self.clock(),PINS,K))
        atomic_json(self.root/"development-manifest.json",e,immutable=True)
        self.clock.t+=m.SEC
        self.assertEqual(self.run_monitor()["status"],"FROZEN")
        self.assertEqual(read_json(self.root/"development-manifest.json"),e)
    def test_late_no_new_manifest(self):
        self.ready=True;self.clock.t=ts(D+timedelta(days=1),0)
        self.assertEqual(self.run_monitor()["status"],"HOLD_FREEZE_LATE")
        self.assertFalse((self.root/"development-manifest.json").exists());self.assertEqual(self.pub.calls,0)
    def test_pending_expiration(self):
        self.ready=True;self.pub.mode="pending"
        self.assertEqual(self.run_monitor()["status"],"READY_LOCAL_PENDING_GIT")
        self.clock.t=ts(D+timedelta(days=1),0);self.pub.mode="ok"
        self.assertEqual(self.run_monitor()["status"],"HOLD_FREEZE_LATE");self.assertEqual(self.pub.calls,1)
        self.assertEqual(self.run_monitor()["status"],"HOLD_FREEZE_LATE")
    def test_conflict(self):
        self.ready=True;self.pub.mode="conflict"
        self.assertEqual(self.run_monitor()["status"],"HOLD_INTEGRITY")
    def test_clock_skew(self):
        self.ready=True;self.pub.mode="skew"
        self.assertEqual(self.run_monitor()["status"],"HOLD_INTEGRITY")
    def test_local_clock_regression(self):
        self.assertEqual(self.run_monitor()["status"],"WARMUP")
        self.clock.t-=m.SEC
        self.assertEqual(self.run_monitor()["status"],"HOLD_CLOCK")
    def test_tampered_manifest_resealed(self):
        self.ready=True;self.pub.mode="pending"
        self.run_monitor();e=read_json(self.root/"development-manifest.json")
        e["payload"]["issued_us"]-=m.SEC;e=m.seal(e["payload"])
        atomic_json(self.root/"development-manifest.json",e)
        self.clock.t+=m.SEC;self.pub.mode="ok"
        self.assertEqual(self.run_monitor()["status"],"HOLD_INTEGRITY")
        self.assertEqual(self.pub.calls,1)
    def test_warmup_deadline(self):
        self.ready="deadline";self.assertEqual(self.run_monitor()["status"],"HOLD_WARMUP")
    def test_mature_no_outcomes(self):
        self.ready=True;self.run_monitor()
        e=read_json(self.root/"development-manifest.json")
        self.clock.t=m.midnight(m.day(e["payload"]["dates"][-1])+timedelta(days=1))
        r=self.run_monitor();self.assertEqual(r["status"],"DEVELOPMENT_MATURE")
        self.assertFalse(r["real_returns_calculated"]);self.assertEqual(self.pub.calls,1)
    def test_immutable_file(self):
        self.root.mkdir(mode=0o700);p=self.root/"x.json"
        atomic_json(p,{"a":1},immutable=True)
        atomic_json(p,{"a":1},immutable=True)
        with self.assertRaises(Conflict):atomic_json(p,{"a":2},immutable=True)
        self.assertEqual(read_json(p),{"a":1})
    def test_remote_receipt_tampering(self):
        self.ready=True;self.run_monitor();p=self.root/"github-receipt.json"
        r=read_json(p);r["blob_sha"]="a"*40;atomic_json(p,r)
        self.clock.t+=m.SEC
        self.assertEqual(self.run_monitor()["status"],"HOLD_INTEGRITY")

class FakeGit(GitPublisher):
    def __init__(self,root,clock,data):
        super().__init__(root,clock);self.data=data;self.calls=[];self.bad=False
    def api(self,suffix,params):
        self.calls.append((suffix,params))
        if suffix=="/commits":return [{"sha":"b"*40}],self.clock(),self.clock()
        data=self.data if not self.bad else b"other"
        return dict(path=GIT_PATH,type="file",encoding="base64",size=len(data),
                    content=base64.b64encode(data).decode(),sha=git_blob(data)),self.clock(),self.clock()

class TestRemote(unittest.TestCase):
    def test_readback_exact(self):
        clock=Clock();e={"sha256":"d"*64,"payload":{"synthetic":1}}
        g=FakeGit(Path("/tmp"),clock,bytes_json(e))
        r=g.verify_remote(e,bytes_json(e),clock()+m.SEC)
        self.assertEqual(r["commit_sha"],"b"*40);self.assertEqual(len(g.calls),4)
        self.assertEqual(g.calls[2][1]["ref"],"b"*40)
    def test_existing_diff_conflict(self):
        clock=Clock();e={"sha256":"d"*64,"payload":{"synthetic":1}}
        g=FakeGit(Path("/tmp"),clock,bytes_json(e));g.bad=True
        with self.assertRaises(Conflict):g.verify_remote(e,bytes_json(e),clock()+m.SEC)
    def test_late_readback(self):
        clock=Clock();e={"sha256":"d"*64,"payload":{"synthetic":1}}
        g=FakeGit(Path("/tmp"),clock,bytes_json(e))
        with self.assertRaises(Late):g.verify_remote(e,bytes_json(e),clock())

class TestTransport(unittest.TestCase):
    def test_staged_blob_mismatch_no_push(self):
        class T(GitPublisher):
            def __init__(self,root,clock):
                super().__init__(root,clock);self.calls=[]
                self.key.write_text("synthetic-not-a-key");self.key.chmod(0o600)
                self.hostfile.write_text("synthetic")
            def verify_remote(self,env,data,limit):return None
            def _git(self,args,cwd=None,limit=None):
                self.calls.append(args[0])
                if args[0]=="clone":Path(args[-1]).mkdir()
                if args[0]=="rev-parse":return b"0"*40+b"\\n"
                return b""
        with tempfile.TemporaryDirectory() as td:
            clock=Clock();p=T(Path(td),clock)
            with self.assertRaisesRegex(Conflict,"staged Git blob"):p.publish({"sha256":"d"*64,"payload":{}},clock()+60*m.SEC)
            self.assertNotIn("push",p.calls)
            self.assertNotIn("-c",p.calls)
    def test_checkout_path_escape_no_write(self):
        class T(GitPublisher):
            def __init__(self,root,clock,outside):
                super().__init__(root,clock);self.outside=outside
                self.key.write_text("synthetic");self.key.chmod(0o600);self.hostfile.write_text("synthetic")
            def verify_remote(self,env,data,limit):return None
            def _git(self,args,cwd=None,limit=None):
                if args[0]=="clone":
                    p=Path(args[-1]);p.mkdir()
                    (p/"group-a-dev").symlink_to(self.outside,target_is_directory=True)
                return b""
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);outside=root/"outside";outside.mkdir()
            clock=Clock();p=T(root,clock,outside)
            with self.assertRaisesRegex(Conflict,"escapes checkout"):p.publish({"sha256":"d"*64,"payload":{}},clock()+60*m.SEC)
            self.assertFalse((outside/"edge001-f3").exists())

if __name__=="__main__":unittest.main()
