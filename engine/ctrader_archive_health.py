"""R2-NEW.114 — archive-aware B health/capacity preview; no runtime activation.
Only explicit archive/retention references, no automatic discovery of active catalog.
"""
import argparse,hashlib,json,os,stat,time
from pathlib import Path
from collectors import ctrader_archive_global_reader as g,ctrader_archive_period_catalog as c
from collectors import ctrader_archive_reader as r
from engine import ctrader_market_health as markets,ctrader_depth_health as depth,remura_capacity as capacity

VERSION="ctrader-storage-accounting-v1"
MAX_FILES=30000
CATEGORIES=("hot","catalogued","staged","retained","project_backups")

def inventory(root,*,active=(),staged=(),retained=()):
    """active entries=(validated Catalog, pack folder, active role tuple).
    Trusted operator configuration only; retained files explicitly declared.
    Physical file accounting, not an integrity audit or complete filesystem usage.
    """
    root=Path(root).resolve(strict=True)
    active,staged,retained=tuple(active),tuple(staged),tuple(retained)
    totals={k:{"files":0,"apparent_bytes":0,"allocated_bytes":0} for k in CATEGORIES}
    seen={};aliases=0;skips=0;visited=0
    epoch={};cutoffs={}
    def add(path,category,*,optional=False):
        nonlocal aliases,visited
        path=Path(path)
        visited+=1
        if visited>MAX_FILES:raise ValueError("inventory file cap")
        try:s=path.lstat()
        except FileNotFoundError:
            if optional:return None
            raise
        if not stat.S_ISREG(s.st_mode) or path.resolve(strict=True)!=path.absolute() or not path.is_relative_to(root):
            raise ValueError("unsafe inventory path")
        key=(s.st_dev,s.st_ino)
        if key in seen:
            aliases+=1
        else:
            seen[key]=category;v=totals[category];v["files"]+=1
            v["apparent_bytes"]+=s.st_size;v["allocated_bytes"]+=s.st_blocks*512
        return s
    for role in r.ROLES:
        p=root/r.spec(role)[1]
        s=add(p,"hot")
        epoch[role]={"device":s.st_dev,"inode":s.st_ino,"manifest_sha":None}
        cutoffs[role]=None
        for suffix in ("-wal","-shm","-journal"):add(Path(str(p)+suffix),"hot",optional=True)
    for cat,folder,roles in active:
        if not roles or not set(roles)<=set(c.roles(cat.kind)):raise ValueError("active roles")
        for role in roles:
            if epoch[role]["manifest_sha"] is not None:raise ValueError("duplicate active role")
            epoch[role]["manifest_sha"]=cat.sha256;cutoffs[role]=cat.ends[-1]
        for period in cat.periods:
            for ref in period.packs:
                path=Path(folder)/ref.name
                # Capacity polling is size-only: audit SHA in existing archive reader.
                s=add(path,"catalogued")
                if s.st_size!=ref.size:raise ValueError("catalog pack size")
    for path in staged:add(path,"staged")
    for path in retained:add(path,"retained")
    backup=root/"backups"
    if backup.exists():
        if backup.is_symlink():raise ValueError("backup symlink")
        def fail(exc):raise exc
        for folder,dirs,files in os.walk(backup,followlinks=False,onerror=fail):
            dirs[:]=sorted(dirs)
            for name in list(dirs):
                visited+=1
                if visited>MAX_FILES:raise ValueError("inventory file cap")
                if (Path(folder)/name).is_symlink():dirs.remove(name);skips+=1
            for name in sorted(files):
                p=Path(folder)/name
                if p.is_symlink():skips+=1;continue
                add(p,"project_backups")
    scope=hashlib.sha256(json.dumps({"active":sorted((cat.sha256,sorted(roles)) for cat,_,roles in active),
        "staged":sorted(str(Path(x).relative_to(root)) for x in staged),
        "retained":sorted(str(Path(x).relative_to(root)) for x in retained)},sort_keys=True).encode()).hexdigest()
    return {"version":VERSION,"scope_sha256":scope,"categories":totals,"epoch":epoch,"cold_cutoffs_us":cutoffs,
            "unique_apparent_bytes":sum(x["apparent_bytes"] for x in totals.values()),
            "unique_allocated_bytes":sum(x["allocated_bytes"] for x in totals.values()),
            "hardlink_aliases":aliases,"backup_symlinks_skipped":skips,
            "retained_inventory":"explicit references only","catalog_integrity_audited":False,
            "note":"Unique inodes, apparent size and allocated blocks estimate; project backups include other sources. Excludes unlisted files, directory blocks and filesystem overhead; not billing or live savings."}

def previous_for(previous,inv,roles):
    """First adoption or any affected inode/catalog change resets baseline."""
    key={role:inv["epoch"][role] for role in roles}
    if not isinstance(previous,dict) or previous.get("archive_epoch")!=key:
        return None,key,True
    return previous,key,False

