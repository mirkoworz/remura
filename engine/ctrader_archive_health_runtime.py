"""R2-NEW.116: native-only archive health adapter for the existing timer."""
import json,os
from pathlib import Path
from engine import ctrader_archive_health_publisher as p
from engine import ctrader_health as legacy

CONFIG="config/ctrader-archive-health.json"
CONFIG_CAP=65536

def run_if_configured(root,now,proc):
    root=Path(root).resolve(strict=True)
    target=root/CONFIG
    private=root/"private"
    def old(kind):
        name,cap=p.REPORTS[kind]
        try:return p.read_report(private/name,cap)
        except (OSError,ValueError,TypeError):return None
    def write(kind,data):
        p.projection_check(kind,data)
        legacy.write_atomic(private/p.REPORTS[kind][0],data)
        fd=os.open(private,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    try:
        if target.is_symlink():raise ValueError("config symlink")
        try:
            with target.open("rb") as f:raw=f.read(CONFIG_CAP+1)
        except FileNotFoundError:return False
        if len(raw)>CONFIG_CAP:raise ValueError("config cap")
        cfg=json.loads(raw)
        if type(cfg) is not dict or set(cfg)!={"version","enabled","active","staged","retained"} or cfg["version"]!=p.VERSION or type(cfg["enabled"]) is not bool:
            raise ValueError("runtime config schema")
        if not cfg["enabled"]:return False
        if type(cfg["active"]) is not list or cfg["active"]:raise ValueError("native mode only")
    except (OSError,ValueError,TypeError) as exc:
        write("market",p.invalidate(old("market")))
        raise RuntimeError("archive health configuration unavailable") from exc
    cfg={k:v for k,v in cfg.items() if k!="enabled"}
    result=p.publish_batch(root,cfg,now,proc,old,write)
    if result["status"]!="ok":raise RuntimeError("archive health "+result["error_type"])
    return True
