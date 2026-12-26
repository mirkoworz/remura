#!/usr/bin/env python3
"""Build a deterministic, disarmed-only module bundle. No network or deploy."""
import argparse, hashlib, json, pathlib, re
HERE = pathlib.Path(__file__).resolve().parent
BASE = "tradingview_science_v3_watchlist_131.mjs"
VERSION = "256d647f-a672-4fac-adc0-947dda513cf4"
LATEST = "99555eb8-3869-42a8-ae52-7a0f6466c6e"
WORKER_ID = "f2d6bc6567484e1cbc46df6fe69fb839"
NAMES = ["INGEST_TOKEN","MODE","PILOT_SYMBOL","PULL_TOKEN","SPOOL"]
def sha(data): return hashlib.sha256(data).hexdigest()
def json_bytes(doc): return (json.dumps(doc, indent=2, sort_keys=True)+"\n").encode()
def build(root, baseline, out):
    lock = json.loads((HERE/"source-lock-172.json").read_text())
    sources = {}
    for rel, expected in lock.items():
        path = baseline if rel == BASE else HERE/"worker_integrated_172.mjs" if rel.startswith("stage-r2-new-172/") else root/rel
        data = path.read_bytes()
        if sha(data) != expected: raise ValueError(f"source digest mismatch: {rel}")
        name = pathlib.PurePosixPath(rel).name
        if name in sources: raise ValueError(f"duplicate module basename: {name}")
        sources[name] = (rel, data)
    if lock[BASE] != "5eadf6fd67c4c949285a7696f955b8338b05f8d63b1174ce5e8ec329b0362fbd": raise ValueError("not v15")
    packages = {}
    for name,(rel,data) in sources.items():
        def flat(m):
            name = pathlib.PurePosixPath(m.group(2)).name
            if name not in sources: raise ValueError(f"unlisted import: {name}")
            return m.group(1)+"./"+name+m.group(3)
        normalized = re.sub(r'(from\s+")((?:\.\.?/)[^"]+\.mjs)(")',flat,data.decode()).encode()
        packages[name]=normalized
    if packages[BASE] != sources[BASE][1]: raise ValueError("production mutated")
    metadata={"main_module":"worker_integrated_172.mjs","compatibility_date":"2026-12-17",
       "compatibility_flags":[],"usage_model":"standard",
       "bindings":[{"type":"inherit","name":name,"version_id":VERSION} for name in NAMES]+[
          {"type":"plain_text","name":"R2_COMBINED_CANARY_ENABLED","text":"0"}],
       "annotations":{"workers/message":"R2-NEW.172 disarmed integration candidate"}}
    # This explicit version inheritance requires the ID-based Workers version API,
    # never the legacy scripts endpoint (which accepts only latest).
    manifest={"schema":"remura.worker.stage.172","state":"DISARMED_STAGING_ONLY",
       "worker_name":"remura2-science-v3-production","worker_id":WORKER_ID,
       "upload_endpoint":"/accounts/{account_id}/workers/workers/"+WORKER_ID+"/versions",
       "active_version":VERSION,"observed_latest_version":LATEST,
       "rollback_version":VERSION,"primary_d1_id":"4fd9b2bd-299b-4ce3-92aa-00b920100727",
       "main_module":metadata["main_module"],"metadata_sha256":sha(json_bytes(metadata)),
       "modules":{name:{"source":rel,"source_sha256":sha(data),"module_sha256":sha(packages[name]),
                       "bytes":len(packages[name])} for name,(rel,data) in sources.items()}}
    result={**packages,"metadata-disabled.json":json_bytes(metadata),"release-manifest-172.json":json_bytes(manifest)}
    out.mkdir(parents=True,exist_ok=True)
    for name,data in result.items():
        path=out/name
        if path.exists() and path.read_bytes()!=data: raise ValueError(f"refuse overwrite different artifact: {path}")
        path.write_bytes(data)
    if {p.name for p in out.iterdir()}!=set(result):raise ValueError("unexpected bundle files")
    print(json.dumps({"modules":len(packages),"bytes":sum(map(len,packages.values())),"baseline_sha256":sha(packages[BASE]),"state":manifest["state"]}))
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=pathlib.Path,default=HERE.parent)
    p.add_argument("--baseline",type=pathlib.Path)
    p.add_argument("--out",type=pathlib.Path,default=HERE/"bundle")
    a=p.parse_args();build(a.root,a.baseline or a.root/BASE,a.out)
