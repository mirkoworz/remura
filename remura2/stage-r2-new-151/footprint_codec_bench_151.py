"""Offline lexical dictionary benchmark. No payload mutation, no provider calls."""
import json, sqlite3, zlib, hashlib, collections
from pathlib import Path
ROOT=Path("/srv/remura2")
def compact_json(x):return json.dumps(x,separators=(",",":"),ensure_ascii=True)
def encode(rows):
    dictionary=[];index={};out=[]
    for row in rows:
        if len(row)!=8 or any(type(x) is not str for x in row[:6]) or any(type(x) is not bool for x in row[6:]):
            raise ValueError("unexpected footprint row")
        codes=[]
        for token in row[:6]:
            if token not in index:index[token]=len(dictionary);dictionary.append(token)
            codes.append(index[token])
        out.append(codes+[int(row[6])+2*int(row[7])])
    return {"encoding":"numeric-lexemes-dict-mask-v1","dict":dictionary,"rows":out}
def decode(x):
    d=x["dict"];out=[]
    for row in x["rows"]:
        if len(row)!=7 or any(type(v) is not int or v<0 or v>=len(d) for v in row[:6]) or type(row[6]) is not int or not 0<=row[6]<=3:
            raise ValueError("invalid code")
        out.append([d[v] for v in row[:6]]+[bool(row[6]&1),bool(row[6]&2)])
    return out
def b36(n):
    if type(n) is not int or n<0:raise ValueError("nonnegative")
    digits="0123456789abcdefghijklmnopqrstuvwxyz";out=""
    while n:out=digits[n%36]+out;n//=36
    return out or "0"
def encode_front(rows):
    x=encode(rows)
    d=sorted(x["dict"]);by={v:i for i,v in enumerate(d)}
    prev="";tokens=[]
    for token in d:
        # Json numeric lexemes contain neither : nor ;.
        if ":" in token or ";" in token or not token:raise ValueError("token delimiters")
        n=0
        while n<min(len(prev),len(token)) and prev[n]==token[n]:n+=1
        tokens.append(b36(n)+":"+token[n:]);prev=token
    codes=[]
    for row in x["rows"]:
        codes.append(".".join([b36(by[x["dict"][v]]) for v in row[:6]]+[b36(row[6])]))
    return {"encoding":"front-dict-b36-mask-v1","dict":";".join(tokens),"rows":";".join(codes)}
def decode_front(x):
    d=[];prev=""
    for segment in x["dict"].split(";"):
        prefix,suffix=segment.split(":",1);n=int(prefix,36)
        if not 0<=n<=len(prev):raise ValueError("prefix")
        token=prev[:n]+suffix
        if not token or (d and token<=prev):raise ValueError("ordered lexemes")
        d.append(token);prev=token
    return decode({"dict":d,"rows":[[int(v,36) for v in r.split(".")] for r in x["rows"].split(";")]})
def lexical_rows(rows):
    return "["+",".join("["+",".join(r[:6]+["true" if x else "false" for x in r[6:]])+"]" for r in rows)+"]"
def assess(raw,sha):
    assert hashlib.sha256(raw).hexdigest()==sha
    z=json.loads(raw,parse_int=str,parse_float=str);f=z["footprint_detail"];rows=f["rows"]
    if not isinstance(rows,list) or not rows:return None
    encoded=encode(rows);encoded_text=compact_json(encoded); assert decode(json.loads(encoded_text))==rows
    front=encode_front(rows);front_text=compact_json(front);assert decode_front(json.loads(front_text))==rows
    old=lexical_rows(rows);assert json.loads(old,parse_int=str,parse_float=str)==rows
    # Compare exactly the row array alone to the entire alternative row codec,
    # including dictionary+encoding overhead. No claim about final envelope.
    return {"symbol":z["chart"]["ticker_standard"],"close_ms":int(z["snapshot"]["bar_close_ms"]),
            "status":f["status"],"sent":len(rows),"total":int(f["total_rows"]),
            "legacy_row_bytes":len(old.encode()),"codec_bytes":len(encoded_text.encode()),
            "front_codec_bytes":len(front_text.encode()),"distinct_tokens":len(encoded["dict"]),"raw_bytes":len(raw),"sha":sha}
def run():
    can=ROOT/"private/tv-rc34-xag-canary-146.sqlite"
    main=ROOT/"private/tv-v3-production-real.sqlite";result=[]
    with sqlite3.connect("file:"+str(can)+"?mode=ro",uri=True) as db:
        for sha,z in db.execute("select sha256,compressed from packets order by close_ms"):
            result.append(assess(zlib.decompress(z),sha))
    with sqlite3.connect("file:"+str(main)+"?mode=ro",uri=True) as db:
        for sym in ["FX:EURUSD","OANDA:XAUUSD","COMEX_DL:SI1!","CME_MINI_DL:NQ1!"]:
            for sha,z in db.execute("select sha256,compressed from packets where symbol=? and compressed is not null and footprint_status='COMPLETE_ARRAY' order by close_ms desc limit 3",(sym,)):
                x=assess(zlib.decompress(z),sha)
                if x:result.append(x)
    return result
if __name__=="__main__":print(json.dumps(run(),separators=(",",":")))
