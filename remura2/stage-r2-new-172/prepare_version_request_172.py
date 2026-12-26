#!/usr/bin/env python3
"""Print a verified JSON request body for the ID-based versions API. NO network."""
import base64, hashlib, json, pathlib, sys
HERE=pathlib.Path(__file__).resolve().parent
def sha(data): return hashlib.sha256(data).hexdigest()
def need(x,msg):
    if not x: raise ValueError(msg)
def prepare(bundle):
    manifest=json.loads((bundle/"release-manifest-172.json").read_bytes())
    raw=(bundle/"metadata-disabled.json").read_bytes()
    need(sha(raw)==manifest["metadata_sha256"],"metadata digest")
    m=json.loads(raw)
    version="256d647f-a672-4fac-adc0-947dda513cf4"
    names=["INGEST_TOKEN","MODE","PILOT_SYMBOL","PULL_TOKEN","SPOOL"]
    expected=[{"type":"inherit","name":name,"version_id":version} for name in names]+[
        {"type":"plain_text","name":"R2_COMBINED_CANARY_ENABLED","text":"0"}]
    need(manifest["state"]=="DISARMED_STAGING_ONLY" and manifest["active_version"]==version and m["bindings"]==expected,"disarmed-only metadata")
    need(m["main_module"]=="worker_integrated_172.mjs" and m["compatibility_date"]=="2026-12-17" and
         m["usage_model"]=="standard" and m["compatibility_flags"]==[],"runtime")
    need(set(m)=={"main_module","compatibility_date","compatibility_flags","usage_model","bindings","annotations"},"metadata keys")
    need(len(manifest["modules"])==11 and set(p.name for p in bundle.iterdir())==set(manifest["modules"])|{"metadata-disabled.json","release-manifest-172.json"},"module set")
    modules=[]
    for name,desc in sorted(manifest["modules"].items()):
        need(pathlib.PurePath(name).name==name and name.endswith(".mjs"),"module filename")
        data=(bundle/name).read_bytes()
        need(len(data)==desc["bytes"] and sha(data)==desc["module_sha256"],"module digest "+name)
        if name=="tradingview_science_v3_watchlist_131.mjs":
            need(sha(data)=="5eadf6fd67c4c949285a7696f955b8338b05f8d63b1174ce5e8ec329b0362fbd","v15 digest")
        modules.append({"name":name,"content_type":"application/javascript+module","content_base64":base64.b64encode(data).decode("ascii")})
    need(any(x["name"]==m["main_module"] for x in modules),"entrypoint")
    return {**m,"modules":modules}
if __name__=="__main__":
    print(json.dumps(prepare(HERE/"bundle"),separators=(",",":"),sort_keys=True))
