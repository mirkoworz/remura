"""R2-NEW.115 — isolated integration of B archive health publisher.
The preview CLI never writes live reports; the validated batch is shared
with the native runtime adapter.
"""
import argparse,copy,json,os,re,sqlite3,tempfile,time
from pathlib import Path
from collectors import ctrader_archive_period_catalog as c,ctrader_archive_global_reader as g
from collectors import ctrader_archive_reader as r
from engine import ctrader_archive_health as a,ctrader_health as legacy
from engine import ctrader_market_health as markets

VERSION="ctrader-health-publisher-preview-v1"
REPORTS={"depth":("ctrader-depth-health-v1.json",100000),
         "capacity":("remura-capacity-v1.json",200000),
         "market":("ctrader-market-health-v1.json",100000)}
MAX_CONFIG_REFS=1024
FAULT="archive_health_unavailable"

def private_path(root,value,*,directory=False):
    if type(value) is not str or len(value)>512:raise ValueError("config path")
    path=Path(value)
    if path.is_absolute() or ".." in path.parts or not path.parts or path.parts[0] not in ("private","backups"):
        raise ValueError("config path")
    full=root/path
    if full.resolve(strict=True)!=full or full.is_symlink():raise ValueError("config symlink")
    if not (full.is_dir() if directory else full.is_file()):raise ValueError("config file type")
    return full

def load_config(root,cfg):
    root=Path(root).resolve(strict=True)
    if type(cfg) is not dict or set(cfg)!={"version","active","staged","retained"} or cfg["version"]!=VERSION:
        raise ValueError("configuration schema")
    if any(type(cfg[k]) is not list for k in ("active","staged","retained")) or len(cfg["active"])>1 or len(cfg["staged"])+len(cfg["retained"])>MAX_CONFIG_REFS:
        raise ValueError("configuration limits")
    active=[]
    for item in cfg["active"]:
        if type(item) is not dict or set(item)!={"role","manifest","sha256","pack_folder"} or item["role"]!="extra" or not c.digest(item["sha256"]):
            raise ValueError("only extra catalog preview supported")
        cat=c.load(private_path(root,item["manifest"]),item["sha256"])
        if cat.kind!="spot":raise ValueError("catalog kind")
        active.append((cat,private_path(root,item["pack_folder"],directory=True),("extra",)))
    staged=[private_path(root,x) for x in cfg["staged"]]
    retained=[private_path(root,x) for x in cfg["retained"]]
    if len(set(staged+retained))!=len(staged)+len(retained):raise ValueError("duplicate configured path")
    # Read-only capacity preview: config is never an activation authorization.
    return a.inventory(root,active=active,staged=staged,retained=retained)

def read_report(path,cap):
    if path.is_symlink():raise ValueError("report symlink")
    with path.open("rb") as f:raw=f.read(cap+1)
    if len(raw)>cap:raise ValueError("report cap")
    data=json.loads(raw)
    if not isinstance(data,dict):raise ValueError("report mapping")
    return data

