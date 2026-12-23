"""R2-NEW.156 bounded streaming lexical footprint codec; staging only.
Preserves six JSON numeric/null lexemes and two flags, no arithmetic reconstruction.
Transport candidate is NOT compatible with the unmodified v3 validator.
"""
import json,re
MAX_ROWS=2048
MAX_WIRE=36000
MAX_TOKEN=64
ENCODING="stream-dict-prefix-v1"
DIGITS="0123456789abcdefghijklmnopqrstuvwxyz"
PREFIXES=(16,12,8,6,4)
TOKEN=re.compile(r"(?:null|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)\Z",re.ASCII)
CODE=re.compile(r"(?:0|[1-9a-z][0-9a-z]{0,2})\Z",re.ASCII)
def compact(x):return json.dumps(x,separators=(",",":"),ensure_ascii=True)
OVERHEAD=len(compact({"encoding":ENCODING,"rows":""}))
def token_ok(t):return type(t) is str and 0<len(t)<=MAX_TOKEN and TOKEN.fullmatch(t) is not None
def b36(n):
    if type(n) is not int or not 0<=n<36**3:raise ValueError("base36 bounds")
    if n<36:return DIGITS[n]
    if n<1296:return DIGITS[n//36]+DIGITS[n%36]
    return DIGITS[n//1296]+DIGITS[(n//36)%36]+DIGITS[n%36]
def un36(s):
    if not CODE.fullmatch(s):raise ValueError("base36 code")
    return int(s,36)
def verify_row(r):
    if not isinstance(r,list) or len(r)!=8 or not all(token_ok(t) for t in r[:6]) or any(type(v) is not bool for v in r[6:]):
        raise ValueError("invalid row")
def lexical_row(r):
    verify_row(r)
    return "["+",".join(r[:6]+["true" if v else "false" for v in r[6:]])+"]"
def legacy(rows):return "["+",".join(map(lexical_row,rows))+"]"
def prefix(t,p):
    return next((n for n in PREFIXES if len(p)>=n and len(t)>=n and t[:n]==p[:n]),0)
def encode(rows,budget=MAX_WIRE):
    if type(budget) is not int or not OVERHEAD<=budget<=MAX_WIRE:raise ValueError("wire budget")
    if not isinstance(rows,list):raise ValueError("rows")
    d={};prev=[""]*6;parts=[];used=OVERHEAD
    for r in rows[:MAX_ROWS]:
        verify_row(r)
        cells=[]
        for i,t in enumerate(r[:6]):
            if t in d:cell=b36(d[t])
            else:
                d[t]=len(d);n=prefix(t,prev[i])
                cell="~"+b36(n)+":"+t[n:] if n else "!"+t
            prev[i]=t;cells.append(cell)
        line=",".join(cells+[str(int(r[6])+2*int(r[7]))])
        added=len(line)+bool(parts)
        if used+added>budget:break
        parts.append(line);used+=added
    obj={"encoding":ENCODING,"rows":";".join(parts)}
    assert len(compact(obj))==used
    return obj,len(parts)
def decode(obj,expected_rows=None):
    if type(obj) is not dict or set(obj)!={"encoding","rows"} or obj["encoding"]!=ENCODING or type(obj["rows"]) is not str:
        raise ValueError("codec shape")
    stream=obj["rows"]
    if not stream.isascii() or len(compact(obj))>MAX_WIRE:raise ValueError("wire limit")
    lines=stream.split(";") if stream else []
    if len(lines)>MAX_ROWS:raise ValueError("row limit")
    if expected_rows is not None and (type(expected_rows) is not int or expected_rows!=len(lines)):raise ValueError("row count")
    d=[];seen=set();prev=[""]*6;out=[]
    for line in lines:
        cells=line.split(",")
        if len(cells)!=7 or cells[-1] not in ("0","1","2","3"):raise ValueError("row shape/mask")
        row=[]
        for i,cell in enumerate(cells[:6]):
            new=cell.startswith(("!","~"))
            if cell.startswith("!"):t=cell[1:]
            elif cell.startswith("~"):
                value=cell[1:].split(":",1)
                if len(value)!=2:raise ValueError("prefix shape")
                n=un36(value[0])
                if n not in PREFIXES or n>len(prev[i]):raise ValueError("prefix bounds")
                t=prev[i][:n]+value[1]
            else:
                j=un36(cell)
                if j>=len(d):raise ValueError("unknown reference")
                t=d[j]
            if new:
                if not token_ok(t) or t in seen or len(d)>=MAX_ROWS*6:raise ValueError("new token")
                seen.add(t);d.append(t)
            row.append(t);prev[i]=t
        m=int(cells[-1]);out.append(row+[bool(m&1),bool(m&2)])
    return out
def choose(rows,budget):
    if type(budget) is not int or not 0<=budget<=MAX_WIRE:raise ValueError("budget")
    if not isinstance(rows,list):raise ValueError("rows")
    legacy_parts=[];used=2
    for r in rows[:MAX_ROWS]:
        text=lexical_row(r)
        added=len(text)+bool(legacy_parts)
        if used+added>budget:break
        legacy_parts.append(text);used+=added
    best={"encoding":"legacy","sent_rows":len(legacy_parts),"text":"["+",".join(legacy_parts)+"]"} if legacy_parts else {"encoding":"none","sent_rows":0,"text":"null"}
    if budget>=OVERHEAD:
        obj,n=encode(rows,budget)
        text=compact(obj)
        if n>best["sent_rows"] or (n>0 and n==best["sent_rows"] and len(text)<len(best["text"])):
            best={"encoding":ENCODING,"sent_rows":n,"text":text}
    return best
