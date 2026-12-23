import csv,json,glob,hashlib,datetime,collections,sys
from decimal import Decimal
from pathlib import Path
tz=datetime.timezone(datetime.timedelta(hours=1))
def hh(t):return datetime.datetime.fromtimestamp(t/1000,tz).strftime('%H:%M')
def check(v,message):
 if not v:raise ValueError(message)
def unique(pairs):
 d={}
 for k,v in pairs:
  check(k not in d,'duplicate JSON field '+k);d[k]=v
 return d
def dec(s):return json.loads(s,parse_float=Decimal,object_pairs_hook=unique,parse_constant=lambda p:(_ for _ in ()).throw(ValueError(p)))
def load(path):
 p=Path(path); b=p.read_bytes()
 r=list(csv.DictReader(p.open(encoding='utf-8-sig',newline='')))
 check(all(set(x)=={'Data','Messaggio'} and x['Messaggio'] and x['Data'] for x in r),'CSV structure')
 for x in r: datetime.datetime.fromisoformat(x['Data'])
 return r,{'sha256':hashlib.sha256(b).hexdigest(),'size':len(b),'csv_records':len(r)}
def ohlcv(r):return [r[0][2],max(x[3] for x in r),min(x[4] for x in r),r[-1][5],sum(x[6] for x in r)]
def validate_rows(rows,b,e):
 check(e-b==300000 and b%300000==0,'bad M5 interval')
 check(len(rows)==5,'bad count')
 for i,row in enumerate(rows):
  check(len(row)==7 and row[:2]==[b+i*60000,b+(i+1)*60000],'M1 identity')
  o,h,l,c,v=row[2:]
  check(all(isinstance(x,(int,Decimal)) and not isinstance(x,bool) for x in row) and l<=min(o,c)<=max(o,c)<=h and v>=0,'M1 shape')
def validate_chart(c):
 check(len(c)==5 and all(isinstance(x,(int,Decimal)) and not isinstance(x,bool) for x in c),'chart shape')
 o,h,l,x,v=c;check(l<=min(o,x)<=max(o,x)<=h and v>=0,'chart values')
def validate_qa(r,kind):
 expect={'154B':'remura.qa.m5shift.reconcile.v1','152':'remura.qa.m1.reconcile.v1'}[kind]
 check(r['schema']==expect and r['symbol']=='OANDA:XAGUSD' and r['session']=='regular' and r['mintick']==Decimal('0.00001') and r['contiguous'] is True,'QA identity')
 b,e=r['bar_open_ms'],r['bar_close_ms'];validate_rows(r['m1'],b,e)
 validate_chart(r['m5_previous_chart'] if kind=='154B' else r['m5'])
 check(60000<=r['observed_ms']-e<=240000,'QA observation window')
 check(r['first_next_m1_ms']==e if kind=='154B' else r['capture_close_ms']==e+60000,'QA bar identity')
