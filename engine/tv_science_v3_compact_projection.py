"""R2-NEW.122: single aggregate projection for a quiescent compact rehearsal."""
from contextlib import closing
from datetime import datetime,timedelta,timezone,date
import hashlib,json,os,re,tempfile
from pathlib import Path
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_compact_reader as b
from engine import tv_science_v3_compact_rotation as r
from engine import tv_science_v3_compact_generation_cache as g
from engine import tv_science_v3_archive_index as i
from engine import tv_science_v3_partitions as p
from engine import tv_science_v3_compact_writer_rehearsal as w

VERSION="R2-NEW.122"
NAME="tv-compact-projection-122.json"
UTC=timezone.utc
MAX_OUTPUT=128*1024

def iso(us):
    return datetime.fromtimestamp(us/1e6,UTC).isoformat(timespec="seconds") if us is not None else None

def desk(db,now,hot,sidecars):
    today=now.date()
    start=int(datetime.combine(today-timedelta(days=13),datetime.min.time(),UTC).timestamp()*1e6)
    result=b.desk_projection(db,start)
    rows=[]
    for symbol,n,yes,unknown,conflict,miss,end,receipt,first in result["symbols"]:
        if not symbol or not re.fullmatch(r"[A-Za-z0-9_:.!\-]{1,64}",symbol):continue
        rows.append(dict(symbol=symbol,count=n,claimed=yes,unknown=unknown,conflicts=conflict,
                         missing=miss,close=iso(end*1000 if end else None),received=iso(receipt),first=iso(first)))
    return dict(rows=rows,size=hot,total_bytes=hot+sidecars,
                daily=[dict(day=day,count=n) for day,n in result["daily"]],
                utc_day=today.isoformat(),at=now.isoformat())

def file_measure(path):
    size=w.private_file(path);s=path.lstat()
    return size,s.st_blocks*512,(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)

def inventory(path,refs):
    """All published pack dirs measured; only referenced ones have scientific coverage."""
    root=path.parent/"packs"
    if root.is_symlink() or not root.is_dir():raise ValueError("pack root")
    records={};files={};sums={x:[0,0] for x in ("hot","hot_sidecars","cold_active","cold_unreferenced","cache","cache_sidecars")}
    def add(f,kind):
        a,b_,identity=file_measure(f)
        if identity[:2] in files:raise ValueError("duplicate physical inode")
        files[identity[:2]]=identity
        sums[kind][0]+=a;sums[kind][1]+=b_
        return a,b_
    add(path,"hot")
    cache=path.parent/g.CACHE_NAME;add(cache,"cache")
    for f,kind in ((path,"hot_sidecars"),(cache,"cache_sidecars")):
        for suffix in ("-wal","-shm","-journal"):
            side=Path(str(f)+suffix)
            if os.path.lexists(side):add(side,kind)
    for n,folder in enumerate(root.iterdir(),1):
        if n>i.MAX_PARTITIONS:raise ValueError("pack inventory cap")
        folder,rows=b.folder_for(path,folder.name)
        kind="cold_active" if folder.name in refs else "cold_unreferenced"
        a=allocated=0
        for file in ("manifest.json","index.sqlite","blocks.bin"):
            f=folder/file
            if any(os.path.lexists(str(f)+s) for s in ("-wal","-shm","-journal")):raise ValueError("pack sidecar")
            size,blocks=add(f,kind);a+=size;allocated+=blocks
        records[folder.name]=(rows,a,allocated)
    if not set(refs)<=set(records):raise ValueError("missing active pack")
    storage={name:dict(apparent_bytes=a,allocated_bytes=b_) for name,(a,b_) in sums.items()}
    storage["scope_total"]=dict(apparent_bytes=sum(a for a,_ in sums.values()),allocated_bytes=sum(b_ for _,b_ in sums.values()))
    return storage,records,files

