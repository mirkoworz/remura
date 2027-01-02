"""R2-NEW.183 EIA source-lane/delta rehearsal, memory only.
No transport, quota mutation, real database path, timer, or publication.
Existing eia_captures/eia_values plus two small append-only provenance tables.
"""
from dataclasses import dataclass
from datetime import date,datetime,timezone
from decimal import Decimal
import hashlib,json,sqlite3,zlib
from collectors import eia_energy as e

VERSION="R2-NEW.183"
API_PREFIX=e.BASE
CAP=e.CAP
MAX_ROWS=e.LIMIT
DDL="""
CREATE TABLE eia_public_snapshot_v1(
 capture_id TEXT PRIMARY KEY REFERENCES eia_captures(id),
 profile TEXT NOT NULL, release_date TEXT NOT NULL,
 full_rows INTEGER NOT NULL CHECK(full_rows>0), full_sha256 TEXT NOT NULL,
 economic_received_at TEXT NOT NULL, synthetic INTEGER NOT NULL CHECK(synthetic IN (0,1))
);
CREATE TABLE eia_public_receipt_v1(
 capture_id TEXT NOT NULL REFERENCES eia_public_snapshot_v1(capture_id),
 received_at TEXT NOT NULL, receipt_sha256 TEXT NOT NULL, receipt_json TEXT NOT NULL,
 PRIMARY KEY(capture_id,received_at)
);
"""
class Hold(ValueError):pass
def need(ok,why):
    if not ok:raise Hold(why)
def digest(b):return hashlib.sha256(b).hexdigest()
def encode(obj):return json.dumps(obj,ensure_ascii=True,separators=(",",":"),sort_keys=True,allow_nan=False).encode()
def canonical(s):
    try:d=datetime.fromisoformat(s)
    except (TypeError,ValueError):raise Hold("timestamp")
    need(d.tzinfo is not None and d.astimezone(timezone.utc).isoformat(timespec="microseconds")==s,"canonical UTC")
    return s
def day(s):
    try:d=date.fromisoformat(s)
    except (TypeError,ValueError):raise Hold("period")
    need(d.isoformat()==s,"period")
    return d
def memory(db):
    need(type(db) is sqlite3.Connection and db.execute("PRAGMA database_list").fetchall()==[(0,"main","")],"anonymous memory database only")
def setup(db):
    memory(db);need(not db.in_transaction,"caller transaction")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA temp_store=MEMORY")
    db.executescript(e.SCHEMA+DDL)
def budget(db):
    return db.execute("PRAGMA page_count").fetchone()[0]*db.execute("PRAGMA page_size").fetchone()[0]
@dataclass(frozen=True)
class Source:
    series:str
    url:str
    unit:str
    title:str
    profile:str
def source(b):
    return Source(**{k:b[k] for k in ("series","url","unit","title","profile")})
def identity(s,sha):
    # same canonical content identity as .177-.182
    return digest(json.dumps((s.profile,s.series,s.url,sha),ensure_ascii=True,separators=(",",":")).encode())
def value_equal(x,y):
    # lexical values are retained; only semantic equality controls economic freshness.
    return (x is None and y is None) or (x is not None and y is not None and Decimal(x)==Decimal(y))
def validate(s,receipt,raw,release,rows,generated):
    need(type(s) is Source and s.series in e.SERIES and s.url.startswith("https://www.eia.gov/dnav/") and s.profile.startswith("EIA_PUBLIC_WEEKLY_DNAV"),"source binding")
    need(type(receipt) is dict and set(receipt)=={"url","received_at","raw_bytes","sha256","content_type","http_status","synthetic"},"receipt shape")
    at=canonical(receipt["received_at"]);now=canonical(generated)
    need(at<=now and day(release)<=day(at[:10]),"receipt/release chronology")
    need(receipt["url"]==s.url and receipt["content_type"]=="text/html" and type(receipt["http_status"]) is int and receipt["http_status"]==200 and type(receipt["synthetic"]) is bool,"receipt identity")
    need(type(raw) is bytes and 0<len(raw)<=e.MAX_BYTES and type(receipt["raw_bytes"]) is int and receipt["raw_bytes"]==len(raw) and receipt["sha256"]==digest(raw),"raw digest/length")
    need(type(rows) is tuple and 0<len(rows)<MAX_ROWS,"row bound")
    prev=None
    for row in rows:
        need(type(row) is tuple and len(row)==5,"row shape")
        p,key,v,unit,desc=row
        day(p)
        need((prev is None or prev<p) and p<=release and key==s.series.split(".")[1] and unit==s.unit and desc==s.title,"row identity/order")
        need(v is None or type(v) is str and e.text_value(v)==v and v not in ("","NA","--","W","-"),"decimal text")
        prev=p
    need(any(r[2] is not None for r in rows),"empty values")
    return identity(s,receipt["sha256"])