def same_except_clock(a,b):return {k:v for k,v in a.items() if k!='observed_ms'}=={k:v for k,v in b.items() if k!='observed_ms'}
def run(paths):
 files={};rd={}
 for k,p in paths.items():rd[k],files[k]=load(p)
 wire={};meta={};refs={}
 for row in rd['rc35']:
  pre,kind,raw=row['Messaggio'].split('|',2);check(pre=='R160','prefix')
  r=dec(raw)
  if kind=='WIRE':
   s=r['snapshot'];e=s['bar_close_ms'];b=s['bar_open_ms'];event=s['event_id']
   check(e not in wire and r['schema']=='remura.tv.flow.science.v3.codec1' and s['schema']=='remura.tv.flow.science.snapshot.v3','wire dup/schema')
   check(s['symbol']==r['configuration']['symbol']==r['chart']['ticker_standard']=='OANDA:XAGUSD' and s['timeframe']==r['configuration']['timeframe']=='5' and s['version']==r['configuration']['indicator_version']=='1.0.0-rc3.5' and s['profile']==r['configuration']['profile']=='profile-1' and r['clock']['chart_session']=='regular' and r['clock']['bar_duration_ms']==300000 and s['confirmed'] is True and s['realtime'] is True and r['chart']['mintick']==Decimal('0.00001') and r['chart']['volume_type']=='tick','wire identity')
   check(event==f'OANDA:XAGUSD|regular|5|{e}|profile-1|1.0.0-rc3.5','event id')
   check(r['clock']['utc_close']==datetime.datetime.fromtimestamp(e/1000,datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S%z'),'utc close')
   check(r['clock']['rome_close']==datetime.datetime.fromtimestamp(e/1000,tz).strftime('%Y-%m-%dT%H:%M:%S%z'),'rome close')
   check(s['sent_clock_ms']>=e,'wire clock')
   rr=r['m1']['rows'];check(r['m1']['status']=='COMPLETE_ARRAY','m1 status');validate_rows(rr,b,e)
   chart=[s['ohlc'][f] for f in ('open','high','low','close')]+[r['chart']['volume']];validate_chart(chart)
   ag=ohlcv(rr);q=r['delta_qa']
   check(q['m1_count']==5 and q['m1_total_volume']==ag[-1] and q['m1_minus_m5_volume']==ag[-1]-chart[-1],'reported volume')
   # All observed values are exact on this sample; no tolerance added.
   check(q['m1_m5_ohlc_match']==(ag[:4]==chart[:4]) and q['m1_m5_volume_match']==(ag[-1]==chart[-1]),'reported flags')
   wire[e]=(r,chart,ag)
  elif kind=='META':
   check(r['event_id'] not in meta,'duplicate META');meta[r['event_id']]=r
  elif kind=='REF':refs.setdefault(r['event_id'],[]).append(r)
  else:raise ValueError('unknown log record')
 check(set(meta)==set(refs)=={w[0]['snapshot']['event_id'] for w in wire.values()},'unpaired META/REF')
 for r,c,a in wire.values():
  event=r['snapshot']['event_id'];m=meta[event]
  check(0<=m['observed_ms']-r['snapshot']['sent_clock_ms']<=1000,'immediate QA clock delta')
  check(all(x['observed_ms']==m['observed_ms'] for x in refs[event]),'reference clock')
 groups={}
 for k in ('154B','152'):
  group={}
  for row in rd[k]:
   r=dec(row['Messaggio']);validate_qa(r,k);group.setdefault(r['bar_close_ms'],[]).append(r)
  for e,rs in group.items():
   check(all(same_except_clock(rs[0],x) for x in rs),'conflicting duplicate')
  groups[k]=group
 common=sorted(set(wire)&set(groups['154B'])&set(groups['152']))
 check(len(common)>=6 and all(y-x==300000 for x,y in zip(common,common[1:])),'common consecutive')
 check(set(groups['154B'])==set(groups['152'])==set(common),'unpaired QA')
 bars=[]
 for e in sorted(wire):
  r,c,a=wire[e];q=r['delta_qa'];m=meta[r['snapshot']['event_id']]
  o={'close_ms':e,'close_rome':hh(e),'original_chart':c,'original_m1':a,'original_ohlcv_match':a==c,'original_science_eligible':q['science_eligible'],'original_reason':q['reason'],'original_sent_delay_ms':r['snapshot']['sent_clock_ms']-e,'original_lookback_ready':q['lookback_ready'],'original_footprint_status':m['actual_status'],'original_footprint_sent':m['actual_sent'],'original_footprint_total':m['total_rows'],'original_vwap_day_coverage':r['vwap_day']['coverage_contiguous_from_anchor'],'original_vwap_week_coverage':r['vwap_week']['coverage_contiguous_from_anchor']}
  if e in common:
   ss=groups['154B'][e];ii=groups['152'][e];s=ss[0];i=ii[0];sr=s['m1'];ir=i['m1'];orig=r['m1']['rows']
   o.update(shifted_chart=s['m5_previous_chart'],independent_chart=i['m5'],shifted_m1=ohlcv(sr),independent_m1=ohlcv(ir),shifted_observed_delay_ms=[x['observed_ms']-e for x in ss],independent_observed_delay_ms=[x['observed_ms']-e for x in ii],shifted_ohlcv_match=ohlcv(sr)==s['m5_previous_chart'],independent_ohlcv_match=ohlcv(ir)==i['m5'],m5_all_exact=c==s['m5_previous_chart']==i['m5'],later_m1_all_exact=sr==ir,changed_m1=[{'minute':n+1,'original':x,'shifted':y,'independent':z} for n,(x,y,z) in enumerate(zip(orig,sr,ir)) if x!=y or x!=z])
  bars.append(o)
 matched=[x for x in bars if x['close_ms'] in common]
 return {'test':'R2-NEW.163','symbol':'OANDA:XAGUSD','session':'regular','files':files,'common_count':len(common),'common_start':hh(common[0]),'common_end':hh(common[-1]),'original_match':sum(x['original_ohlcv_match'] for x in matched),'shifted_match':sum(x['shifted_ohlcv_match'] for x in matched),'independent_match':sum(x['independent_ohlcv_match'] for x in matched),'m5_exact':sum(x['m5_all_exact'] for x in matched),'later_m1_exact':sum(x['later_m1_all_exact'] for x in matched),'original_m1_exact_rows':sum(5-len(x['changed_m1']) for x in matched),'duplicates_152':sum(len(v)-1 for v in groups['152'].values()),'bars':bars,'limits':['Observational single-feed sample. No provider refetch proof. OHLCV reconciliation only, not a retrospective delta/CVD/footprint/VWAP certification. Duplicate same-content native logs counted once; clocks retained. Screenshots not supplied. No native webhook test.']}
if __name__=='__main__':
 result=run(dict(zip(('rc35','154B','152'),sys.argv[1:])))
 # Decimal as string for exact preserved lexemes in report, source remains authoritative.
 print(json.dumps(result,default=str,indent=2))
