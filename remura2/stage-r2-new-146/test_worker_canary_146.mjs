// R2-NEW.146 Node fake D1 in RAM, no network or provider data.
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import worker from "./tradingview_science_v3_canary_146.mjs";
const db=new DatabaseSync(":memory:");
const schema=(name)=>"CREATE TABLE "+name+"(id INTEGER PRIMARY KEY, sha TEXT UNIQUE, received_ms INTEGER NOT NULL, body TEXT NOT NULL, raw_bytes INTEGER NOT NULL)";
db.exec(schema("packets")); db.exec(schema("canary_xag_146"));
const ddl=db.prepare("SELECT sql FROM sqlite_master WHERE name='canary_xag_146'").get().sql;
const spool={prepare:(sql)=>({bind:(...args)=>({run:async()=>({meta:{changes:Number(db.prepare(sql).run(...args).changes)}}),first:async()=>db.prepare(sql).get(...args),all:async()=>({results:db.prepare(sql).all(...args)})})})};
const now=Date.now(), close=now-now%300000;
const env={MODE:"PRODUCTION_INTERCLASS",PILOT_SYMBOL:"FX:EURUSD",INGEST_TOKEN:"a".repeat(64),PULL_TOKEN:"b".repeat(64),SPOOL:spool,CANARY_FROM_MS:String(now-60000),CANARY_UNTIL_MS:String(now+3600000)};
const prod="/v3/production",can="/v3/canary/xag";
let checks=0;
function sample(symbol="OANDA:XAGUSD",version="1.0.0-rc3.4",stamp=close,extra=0){
  return {schema:"remura.tv.flow.science.v3",snapshot:{symbol,version,profile:"profile-1",feed:symbol.split(":")[0],confirmed:true,realtime:true,timeframe:"5",bar_close_ms:stamp,event_id:symbol+"|regular|5|"+stamp+"|profile-1|"+version},configuration:{symbol,indicator_version:version,timeframe:"5",profile:"profile-1",lower_tf:"1",telemetry_enabled:true,telemetry_heartbeat:true},chart:{ticker_standard:symbol,instrument_type:"cfd",futures_continuous:false,futures_roll_history_verified:false},clock:{chart_session:"regular"},cvd:{model:"D08_SEGMENT_MULTIMARKET_"+version.replace("1.0.0-rc","RC")},fixture_marker:extra};
}
async function request(path,method,payload,env0=env,auth=true){
  const headers={"Content-Type":"application/json","CF-Connecting-IP":"52.89.214.238"};
  if(auth)headers.Authorization="Bearer "+env.PULL_TOKEN;
  const r=await worker.fetch(new Request("https://example.invalid"+path,{method,headers,body:payload===undefined?undefined:JSON.stringify(payload)}),env0);
  return [r.status,await r.json()];
}
async function ing(path,x,status,env0=env){const r=await request(path+"/ingest/"+env.INGEST_TOKEN,"POST",x,env0);assert.equal(r[0],status);checks++;return r[1];}
async function pull(path){return (await request(path+"/pull","GET"))[1].packets}
async function ack(path,sha,n){const r=await request(path+"/ack","POST",{sha});assert.equal(r[0],200);assert.equal(r[1].deleted,n);checks++;}
function count(name){return Number(db.prepare("SELECT count(*) n FROM "+name).get().n)}
const normal=sample("OANDA:XAGUSD","1.0.0-rc3.3"),cand=sample();
const p=await ing(prod,normal,201);
const q=await ing(can,cand,201);
assert.notEqual(p.sha,q.sha);checks++;
assert.equal(count("packets"),1);assert.equal(count("canary_xag_146"),1);checks++;
await ing(prod,cand,400);await ing(can,normal,400);
for(const [sec,key,value] of [["cvd","model","D08_SEGMENT_MULTIMARKET_RC3.3"],["clock","chart_session","extended"],["configuration","profile","profile-2"],["snapshot","confirmed",false]]){const x=structuredClone(cand);x[sec][key]=value;await ing(can,x,400)}
await ing(can,sample("OANDA:XAUUSD"),400);
await ing(can,cand,200);
await ing(can,cand,403,{...env,CANARY_UNTIL_MS:String(now-1)});
await ing(can,cand,403,{...env,CANARY_FROM_MS:undefined});
assert.equal((await request(can+"/pull","GET",undefined,env,false))[0],401);checks++;
assert.equal((await request(can+"/ingest/"+"f".repeat(64),"POST",cand))[0],401);checks++;
assert.equal((await pull(prod))[0].body,JSON.stringify(normal));assert.equal((await pull(can))[0].body,JSON.stringify(cand));checks++;
await ack(prod,[q.sha],0);await ack(can,[p.sha],0);
assert.equal(count("packets"),1);assert.equal(count("canary_xag_146"),1);checks++;
await ack(prod,[p.sha],1);assert.equal(count("canary_xag_146"),1);checks++;
for(let i=1;i<64;i++)await ing(can,sample("OANDA:XAGUSD","1.0.0-rc3.4",close,i),201);
assert.equal(count("canary_xag_146"),64); checks++;
await ing(can,sample("OANDA:XAGUSD","1.0.0-rc3.4",close,64),503);
const normal2=await ing(prod,sample("OANDA:XAGUSD","1.0.0-rc3.3",close+300000),201);
let drained=0;while(count("canary_xag_146")){const rows=await pull(can);assert.ok(rows.length<=4);await ack(can,rows.map(x=>x.sha),rows.length);drained+=rows.length;}
assert.equal(drained,64);assert.equal(count("packets"),1);checks++;
const diag={schema:"remura.tv.flow.science.v3.error",reason:"CORE_SIZE_LIMIT",symbol:cand.snapshot.symbol,event_id:cand.snapshot.event_id,bar_close_ms:close};
await ing(can,diag,201);await ing(prod,diag,400);
const d=(await pull(can))[0];await ack(can,[d.sha],1);
db.exec("DROP TABLE canary_xag_146");
await ing(can,cand,503);await ack(prod,[normal2.sha],1);await ing(prod,normal,201);
assert.equal(count("packets"),1);checks++;
console.log(JSON.stringify({checks,disjoint_fifo:true,drained,production_unaffected_missing_canary_table:true,synthetic:true}));
db.close();
