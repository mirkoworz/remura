"""R2-NEW.040: bounded live synthetic LAB HTTPS acceptance probe. No real data."""
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import time
import urllib.error
import urllib.request
from contextlib import closing
from pathlib import Path
from collectors import tradingview_science_v3 as v
from collectors import tradingview_science_v3_lab_pull as bridge

ROOT=Path("/srv/remura2")
def probe():
    # Read secrets locally; never emit them or HTTP headers.
    path=ROOT/"config/tv-v3-lab-credentials.json"
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"r",encoding="utf-8") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1:raise PermissionError("private credentials")
        credentials=json.loads(f.read(4096))
    if any(not isinstance(credentials.get(k),str) or not re.fullmatch(r"[a-f0-9]{64}",credentials[k]) for k in ("ingest","pull")) or credentials["ingest"]==credentials["pull"]:
        raise ValueError("credential format")
    sys.path.insert(0,str(ROOT/"tests"))
    from test_tradingview_science_v3 import fixture,raw
    x=fixture("LAB:EURUSD")
    x["configuration"]["lab_probe"]="R2-NEW.040-HTTPS"
    body=raw(x);v.validate(body);sha=hashlib.sha256(body).hexdigest()
    a=v.Archive(ROOT/"data/tv-v3-lab-https-040-synthetic.sqlite",synthetic=True)
    t=bridge.LabTransport(credentials["pull"])
    opener=urllib.request.build_opener(bridge.NoRedirect(),urllib.request.ProxyHandler({}))
    result={"version":"R2-NEW.040","synthetic":True,"sha256":sha,"raw_bytes":len(body),"requests":[]}
    def send(path,token,data,expected,extra=None):
        headers={"Authorization":"Bearer "+token,"Content-Type":"application/json","Accept":"application/json","User-Agent":"REMURA-Science-v3-LAB/1.0"}
        if extra:headers.update(extra)
        req=urllib.request.Request(bridge.BASE+path,data=data,headers=headers)
        start=time.monotonic()
        try:
            with opener.open(req,timeout=10) as r:
                status=r.status;payload=json.loads(r.read(16384))
        except urllib.error.HTTPError as e:
            status=e.code
            try:payload=json.loads(e.read(16384))
            except (ValueError,UnicodeError):payload={}
        result["requests"].append({"route":path,"http":status,"status":payload.get("status"),"elapsed_ms":round((time.monotonic()-start)*1000,1)})
        if status!=expected:raise RuntimeError("unexpected HTTP status")
        return payload
    try:
        # Distinct credentials and synthetic-cohort restriction.
        assert t.pull()=={"mode":"SYNTHETIC_LAB","packets":[]}
        result["initial_empty"]=True
        send("/v3/lab/ingest",credentials["pull"],body,401,{"X-REMURA-LAB":"synthetic"})
        send("/v3/lab/ingest",credentials["ingest"],body,401)
        real=raw(fixture("FX:EURUSD"))
        send("/v3/lab/ingest",credentials["ingest"],real,400,{"X-REMURA-LAB":"synthetic"})
        p=send("/v3/lab/ingest",credentials["ingest"],body,201,{"X-REMURA-LAB":"synthetic"})
        assert p["sha"]==sha
        p=send("/v3/lab/ingest",credentials["ingest"],body,200,{"X-REMURA-LAB":"synthetic"})
        assert p["sha"]==sha and p["status"]=="duplicate"
        # Deliberately simulate a lost ACK without deleting the remote copy.
        class LostAck:
            def pull(self):return t.pull()
            def ack(self,digests):raise OSError("synthetic lost ACK")
        try:
            bridge.sync_once(a,LostAck())
        except OSError as e:
            if str(e)!="synthetic lost ACK":raise
            result["lost_ack_simulated"]=True
        else:raise AssertionError("expected simulated ACK failure")
        assert len(t.pull()["packets"])==1
        result["retry"]=bridge.sync_once(a,t)
        assert result["retry"]["results"]==["duplicate"] and result["retry"]["acknowledged"]==1
        assert t.pull()=={"mode":"SYNTHETIC_LAB","packets":[]}
        with closing(a.connect()) as c:
            r=c.execute("SELECT compressed,raw_bytes,sha256,received_us FROM packets").fetchall()
            assert len(r)==1 and v.restore(*r[0][:3])==body
            assert c.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        result.update({"restored_exact":True,"compressed_bytes":len(r[0][0]),"archive_rows":1,"queue_empty":True,"integrity":"ok","success":True})
    except Exception as e:
        result.update({"success":False,"error_type":type(e).__name__})
        if isinstance(e,urllib.error.HTTPError):
            result['http_error_code']=e.code
        # Deliberately omit exception messages, which could contain sensitive data.
    print(json.dumps(result))
    return 0 if result["success"] else 1
if __name__=="__main__":sys.exit(probe())
