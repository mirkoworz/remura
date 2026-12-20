"""R2-NEW.109 private, read-only historical consumer contract v1."""
import argparse, hashlib, json, os, resource, tempfile, time
from dataclasses import dataclass, asdict
from pathlib import Path
from collectors import ctrader_archive_global_reader as g
from collectors import ctrader_archive_period_catalog as c
from collectors import ctrader_archive_reader as r
from collectors import ctrader_archive_multipack as m
from collectors.ctrader_archive_rotation_rehearsal import backup

VERSION = "ctrader-historical-consumer-v1"
MAX_SAMPLE_BYTES = 2 * 1024**2
MAX_RECEIPT_US = 2**63 - 1

@dataclass(frozen=True)
class Request:
    role: str
    start_us: int
    end_us: int
    scope: str = "range"
    source: str | None = None
    instrument: str | None = None
    limit: int = 100

    def validate(self):
        if self.role not in r.ROLES or self.scope not in ("range", "global"):
            raise ValueError("role/scope")
        if (type(self.start_us) is not int or type(self.end_us) is not int
                or not 0 <= self.start_us < self.end_us <= MAX_RECEIPT_US):
            raise ValueError("receipt interval")
        if type(self.limit) is not int or not 0 <= self.limit <= g.MAX_RESULT_ROWS:
            raise ValueError("sample row cap")
        for value in (self.source, self.instrument):
            if value is not None and (type(value) is not str or not value.strip() or len(value) > 256):
                raise ValueError("source/instrument filter")

def project(row, session, cols):
    # Preserve native values, including nullable prices, raw timestamps and
    # serialized depth changes. Never convert event receipts into market time.
    return {**dict(zip(cols, row, strict=True)), "source": session[1],
            "instrument": session[2], "session_started_us": session[3]}

def query(root, folder, cat, scratch, request, **reader_limits):
    """Trusted in-process caller supplies pinned catalog and resource policy.
    Return only after fully draining audited scope. Exceptions mean no result.
    Sample is identity ordered, not chronological and not a pagination cursor.
    """
    if type(request) is not Request:
        raise TypeError("Request required")
    request.validate()
    if request.role not in c.roles(cat.kind):
        raise ValueError("catalog role")
    module, _, _, cols, st, scols, pk, _ = r.spec(request.role)
    cols = cols.split(",")
    digest = hashlib.sha256()
    count = 0
    first = last = None
    sample = []
    size = 2  # JSON array brackets; commas accounted below
    truncated = False
    with g.open_archive(root, folder, cat, request.role, scratch,
                        start=request.start_us, end=request.end_us,
                        scope=request.scope, **reader_limits) as (rows, stats, hot):
        sessions = {s[0]: s for s in hot.execute("SELECT " + scols + " FROM " + st + " ORDER BY " + pk)}
        for row in rows:
            session = sessions[row[0]]
            if request.source is not None and session[1] != request.source:
                continue
            if request.instrument is not None and session[2] != request.instrument:
                continue
            digest.update(module.canon(row))
            count += 1
            received = row[2]
            first = received if first is None else min(first, received)
            last = received if last is None else max(last, received)
            if not truncated and len(sample) < request.limit:
                item = project(row, session, cols)
                item_size = len(json.dumps(item, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode()) + bool(sample)
                if size + item_size <= MAX_SAMPLE_BYTES:
                    sample.append(item)
                    size += item_size
                    continue
            truncated = True
        if not stats["audit_complete"]:
            raise ValueError("incomplete audit")
        return {"version": VERSION, "request": asdict(request), "audit": dict(stats),
                "matched_rows": count, "native_sha256": digest.hexdigest(),
                "first_received_us": first, "last_received_us": last,
                "sample": sample, "sample_rows": len(sample), "sample_bytes": size,
                "truncated": truncated, "order": "session,seq",
                "coverage": "catalogued receipts and pinned hot rows; not provider completeness"}

def query_pinned(root, folder, manifest, expected_sha, scratch, request, **limits):
    """Pin explicit manifest SHA from trusted configuration, not caller input."""
    return query(root, folder, c.load(manifest, expected_sha), scratch, request, **limits)

def rehearsal(root):
    """Real read-only test on disposable native copies and existing packs."""
    os.umask(0o077)
    root = Path(root)
    folder = root / "private"
    begin = time.monotonic()
    cpu = time.process_time()
    reports = []
    with tempfile.TemporaryDirectory(prefix="ctrader-consumer-109-", dir=folder) as tmp:
        scratch = Path(tmp)
        native = scratch / "native"
        hashes = {}
        for role in r.ROLES:
            _, rel, *_ = r.spec(role)
            hashes[rel] = backup(root / rel, native / rel)
        for kind, (name, sha) in g.LEGACY.items():
            ref = c.describe(folder / name)
            if ref.sha256 != sha:
                raise ValueError("legacy digest")
            with r.ro(folder / name) as db:
                _, lo, end, _ = m.pack_meta(db, c.roles(kind)[0])
            cat = c.decode_manifest(c.encode_manifest(kind, [c.Period(lo, end, (ref,))]))
            for role in c.roles(kind):
                module, rel, _, cols, st, scols, pk, _ = r.spec(role)
                start = end - 86_400_000_000
                with r.ro(native / rel) as db:
                    sessions = {s[0]: s for s in db.execute("SELECT " + scols + " FROM " + st + " ORDER BY " + pk)}
                    # Pick a real source/instrument with receipts in the range.
                    first = next(x for x in r.hot_rows(db, role) if start <= x[2] < end)
                    s = sessions[first[0]]
                    req = Request(role, start, end, "range", s[1], s[2], 3)
                    h = hashlib.sha256()
                    n = 0
                    sample = []
                    low = high = None
                    for row in r.hot_rows(db, role):
                        ss = sessions[row[0]]
                        if not start <= row[2] < end or ss[1:3] != s[1:3]:
                            continue
                        h.update(module.canon(row))
                        n += 1
                        low = row[2] if low is None else min(low, row[2])
                        high = row[2] if high is None else max(high, row[2])
                        if len(sample) < 3:
                            sample.append(dict(zip(cols.split(","), row), source=ss[1], instrument=ss[2], session_started_us=ss[3]))
                result = query(native, folder, cat, scratch, req)
                if (result["matched_rows"], result["native_sha256"], result["sample"], result["first_received_us"], result["last_received_us"]) != (n, h.hexdigest(), sample, low, high):
                    raise ValueError("native consumer mismatch")
                if not n or result["audit"]["global_complete"] or not result["audit"]["audit_complete"]:
                    raise ValueError("audit scope mismatch")
                reports.append({"role": role, "matched_rows": n, "native_sha256": h.hexdigest(),
                                "sample_rows": result["sample_rows"], "scope": "range",
                                "audit_complete": True, "global_complete": False})
        if any(r.sha_file(native / rel) != sha for rel, sha in hashes.items()):
            raise ValueError("native backup changed")
    return {"version": VERSION, "roles": reports, "native_copies_unchanged": True,
            "legacy_packs_reused": True, "live_rotation": False,
            "seconds": round(time.monotonic() - begin, 3),
            "cpu_seconds": round(time.process_time() - cpu, 3),
            "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(rehearsal(args.root), sort_keys=True), flush=True)