def snapshot_meta(db,s,cid):
    rec=db.execute("""SELECT c.received_at,c.source_url,c.series_id,c.sha256,c.raw_bytes,c.rows,
           m.profile,m.release_date,m.full_rows,m.full_sha256,m.economic_received_at,m.synthetic
           FROM eia_captures c JOIN eia_public_snapshot_v1 m ON m.capture_id=c.id WHERE c.id=?""",(cid,)).fetchone()
    need(rec is not None and rec[1:3]==(s.url,s.series) and rec[6]==s.profile,"public snapshot provenance")
    need(cid==identity(s,rec[3]),"capture identity")
    return rec
def reconstruct(db,s,cid):
    memory(db);meta=snapshot_meta(db,s,cid)
    rows=tuple(db.execute("""WITH revisions AS (
         SELECT v.period,v.source_key,v.value_text,v.units,v.description,
         row_number() OVER(PARTITION BY v.period ORDER BY c.received_at DESC,c.id DESC) AS rev
         FROM eia_values v JOIN eia_captures c ON c.id=v.capture_id
         JOIN eia_public_snapshot_v1 m ON m.capture_id=c.id
         WHERE c.series_id=? AND c.source_url=? AND m.profile=? AND c.received_at<=?
           AND m.synthetic=?
        ) SELECT period,source_key,value_text,units,description
          FROM revisions WHERE rev=1 ORDER BY period""",(s.series,s.url,s.profile,meta[0],meta[11])))
    need(len(rows)==meta[8] and digest(encode(rows))==meta[9],"snapshot reconstruction")
    return rows
def latest_public(db,s,synthetic):
    return db.execute("""SELECT c.id,c.received_at,m.release_date,m.economic_received_at FROM eia_captures c
      JOIN eia_public_snapshot_v1 m ON m.capture_id=c.id
      WHERE c.series_id=? AND c.source_url=? AND m.profile=? AND m.synthetic=?
      ORDER BY c.received_at DESC,c.id DESC LIMIT 1""",(s.series,s.url,s.profile,int(synthetic))).fetchone()
def store_public(db,s,receipt,raw,release,rows,generated):
    """Atomic raw+delta+receipt; stage only. Original receipt immutable.
    Distinct real and synthetic lanes must never coexist for a source in rehearsal.
    Caller supplies rows from the pinned parser, not arbitrary transport.
    """
    memory(db);need(not db.in_transaction,"caller transaction")
    cid=validate(s,receipt,raw,release,rows,generated)
    received=receipt["received_at"];synthetic=int(receipt["synthetic"]);full_digest=digest(encode(rows))
    compressed=zlib.compress(raw);rjson=encode(receipt).decode();rsha=digest(rjson.encode())
    db.execute("BEGIN IMMEDIATE")
    try:
        # Never reinterpret identical raw under another parser, source spelling or synthetic marker.
        conflicts=db.execute("""SELECT c.id,m.profile,m.synthetic FROM eia_captures c
          LEFT JOIN eia_public_snapshot_v1 m ON m.capture_id=c.id
          WHERE c.series_id=? AND c.source_url=? AND c.sha256=?""",(s.series,s.url,receipt["sha256"])).fetchall()
        need(not conflicts or conflicts==[(cid,s.profile,synthetic)],"same raw identity conflict")
        cross=db.execute("""SELECT 1 FROM eia_captures c JOIN eia_public_snapshot_v1 m ON c.id=m.capture_id
        WHERE c.series_id=? AND (c.source_url<>? OR m.profile<>? OR m.synthetic<>?) LIMIT 1""",(s.series,s.url,s.profile,synthetic)).fetchone()
        need(cross is None,"public profile/source/synthetic conflict")
        if conflicts:
            meta=snapshot_meta(db,s,cid)
            need(meta[7]==release and meta[8]==len(rows) and meta[9]==full_digest and meta[4]==len(raw) and reconstruct(db,s,cid)==rows,"same raw changed normalized snapshot")
            stored=db.execute("SELECT compressed FROM eia_captures WHERE id=?",(cid,)).fetchone()[0]
            need(stored==compressed,"raw conflict")
            old=db.execute("SELECT receipt_sha256,receipt_json FROM eia_public_receipt_v1 WHERE capture_id=? AND received_at=?",(cid,received)).fetchone()
            if old:
                need(old==(rsha,rjson),"receipt conflict")
                db.commit();return dict(status="idempotent",capture_id=cid,delta_rows=0,economic_changed=False)
            last=db.execute("SELECT max(received_at) FROM eia_public_receipt_v1 WHERE capture_id=?",(cid,)).fetchone()[0]
            need(last is not None and received>last,"receipt regression")
            # A late re-observation of old raw is stored, never promoted.
            db.execute("INSERT INTO eia_public_receipt_v1 VALUES (?,?,?,?)",(cid,received,rsha,rjson))
            need(budget(db)<=CAP,"archive cap")
            db.commit();return dict(status="duplicate_raw_receipt",capture_id=cid,delta_rows=0,economic_changed=False)
        prev=latest_public(db,s,receipt["synthetic"])
        base={}
        if prev:
            # Snapshot chronology is strict and original receipts are never backdated.
            latest_seen=db.execute("""SELECT max(r.received_at) FROM eia_public_receipt_v1 r
              JOIN eia_captures c ON c.id=r.capture_id WHERE c.series_id=? AND c.source_url=?""",(s.series,s.url)).fetchone()[0]
            need(received>prev[1] and received>latest_seen and release>=prev[2],"capture/release regression")
            base={r[0]:r for r in reconstruct(db,s,prev[0])}
        current={r[0]:r for r in rows}
        need(base.keys()<=current.keys(),"withdrawal requires explicit policy")
        delta=tuple(r for r in rows if base.get(r[0])!=r)
        economic=any(r[0] not in base or not value_equal(r[2],base[r[0]][2]) for r in delta)
        econ_at=received if economic or not prev else prev[3]
        db.execute("INSERT INTO eia_captures VALUES (?,?,?,?,?,?,?,?,?,?)",(cid,s.series,received,rows[0][0],rows[-1][0],s.url,receipt["sha256"],len(raw),compressed,len(delta)))
        db.execute("INSERT INTO eia_public_snapshot_v1 VALUES (?,?,?,?,?,?,?)",(cid,s.profile,release,len(rows),full_digest,econ_at,synthetic))
        db.executemany("INSERT INTO eia_values VALUES (?,?,?,?,?,?)",[(cid,*r) for r in delta])
        db.execute("INSERT INTO eia_public_receipt_v1 VALUES (?,?,?,?)",(cid,received,rsha,rjson))
        need(reconstruct(db,s,cid)==rows and budget(db)<=CAP,"readback or archive cap")
        db.commit()
        return dict(status="stored",capture_id=cid,delta_rows=len(delta),economic_changed=economic)
    except BaseException:
        db.rollback();raise
