"""Reproducible, offline minimal RC3.6 candidate from the exact .160 bytes."""
from pathlib import Path
import hashlib, sys

BASE_SHA = "5b0242ef154176b59bc1645fb0ce8994d88b541184b4a7b11b578dc8afde3b71"
STAMP = "01/01/2027 19:04 CET"
OUT = "REMURA-v1.0.0-rc3.6-CANDIDATE-D010.002.txt"

def digest(data):
    return hashlib.sha256(data).hexdigest()

def one(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"anchor count !=1: {old[:80]!r}")
    return text.replace(old, new, 1)

def build(raw):
    if digest(raw) != BASE_SHA:
        raise ValueError("unapproved baseline")
    src = raw.decode("utf-8")
    src = one(src, "// REMURA v1.0.0-rc3.5 CODEC1 CANDIDATE — R2-NEW.160 — 23/12/2026 11:28 CET",
              f"// REMURA v1.0.0-rc3.6 CODEC1 CANDIDATE — D010.002 — {STAMP}")
    src = one(src, "// RC3.5: QA LOG DEFAULT ON, webhook DEFAULT OFF. Candidate only, no live receiver activated.",
              "// RC3.6: QA LOG DEFAULT ON, webhook DEFAULT OFF. New version not admitted by the current receiver.\n"
              "// Pinned RC3.5 .160 base; D003 minimum positive-weight guard for VWAP z/zone only.")
    src = one(src, 'indicator("REMURA MULTIMARKET v1.0.0-rc3.5 | 23/12/2026 11:28 CET",',
              f'indicator("REMURA MULTIMARKET v1.0.0-rc3.6 | {STAMP}",')
    # Only version labels/identity, never the existing D08 model or schemas.
    if src.count("RC3.5") != 9 or src.count("1.0.0-rc3.5") != 3:
        raise ValueError("unexpected historical version occurrences")
    src = src.replace("RC3.5 | .160", "RC3.6 | D010.002")
    src = src.replace("RC3.5", "RC3.6")
    # Provenance reference added above is deliberately restored.
    src = one(src, "// Pinned RC3.6 .160 base;", "// Pinned RC3.5 .160 base;")
    src = src.replace("1.0.0-rc3.5", "1.0.0-rc3.6")
    if src.count("R160|") != 4:
        raise ValueError("unexpected QA tag count")
    src = src.replace("R160|", "D010002|")
    src = one(src, "// R2-NEW.160: CODEC1 candidate. QA logs default on, webhook requires explicit opt-in after gates.",
              "// D010.002: CODEC1 candidate. QA logs default on, webhook requires explicit opt-in and a compatible receiver.")
    # Count distinct chart bars with positive volume, saturating at two.
    # Ordinary var follows Pine realtime rollback; no varip state here.
    src = one(src, "var int swBarsW = 0\nif swResetD",
              "var int swBarsW = 0\n"
              "// D003: one positive-weight observation has zero true dispersion.\n"
              "// Keep native sigma/bands for raw evidence; suppress only undefined z/zone.\n"
              "var int swPosD = 0\nvar int swPosW = 0\nif swResetD")
    for suffix in ("D","W"):
        src = one(src, f"    swBars{suffix} := 0\n", f"    swBars{suffix} := 0\n    swPos{suffix} := 0\n")
        src = one(src, f"        swSum{suffix} += volume\n",
                  f"        swSum{suffix} += volume\n"
                  f"        if swPos{suffix} < 2 and math.sign(volume) == 1\n"
                  f"            swPos{suffix} += 1\n")
        src = one(src, f"barstate.isconfirmed and swValid{suffix} and swSig{suffix} > 0 ?",
                  f"barstate.isconfirmed and swValid{suffix} and swPos{suffix} >= 2 and swSig{suffix} > 0 ?")
    # Additional telemetry ONLY in local QA META; production envelope shape is unchanged.
    old = r' + ",\"wire_chars\":" + tvInt(str.length(envelope)) + "}"'
    new = r' + ",\"wire_chars\":" + tvInt(str.length(envelope)) + ",\"vwap_pos_d_capped\":" + tvInt(swPosD) + ",\"vwap_pos_w_capped\":" + tvInt(swPosW) + "}"'
    src = one(src, old, new)
    return src.encode("utf-8")

if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: python3 build.py <pinned RC3.5> <output dir>")
    out = Path(sys.argv[2]) / OUT
    out.write_bytes(build(Path(sys.argv[1]).read_bytes()))
    print(digest(out.read_bytes()), out)
