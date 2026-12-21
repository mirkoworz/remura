// R2-NEW.127 standalone Node >=22 local SQLite Worker harness. No network.
// Synthetic credentials are isolated and never correspond to production.
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {mkdtempSync, rmSync, statSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {performance} from "node:perf_hooks";
import worker from "../tradingview_science_v3_spool_stage_127.mjs";
const home=mkdtempSync(join(tmpdir(),"remura-127-"));
const file=join(home,"synthetic.sqlite");
const db=new DatabaseSync(file);
db.exec("CREATE TABLE packets (id INTEGER PRIMARY KEY, sha TEXT NOT NULL UNIQUE CHECK(length(sha)=64), received_ms INTEGER NOT NULL, body TEXT NOT NULL, raw_bytes INTEGER NOT NULL CHECK(raw_bytes BETWEEN 1 AND 144000))");
const spool={
  prepare(sql){
    return {bind(...args){const stmt=db.prepare(sql);return {
      async run(){const x=stmt.run(...args);return {meta:{changes:Number(x.changes)}}},
      async all(){return {results:stmt.all(...args)}},
      async first(){return stmt.get(...args)??null}
    }}}
  }
};
const env={MODE:"PRODUCTION_INTERCLASS",PILOT_SYMBOL:"FX:EURUSD",INGEST_TOKEN:"a".repeat(64),PULL_TOKEN:"b".repeat(64),SPOOL:spool};
const ingest=body=>worker.fetch(new Request("https://sandbox.invalid/v3/production/ingest/"+env.INGEST_TOKEN,{method:"POST",body,headers:{"Content-Type":"application/json","CF-Connecting-IP":"52.89.214.238"}}),env);
const pull=()=>worker.fetch(new Request("https://sandbox.invalid/v3/production/pull",{headers:{Authorization:"Bearer "+env.PULL_TOKEN}}),env);
const ack=shas=>worker.fetch(new Request("https://sandbox.invalid/v3/production/ack",{method:"POST",headers:{Authorization:"Bearer "+env.PULL_TOKEN,"Content-Type":"application/json"},body:JSON.stringify({sha:shas})}),env);
const count=()=>Number(db.prepare("SELECT count(*) AS n FROM packets").get().n);
const close=1797838500000;
function body(i,size=36000,symbol="FX:EURUSD"){
 const profile="profile-"+(i+1), version="1.0.0-rc3.3";
 const x={schema:"remura.tv.flow.science.v3",snapshot:{symbol,version,timeframe:"5",confirmed:true,realtime:true,bar_close_ms:close,event_id:[symbol,"regular","5",close,profile,version].join("|"),feed:symbol.split(":")[0],profile},chart:{ticker_standard:symbol,instrument_type:"forex",futures_continuous:false,futures_roll_history_verified:false},configuration:{symbol,timeframe:"5",indicator_version:version,profile,lower_tf:"1",telemetry_enabled:true,telemetry_heartbeat:true},padding:""};
 const empty=JSON.stringify(x);if(size<empty.length)throw Error("size");
 x.padding="界".repeat(size-empty.length);
 return JSON.stringify(x);
}
const began=performance.now();
try {
 assert.equal((await ingest(body(0,36001))).status,413);
 assert.equal((await ingest(body(0,36000,"OANDA:EURUSD"))).status,400);
 let first;
 for(let i=0;i<2048;i+=49){
  const n=Math.min(49,2048-i);
  const responses=await Promise.all(Array.from({length:n},(_,j)=>ingest(body(i+j))));
  for(const r of responses){
   assert.equal(r.status,201);
   const v=await r.json();if(!first)first=v.sha;
  }
 }
 assert.equal(count(),2048);
 assert.equal((await ingest(body(2048))).status,503);
 assert.equal((await ingest(body(0))).status,200);
 const allocated=statSync(file).size;
 const r=await pull();assert.equal(r.status,200);const payload=await r.text();
 const reply=JSON.parse(payload);
 const firstBatch=reply.packets.map(x=>x.sha);
 assert.equal(firstBatch.length,8);assert.equal(firstBatch[0],first);assert.ok(Buffer.byteLength(payload)<4*1024**2);
 for(let i=0;i<8;i++){assert.equal(reply.packets[i].body,body(i));assert.equal(reply.packets[i].raw_bytes,Buffer.byteLength(body(i)));assert.equal(await (async()=>Buffer.from(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(body(i)))).toString("hex"))(),firstBatch[i]);}
 assert.equal((await (await ack(firstBatch)).json()).deleted,8);
 assert.equal((await (await ack(firstBatch)).json()).deleted,0);
 assert.equal(count(),2040);
 for(let i=2048;i<2056;i++)assert.equal((await ingest(body(i))).status,201);
 assert.equal(count(),2048);
 assert.equal((await ingest(body(2056))).status,503);
 // Sparse interior hole conservatively refuses admission until the FIFO head moves.
 const cursor=db.prepare("SELECT id,sha FROM packets ORDER BY id LIMIT 2").all();
 assert.equal((await (await ack([cursor[1].sha])).json()).deleted,1);
 assert.equal(count(),2047);
 assert.equal((await ingest(body(2056))).status,503);
 assert.equal((await (await ack([cursor[0].sha])).json()).deleted,1);
 assert.equal((await ingest(body(2056))).status,201);
 assert.equal(db.prepare("PRAGMA quick_check").get().quick_check,"ok");
 console.log(JSON.stringify({pass:true,capacity:2048,syntheticPayloadUtf16:body(0).length,syntheticPayloadBytes:Buffer.byteLength(body(0)),maxQueueFileBytes:allocated,pullBytes:Buffer.byteLength(payload),elapsedMs:Math.round(performance.now()-began),rssBytes:process.memoryUsage().rss,actualWorkerNetwork:false},null,2));
}finally{db.close();rmSync(home,{recursive:true,force:true})}
