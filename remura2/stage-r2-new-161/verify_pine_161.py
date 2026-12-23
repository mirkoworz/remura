"""R2-NEW.161 on-chart log-only verifier. No network, no production writes."""
import argparse,csv,hashlib,json,sys
from collections import defaultdict
from pathlib import Path
ROOT=Path('/srv/remura2')
sys.path.insert(0,str(ROOT/'stage-r2-new-158'))
from codec_transport_158 import parse_lex,lexical_json,lexical_rows,Lex,verify,wire_sha
from footprint_codec_156 import ENCODING,OVERHEAD,MAX_ROWS,token_ok,legacy,lexical_row,encode,compact,choose,decode

def need(ok,msg):
    if not ok: raise ValueError(msg)

def candidate(rows,budget):
    n=0; used=2
    for row in rows:
        added=len(lexical_row(row))+(n>0)
        if used+added>budget:break
        n+=1;used+=added
    obj,s=encode(rows,budget) if budget>=OVERHEAD else ({"encoding":ENCODING,"rows":""},0)
    return n,used,s,len(compact(obj)),choose(rows,budget)

def source_row(r):
    need(type(r) is list and len(r)==8 and all(type(t) in (Lex,type(None)) for t in r[:6]) and all(type(v) is bool for v in r[6:]),'reference shape')
    return [str(t) if type(t) is Lex else 'null' for t in r[:6]]+r[6:]

def verify_messages(messages):
    groups=defaultdict(lambda:defaultdict(set))
    for msg in messages:
        if not msg.startswith('R160|'):continue
        _,kind,body=msg.split('|',2)
        need(kind in ('META','WIRE','REF'),'unknown message type')
        x=parse_lex(body)
        event=(x.get('snapshot',{}).get('event_id') if kind=='WIRE' and 'snapshot' in x else x.get('event_id'))
        need(type(event) is str,'missing event ID')
        groups[event][kind].add(body)
    need(groups,'no R160 messages')
    results=[]
    for event,g in sorted(groups.items()):
        need(len(g['META'])==len(g['WIRE'])==1,'missing or conflicting META/WIRE')
        m=json.loads(next(iter(g['META']))); wire=next(iter(g['WIRE']))
        raw=wire.encode('utf-8')
        v=verify(raw,wire_sha(raw))
        fields=('total_rows','legacy_sent','stream_sent','legacy_chars','stream_chars','budget','core_chars','reference_count','actual_sent','wire_chars','observed_ms')
        need(all(type(m[k]) is int and m[k]>=0 for k in fields),'invalid meta numbers')
        total=m['total_rows']; refn=m['reference_count']; budget=m['budget']
        need(0<=refn<=min(total,MAX_ROWS) and budget==max(0,36000-m['core_chars']-512),'reference count/budget')
        need(v.meta.event==event and v.meta.symbol in ('OANDA:XAGUSD','OANDA:XAUUSD') and event.split('|')[1:3]==['regular','5'] and event.split('|')[4]=='profile-1','scope')
        need(m['wire_chars']==len(wire)<=36000 and m['actual_status']==v.meta.footprint_status and m['actual_sent']==v.sent_rows and m['actual_encoding']==v.encoding,'wire/meta mismatch')
        # Pine reads timenow separately during snapshot assembly and QA logging.
        # Diagnostic only, fail on negative or >1000 ms, no changes to raw or receiver clock.
        qa_clock_delta_ms=None if v.meta.sent_ms is None else m['observed_ms']-v.meta.sent_ms
        if qa_clock_delta_ms is not None:need(0<=qa_clock_delta_ms<=1000,'observed clock outside QA bound')
        refs={}
        for body in g['REF']:
            z=json.loads(body); zz=parse_lex(body)
            first=z['first']; count=z['count']
            need(z['event_id']==event and z['observed_ms']==m['observed_ms'],'reference identity')
            need(type(first) is int and type(count) is int and 0<=first<refn and 0<count<=refn-first and len(zz['rows'])==count,'reference bounds')
            for i,r in enumerate(zz['rows'],first):
                need(i not in refs,'overlap')
                refs[i]=source_row(r)
        need(set(refs)==set(range(refn)),'missing reference chunk')
        rows=[refs[i] for i in range(refn)]
        valid=[]
        for r in rows:
            if not all(token_ok(t) for t in r[:6]):break
            valid.append(r)
        need(len(valid)>=refn-1,'more observations after invalid token')
        n,a,s,b,best=candidate(valid,budget)
        need((n,a,s,b,best['encoding'])==(m['legacy_sent'],m['legacy_chars'],m['stream_sent'],m['stream_chars'],m['selected']),'adaptive mismatch')
        st=m['actual_status']
        if st!='CORE_SIZE_LIMIT':
            x=parse_lex(wire); f=x['footprint_detail']
            p=wire.rfind(',"footprint_detail":')
            need(p==m['core_chars'] and int(f['total_rows'])==total,'core/total mismatch')
            if st in ('EMPTY','UNAVAILABLE','DISABLED'):
                need(refn==n==s==0,'unexpected reference rows')
            else:
                if refn<min(total,MAX_ROWS) and not (budget<2 and budget<OVERHEAD):
                    need(refn>max(n,s),'premature source stop')
                if st!='ENVELOPE_SIZE_LIMIT':
                    expected='COMPLETE_ARRAY' if best['sent_rows']==total else 'PARTIAL_COUNT_LIMIT' if best['sent_rows']==MAX_ROWS else 'PARTIAL_SIZE_LIMIT'
                    need(st==expected and v.sent_rows==best['sent_rows'] and v.encoding==best['encoding'],'adaptive result/status')
                    need(lexical_json(f['rows'])==best['text'],'exact encoding mismatch')
                    expected_sha=wire_sha(legacy(valid[:v.sent_rows]).encode('ascii')) if v.sent_rows else None
                    need(v.row_sha==expected_sha,'row digest mismatch')
        else:
            need(v.sent_rows==0,'error unexpectedly contains rows')
        results.append({'event':event,'status':st,'qa_clock_delta_ms':qa_clock_delta_ms,'encoding':v.encoding,'total':total,'sent':v.sent_rows,'legacy':n,'stream':s,'reference_count':refn,'row_sha':v.row_sha,'wire_sha':v.raw_sha,'parity':('EXACT_SENT_PREFIX' if v.sent_rows else 'NO_ROWS_TO_COMPARE')})
    return results

def verify_csv(path):
    with path.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        col=next((x for x in ('Messaggio','Message') if x in (reader.fieldnames or [])),None)
        need(col is not None,'CSV message column')
        return verify_messages(r[col] for r in reader)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('csv',type=Path);a=p.parse_args()
    print(json.dumps(verify_csv(a.csv),indent=2))
