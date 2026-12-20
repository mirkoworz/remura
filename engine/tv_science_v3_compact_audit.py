"""R2-NEW.119: isolated compact-ledger Science v3 audit using the native numerical rules."""
import argparse,json,sqlite3
from contextlib import closing
from pathlib import Path
from engine import tv_science_v3_pilot_audit as audit
from engine import tv_science_v3_compact_reader as reader
from engine import tv_science_v3_partitions as p

VERSION="R2-NEW.119"

def report(path,symbol="FX:EURUSD",limit=288):
    path=reader.ledger_path(path)
    if symbol not in audit.COHORTS[audit.MODE]:raise ValueError("unapproved market")
    if type(limit) is not int or not 1<=limit<=2016:raise ValueError("sample limit")
    with closing(p.opened(path)) as c:
        c.execute("BEGIN");reader.check(c)
        total=c.execute("SELECT count(*) FROM packets WHERE symbol=?",(symbol,)).fetchone()[0]
        rows=c.execute("SELECT sha256,NULL,raw_bytes,close_ms,sent_ms,received_us,identity_conflict,config_sha256 FROM packets WHERE symbol=? ORDER BY close_ms DESC,sha256 LIMIT ?",(symbol,limit)).fetchall()[::-1]
        hot,cold=c.execute("SELECT coalesce(sum(cold_partition IS NULL),0),coalesce(sum(cold_partition IS NOT NULL),0) FROM (SELECT cold_partition FROM packets WHERE symbol=? ORDER BY close_ms DESC,sha256 LIMIT ?)",(symbol,limit)).fetchone()
        def resolve(row):
            try:meta,raw=reader.raw_for(path,row[0])
            except (OSError,sqlite3.Error) as exc:raise ValueError("payload unavailable") from exc
            if (meta[0],meta[12],meta[3],meta[4],meta[5],meta[11],meta[7])!=(row[0],*row[2:]):
                raise ValueError("audit snapshot metadata changed")
            return raw,None
        result=audit.summarize(symbol,total,rows,resolve,measure_packed=False)
        c.rollback()
    result.update(adapter_version=VERSION,archive_mode="isolated_compact",
                  sample_hot=hot,sample_cold=cold,
                  sample_status="review" if result["sample_integrity_or_audit_failures"] else ("observed" if rows else "empty"),
                  compression_note="Shared pack blocks have no per-packet physical compressed size; null is intentional. No capacity forecast from these samples.",
                  production_switch_authorized=False)
    return result

def storage(path):
    """Physical apparent bytes of ledger, sidecars and referenced packs, separately from audit."""
    path=reader.ledger_path(path)
    with closing(p.opened(path)) as c:
        c.execute("BEGIN");reader.check(c)
        refs=c.execute("SELECT DISTINCT cold_partition FROM packets WHERE cold_partition IS NOT NULL LIMIT 129").fetchall()
        if len(refs)>128:raise ValueError("pack limit")
        ledger=0
        for suffix in ("","-wal","-shm","-journal"):
            f=Path(str(path)+suffix)
            if f.is_symlink():raise ValueError("ledger symlink")
            try:ledger+=f.stat().st_size
            except FileNotFoundError:
                if not suffix:raise
        packs=0
        for name, in refs:
            folder,_=reader.folder_for(path,name)
            packs+=sum((folder/f).stat().st_size for f in ("manifest.json","index.sqlite","blocks.bin"))
        c.rollback()
    return {"ledger_apparent_bytes":ledger,"referenced_pack_apparent_bytes":packs,
            "referenced_total_apparent_bytes":ledger+packs,"referenced_packs":len(refs),
            "note":"Excludes unreferenced/staged packs, backups and filesystem allocation overhead. No billing verification or capacity forecast."}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger",type=Path,required=True);parser.add_argument("--symbol",default="FX:EURUSD")
    parser.add_argument("--limit",type=int,default=288)
    args=parser.parse_args()
    print(json.dumps({"audit":report(args.ledger,args.symbol,args.limit),"storage":storage(args.ledger)},sort_keys=True))
if __name__=="__main__":main()
