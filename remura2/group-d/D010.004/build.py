"""Generate a strictly RC3.6-only, DISARMED overlay of pinned B sources.
No network, no deployment, no database access or runtime configuration.
Usage: python build.py <B clone>/remura2 <new empty output directory>
"""
import argparse, hashlib, json
from pathlib import Path
HERE=Path(__file__).resolve().parent
RELEASE="1.0.0-rc3.6"
ORIGINAL_MODE="XAG_RC36_CANARY_D010004"
DELAYED_MODE="XAG_DELAYED_RC36_D010004"
J="stage-r2-new-172/bundle/"
def sha(b): return hashlib.sha256(b).hexdigest()
def replace(s,a,b,n=1):
    if s.count(a)!=n: raise ValueError(f"patch context count {s.count(a)} expected {n}: {a!r}")
    return s.replace(a,b)
def build(source,out):
    pins=json.loads((HERE/"source-lock.json").read_text())
    inputs={}
    for path,info in pins["files"].items():
        b=(source/path).read_bytes()
        if sha(b)!=info["sha256"]: raise ValueError("source changed: "+path)
        inputs[path]=b.decode("utf-8")
    if out.exists():raise ValueError("output must not exist")
    manifest=json.loads(inputs[J+"release-manifest-172.json"])
    for f,info in manifest["modules"].items():
        b=inputs[J+f].encode()
        if (len(b),sha(b))!=(info["bytes"],info["module_sha256"]):raise ValueError("bundle pin "+f)
    if sha(inputs[J+"metadata-disabled.json"].encode())!=manifest["metadata_sha256"]:raise ValueError("metadata pin")
    files={}
    for f in manifest["modules"]:
        s=inputs[J+f]
        if f=="codec_edge_validator_159.mjs":
            s=replace(s,"1.0.0-rc3.5",RELEASE)
        if f in ("original_edge_170.mjs","worker_integrated_172.mjs"):
            s=replace(s,"XAG_RC35_CANARY_159",ORIGINAL_MODE)
        if f=="original_edge_170.mjs":
            # Consumer .164 necessarily rejects source-before-close and cannot
            # ACK a source at/after drain expiry. Prevent impossible FIFO heads.
            # Do NOT impose source<=edge receipt: cross-clock skew is unverified.
            s=replace(s,"&&now>=v.close_ms&&now-v.close_ms<=120000;",
                      "&&now>=v.close_ms&&now-v.close_ms<=120000&&(v.sent_ms===null||(v.sent_ms>=v.close_ms&&v.sent_ms<w.until+GRACE));")
        if f in ("delayed_validator_168.mjs","worker_integrated_172.mjs"):
            s=replace(s,"XAG_DELAYED_CANARY_168",DELAYED_MODE)
        if f in ("combined_meter_170.mjs","original_edge_170.mjs","delayed_edge_170.mjs"):
            # Every admission, completion and emergency halt must target the
            # matching release. No old-schema fallback, new table or extra SQL.
            s=replace(s,"WHERE slot=1 AND lo=? AND hi=?","WHERE slot_rc36=1 AND release='"+RELEASE+"' AND lo=? AND hi=?",3 if f=="combined_meter_170.mjs" else 2)
        files["edge/"+f]=s
    meta=json.loads(inputs[J+"metadata-disabled.json"])
    if [b for b in meta["bindings"] if b["name"]=="R2_COMBINED_CANARY_ENABLED"][0]["text"]!="0":raise ValueError("not disarmed")
    meta["annotations"]["workers/message"]="D010.004 RC3.6 candidate DISARMED — NOT FOR UPLOAD"
    files["edge/metadata-disabled.json"]=json.dumps(meta,indent=2,sort_keys=True)+"\n"
    sql=inputs["stage-r2-new-170/combined_queue_170.sql"]
    sql=replace(sql,"slot INTEGER PRIMARY KEY CHECK(slot=1),","slot_rc36 INTEGER PRIMARY KEY CHECK(slot_rc36=1),\n  release TEXT NOT NULL CHECK(release='"+RELEASE+"'),")
    files["edge/combined_queue_170.sql"]=sql
    for p in ("stage-r2-new-158/semantics_158.py","stage-r2-new-158/codec_transport_158.py","stage-r2-new-164/consumer_164.py","stage-r2-new-168/unified_consumer_168.py","stage-r2-new-166/delayed_166.py","stage-r2-new-170/tv_combined_canary_170.py","stage-r2-new-156/footprint_codec_156.py","stage-r2-new-163/reconcile_163.py"):
        f=Path(p).name;s=inputs[p]
        if f=="semantics_158.py":
            s=replace(s,'VERSION="1.0.0-rc3.5"','VERSION="'+RELEASE+'"')
        if f=="codec_transport_158.py":
            s=replace(s,"sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'stage-r2-new-156'))",
                      "# D010.004: siblings are the pinned overlay; no fallback to an old stage.")
        if f=="consumer_164.py":
            s=replace(s,"from codec_transport_158 import verify, old, wire_sha","from codec_transport_158 import verify, old, wire_sha, VERSION as WIRE_RELEASE")
            s=replace(s,'for stage in ("158", "163"):\n    sys.path.insert(0, str(ROOT / ("stage-r2-new-" + stage)))\n',"")
            s=replace(s,'TAG = "R2-NEW.164/codec1/immutable"','TAG = "D010.004/rc3.6/codec1/immutable"')
            s=replace(s,"XAG_RC35_CANARY_159",ORIGINAL_MODE)
            s=replace(s,"1.0.0-rc3.5",RELEASE)
            s=replace(s,'BATCH, CAP, FLOOR, GRACE =','if WIRE_RELEASE != RELEASE: raise RuntimeError("D010.004 wire release mismatch")\nBATCH, CAP, FLOOR, GRACE =')
        if f=="delayed_166.py":
            s=replace(s,'sys.path.insert(0,str(ROOT/"stage-r2-new-164"))\n',"")
        if f=="unified_consumer_168.py":
            s=replace(s,'for stage in ("164","166"):\n    sys.path.insert(0,str(ROOT/("stage-r2-new-"+stage)))\n',"")
            s=replace(s,"XAG_DELAYED_CANARY_168",DELAYED_MODE)
            s=replace(s,'ROOT_168=C.PRIVATE/', 'if C.RELEASE!="'+RELEASE+'" or D.C is not C: raise RuntimeError("D010.004 consumer release mismatch")\nROOT_168=C.PRIVATE/')
        if f=="tv_combined_canary_170.py":
            s=replace(s,'LANES=("original","delayed")','LANES=("original","delayed")\nRELEASE="'+RELEASE+'"')
            s=replace(s,'set(cfg)=={"armed","from_ms","until_ms","normal_session_evidence",','set(cfg)=={"release","armed","from_ms","until_ms","normal_session_evidence",')
            s=replace(s,'and type(cfg["armed"]) is bool','and type(cfg["armed"]) is bool and cfg["release"]==RELEASE')
            s=replace(s,'scope(id INTEGER PRIMARY KEY CHECK(id=1),lo INTEGER','scope(id INTEGER PRIMARY KEY CHECK(id=1),release TEXT NOT NULL CHECK(release=\''+RELEASE+'\'),lo INTEGER')
            s=replace(s,'INSERT INTO scope VALUES(1,?,?,-1,\'delayed\')",(lo,hi)','INSERT INTO scope VALUES(1,?,?,?,-1,\'delayed\')",(RELEASE,lo,hi)')
            s=replace(s,'SELECT lo,hi,last_slot,last_lane FROM scope WHERE id=1','SELECT lo,hi,last_slot,last_lane FROM scope WHERE id=1 AND release=\''+RELEASE+'\'',2)
            s=replace(s,'sys.path.insert(0,"/srv/remura2/stage-r2-new-168")','sys.path.insert(0,str(Path(__file__).resolve().parent))')
            s=replace(s,'import unified_consumer_168 as u\n    return u','import unified_consumer_168 as u\n    need(u.C.RELEASE==RELEASE and u.C.MODE=="'+ORIGINAL_MODE+'" and u.MODE=="'+DELAYED_MODE+'" and Path(u.__file__).resolve().parent==Path(__file__).resolve().parent,"consumer_release_mismatch")\n    return u')
        files["python/"+f]=s
    # Test-only pinned old dependencies, not an installation of collectors.
    for p in ("collectors/tradingview_science_v3_dual_146.py","collectors/tv_watchlist_131.py"):
        files["test-deps/"+p]=inputs[p]
    files["test-deps/collectors/__init__.py"]=""
    files["BUILD-MANIFEST.json"]=json.dumps({"state":"OFFLINE_ONLY_NOT_FOR_UPLOAD","release":RELEASE,
       "source_commit":pins["b_commit"],"files":{k:sha(v.encode()) for k,v in sorted(files.items())}},sort_keys=True,indent=2)+"\n"
    for p,s in files.items():
        dest=out/p;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(s.encode())
    print(f"generated {len(files)} files, {sum(len(s.encode()) for s in files.values())} bytes; {len(inputs)} source pins")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("source",type=Path);p.add_argument("out",type=Path)
    a=p.parse_args();build(a.source,a.out)