def usage_delta(now,previous,inv):
    if not isinstance(previous,dict):return None
    old=previous.get("archive_storage")
    at=previous.get("generated_us")
    if (not isinstance(old,dict) or old.get("version")!=VERSION or old.get("scope_sha256")!=inv["scope_sha256"]
            or type(at) is not int or not 0<now-at<=24*capacity.HOUR):return None
    if type(old.get("unique_allocated_bytes")) is not int:return None
    return {"elapsed_seconds":(now-at)/1e6,
            "allocated_bytes_change":inv["unique_allocated_bytes"]-old["unique_allocated_bytes"],
            "note":"Observed accounted file allocation change including backups; not data growth forecast."}

def preview(kind,root,now,previous,proc,inv):
    """Call existing read-only report, preserve schema/version/flags.
    Growth is reset only for relevant affected DB generation.
    """
    mapping={"market":(markets.report,("extra",)),"depth":(depth.report,("depth",)),
             "capacity":(capacity.report,("main","depth"))}
    if kind not in mapping:raise ValueError("report kind")
    fn,roles=mapping[kind]
    old,key,reset=previous_for(previous,inv,roles)
    result=fn(root,now,old,proc)
    # Detect inode changes during query: do not certify a mixed snapshot.
    for role in r.ROLES:
        path=Path(root)/r.spec(role)[1];s=path.stat()
        if (s.st_dev,s.st_ino)!=(inv["epoch"][role]["device"],inv["epoch"][role]["inode"]):
            raise ValueError("database replaced during preview")
    # Desk projection calls .get on growth; represent unknown baseline as
    # an object of null values, not zero or a misleading rate.
    if kind=="market" and result["growth"] is None:
        result["growth"]={k:None for k in ("elapsed_seconds","db_bytes_change","bytes_per_day_linear")}
    elif kind=="capacity" and result["growth"] is None:
        result["growth"]={k:None for k in ("elapsed_seconds","main_db_bytes_change","depth_db_bytes_change",
            "main_db_bytes_per_day_linear","depth_db_bytes_per_day_linear")}
    result["archive_epoch"]=key
    result["archive_growth_baseline_reset"]=reset
    result["archive_storage"]=inv
    result["archive_usage_change"]=usage_delta(now,previous,inv)
    # Existing flags are retained. If the recent raw window intersects cold
    # history, explicitly flag incomplete diagnostic coverage (fail safe).
    if kind=="market":
        cutoff=inv["cold_cutoffs_us"]["extra"]
        if cutoff is not None and cutoff>now-markets.WINDOW:
            for name in markets.PRIORITY:
                flags=result["markets"][name]["flags"]
                if "archive_window_review" not in flags:flags.append("archive_window_review")
            if "market_review" not in result["flags"]:result["flags"].append("market_review")
    elif kind=="depth":
        cutoff=inv["cold_cutoffs_us"]["depth"]
        result["archive_window_review"]=cutoff is not None and cutoff>now-depth.WINDOW_US
    return result

def rehearsal(root):
    root=Path(root).resolve(strict=True)
    # Existing physical packs are STAGED, no live manifest/rotation.
    staged=[]
    for name,sha in g.LEGACY.values():
        path=root/"private"/name
        if r.sha_file(path)!=sha:raise ValueError("staged pack SHA")
        staged.append(path)
    inv=inventory(root,staged=staged)
    now=time.time_ns()//1000
    from engine.ctrader_health import process
    proc=process()
    results={}
    for kind,name in (("market","ctrader-market-health-v1.json"),("depth","ctrader-depth-health-v1.json"),("capacity","remura-capacity-v1.json")):
        old=json.loads((root/"private"/name).read_text())
        result=preview(kind,root,now,old,proc,inv)
        if not set(old)<=set(result):raise ValueError("legacy fields lost")
        if not result["archive_growth_baseline_reset"]:raise ValueError("legacy baseline not reset")
        if kind in ("market","capacity") and any(v is not None for v in result["growth"].values()):raise ValueError("growth not reset")
        if kind=="depth" and result["storage"]["previous_sample_change"] is not None:raise ValueError("depth growth not reset")
        # No raw market payload in rehearsal report; live reports unchanged.
        results[kind]={"legacy_version":result["version"],"legacy_keys_preserved":True,
                       "baseline_reset":True,"unknown_growth_projectable":kind in ("market","capacity"),"flags":result.get("flags",[])}
    return {"version":VERSION,"inventory":inv,"reports":results,"process":proc,
            "active_catalogs":0,"staged_sha_verified":True,"live_activation":False}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True)
    print(json.dumps(rehearsal(p.parse_args().root),sort_keys=True),flush=True)
