import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {readFileSync,writeFileSync} from "node:fs";
import {resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {createHash} from "node:crypto";
const [src,build,work,phase]=process.argv.slice(2).map((s,i)=>i===3?s:resolve(s));
const f=JSON.parse(readFileSync(work+"/fixtures.json"));
const imp=async(dir,name)=>import(pathToFileURL(dir+"/"+name));
const old=await imp(src+"/stage-r2-new-172/bundle","codec_edge_validator_159.mjs");
const {checkWire,VERSION}=await imp(build+"/edge","codec_edge_validator_159.mjs");
const {default:oldWorker}=await imp(src+"/stage-r2-new-172/bundle","worker_integrated_172.mjs");
const {default:worker}=await imp(build+"/edge","worker_integrated_172.mjs");
const {default:primary}=await imp(build+"/edge","tradingview_science_v3_watchlist_131.mjs");
const {RESERVED}=await imp(build+"/edge","combined_meter_170.mjs");
const O="/v3/canary/codec1/xag",D="/v3/canary/delayed/xag",P="/v3/production";
const OM="XAG_RC36_CANARY_D010004",DM="XAG_DELAYED_RC36_D010004";
const t=["a","b","c","d","e","f","0"].map(x=>x.repeat(64));
const sha=s=>createHash("sha256").update(s).digest("hex");
const enc=s=>new TextEncoder().encode(s);
const sql=readFileSync(build+"/edge/combined_queue_170.sql","utf8");
const oldsql=readFileSync(src+"/stage-r2-new-170/combined_queue_170.sql","utf8");
let now=f.closes[0]+70000;Date.now=()=>now;
let passed=[];
const test=async(name,fn)=>{await fn();passed.push(name);console.log("PASS",name)};
function bind(db,trace,label){return {prepare(q){return {bind(...args){const s=db.prepare(q);return {
 async run(){trace.push([label,q]);const n=Number(s.run(...args).changes);return {success:true,meta:{changes:n,rows_read:1,rows_written:n}}},
 async all(){trace.push([label,q]);const results=s.all(...args);return {success:true,results,meta:{changes:0,rows_read:Math.max(1,results.length),rows_written:0}}},
 async first(){trace.push([label,q]);return s.get(...args)??null}
};}};}};}
function env(db,trace=[]){return {MODE:"PRODUCTION_INTERCLASS",PILOT_SYMBOL:"FX:EURUSD",INGEST_TOKEN:t[5],PULL_TOKEN:t[6],SPOOL:bind(db,trace,"prod"),
 R2_COMBINED_CANARY_ENABLED:"1",COMBINED170_SPOOL:bind(db,trace,"candidate"),CODEC1_MODE:OM,CODEC1_FROM_MS:String(f.lo),CODEC1_UNTIL_MS:String(f.hi),
 CODEC1_INGEST_TOKEN:t[0],CODEC1_PULL_TOKEN:t[1],DELAYED168_MODE:DM,DELAYED168_FROM_MS:String(f.lo),DELAYED168_UNTIL_MS:String(f.hi),
 DELAYED168_SHIFT_TOKEN:t[2],DELAYED168_M1_TOKEN:t[3],DELAYED168_PULL_TOKEN:t[4]};}
const req=(p,method="GET",body,token)=>new Request("https://offline.invalid"+p,{method,headers:{...(token?{Authorization:"Bearer "+token}:{}),"Content-Type":"application/json","CF-Connecting-IP":"52.89.214.238"},...(body===undefined?{}:{body})});
const original=s=>req(O+"/ingest/"+t[0],"POST",s);
const late=(l,s)=>req(D+"/ingest/"+l+"/"+t[l==="154B"?2:3],"POST",s);
const pull=p=>req(p+"/pull","GET",undefined,t[p===O?1:4]);
const ack=(p,shas)=>req(p+"/ack","POST",JSON.stringify({sha:shas}),t[p===O?1:4]);
const call=(q,e)=>worker.fetch(q,e);
const result=async r=>({status:r.status,headers:[...r.headers],body:await r.text()});
const obj=async r=>{assert.equal(r.status,200);return r.json()};
const db=new DatabaseSync(work+"/spool.sqlite");
const count=table=>db.prepare("SELECT count(*) n FROM "+table).get().n;
const stats=()=>db.prepare("SELECT * FROM combined170_budget").get();
if(phase==="ingest"){
 await test("pins_and_same_budget",()=>{assert.equal(VERSION,"1.0.0-rc3.6");assert.deepEqual(RESERVED,{r:15360,w:1952,calls:248});});
 await test("four_rc36_shapes_and_unavailable_exact_raw_legacy_compressed_lexical",async()=>{
  for(const s of [...f.original,f.unavailable]){const n=await checkWire(enc(s));assert.equal(n.raw_sha,sha(s));assert.ok(n.event.endsWith(VERSION));await assert.rejects(old.checkWire(enc(s)));}
  const a=await checkWire(enc(f.original[0])),b=await checkWire(enc(f.original[1]));
  assert.equal(a.row_sha,b.row_sha);assert.equal(a.sent_rows,2);assert.equal(b.encoding,"legacy");
  assert.equal((await checkWire(enc(f.original[2]))).missing_rows,1);
 });
 await test("old_and_mixed_identity_rejected_both_versions",async()=>{
  for(const s of [f.legacy35,f.error35]){await old.checkWire(enc(s));await assert.rejects(checkWire(enc(s)));}
  for(const k of ["snapshot","configuration","event"]){let x=JSON.parse(f.original[0]);
   if(k==="snapshot")x.snapshot.version="1.0.0-rc3.5";
   if(k==="configuration")x.configuration.indicator_version="1.0.0-rc3.5";
   if(k==="event")x.snapshot.event_id=x.snapshot.event_id.replace("rc3.6","rc3.5");
   await assert.rejects(checkWire(enc(JSON.stringify(x))));}
 });
 await test("legacy_budget_schema_denies_original_and_delayed_even_same_window",async()=>{
  let d=new DatabaseSync(":memory:");d.exec(oldsql);d.prepare("INSERT INTO combined170_budget(slot,lo,hi) VALUES(1,?,?)").run(f.lo,f.hi);let e=env(d);
  for(const q of [original(f.original[0]),late("154B",f.delayed["154B"]),pull(O),pull(D),ack(O,[sha(f.original[0])])])assert.equal((await call(q,e)).status,503);
  assert.equal(d.prepare("SELECT original_ing,delayed_ing,halted FROM combined170_budget").get().original_ing,0);
  assert.equal(d.prepare("SELECT count(*) n FROM original170_packets").get().n,0);
  assert.equal(d.prepare("SELECT count(*) n FROM delayed170_packets").get().n,0);d.close();
 });
 await test("wrong_release_marker_denies_without_meter_or_queue_mutation",async()=>{
  let d=new DatabaseSync(":memory:");d.exec(sql.replace(" CHECK(release='1.0.0-rc3.6')",""));d.prepare("INSERT INTO combined170_budget(slot_rc36,release,lo,hi) VALUES(1,?,?,?)").run("1.0.0-rc3.5",f.lo,f.hi);let e=env(d);
  for(const q of [original(f.original[0]),late("154B",f.delayed["154B"]),pull(O),pull(D),ack(O,[sha(f.original[0])])])assert.equal((await call(q,e)).status,409);
  let b=d.prepare("SELECT * FROM combined170_budget").get();assert.equal(b.original_ing+b.delayed_ing+b.original_pull+b.delayed_pull+b.original_ack+b.halted,0);d.close();
 });
 db.exec(sql);db.exec("CREATE TABLE packets(id INTEGER PRIMARY KEY AUTOINCREMENT,sha TEXT UNIQUE,received_ms INTEGER,body TEXT,raw_bytes INTEGER)");
 db.prepare("INSERT INTO combined170_budget(slot_rc36,release,lo,hi) VALUES(1,?,?,?)").run(VERSION,f.lo,f.hi);
 let trace=[],e=env(db,trace);
 await test("default_disabled_and_old_mode_zero_sql",async()=>{
  for(const q of [original(f.original[0]),late("154B",f.delayed["154B"]),pull(O),pull(D)])assert.equal((await call(q,{...e,R2_COMBINED_CANARY_ENABLED:"0"})).status,404);
  assert.equal((await call(pull(O),{...e,CODEC1_MODE:"XAG_RC35_CANARY_159"})).status,503);
  assert.equal((await call(pull(D),{...e,DELAYED168_MODE:"XAG_DELAYED_CANARY_168"})).status,503);assert.equal(trace.length,0);
 });
 await test("primary_route_unmodified_no_candidate_config",async()=>{
  let pe=new Proxy(e,{get(target,key){if(typeof key==="string"&&/^(CODEC1|DELAYED168|COMBINED170|R2_COMBINED|CANARY_)/.test(key))throw Error("candidate config access");return target[key]}});
  const q=()=>req(P+"/pull","GET",undefined,t[6]);
  assert.deepEqual(await result(await call(q(),pe)),await result(await primary.fetch(q(),pe)));
  assert.ok(trace.every(x=>x[0]==="prod"));
 });
 await test("old_worker_cannot_operate_rc36_budget_even_with_old_mode_reconfigured",async()=>{
  let oe={...e,CODEC1_MODE:"XAG_RC35_CANARY_159",DELAYED168_MODE:"XAG_DELAYED_CANARY_168"};
  let b=stats();
  for(const q of [original(f.legacy35),late("154B",f.delayed["154B"]),pull(O),pull(D),ack(O,[sha(f.legacy35)])])
   assert.equal((await oldWorker.fetch(q,oe)).status,503);
  assert.deepEqual(stats(),b);assert.equal(count("original170_packets")+count("delayed170_packets"),0);
 });
 await test("invalid_rc35_wire_does_not_consume_admission",async()=>{
  let b=stats();for(const s of [f.legacy35,f.error35])assert.equal((await call(original(s),e)).status,400);assert.deepEqual(stats(),b);
 });
 await test("impossible_source_clock_rejected_before_spool_but_not_error",async()=>{
  let b=stats();for(const n of [f.closes[0]-1,f.hi+3600000]){
   let x=JSON.parse(f.original[0]);x.snapshot.sent_clock_ms=n;
   const bad=JSON.stringify(x);await checkWire(enc(bad)); // structural validator intentionally independent
   assert.equal((await call(original(bad),e)).status,400);
  }
  assert.deepEqual(stats(),b);assert.equal(count("original170_packets"),0);
 });
 await test("candidate_spool_roundtrip_four_original_two_delayed_with_exact_sha",async()=>{
  for(let i=0;i<4;i++){now=f.closes[i]+70000;assert.equal((await call(original(f.original[i]),e)).status,201);
   if(i===0){for(const [l,s] of Object.entries(f.delayed))assert.equal((await call(late(l,s),e)).status,201);}}
  const a=await obj(await call(pull(O),e)),b=await obj(await call(pull(D),e));
  assert.equal(a.mode,OM);assert.equal(b.mode,DM);assert.equal(a.packets.length,4);assert.equal(b.packets.length,2);
  assert.deepEqual(a.packets.map(x=>x.body),f.original);assert.deepEqual(b.packets.map(x=>x.body),Object.values(f.delayed));
  for(const p of [...a.packets,...b.packets])assert.equal(p.sha,sha(p.body));
  writeFileSync(work+"/pulled.json",JSON.stringify({original:a,delayed:b,now}));assert.equal(count("original170_packets"),4);assert.equal(count("delayed170_packets"),2);
 });
}else if(phase==="ack"){
 const e=env(db);now=f.closes[3]+70000;
 await test("acks_only_from_python_full_commit_receipts_keep_edge_bytes",async()=>{
  let a=JSON.parse(readFileSync(work+"/ack.json"));
  for(const [lane,p] of [["original",O],["delayed",D]]){
   const b=await obj(await call(ack(p,a[lane]),e));assert.equal(b.deleted,a[lane].length);
   assert.equal((await obj(await call(pull(p),e))).packets.length,0);}
  for(const [table,raw] of [["original170_packets",f.original],["delayed170_packets",Object.values(f.delayed)]]){
   const rows=db.prepare("SELECT body,sha,acked FROM "+table+" ORDER BY id").all();
   assert.deepEqual(rows.map(x=>x.body),raw);assert.ok(rows.every(x=>x.acked===1&&x.sha===sha(x.body)));}
  console.log("SIMULATED D1 counters",JSON.stringify(stats()));
 });
}else throw Error("phase");
db.close();console.log("EDGE",phase,passed.length,"PASS");
