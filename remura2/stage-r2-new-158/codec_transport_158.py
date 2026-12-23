"""R2-NEW.158 isolated candidate transport. No deployed receiver or live ACK.
Raw wire is the authority, decoded numeric tokens remain lexical; semantic view is ephemeral.
"""
import hashlib,hmac,json,sys
from pathlib import Path
ROOT=Path('/srv/remura2')
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'stage-r2-new-156'))
from collectors import tradingview_science_v3_dual_146 as old
from footprint_codec_156 import decode, legacy, token_ok, ENCODING, MAX_ROWS
from semantics_158 import validate_object,SCHEMA,ERROR,VERSION
from dataclasses import dataclass

class Lex(str): pass
def parse_lex(raw):
    return json.loads(raw,object_pairs_hook=old.pairs,parse_int=Lex,parse_float=Lex,parse_constant=old.invalid_constant)

def lexical_json(x):
    if type(x) is Lex:return str(x)
    if type(x) is dict:return '{'+','.join(json.dumps(k,ensure_ascii=True)+':'+lexical_json(v) for k,v in x.items())+'}'
    if type(x) is list:return '['+','.join(map(lexical_json,x))+']'
    return json.dumps(x,ensure_ascii=True,separators=(',',':'),allow_nan=False)

def lexical_rows(rows):
    if not isinstance(rows,list):raise ValueError('array')
    result=[]
    for r in rows:
        if not isinstance(r,list) or len(r)!=8 or any(type(t) not in (Lex,type(None)) for t in r[:6]) or any(type(t) is not bool for t in r[6:]):raise ValueError('row')
        row=[str(t) if type(t) is Lex else 'null' for t in r[:6]]+r[6:]
        if not all(token_ok(t) for t in row[:6]):raise ValueError('token')
        result.append(row)
    return result

def wire_sha(raw):return hashlib.sha256(raw).hexdigest()
@dataclass(frozen=True)
class Verified:
    meta:old.Envelope
    raw_sha:str
    encoding:str
    sent_rows:int
    row_sha:str|None
    row_bytes:int
    raw_bytes:int

def verify(raw,expected_sha):
    if not isinstance(raw,bytes) or not 0<len(raw)<=old.MAX_BODY:raise old.Reject(413,'body_size')
    if not isinstance(expected_sha,str) or len(expected_sha)!=64 or not hmac.compare_digest(wire_sha(raw),expected_sha):raise old.Reject(409,'wire_sha_mismatch')
    try:
        text=raw.decode('utf-8')
        if len(text)>old.MAX_CHARS:raise old.Reject(413,'character_limit')
        # Ordinary parse preserves existing semantic numeric behavior (finite floats).
        x=json.loads(text,object_pairs_hook=old.pairs,parse_float=old.finite_float,parse_constant=old.invalid_constant)
        old.require(type(x) is dict and x.get('schema') in (SCHEMA,ERROR))
        if x['schema']==ERROR:
            m=validate_object(x)
            return Verified(m,expected_sha,'none',0,None,0,len(raw))
        f=x['footprint_detail'];sent=old.count(f['sent_rows']);total=old.count(f['total_rows'])
        old.require(sent<=min(total,MAX_ROWS))
        payload=f['rows'];enc='none';rows=[]
        if sent:
            if type(payload) is dict:
                enc=ENCODING;rows=decode(payload,sent)
            elif type(payload) is list:
                old.require(len(payload)==sent)
                enc='legacy';rows=lexical_rows(parse_lex(text)['footprint_detail']['rows'])
            else:raise ValueError('sent shape')
            # Only bounded six numeric/null lexemes + bools. Never coerce tokens to JS Number.
            canonical=legacy(rows).encode('ascii')
            old.require(len(canonical)<=MAX_ROWS*410+2)
            # Convert for OLD semantic checks, never store normalized as original.
            f['rows']=json.loads(canonical,parse_float=old.finite_float,parse_constant=old.invalid_constant)
            row_sha=wire_sha(canonical);row_bytes=len(canonical)
        else:
            old.require(payload is None)
            row_sha=None;row_bytes=0
        m=validate_object(x)
        return Verified(m,expected_sha,enc,sent,row_sha,row_bytes,len(raw))
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError,OverflowError):
        raise old.Reject(400,'invalid_codec1') from None