def api_rows(db,s):
    """Default lane. No unknown URL or public fallback; conflicting tied latest
    API rows fail closed instead of arbitrary source selection."""
    memory(db)
    rows=db.execute("""WITH versions AS (
        SELECT v.period,v.source_key,v.value_text,v.units,v.description,c.received_at,
        dense_rank() OVER(PARTITION BY v.period ORDER BY c.received_at DESC) AS rev
        FROM eia_values v JOIN eia_captures c ON c.id=v.capture_id
        WHERE c.series_id=? AND c.source_url=?
        ) SELECT period,source_key,value_text,units,description,received_at
          FROM versions WHERE rev=1 ORDER BY period""",(s.series,API_PREFIX+s.series))
    found={}
    for p,k,v,u,d,at in rows:
        need(u==s.unit and k==s.series.split(".")[1],"API metadata")
        candidate=(p,k,v,u,d,at)
        if p in found:
            prior=found[p]
            need(value_equal(v,prior[2]) and (k,u,d,at)==(prior[1],prior[3],prior[4],prior[5]),"ambiguous API latest")
            # identical semantics, deterministic textual representative
            candidate=min((candidate,prior),key=lambda x:encode(x))
        found[p]=candidate
    return tuple(found.values())
def public_preview(db,sources,approved_roster):
    """Explicit complete roster ONLY; not a live reader or scientific admission.
    No publication timestamp/availability fabricated. Caller manifest is a
    staging selection, not evidence of human approval or signed production gate."""
    memory(db)
    expected={s.series for s in sources}
    need(expected==set(e.SERIES) and len(sources)==len(expected) and set(approved_roster)==expected,"complete fourteen-series roster")
    out=[];synthetics=set()
    for s in sorted(sources,key=lambda x:x.series):
        cid=approved_roster[s.series];meta=snapshot_meta(db,s,cid);rows=reconstruct(db,s,cid);synthetics.add(meta[11])
        latest_seen=db.execute("SELECT max(received_at) FROM eia_public_receipt_v1 WHERE capture_id=?",(cid,)).fetchone()[0]
        need(latest_seen is not None and latest_seen>=meta[0],"missing receipt")
        out.append(dict(id=s.series,lane="public_dnav",capture_id=cid,unit=s.unit,count=len(rows),
          points=[[r[0],r[2]] for r in rows[-120:]],latest_period=rows[-1][0],
          received_at=meta[0],last_same_raw_receipt_at=latest_seen,economic_received_at=meta[10],
          printed_release_date=meta[7],available_at=None,science_status="HOLD",freshness="UNASSESSED",synthetic=bool(meta[11])))
    need(len(synthetics)==1,"mixed synthetic and real")
    return {"schema":"EIA_SOURCE_LANES_STAGE_V1","status":"STAGING_ONLY","series":out}
