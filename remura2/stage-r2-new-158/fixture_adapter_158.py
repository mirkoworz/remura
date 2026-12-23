"""Fixture adapter only: intentionally synthetic wire derived from historical raw.
Never submit output to live endpoints or treat its candidate timestamps as live observations.
"""
import sqlite3,zlib
from contextlib import closing
from codec_transport_158 import ROOT,old,parse_lex,lexical_json,lexical_rows,wire_sha,SCHEMA,VERSION
from semantics_158 import MODEL
from footprint_codec_156 import choose,encode,legacy
from engine import tv_science_v3_compact_pack as pack

def load_raw(digest,canary):
    p=ROOT/'private';db=p/('tv-rc34-xag-canary-146.sqlite' if canary else 'tv-v3-production-real.sqlite')
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:
        c.execute('PRAGMA query_only=ON')
        fields='compressed' if canary else 'compressed,cold_partition'
        rec=c.execute('SELECT '+fields+' FROM packets WHERE sha256=?',(digest,)).fetchone()
        if rec is None:raise KeyError(digest)
        raw=zlib.decompress(rec[0]) if rec[0] is not None else pack.get(p/'compact-packs'/rec[1],digest)[1]
        assert wire_sha(raw)==digest
        return raw

def candidate_core(original):
    old.validate(original)
    x=parse_lex(original)
    x['schema']=SCHEMA;s=x['snapshot'];s['version']=VERSION;s['event_id']=s['event_id'].rsplit('|',1)[0]+'|'+VERSION
    x['configuration']['indicator_version']=VERSION
    x['cvd']['model']=MODEL # explicit synthetic identity translation; not new market observation
    return x

def wire(x):return lexical_json(x).encode('ascii')

def convert(original,mode='adaptive'):
    x=candidate_core(original);f=x['footprint_detail'];original_rows=f['rows'];rows=lexical_rows(original_rows)
    f['rows']=None;budget=old.MAX_CHARS-len(wire(x))+4
    if mode=='adaptive':
        candidate=choose(rows,min(36000,budget))
        if candidate['sent_rows']!=len(rows):raise ValueError('fixture cannot keep all stored rows')
        f['rows']=parse_lex(candidate['text'])
    elif mode=='stream':
        obj,n=encode(rows,min(36000,budget));assert n==len(rows);f['rows']=obj
    elif mode=='legacy':f['rows']=original_rows
    else:raise ValueError('mode')
    raw=wire(x);assert len(raw)<=old.MAX_CHARS
    return raw,wire_sha(legacy(rows).encode()),len(rows)