def projection_check(kind,report):
    """Match the inspected C projection contract, without importing C code."""
    def mapping(value):
        if not isinstance(value,dict):raise ValueError("projection mapping")
        return value
    def fields(obj,names):
        obj=mapping(obj)
        return {k:obj.get(k) for k in names.split()}
    if type(report["generated_us"]) is not int:raise ValueError("report time")
    if "flags" in report and (not isinstance(report["flags"],list) or any(type(x) is not str for x in report["flags"])):raise ValueError("report flags")
    if kind=="market":
        ms=mapping(report["markets"])
        if not 1<=len(ms)<=64:raise ValueError("market inventory")
        for symbol,row in ms.items():
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9._!-]{1,23}",symbol):raise ValueError("symbol")
            fields(row,"state committed_total sample_count sample_seconds events_per_second bid_updates ask_updates crossed_quotes timestamp_not_plausible sample_truncated")
            fields(row["age_seconds"],"ask bid event")
            if not isinstance(row["flags"],list) or any(type(x) is not str for x in row["flags"]):raise ValueError("market flags")
        fields(report["storage"],"extra_db_bytes extra_total_bytes extra_soft_cap_bytes")
        fields(report["growth"],"bytes_per_day_linear db_bytes_change elapsed_seconds")
        for sample in report["hourly_samples"][-25:]:fields(sample,"at_us db_bytes")
    elif kind=="depth":
        fields(report["depth"],"state count window_seconds events_per_second gaps_over_5s local_sequence_breaks truncated")
        if type(report["status_fresh"]) is not bool or type(report["snapshot_complete"]) is not bool:raise ValueError("depth status")
    elif kind=="capacity":
        for v in mapping(report["quota_reserved"]).values():fields(v,"reserved configured_cap ledger_cap cap_mismatch remaining")
        fields(report["cpu"],"load_average logical_count")
        fields(report["memory_bytes"],"MemTotal MemAvailable")
        fields(report["filesystem"],"used_bytes total_bytes available_bytes")
        fields(report["storage"],"main_db_bytes main_total_bytes main_soft_cap_bytes depth_db_bytes depth_total_bytes depth_soft_cap_bytes")
        fields(report["growth"],"elapsed_seconds main_db_bytes_change depth_db_bytes_change")
        for sample in report["hourly_samples"][-25:]:fields(sample,"at_us main_db_bytes depth_db_bytes")
    else:raise ValueError("projection kind")
    # Same serialization as legacy.write_atomic, including indentation/newline.
    size=len((json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    if size>REPORTS[kind][1]:raise ValueError("projection byte cap")
    return size

def invalidate(previous):
    """Keep observation time unchanged; never recertify stale samples.
    For absent/bad previous report, explicit unavailable (timestamp 0).
    """
    try:
        out=copy.deepcopy(previous)
        projection_check("market",out)
    except (ValueError,TypeError,KeyError,AttributeError):
        out={"version":markets.VERSION,"generated_us":0,"generated_at":None,
             "markets":{x:{"state":"unavailable","flags":[],"age_seconds":{}} for x in ("EURUSD",*markets.PRIORITY)},
             "storage":{},"hourly_samples":[],"growth":{},"flags":[]}
    out["archive_health_state"]="unavailable"
    out["flags"]=list(dict.fromkeys([*out.get("flags",[]),"market_review",FAULT]))
    for row in out["markets"].values():
        row["flags"]=list(dict.fromkeys([*row["flags"],FAULT]))
    # Explicit required market entries if older input incomplete.
    for name in markets.PRIORITY:
        out["markets"].setdefault(name,{"state":"unavailable","flags":[FAULT],"age_seconds":{}})
    try:projection_check("market",out)
    except (ValueError,TypeError,KeyError,AttributeError):
        if previous is None:raise
        return invalidate(None)
    return out

class PreviewWorkspace:
    """Only creates a private disposable output directory; cannot publish live."""
    def __init__(self,root):
        self.root=Path(root).resolve(strict=True)
        self.temp=tempfile.TemporaryDirectory(prefix="ctrader-health-publish-115-",dir=self.root/"private")
        self.output=Path(self.temp.name)
    def __enter__(self):return self
    def __exit__(self,*_):self.temp.cleanup()
    def old(self,kind):
        name,cap=REPORTS[kind]
        path=self.output/name
        if not path.exists():path=self.root/"private"/name
        try:return read_report(path,cap)
        except (OSError,ValueError,TypeError):return None
    def write(self,kind,result):
        projection_check(kind,result)
        legacy.write_atomic(self.output/REPORTS[kind][0],result)
        fd=os.open(self.output,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    def run(self,cfg,now,proc):
        return publish_batch(self.root,cfg,now,proc,self.old,self.write)

def publish_batch(root,cfg,now,proc,read_previous,write):
    previous={kind:read_previous(kind) for kind in REPORTS}
    try:
        inv=load_config(root,cfg)
        batch={kind:a.preview(kind,root,now,previous[kind],proc,inv) for kind in REPORTS}
        for kind,value in batch.items():
            value["archive_health_state"]="observed"
            projection_check(kind,value)
        # Market last, because planner uses it. No multi-file atomic claim.
        for kind,value in batch.items():write(kind,value)
        return {"status":"ok","reports":{kind:projection_check(kind,value) for kind,value in batch.items()},
                "baseline_reset":{kind:val["archive_growth_baseline_reset"] for kind,val in batch.items()}}
    except (OSError,ValueError,TypeError,KeyError,AttributeError,sqlite3.Error) as exc:
        write("market",invalidate(previous["market"]))
        return {"status":"unavailable","error_type":type(exc).__name__}

def rehearsal(root):
    root=Path(root).resolve(strict=True)
    cfg={"version":VERSION,"active":[],"staged":[],"retained":[]}
    for name,sha in g.LEGACY.values():
        path=root/"private"/name
        if r.sha_file(path)!=sha:raise ValueError("staged digest")
        cfg["staged"].append("private/"+name)
    proc=legacy.process()
    with PreviewWorkspace(root) as ws:
        first=ws.run(cfg,time.time_ns()//1000,proc)
        second=ws.run(cfg,time.time_ns()//1000,proc)
        if first["status"]!="ok" or second["status"]!="ok" or not all(first["baseline_reset"].values()) or any(second["baseline_reset"].values()):
            raise ValueError("publisher baseline")
        prior=ws.old("market")
        # Config failure on workspace only; verify freshness not advanced and
        # planner-facing per-market review flags all set.
        bad=ws.run({**cfg,"active":[{"role":"main"}]},time.time_ns()//1000,proc)
        failed=ws.old("market")
        if bad["status"]!="unavailable" or failed["generated_us"]!=prior["generated_us"] or not all(FAULT in failed["markets"][name]["flags"] for name in markets.PRIORITY):
            raise ValueError("failure admission")
        return {"version":VERSION,"first":first,"second":second,"invalid_config":bad,
                "fault_kept_observation_time":True,"all_extra_markets_flagged":True,
                "output_isolated":True,"live_activation":False}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True)
    print(json.dumps(rehearsal(p.parse_args().root),sort_keys=True),flush=True)
