"""Synthetic test of the log verifier using an existing isolated .159 historical fixture."""
import copy,gzip,json,unittest
from verify_pine_160 import *

def fixture():
    with gzip.open(ROOT/'private/tv-qa-159/full-fixtures.jsonl.gz','rt') as f:
        for line in f:
            x=parse_lex(json.loads(line)['wire'])
            if x['snapshot']['symbol'] in ('OANDA:XAGUSD','OANDA:XAUUSD') and x['clock']['chart_session']=='regular' and x['snapshot']['profile']=='profile-1' and int(x['footprint_detail']['sent_rows'])>0:break
        else:raise ValueError('no suitable synthetic fixture')
    f=x.pop('footprint_detail')
    rows=decode(f['rows']) if type(f['rows']) is dict else lexical_rows(f['rows'])
    core=lexical_json(x)[:-1]
    budget=max(0,36000-len(core)-512)
    n,a,s,b,best=candidate(rows,budget)
    need(best['sent_rows']==len(rows),'fixture budget')
    # Deliberately model only the already-observed ladder, not missing historical rows.
    f['total_rows']=Lex(str(len(rows)));f['sent_rows']=Lex(str(len(rows)))
    f['status']='COMPLETE_ARRAY';f['rows']=parse_lex(best['text'])
    wire=core+',"footprint_detail":'+lexical_json(f)+'}'
    key={'event_id':x['snapshot']['event_id'],'observed_ms':int(x['snapshot']['sent_clock_ms'])}
    m=dict(key,total_rows=len(rows),legacy_sent=n,stream_sent=s,legacy_chars=a,stream_chars=b,budget=budget,core_chars=len(core),reference_count=len(rows),selected=best['encoding'],actual_status='COMPLETE_ARRAY',actual_sent=len(rows),actual_encoding=best['encoding'],wire_chars=len(wire))
    mlog='R160|META|'+compact(m)
    refs=[]
    for i in range(0,len(rows),20):
        rr=rows[i:i+20]
        prefix=compact(dict(key,first=i,count=len(rr)))[:-1]
        refs.append('R160|REF|'+prefix+',"rows":'+legacy(rr)+'}')
    return [mlog,'R160|WIRE|'+wire]+refs

class T(unittest.TestCase):
    def setUp(self):self.m=fixture()
    def test_exact(self):self.assertEqual(verify_messages(self.m)[0]['parity'],'EXACT_SENT_PREFIX')
    def test_duplicate(self):self.assertEqual(len(verify_messages(self.m+self.m)),1)
    def test_missing(self):
        with self.assertRaises(ValueError):verify_messages(self.m[:-1])
    def test_meta(self):
        z=json.loads(self.m[0].split('|',2)[2]);z['legacy_sent']+=1
        self.m[0]='R160|META|'+compact(z)
        with self.assertRaises(ValueError):verify_messages(self.m)
    def test_wire_missing(self):
        with self.assertRaises(ValueError):verify_messages(self.m[:1]+self.m[2:])
    def test_reference_mutation(self):
        z=parse_lex(self.m[2].split('|',2)[2]);z['rows'][0][0]=Lex('123.456')
        self.m[2]='R160|REF|'+lexical_json(z)
        with self.assertRaises(ValueError):verify_messages(self.m)
    def test_model_small_budget(self):
        self.assertEqual(candidate([['1']*6+[False,True]],0)[4]['encoding'],'none')
    def test_no_logs(self):
        with self.assertRaises(ValueError):verify_messages(['unrelated'])
if __name__=='__main__':unittest.main()
