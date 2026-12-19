"""R2-NEW.105: immutable period catalog, copy-only; no live pointer or rotation.

Each period has its own deterministic anchor, not the digest of the prior
period. Existing pack codec is reused. Manifest references are relative
basenames; readers pin a manifest digest. Global canonical merge is bounded;
interval lookup and individual period audits are independent of total history.
"""
import argparse, bisect, hashlib, heapq, json, os, re, resource, tempfile, time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path
from collectors import ctrader_archive_reader as r, ctrader_archive_multipack as m
from collectors import ctrader_spot_pack as spot, ctrader_depth_pack as depth
from collectors.ctrader_archive_rotation_rehearsal import backup, same

VERSION = "R2-NEW.105"
MAX_PERIODS = 10000
MAX_MANIFEST = 32 * 1024 * 1024
MAX_AUDIT_PACKS = 24
HEX = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,199}\.sqlite")

def roles(kind):
    if kind == "spot": return ("main", "extra")
    if kind == "depth": return ("depth",)
    raise ValueError("invalid kind")

def digest(value):
    return isinstance(value, str) and HEX.fullmatch(value) is not None

def anchor(kind, lower):
    roles(kind)
    # First period starts at epoch and retains legacy prefix compatibility.
    return None if lower == 0 else hashlib.sha256(
        f"REMURA/period/v1/{kind}/{lower}".encode()).hexdigest()

