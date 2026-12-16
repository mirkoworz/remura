"""Project the existing B ECB export into a public, allowlisted snapshot.
No network, database access or credentials. Atomic replace after validation.
"""
import json, os, re, tempfile
from pathlib import Path
from datetime import date, datetime
from decimal import Decimal
PAIRS = {"EUR"+x for x in ("USD","GBP","JPY","CHF","CAD","AUD","NZD")}
def stamp(value):
    t = datetime.fromisoformat(value.replace("Z","+00:00"))
    if t.utcoffset() is None: raise ValueError("timezone missing")
    return t
def project(d):
    if (d.get("schema"),d.get("data_kind"),d.get("attribution")) != ("remura-fx-reference-v1","official_reference_rate","European Central Bank"):
        raise ValueError("source contract")
    generated = stamp(d["generated_at"])
    result = []
    seen = set()
    for p in d["pairs"]:
        pair = p["pair"]
        if pair not in PAIRS or pair in seen or p["state"] not in ("available","missing","review_required"):
            raise ValueError("pair/state")
        seen.add(pair)
        history = []
        prev = None
        if len(p["history"]) > 90: raise ValueError("history limit")
        for r in p["history"]:
            day = date.fromisoformat(r["date"])
            rate = r["rate"]
            obs = stamp(r["first_observed_at"])
            rev = r["revision"]
            if day.isoformat() != r["date"] or (prev is not None and day <= prev) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?",rate) or len(rate)>32 or not Decimal(rate)>0 or obs.date()<day or obs>generated or type(rev) is not int or rev<0 or rev>9007199254740991:
                raise ValueError("observation")
            prev = day
            history.append({k:r[k] for k in ("date","rate","first_observed_at","revision")})
        if bool(history) != (p["state"]!="missing"): raise ValueError("missing state")
        if history and any(p["latest"].get(k)!=v for k,v in history[-1].items()): raise ValueError("latest mismatch")
        if not history and p["latest"] is not None: raise ValueError("missing latest")
        result.append({"pair":pair,"state":p["state"],"history":history})
    if seen != PAIRS: raise ValueError("incomplete pair catalog")
    return {"schema":"remura.public.fx.v1","data_kind":"official_reference_rate","attribution":"European Central Bank","generated_at":d["generated_at"],"pairs":result}
def main():
    source=Path("/srv/remura2/exports/fx-reference-v1.json")
    target=Path(__file__).with_name("fx-public.json")
    if source.stat().st_size>1000000: raise ValueError("source too large")
    result=project(json.loads(source.read_text()))
    if target.exists():
        old=json.loads(target.read_text())
        if stamp(result["generated_at"])<stamp(old["generated_at"]): raise ValueError("older export")
    with tempfile.NamedTemporaryFile(mode="w",dir=target.parent,delete=False,encoding="utf-8") as f:
        name=f.name
        try:
            json.dump(result,f,separators=(",",":"),ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
            os.replace(name,target)
        finally:
            if os.path.exists(name): os.unlink(name)
    print("BCE:",sum(len(p["history"]) for p in result["pairs"]),"observations;",len(result["pairs"]),"pairs;",result["generated_at"])
if __name__=="__main__": main()
