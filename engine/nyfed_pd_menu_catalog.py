"""R2-NEW.094: exact-regime public NY Fed menu labels, separate from full descriptions."""
import argparse,collections,hashlib,json,os,re,sqlite3,tempfile
from pathlib import Path
from datetime import datetime,timezone
from collectors.nyfed_pd_history import REGIMES
from engine.nyfed_pd_key_catalog import ATTRIBUTION,TERMS

VERSION="R2-NEW.094"
MENU_URL="https://markets.newyorkfed.org/read?productCode=refdata&targetProductCode=40&group=menu"
MAX_BYTES=8*1024**2
def digest(b):return hashlib.sha256(b).hexdigest()
def bounded(p):
    with p.open("rb") as f:b=f.read(MAX_BYTES+1)
    if not 0<len(b)<=MAX_BYTES:raise ValueError("size")
    return b
def read_menu(raw):
    obj=json.loads(raw)
    if len(obj["data"])!=1 or len(obj["data"][0]["referenceData"])!=1:raise ValueError("menu envelope")
    return obj["data"][0]["referenceData"][0]["pd"]["menu"]
def menu_paths(tree):
    out=collections.defaultdict(list)
    def walk(t,crumbs=(),keys=()):
        if not isinstance(t,dict) or len(keys)>20:raise ValueError("menu structure")
        for key,node in t.items():
            if not isinstance(node,dict) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}",key):raise ValueError("menu key")
            label=node["label"];typ=node.get("type");col=node.get("column_name");children=node.get("submenu")
            if not isinstance(label,str) or not label.strip() or len(label)>16000 or typ not in ("menu","table-columns","table",None) or (col is not None and (not isinstance(col,str) or not col.strip())):raise ValueError("label/type")
            if children is not None and (not isinstance(children,dict) or not children):raise ValueError("children")
            path=crumbs+(label,);keypath=keys+(key,)
            out[key].append({"labels":list(path),"keys":list(keypath),"node_type":typ,"column_name":col,"has_children":children is not None})
            if children is not None:walk(children,path,keypath)
    walk(tree)
    return out
def classify(candidates):
    if len(candidates)==1 and not candidates[0]["has_children"] and candidates[0]["node_type"] in ("table",None):return "official_menu_exact_leaf"
    if len(candidates)>1:return "ambiguous_menu_paths"
    if candidates:return "nonleaf_menu_only"
    return "unavailable"
def enrich(base,menus,source,base_sha):
    expected={r[0]:(r[1],r[2]) for r in REGIMES}
    if set(menus)!=set(expected) or {r["regime"] for r in base["regimes"]}!=set(expected):raise ValueError("regimes")
    seen=set()
    for r in base["regimes"]:
        regime=r["regime"];start,end=expected[regime];m=menus[regime]
        if (r["regime_start"],r["regime_end"])!=(start,end) or m["startdate"]!=start or (m["enddate"]!=end and not (regime=="SBN2024" and end=="9999-12-31" and m["enddate"]=="2099-01-01")):raise ValueError("regime dates")
        paths=menu_paths(m["jsonMenu"])
        stat=collections.Counter()
        for row in r["series"]:
            key=row["keyid"];ident=(regime,key)
            if ident in seen:raise ValueError("duplicate observation key")
            seen.add(ident)
            candidates=paths.get(key,[])
            status=classify(candidates)
            row["menu_status"]=status
            row["menu_paths"]=candidates
            # Keep full official description fields unchanged. Never promote hierarchy to definition.
            row["semantic_coverage"]="full_catalog_description" if row["description_status"]=="official_exact_regime" and row["description"] else status
            stat[row["semantic_coverage"]]+=1
        if sum(stat.values())!=r["keys"]:raise ValueError("coverage")
        r["semantic_coverage_counts"]=dict(stat)
        r["public_menu_regime_label"]=m["label"]
        r["public_menu_end"]=m["enddate"]
    base["version"]=VERSION
    base["generated_at"]=datetime.now(timezone.utc).isoformat()
    base["base_catalog_sha256"]=base_sha
    base["menu_source"]=source
    base["semantic_note"]="Exact provider key and regime only. Menu paths are original navigation labels, not full FR2004 definitions; ambiguities retained and not promoted, no guessed units or cross-regime stitching. Menu receipt is not historical point-in-time."
    return base
def build(root,dst):
    priv=root/"private";d=priv/"nyfed-pd-discovery-094"
    raw=bounded(d/"menu.json");src=json.loads(bounded(d/"menu-receipt.json"))
    if src["url"]!=MENU_URL or src["sha256"]!=digest(raw) or src["bytes"]!=len(raw) or datetime.fromisoformat(src["received_at"]).utcoffset() is None:raise ValueError("receipt")
    b=bounded(priv/"nyfed-pd-key-catalog-v1.json");base=json.loads(b)
    if base["version"]!="R2-NEW.080":raise ValueError("base version")
    with sqlite3.connect((priv/"nyfed-pd-history.sqlite").resolve().as_uri()+"?mode=ro",uri=True) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        c=db.execute("select id,received_at from captures").fetchall()
        if c!=[(base["historical_capture"]["sha256"],base["historical_capture"]["received_at"])]:raise ValueError("capture")
        actual=db.execute("select regime,keyid,count(*),count(value_numeric),min(asof_date),max(asof_date) from observations group by regime,keyid").fetchall()
        expected=[(r["regime"],s["keyid"],s["observations"],s["numeric_observations"],s["first_asof"],s["last_asof"]) for r in base["regimes"] for s in r["series"]]
        if sorted(actual)!=sorted(expected):raise ValueError("inventory mismatch")
    result=enrich(base,read_menu(raw),src,digest(b))
    fd,tmp=tempfile.mkstemp(prefix=".nyfed-catalog-v2-",dir=dst.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(result,f,ensure_ascii=False,sort_keys=True,separators=(",",":"));f.write("\n");f.flush();os.fsync(f.fileno())
        os.link(tmp,dst)
    finally:os.unlink(tmp)
    return {r["regime"]:r["semantic_coverage_counts"] for r in result["regimes"]}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);a=p.parse_args()
    dst=a.root/"private/nyfed-pd-key-catalog-v2.json"
    print(json.dumps(build(a.root,dst),sort_keys=True))
    return 0
if __name__=="__main__":raise SystemExit(main())