def publish(ledger,*,floor=v.FLOOR,now=None):
    """Build/atomically replace one private aggregate file. On failure old output is NOT fresh.
    Quiescent sandbox only: reserve ledger writer lock for consistent refresh and view.
    No standalone stale-read interface, no live use or filesystem-wide accounting.
    """
    adapter=w._Adapter(ledger,floor=floor)
    path=adapter.path;target=path.parent/NAME
    now=now or datetime.now(UTC)
    if now.tzinfo is None or now.utcoffset()!=timedelta(0):raise ValueError("UTC time required")
    with closing(ledger.connect()) as guard:
        guard.execute("BEGIN IMMEDIATE");b.check(guard)
        report=g.refresh(path,floor=floor)
        refs={x["partition"]:x["rows"] for x in report["partitions"]}
        if dict(guard.execute("SELECT cold_partition,count(*) FROM packets WHERE cold_partition IS NOT NULL GROUP BY cold_partition"))!=refs:
            raise ValueError("generation mismatch")
        with closing(p.opened(path.parent/g.CACHE_NAME)) as db:
            db.execute("BEGIN")
            if db.execute("SELECT version,binding,generation FROM state").fetchall()!=[(g.VERSION,str(path.resolve()),report["generation"])]:
                raise ValueError("cache generation changed")
            if dict(db.execute("SELECT source,count(*) FROM packets WHERE source!='live' GROUP BY source"))!=refs or db.execute("SELECT count(*) FROM packets").fetchone()[0]!=report["unique_packets"]:
                raise ValueError("cache coverage")
            # Verify cache metadata against pinned ledger; normalize global flags as .118/.120 do.
            h=hashlib.sha256()
            select="SELECT "+",".join(i.META)
            native=guard.execute(select+",coalesce(cold_partition,'live') FROM packets ORDER BY sha256")
            cached=db.execute(select+",source FROM packets ORDER BY sha256")
            from itertools import zip_longest
            for row,copy in zip_longest(native,cached):
                if row is None or copy is None or row[:11]+row[12:]!=copy[:11]+copy[12:] or row[11]>copy[11]:
                    raise ValueError("cache/ledger metadata mismatch")
                h.update(json.dumps(copy,separators=(",",":"),ensure_ascii=False).encode()+b"\n")
            storage,records,files=inventory(path,refs)
            if storage["cold_active"]["apparent_bytes"]>g.PACK_CAP:raise ValueError("active pack byte cap")
            cached_fp=dict(db.execute("SELECT name,fingerprint FROM generations"))
            if set(cached_fp)!=set(refs):raise ValueError("cache generation coverage")
            for name in refs:
                folder,_=b.folder_for(path,name)
                if g.fingerprint(folder)[0]!=cached_fp[name]:raise ValueError("pack changed after refresh")
            legacy_sidecars=sum(w.private_file(Path(str(path)+suffix)) for suffix in ("-wal","-shm") if os.path.lexists(str(path)+suffix))
            tv=desk(db,now,storage["hot"]["apparent_bytes"],legacy_sidecars)
            groups={}
            for name,(pack_rows,size,allocated) in records.items():
                day=name[:10]
                if date.fromisoformat(day)>=now.date():raise ValueError("nonclosed pack day")
                group=groups.setdefault(day,dict(day=day,active_packs=0,unreferenced_packs=0,referenced_rows=0,
                                                active_pack_rows=0,active_bytes=0,unreferenced_bytes=0,created=None))
                if name in refs:
                    group["active_packs"]+=1;group["referenced_rows"]+=refs[name];group["active_pack_rows"]+=pack_rows;group["active_bytes"]+=size
                else:
                    group["unreferenced_packs"]+=1;group["unreferenced_bytes"]+=size
            logical=report["unique_packets"];cold=sum(refs.values());hot=report["live_rows"]
            if logical!=cold+hot:raise ValueError("logical count invariant")
            generation=report["generation"]
            snapshot=hashlib.sha256((generation+h.hexdigest()).encode()).hexdigest()
            result=dict(schema="remura.tv.compact-projection.v1",version=VERSION,at=now.isoformat(),
                        status="sandbox_only",snapshot_id=snapshot,pack_generation=generation,
                        tv=tv,compact_manifest=dict(kind="compact_generation_inventory",days=len(groups),
                            active_packs=len(refs),unreferenced_packs=len(records)-len(refs),
                            rows=[groups[d] for d in sorted(groups)[-30:]],creation_time="unavailable_in_pack_v1",
                            count_semantics="referenced rows only; pack replicas are not additional receipts"),
                        counts=dict(logical=logical,hot=hot,cold=cold),storage=storage,
                        caveats=dict(tv_size="hot ledger only; total_bytes includes ledger WAL/SHM only",
                            storage_scope="ledger, cache, published pack files and their measured sidecars; excludes directories, backups, scratch, legacy copies and output",
                            legacy_tvPartitions="incompatible: compact pack v1 lacks creation timestamp; do not substitute",
                            freshness="valid only for this successful sandbox publication, not evidence of live service"))
            # Recheck measured paths while ledger is pinned; unreferenced packs are size inventory only.
            if inventory(path,refs)!=(storage,records,files):raise ValueError("storage inventory changed")
            db.rollback()
        data=json.dumps(result,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
        if len(data)>MAX_OUTPUT:raise ValueError("projection cap")
        if os.path.lexists(target):w.private_file(target)
        fd,tmp=tempfile.mkstemp(prefix=".projection-",dir=path.parent)
        try:
            with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
            os.replace(tmp,target);p.sync_dir(path.parent)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
        guard.rollback()
    return result
