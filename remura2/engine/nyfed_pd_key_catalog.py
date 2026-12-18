"""R2-NEW.080: inventory historical NY Fed PD series; preserve regime identity."""
import argparse
import collections
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from collectors.nyfed_pd_history import REGIMES
from collectors.nyfed_primary_dealers import BASE, ATTRIBUTION, TERMS

VERSION = "R2-NEW.080"
MAX_BYTES = 4 * 1024**2
KNOWN = {row[0] for row in REGIMES}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_bounded(path):
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if not 1 <= len(raw) <= MAX_BYTES:
        raise ValueError("catalog size")
    return raw


def definitions(raw_json, raw_csv):
    def register(out, regime, key, label):
        if (regime not in KNOWN or not isinstance(key, str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}", key)
                or not isinstance(label, str) or not label.strip()
                or len(label) > 16000 or (regime, key) in out):
            raise ValueError("invalid catalog identity or description")
        out[regime, key] = label

    js, cs = {}, {}
    for row in json.loads(raw_json)["pd"]["timeseries"]:
        register(js, row["seriesbreak"], row["keyid"], row["description"])
    reader = csv.DictReader(io.StringIO(raw_csv.decode("utf-8-sig")), strict=True)
    if reader.fieldnames != ["Key Id", "Label", "Series Break"]:
        raise ValueError("CSV header")
    for row in reader:
        if None in row or None in row.values():
            raise ValueError("CSV row")
        register(cs, row["Series Break"], row["Key Id"], row["Label"])
    if not js or set(js) != set(cs):
        raise ValueError("catalog key disagreement")
    if any(" ".join(v.split()) != " ".join(cs[k].split()) for k, v in js.items()):
        raise ValueError("catalog label disagreement")
    return js


def inventory(db, raw_json, raw_csv, csv_received_at, json_received_at):
    defs = definitions(raw_json, raw_csv)
    with closing(sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)) as c:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        captures = c.execute("SELECT id,received_at FROM captures").fetchall()
        if len(captures) != 1:
            raise ValueError("select one historical capture before inventory")
        capture_id, capture_at = captures[0]
        rows = c.execute("""SELECT regime,keyid,min(asof_date),max(asof_date),
                                   count(*),count(value_numeric)
                            FROM observations WHERE capture_id=?
                            GROUP BY regime,keyid ORDER BY regime,keyid""",
                         (capture_id,)).fetchall()

    by_regime = {k: [] for k in KNOWN}
    seen = set()
    for regime, key, first, last, count, numeric in rows:
        if regime not in KNOWN or not 0 <= numeric <= count:
            raise ValueError("historical identity")
        ident = (regime, key)
        seen.add(ident)
        by_regime[regime].append({
            "keyid": key, "first_asof": first, "last_asof": last,
            "observations": count, "numeric_observations": numeric,
            "description": defs.get(ident),
            "description_status": "official_exact_regime" if ident in defs else "unavailable",
        })

    regimes = []
    for regime, start, end in REGIMES:
        items = by_regime[regime]
        missing = sum(x["description"] is None for x in items)
        regimes.append({"regime": regime, "regime_start": start, "regime_end": end,
                        "keys": len(items), "described": len(items) - missing,
                        "missing_descriptions": missing,
                        "observations": sum(x["observations"] for x in items),
                        "series": items})
    return {"version": VERSION,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "attribution": ATTRIBUTION, "terms": TERMS,
            "historical_capture": {"sha256": capture_id, "received_at": capture_at},
            "definition_sources": [
                {"url": BASE + "/list/timeseries.json", "sha256": digest(raw_json),
                 "received_at": json_received_at},
                {"url": BASE + "/list/timeseries.csv", "sha256": digest(raw_csv),
                 "received_at": csv_received_at}],
            "catalog_keys_without_observation": [
                {"regime": regime, "keyid": key, "description": defs[regime, key]}
                for regime, key in sorted(defs.keys() - seen)],
            "description_note": "Exact regime + provider key only. Null means missing official label; no cross-regime inference. Descriptions are from the catalog capture, not historical point-in-time. Units and FR2004 definitions are not inferred.",
            "regimes": regimes}


def publish(path, result):
    fd, temp = tempfile.mkstemp(prefix=".nyfed-catalog-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, sort_keys=True, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/srv/remura2"))
    args = parser.parse_args()
    private = args.root / "private"
    csv_path = private / "nyfed-pd-discovery-timeseries-080.csv"
    json_path = private / "nyfed-pd-discovery-timeseries-061.json"
    # Local file mtime identifies capture completion, not data availability.
    stamp = lambda path: datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
    result = inventory(private / "nyfed-pd-history.sqlite", read_bounded(json_path),
                       read_bounded(csv_path), stamp(csv_path), stamp(json_path))
    publish(private / "nyfed-pd-key-catalog-v1.json", result)
    print(json.dumps({row["regime"]: {k: row[k] for k in
                    ("keys", "described", "missing_descriptions", "observations")}
                      for row in result["regimes"]}, sort_keys=True))


if __name__ == "__main__":
    main()