def canonical(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()

@dataclass(frozen=True)
class Ref:
    name: str
    sha256: str
    size: int

@dataclass(frozen=True)
class Period:
    lower: int
    upper: int
    packs: tuple

@dataclass(frozen=True)
class Catalog:
    kind: str
    generation: int
    previous: object
    periods: tuple
    ends: tuple
    sha256: str

    def select(self, lower, upper):
        if type(lower) is not int or type(upper) is not int or not 0 <= lower < upper:
            raise ValueError("query interval")
        i = bisect.bisect_right(self.ends, lower)
        j = i
        while j < len(self.periods) and self.periods[j].lower < upper:
            j += 1
        return self.periods[i:j]

def decode_manifest(raw):
    if len(raw) > MAX_MANIFEST: raise ValueError("manifest cap")
    data = json.loads(raw)
    if canonical(data) != raw: raise ValueError("noncanonical manifest")
    if set(data) != {"version", "kind", "generation", "previous", "periods"} or data["version"] != VERSION:
        raise ValueError("manifest schema")
    kind = data["kind"]
    roles(kind)
    gen, prev = data["generation"], data["previous"]
    if type(gen) is not int or gen < 1 or (gen == 1 and prev is not None) or (gen > 1 and not digest(prev)):
        raise ValueError("manifest lineage")
    if not isinstance(data["periods"], list) or not 1 <= len(data["periods"]) <= MAX_PERIODS:
        raise ValueError("period count")
    result, names, shas, cursor = [], set(), set(), 0
    for p in data["periods"]:
        if set(p) != {"lower", "upper", "packs"}: raise ValueError("period schema")
        lo, hi = p["lower"], p["upper"]
        if type(lo) is not int or type(hi) is not int or lo != cursor or hi <= lo or lo % spot.DAY or hi % spot.DAY:
            raise ValueError("period gap/overlap")
        if not isinstance(p["packs"], list) or not 1 <= len(p["packs"]) <= m.MAX_PACKS:
            raise ValueError("per-period pack count")
        refs = []
        for v in p["packs"]:
            if set(v) != {"name", "sha256", "size"}: raise ValueError("ref schema")
            name, sha, size = v["name"], v["sha256"], v["size"]
            if not isinstance(name, str) or not NAME.fullmatch(name) or name in names or not digest(sha) or sha in shas:
                raise ValueError("pack reference")
            if type(size) is not int or not 0 < size <= spot.CAP: raise ValueError("pack size")
            names.add(name); shas.add(sha); refs.append(Ref(name, sha, size))
        if sum(x.size for x in refs) > spot.CAP: raise ValueError("period byte cap")
        result.append(Period(lo, hi, tuple(refs))); cursor = hi
    return Catalog(kind, gen, prev, tuple(result), tuple(p.upper for p in result), hashlib.sha256(raw).hexdigest())

def encode_manifest(kind, periods, previous=None):
    data = {"version": VERSION, "kind": kind, "generation": 1 if previous is None else previous.generation+1,
            "previous": None if previous is None else previous.sha256,
            "periods": [{"lower": p.lower, "upper": p.upper, "packs": [vars(x) for x in p.packs]} for p in periods]}
    raw = canonical(data)
    decode_manifest(raw)
    return raw

def load(path, expected_sha):
    path = Path(path)
    with path.open("rb") as f: raw = f.read(MAX_MANIFEST+1)
    result = decode_manifest(raw)
    if result.sha256 != expected_sha: raise ValueError("manifest SHA")
    return result

def publish(path, raw):
    """Atomic no-overwrite publication, durable file and directory; not an active pointer."""
    cat = decode_manifest(raw)
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=".catalog-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw); f.flush(); os.fsync(f.fileno())
        os.link(tmp, path)
        dfd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(dfd)
        finally: os.close(dfd)
    finally:
        os.unlink(tmp)
    return cat

def describe(path):
    path = Path(path)
    return Ref(path.name, r.sha_file(path), path.stat().st_size)

def build_period(root, kind, dst, lower, upper, *, floor=spot.FLOOR):
    """Initial independent pack; additional packs may chain within the period."""
    dst = Path(dst)
    m.build_window(root, kind, dst, lower, upper, anchor(kind, lower), floor=floor)
    return Period(lower, upper, (describe(dst),))

def verified_path(folder, ref):
    p = folder / ref.name
    if p.is_symlink() or p.resolve(strict=True).parent != folder.resolve(strict=True):
        raise ValueError("pack path")
    if p.stat().st_size != ref.size or r.sha_file(p) != ref.sha256: raise ValueError("pack SHA/size")
    return p

def period_streams(stack, folder, kind, period, role, hot=None, old=None):
    streams = []
    cursor, parent = period.lower, anchor(kind, period.lower)
    old = {} if old is None else old
    for ref in period.packs:
        path = verified_path(folder, ref)
        db = stack.enter_context(r.ro(path)); db.execute("PRAGMA cache_size=-512")
        meta, lo, hi, prev = m.pack_meta(db, role)
        if lo != cursor or hi > period.upper or prev != parent:
            raise ValueError("independent period chain")
        now = m.session_rows(db, role)
        m.progress(old, now, role)
        if hot is not None: r.snapshots(hot, db, role)
        streams.append(m.bounded_cold(db, role, meta, lo, hi))
        cursor, parent, old = hi, ref.sha256, now
    if cursor != period.upper: raise ValueError("incomplete period")
    return streams, old

def audit_period(folder, kind, period):
    """Bounded isolated verification. No completeness claim across periods."""
    report = {}
    for role in roles(kind):
        module, *_ = r.spec(role)
        with ExitStack() as stack:
            streams, sessions = period_streams(stack, Path(folder), kind, period, role)
            h, n = hashlib.sha256(), 0
            for row in r.ordered(heapq.merge(*streams, key=lambda x:x[:2])):
                if row[0] not in sessions: raise ValueError("unknown session")
                h.update(module.canon(row)); n += 1
            report[role] = {"rows": n, "sha256": h.hexdigest(), "sessions": len(sessions)}
    return report

def appended(folder, cat, candidate):
    """Validate an appended independent period, preserving previous references.
    Existing manifest remains immutable. No publication or pointer switch.
    Global identity/completeness still needs a separate audit.
    """
    raw = encode_manifest(cat.kind, (*cat.periods, candidate), cat)
    for role in roles(cat.kind):
        with ExitStack() as stack:
            _, prior = period_streams(stack, Path(folder), cat.kind, cat.periods[-1], role)
            streams, sessions = period_streams(stack, Path(folder), cat.kind, candidate, role, old=prior)
            for row in r.ordered(heapq.merge(*streams,key=lambda x:x[:2])):
                if row[0] not in sessions: raise ValueError("unknown appended session")
    return raw

def replaced(folder, cat, index, candidate):
    """Return a new immutable manifest only after exact period equivalence.
    Later periods keep their old refs. No active pointer, no file deletion.
    """
    if type(index) is not int or not 0 <= index < len(cat.periods): raise ValueError("period index")
    old = cat.periods[index]
    # Multi-pack consolidation must preserve intermediate snapshot provenance;
    # this step deliberately permits only single-pack replacement.
    if len(old.packs) != 1 or len(candidate.packs) != 1:
        raise ValueError("multi-pack replacement requires provenance-aware consolidation")
    if (old.lower, old.upper) != (candidate.lower, candidate.upper):
        raise ValueError("replacement interval")
    periods = list(cat.periods); periods[index] = candidate
    raw = encode_manifest(cat.kind, periods, cat)  # validates all references/caps first
    for role in roles(cat.kind):
        with ExitStack() as stack:
            a, sa = period_streams(stack, Path(folder), cat.kind, old, role)
            b, sb = period_streams(stack, Path(folder), cat.kind, candidate, role)
            if sa != sb: raise ValueError("replacement sessions")
            same(r.ordered(heapq.merge(*a,key=lambda x:x[:2])), r.ordered(heapq.merge(*b,key=lambda x:x[:2])), "period replacement")
    return raw

@contextmanager
def open_full(root, folder, cat, role, *, tail_only=False):
    """Canonical complete-session audit, max 24 simultaneous packs.
    Exhaust the iterator to verify every digest and session count.
    Not a scalable multi-year full scan; use interval index and per-period audits.
    """
    if role not in roles(cat.kind): raise ValueError("role/kind")
    if sum(len(p.packs) for p in cat.periods) > MAX_AUDIT_PACKS:
        raise ValueError("full audit fan-in cap; audit periods separately")
    _, rel, _, _, st, scols, pk, _ = r.spec(role)
    cutoff = cat.ends[-1]; stats = {"cold_only":0,"replicas":0,"hot_pre_cutoff_unpacked":0,"hot_tail":0}
    with ExitStack() as stack:
        hot = stack.enter_context(r.ro(Path(root)/rel))
        ss = {s[0]:s for s in hot.execute("SELECT "+scols+" FROM "+st+" ORDER BY "+pk)}
        streams, old = [], {}
        for period in cat.periods:
            a, old = period_streams(stack, Path(folder), cat.kind, period, role, hot, old); streams.extend(a)
        cold = r.ordered(heapq.merge(*streams,key=lambda x:x[:2]))
        rows = r.validated(m.merge_hot(cold,r.hot_rows(hot,role,cutoff if tail_only else None),cutoff,stats),ss,role)
        yield rows, hot, stats

def verify(root, folder, cat, role, *, tail_only=False):
    module, *_ = r.spec(role)
    h, n = hashlib.sha256(), 0
    with open_full(root,folder,cat,role,tail_only=tail_only) as (rows,hot,stats):
        for a,b in zip_longest(rows,r.hot_rows(hot,role)):
            if a != b: raise ValueError("native source mismatch")
            h.update(module.canon(a)); n += 1
    return {"role":role,"rows":n,"sha256":h.hexdigest(),**stats}

def rehearsal(root, split, end):
    """Online read-only backups, real packs in temporary private workspace."""
    os.umask(0o077); begin=time.monotonic(); cpu=time.process_time()
    with tempfile.TemporaryDirectory(prefix="ctrader-period-105-", dir=root/"private") as tmp:
        folder=Path(tmp); native=folder/"native"; archives=folder/"packs"; archives.mkdir()
        hashes={}
        for role in r.ROLES:
            _,rel,*_=r.spec(role); dst=native/rel
            hashes[rel]=backup(root/rel,dst)
        reports={}
        for kind in ("spot","depth"):
            a=build_period(native,kind,archives/(kind+"-1.sqlite"),0,split)
            b=build_period(native,kind,archives/(kind+"-2.sqlite"),split,end)
            manifest=archives/(kind+"-v1.json")
            cat=publish(manifest,encode_manifest(kind,[a,b]))
            pinned=load(manifest,cat.sha256)
            if pinned.select(split,end)!=(b,) or pinned.select(0,split)!=(a,):raise ValueError("interval index")
            verified=[verify(native,archives,pinned,role) for role in roles(kind)]
            # Rebuild only period 1 from unchanged copy. Period 2 remains byte-identical.
            newer=build_period(native,kind,archives/(kind+"-1-rebuild.sqlite"),0,split)
            updated=publish(archives/(kind+"-v2.json"),replaced(archives,pinned,0,newer))
            if updated.periods[1]!=pinned.periods[1] or load(manifest,pinned.sha256)!=pinned:
                raise ValueError("successor or old manifest changed")
            after=[verify(native,archives,updated,role,tail_only=True) for role in roles(kind)]
            if [(x["rows"],x["sha256"]) for x in verified]!=[(x["rows"],x["sha256"]) for x in after]:
                raise ValueError("replacement mismatch")
            reports[kind]={"periods":2,"pack_bytes":sum(x.size for p in pinned.periods for x in p.packs),
                           "manifest_bytes":manifest.stat().st_size,"generation":updated.generation,
                           "successor_unchanged":True,"old_manifest_retained":True,"full":verified,"tail_simulation":after}
        if any(r.sha_file(native/rel)!=sha for rel,sha in hashes.items()):raise ValueError("backup changed")
        return {"version":VERSION,"results":reports,"seconds":round(time.monotonic()-begin,3),
                "cpu_seconds":round(time.process_time()-cpu,3),"max_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                "live_rotation":False}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True);parser.add_argument("--split",required=True);parser.add_argument("--end",required=True)
    a=parser.parse_args()
    def utc(s):return int(datetime.strptime(s,"%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()*1e6)
    print(json.dumps(rehearsal(a.root,utc(a.split),utc(a.end)),sort_keys=True),flush=True)

if __name__=="__main__": main()
