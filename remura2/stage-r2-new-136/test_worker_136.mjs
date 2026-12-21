import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import worker,{cohort,cohortAllowed} from './tradingview_science_v3_watchlist_136.mjs';
const types={"FX:EURUSD":["forex"],"NASDAQ:QQQ":["fund","stock"],"CME_MINI:NQ1!":["futures"],"CME_MINI:MNQ1!":["futures"],"BATS:QQQ":["fund","stock"],"CME_MINI_DL:NQ1!":["futures"],"CME_MINI_DL:MNQ1!":["futures"],"FX:GBPUSD":["forex"],"FX:AUDUSD":["forex"],"FX:NZDUSD":["forex"],"FX:USDJPY":["forex"],"FX:USDCAD":["forex"],"FX:USDCHF":["forex"],"FX:EURGBP":["forex"],"FX:EURJPY":["forex"],"FX:EURCHF":["forex"],"FX:EURCAD":["forex"],"FX:EURAUD":["forex"],"FX:EURNZD":["forex"],"FX:GBPJPY":["forex"],"FX:GBPCHF":["forex"],"FX:GBPCAD":["forex"],"FX:GBPAUD":["forex"],"FX:GBPNZD":["forex"],"FX:AUDJPY":["forex"],"FX:AUDCAD":["forex"],"FX:AUDCHF":["forex"],"FX:AUDNZD":["forex"],"FX:NZDJPY":["forex"],"FX:NZDCAD":["forex"],"FX:NZDCHF":["forex"],"FX:CADJPY":["forex"],"FX:CADCHF":["forex"],"FX:CHFJPY":["forex"],"OANDA:NAS100USD":["cfd","index"],"OANDA:SPX500USD":["cfd","index"],"OANDA:US30USD":["cfd","index"],"FOREXCOM:GER40":["cfd","index"],"OANDA:XAUUSD":["forex","cfd","commodity"],"OANDA:XAGUSD":["forex","cfd","commodity"],"TVC:DXY":["index"],"TVC:VIX":["index"],"TVC:USOIL":["cfd","commodity","index"],"TVC:UKOIL":["cfd","commodity","index"],"CME_MINI:ES1!":["futures"],"CBOT_MINI:YM1!":["futures"],"COMEX:GC1!":["futures"],"COMEX:SI1!":["futures"],"NYMEX:CL1!":["futures"],"CME:6E1!":["futures"],"CME:6B1!":["futures"],"CME:6J1!":["futures"],"CME_MINI_DL:ES1!":["futures"],"CBOT_MINI_DL:YM1!":["futures"],"COMEX_DL:GC1!":["futures"],"COMEX_DL:SI1!":["futures"],"NYMEX_DL:CL1!":["futures"],"CME_DL:6E1!":["futures"],"CME_DL:6B1!":["futures"],"CME_DL:6J1!":["futures"]},aliases={"={\"settlement-as-close\":true,\"symbol\":\"CME_MINI_DL:NQ1!\"}":"CME_MINI_DL:NQ1!","={\"settlement-as-close\":true,\"symbol\":\"CME_MINI:NQ1!\"}":"CME_MINI:NQ1!","={\"settlement-as-close\":true,\"symbol\":\"CME_MINI:ES1!\"}":"CME_MINI:ES1!","={\"settlement-as-close\":true,\"symbol\":\"CME_MINI_DL:ES1!\"}":"CME_MINI_DL:ES1!","={\"settlement-as-close\":true,\"symbol\":\"CBOT_MINI:YM1!\"}":"CBOT_MINI:YM1!","={\"settlement-as-close\":true,\"symbol\":\"CBOT_MINI_DL:YM1!\"}":"CBOT_MINI_DL:YM1!","={\"settlement-as-close\":true,\"symbol\":\"COMEX:GC1!\"}":"COMEX:GC1!","={\"settlement-as-close\":true,\"symbol\":\"COMEX_DL:GC1!\"}":"COMEX_DL:GC1!","={\"settlement-as-close\":true,\"symbol\":\"COMEX:SI1!\"}":"COMEX:SI1!","={\"settlement-as-close\":true,\"symbol\":\"COMEX_DL:SI1!\"}":"COMEX_DL:SI1!","={\"settlement-as-close\":true,\"symbol\":\"NYMEX:CL1!\"}":"NYMEX:CL1!","={\"settlement-as-close\":true,\"symbol\":\"NYMEX_DL:CL1!\"}":"NYMEX_DL:CL1!","={\"settlement-as-close\":true,\"symbol\":\"CME:6E1!\"}":"CME:6E1!","={\"settlement-as-close\":true,\"symbol\":\"CME_DL:6E1!\"}":"CME_DL:6E1!","={\"settlement-as-close\":true,\"symbol\":\"CME:6B1!\"}":"CME:6B1!","={\"settlement-as-close\":true,\"symbol\":\"CME_DL:6B1!\"}":"CME_DL:6B1!","={\"settlement-as-close\":true,\"symbol\":\"CME:6J1!\"}":"CME:6J1!","={\"settlement-as-close\":true,\"symbol\":\"CME_DL:6J1!\"}":"CME_DL:6J1!","={\"settlement-as-close\":true,\"symbol\":\"CME_MINI_DL:MNQ1!\"}":"CME_MINI_DL:MNQ1!","={\"settlement-as-close\":true,\"symbol\":\"CME_MINI:MNQ1!\"}":"CME_MINI:MNQ1!","={\"session\":\"24h\",\"symbol\":\"BATS:QQQ\"}":"BATS:QQQ","={\"session\":\"24h\",\"symbol\":\"NASDAQ:QQQ\"}":"NASDAQ:QQQ"}, mode='PRODUCTION_INTERCLASS';
const db=new DatabaseSync(':memory:');
db.exec('CREATE TABLE packets(id INTEGER PRIMARY KEY, sha TEXT UNIQUE, received_ms INTEGER, body TEXT, raw_bytes INTEGER)');
const spool={prepare(sql){const stmt=db.prepare(sql);return {bind(...v){return {async run(){return {meta:stmt.run(...v)}},async first(){return stmt.get(...v)},async all(){return {results:stmt.all(...v)}}}}}}};
const env={MODE:mode,PILOT_SYMBOL:'FX:EURUSD',INGEST_TOKEN:'1'.repeat(64),PULL_TOKEN:'2'.repeat(64),SPOOL:spool};
const now=Date.now();
function body(symbol,type,raw=symbol,version='1.0.0-rc3.3'){return {schema:'remura.tv.flow.science.v3',snapshot:{symbol:raw,feed:symbol.split(':')[0],version,timeframe:'5',confirmed:true,realtime:true,bar_close_ms:now,event_id:raw+'|regular|5|'+now+'|profile-1|'+version,profile:'profile-1'},chart:{ticker_standard:symbol,instrument_type:type,futures_continuous:type==='futures',futures_root:type==='futures'?symbol.split(':')[1].slice(0,-2):null,futures_roll_history_verified:false},clock:{chart_session:'regular'},cvd:{model:'D08_SEGMENT_MULTIMARKET_RC'+version.slice(-3)},configuration:{symbol:raw,timeframe:'5',indicator_version:version,profile:'profile-1',lower_tf:'1',telemetry_enabled:true,telemetry_heartbeat:true}}}
function request(x,ip='52.89.214.238'){return worker.fetch(new Request('https://example.test/v3/production/ingest/'+env.INGEST_TOKEN,{method:'POST',headers:{'Content-Type':'application/json','CF-Connecting-IP':ip},body:JSON.stringify(x)}),env)}
assert.deepEqual(cohort(mode),types);let count=0;
const versions=['1.0.0-rc3.3','1.0.0-rc3.4'];
for(const version of versions)for(const [s,t] of Object.entries(types)){for(const typ of t){const x=body(s,typ,s,version);assert.equal(cohortAllowed(x,types),true);assert.equal((await request(x)).status,201);count++}}
for(const version of versions)for(const [raw,s] of Object.entries(aliases)){const x=body(s,types[s][0],raw,version);assert.equal((await request(x)).status,201);count++}
assert.equal((await request(body('FX:EURUSD','forex'))).status,200);
assert.equal((await request(body('OANDA:EURUSD','forex'))).status,400);
assert.equal((await request(body('FX:EURUSD','stock'))).status,400);
assert.equal((await request(body('CME_MINI:ES2!','futures'))).status,400);
assert.equal((await request(body('BATS:QQQ','fund','={"session":"regular","symbol":"BATS:QQQ"}'))).status,400);
assert.equal((await request(body('FX:EURUSD','forex'),'1.1.1.1')).status,401);
let crossRejected=0,diagnostics=0;
for(const sv of versions)for(const ev of versions)for(const cv of versions)for(const mv of versions){
 const x=body('FX:EURUSD','forex','FX:EURUSD',sv);
 x.snapshot.event_id=x.snapshot.event_id.split('|').slice(0,-1).concat(ev).join('|');
 x.configuration.indicator_version=cv;
 x.cvd.model='D08_SEGMENT_MULTIMARKET_RC'+mv.slice(-3);
 if(new Set([sv,ev,cv,mv]).size===1){assert.equal((await request(x)).status,200)}
 else{assert.equal((await request(x)).status,400);crossRejected++}
}
for(const version of versions){
 for(const [section,key,value] of [['snapshot','version','1.0.0-rc3.5'],['snapshot','event_id','wrong'],['configuration','indicator_version','1.0.0-rc3.5'],['cvd','model','wrong'],['clock','chart_session','extended'],['snapshot','profile','profile-2'],['configuration','profile','profile-3'],['snapshot','confirmed',false]]){
   const x=body('FX:EURUSD','forex','FX:EURUSD',version);x[section][key]=value;assert.equal((await request(x)).status,400);crossRejected++;
 }
 const x=body('FX:EURUSD','forex','FX:EURUSD',version);delete x.cvd.model;assert.equal((await request(x)).status,400);crossRejected++;
 for(const [symbol,kind] of Object.entries(types)){
   const s=body(symbol,kind[0],symbol,version).snapshot;
   const d={schema:'remura.tv.flow.science.v3.error',reason:'CORE_SIZE_LIMIT',symbol:s.symbol,event_id:s.event_id,bar_close_ms:s.bar_close_ms};
   assert.equal((await request(d)).status,201);count++;diagnostics++;
 }
 const s=body('FX:EURUSD','forex','FX:EURUSD',version).snapshot;
 const d={schema:'remura.tv.flow.science.v3.error',reason:'CORE_SIZE_LIMIT',symbol:s.symbol,event_id:s.event_id.split('|').slice(0,-1).concat('1.0.0-rc3.5').join('|'),bar_close_ms:s.bar_close_ms};
 assert.equal((await request(d)).status,400);crossRejected++;
}
let drained=0;while(true){const r=await worker.fetch(new Request('https://example.test/v3/production/pull',{headers:{Authorization:'Bearer '+env.PULL_TOKEN}}),env);assert.equal(r.status,200);const j=await r.json();if(!j.packets.length)break;assert(j.packets.length<=8);const a=await worker.fetch(new Request('https://example.test/v3/production/ack',{method:'POST',headers:{Authorization:'Bearer '+env.PULL_TOKEN,'Content-Type':'application/json'},body:JSON.stringify({sha:j.packets.map(x=>x.sha)})}),env);assert.equal(a.status,200);drained+=(await a.json()).deleted}
assert.equal(drained,count);console.log(JSON.stringify({accepted:count,drained,negative:5+crossRejected,diagnostics,duplicate:3}));
