#!/usr/bin/env python3
"""D.003: verifica additiva ancore D/W, senza modificare criteri_v2 o giudice numerico di Claude.
Uso: python3 verifica_ancore_d003.py OMBRA.csv ANCHOR.csv
0: gate congiunto superato; 1: non superato (scarto numerico/ancore); 2: insufficiente; 3: log non valido.
Confronta due implementazioni Pine sulla stessa sorgente TradingView, non due feed indipendenti.
"""
from __future__ import annotations
import csv, io, json, pathlib, sys
import analizza_ombra as A

TAG='R311|ANCHOR|'; SCHEMA='remura.anchor.reference.d003.v1'
CONTEXT=('symbol','tf','standard','first_time','last_time','chart_bars')


def parse_reference(text):
    if '""schema""' in text:
        lines=[c for row in csv.reader(io.StringIO(text)) for c in row if TAG in c]
    else:
        lines=[x[x.index(TAG):] for x in text.splitlines() if TAG in x]
    output={'RST':[], 'SUM':[]}
    for line in lines:
        kind,_,payload=line[line.index(TAG)+len(TAG):].strip().partition('|')
        if kind not in output: raise ValueError(f'Riferimento: tipo {kind!r} non ammesso')
        r=json.loads(payload,object_pairs_hook=A._unique,parse_constant=A._constant)
        if type(r) is not dict: raise ValueError('Riferimento: oggetto atteso')
        output[kind].append(r)
    if len(output['SUM'])!=1: raise ValueError('Riferimento: atteso un solo riepilogo')
    s=output['SUM'][0]
    if set(s)!={'schema',*CONTEXT,'D','W'} or s['schema']!=SCHEMA: raise ValueError('Riferimento: schema/campi errati')
    if any(type(s[k]) is not str for k in ('symbol','tf')) or type(s['standard']) is not bool or any(type(s[k]) is not int for k in ('first_time','last_time','chart_bars','D','W')): raise ValueError('Riferimento: tipi errati')
    if not s['first_time']<s['last_time'] or s['chart_bars']<2 or min(s['D'],s['W'])<0: raise ValueError('Riferimento: intervallo o conteggi invalidi')
    for r in output['RST']:
        if set(r)!={'T','t','i'} or r['T'] not in 'DW' or len(r['T'])!=1 or type(r['t']) is not int or type(r['i']) is not int or not (s['first_time']<r['t']<=s['last_time'] and 0<r['i']<s['chart_bars']): raise ValueError('Riferimento: riga reset non valida')
    out={}
    for T in 'DW':
        items=sorted((r for r in output['RST'] if r['T']==T),key=lambda r:r['i'])
        if len(items)!=s[T] or any(x['i']>=y['i'] or x['t']>=y['t'] for x,y in zip(items,items[1:])): raise ValueError(f'Riferimento {T}: reset duplicati/incoerenti')
        out[T]=items
    return s,out


def gate(ombra,reference):
    s=A.validate(ombra); numeric=A.judge(ombra)
    ref,anchors=reference
    if any(type(s[k]) is not type(ref[k]) or s[k]!=ref[k] for k in CONTEXT):
        return {'gate':'INSUFFICIENTE','motivo':'Stessi simbolo, timeframe, standard, prima/ultima barra e numero barre obbligatori','differenze':{k:[s[k],ref[k]] for k in CONTEXT if s[k]!=ref[k]},'numerico':numeric['esito']}
    if not numeric['contesto_ammesso']:
        return {'gate':'INSUFFICIENTE','motivo':'Contesto ombra non ammesso','numerico':numeric['esito']}
    mismatch=False; details={}
    for T in 'DW':
        xs=anchors[T]
        # L'ombra emette RST a k=3; esclude i reset con meno di tre barre prima del prossimo reset/fine storico.
        expected={r['t'] for j,r in enumerate(xs) if (xs[j+1]['i'] if j+1<len(xs) else ref['chart_bars'])-r['i']>=3}
        observed={r['t'] for r in ombra['RST'] if r['T']==T}
        d={'reset_ombra':s[T]['resets'],'reset_riferimento':ref[T],'campioni_attesi':len(expected),'campioni_ombra':len(observed),'campioni_mancanti_ms':sorted(expected-observed),'campioni_estranei_ms':sorted(observed-expected)}
        mismatch |= d['reset_ombra']!=d['reset_riferimento'] or expected!=observed
        details[T]=d
    anchor_status='MISMATCH' if mismatch else 'CONCORDE'
    result='NON_SUPERATO_ANCORAGGIO' if mismatch else {'ACCETTATA':'SUPERATO_LIMITATO','RESPINTA':'NON_SUPERATO_NUMERICO','INSUFFICIENTE':'INSUFFICIENTE'}[numeric['esito']]
    return {'gate':result,'ancore':anchor_status,'numerico':numeric['esito'],'dettaglio_ancore':details,'motivi_numerici':numeric['motivi'],'limite':'Test di ancore e calcolo sullo storico osservato, stesso feed; non certifica continuita del feed, redditivita o RC3.6.'}


def main(argv):
    try:
        if len(argv)!=2: raise ValueError(__doc__)
        logs=[pathlib.Path(x).read_text(encoding='utf-8-sig') for x in argv]
        report=gate(A.messages(logs[0]),parse_reference(logs[1])); print(json.dumps(report,indent=2,ensure_ascii=False))
        return {'SUPERATO_LIMITATO':0,'NON_SUPERATO_ANCORAGGIO':1,'NON_SUPERATO_NUMERICO':1,'INSUFFICIENTE':2}[report['gate']]
    except Exception as e:
        print(json.dumps({'gate':'LOG_NON_VALIDO','motivo':f'{type(e).__name__}: {e}'},ensure_ascii=False));return 3

if __name__=='__main__': sys.exit(main(sys.argv[1:]))
