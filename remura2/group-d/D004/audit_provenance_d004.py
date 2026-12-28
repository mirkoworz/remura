import pathlib,csv,json,hashlib,collections,math
base=pathlib.Path('/srv/remura2/private')
files=[('161','tv-qa-161/XAGUSD-M5-RC35-20261223-1145-1210.csv','4d7be6448d73b81286c277f0760b445e51505135ff55da69a93e42960f192ae3'),('162','tv-qa-162/XAUUSD-M5-RC35-20261223-1255-1335.csv','6fb346ef97a04b29a70d62d126a9a0a6266ddba8246e3d7c1fa933ce10e2a297'),('163','tv-qa-163/RC35-XAG-M5.csv','df53f5fadcf23cb769ab1c8dd3c8ff27867a90e43583be07860aa95ca515c3e8')]
def same(a,b): return abs(a-b)<=max(1e-6,max(abs(a),abs(b))*1e-6)
def sign(x):return (x>0)-(x<0)
out=[]
for case,rel,expected in files:
 p=base/rel; sha=hashlib.sha256(p.read_bytes()).hexdigest(); assert sha==expected
 stats=collections.Counter(); types=collections.Counter(); statuses=collections.Counter(); coh=collections.Counter(); events=set()
 with p.open(encoding='utf-8-sig',newline='') as f:
  for row in csv.reader(f):
   for c in row:
    if 'R160|WIRE|' not in c:continue
    e=json.loads(c.split('R160|WIRE|',1)[1]);s=e['snapshot'];d=e['delta_qa'];v=e['cvd'];ch=e['chart'];fp=s['footprint'];detail=e['footprint_detail']
    assert s['event_id'] not in events;events.add(s['event_id'])
    stats['packets']+=1;types[str(ch['volume_type'])]+=1;statuses[detail['status']]+=1;coh[s['symbol']]+=1
    for label,flag in [('m1_ok',d['m1_valid']),('ohlc_match',d['m1_m5_ohlc_match']),('volume_match',d['m1_m5_volume_match']),('delta_valid',d['valid']),('science_eligible',d['science_eligible']),('lookback_ready',d['lookback_ready']),('cvd_complete',v['complete']),('cvd_continuous',v['continuous']),('cvd_day_valid',v['day_valid']),('cvd_eligible',v['eligible']),('cvd_trusted_present',v['trusted_delta'] is not None),('footprint_available',fp['available']),('footprint_totals_consistent',d['footprint_totals_consistent']),('footprint_rows_consistent',d['footprint_rows_consistent'])]:
     stats[label]+=int(flag is True)
    stats['fp_rows_total']+=detail['total_rows'] or 0;stats['fp_rows_sent']+=detail['sent_rows'] or 0
    if fp['available'] and fp['total'] is not None and ch['volume'] is not None and d['footprint_totals_consistent']:
     stats['fp_chart_volume_pairs']+=1;stats['fp_chart_volume_equal']+=int(same(fp['total'],ch['volume']))
    x=s['delta_intrabar'];y=v['trusted_delta'];z=fp['delta']
    if d['science_eligible'] and x is not None and y is not None:
     stats['delta_cvd_pairs']+=1;stats['delta_cvd_equal']+=int(same(x,y));stats['delta_cvd_sign_equal']+=int(sign(x)==sign(y))
    if d['science_eligible'] and x is not None and fp['available'] and d['footprint_totals_consistent'] and z is not None:
     stats['delta_fp_pairs']+=1;stats['delta_fp_equal']+=int(same(x,z));stats['delta_fp_sign_equal']+=int(sign(x)==sign(z))
 out.append({'campaign':case,'sha256':sha,'counts':dict(stats),'volume_type':dict(types),'footprint_status':dict(statuses),'cohort':dict(coh)})
print(json.dumps(out,sort_keys=True))
