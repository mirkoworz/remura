// New isolated regressions ONLY. Real file-backed SQLite, simulated D1 metadata.
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {readFileSync,mkdtempSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {makeHandler,CP,MODE,SQL as Q,GRACE,CAP,MAX} from "./worker174.mjs";
import {SQL as M,BUDGET,CAPS,ALLOW} from "./meter174.mjs";
import v15 from "../stage-r2-new-172/bundle/tradingview_science_v3_watchlist_131.mjs";
const lo=Date.UTC(2027,0,4,10),hi=lo+5400000,url="https://offline.invalid",token="a".repeat(64),pullToken="b".repeat(64);
const root=mkdtempSync(join(tmpdir(),"remura174-")),sql=readFileSync(new URL("./canary174.sql",import.meta.url),"utf8");
const id=c=>"OANDA:XAGUSD|regular|5|"+c+"|profile-1|1.0.0-rc3.4";
function diagnostic(c=lo){return JSON.stringify({schema:"remura.tv.flow.science.v3.error",reason:"CORE_SIZE_LIMIT",symbol:"OANDA:XAGUSD",event_id:id(c),bar_close_ms:c});}
function full(c=lo){return JSON.stringify({schema:"remura.tv.flow.science.v3",snapshot:{symbol:"OANDA:XAGUSD",version:"1.0.0-rc3.4",profile:"profile-1",feed:"OANDA",confirmed:true,realtime:true,timeframe:"5",bar_close_ms:c,bar_open_ms:c-300000,event_id:id(c)},configuration:{symbol:"OANDA:XAGUSD",indicator_version:"1.0.0-rc3.4",timeframe:"5",profile:"profile-1",lower_tf:"1",telemetry_enabled:true,telemetry_heartbeat:true},chart:{ticker_standard:"OANDA:XAGUSD",instrument_type:"forex",futures_continuous:false,futures_roll_history_verified:false},clock:{chart_session:"regular",bar_duration_ms:300000},cvd:{model:"D08_SEGMENT_MULTIMARKET_RC3.4"}});}
let serial=0,localMaxBytes=0;const passed=[];
function fixture(){
 const path=join(root,"db"+(++serial));let db,time=lo+1000,inject=null,calls=0,actual={r:0,w:0};
 const open=()=>{db=new DatabaseSync(path);db.exec("PRAGMA foreign_keys=ON;PRAGMA synchronous=FULL;PRAGMA journal_mode=DELETE;");};
 open();db.exec(sql);db.prepare("INSERT INTO rc34174_budget(slot,lo,hi) VALUES(1,?,?)").run(lo,hi);
 const bind={prepare(q){return {bind(...args){const s=db.prepare(q);return {
   async run(){
     calls++;if(inject?.q===q&&inject.kind==="before")throw Error("injected");
     const z=s.run(...args),n=Number(z.changes);let r=1,w=n;
     if(q===Q.insert){r=4;w=n*3;}
     if(q.startsWith("UPDATE rc34174_packets SET acked")){r=Math.max(2,n+1);w=n*3;}
     actual.r+=r;actual.w+=w;
     const meta={changes:n,rows_read:r,rows_written:w};
     if(inject?.q===q){
       if(inject.kind==="missing")delete meta.rows_written;
       if(inject.kind==="overrun")meta.rows_read=99999;
       if(inject.kind==="after")throw Error("lost result");
       if(inject.kind==="pause"&&n===1){inject.enter();await inject.wait;}
     }
     return {success:true,meta};
   },
   async all(){
     calls++;if(inject?.q===q&&inject.kind==="before")throw Error("injected");
     const results=s.all(...args),n=Math.max(1,results.length);actual.r+=n;const meta={changes:0,rows_read:n,rows_written:0};if(inject?.q===q&&inject.kind==="missing")delete meta.rows_read;
     return {success:true,meta,results};
   }
 };}};}};
 const env={SPOOL:bind,MODE:"PRODUCTION_INTERCLASS",PILOT_SYMBOL:"FX:EURUSD",INGEST_TOKEN:token,PULL_TOKEN:pullToken,R2_RC34_CANARY_ENABLED:"1",CANARY_FROM_MS:String(lo),CANARY_UNTIL_MS:String(hi)};
 const H=makeHandler(()=>time);
 return {env,send:(r,e=env)=>H.fetch(r,e),ing:(body=diagnostic(),tok=token,ip="52.89.214.238")=>new Request(url+CP+"/ingest/"+tok,{method:"POST",headers:{"CF-Connecting-IP":ip,"Content-Type":"application/json"},body}),get:(tok=pullToken)=>new Request(url+CP+"/pull",{headers:{Authorization:"Bearer "+tok}}),ack:(sha)=>new Request(url+CP+"/ack",{method:"POST",headers:{Authorization:"Bearer "+pullToken,"Content-Type":"application/json"},body:JSON.stringify({sha})}),time:t=>time=t,rows:()=>db.prepare("SELECT * FROM rc34174_packets ORDER BY id").all(),budget:()=>db.prepare("SELECT * FROM rc34174_budget").get(),run:(q,...a)=>db.prepare(q).run(...a),actual:()=>({...actual}),bytes:()=>db.prepare("PRAGMA page_count").get().page_count*db.prepare("PRAGMA page_size").get().page_size,calls:()=>calls,fail:x=>inject=x,reopen:()=>{db.close();open();},close:()=>db.close()};
}
async function test(name,fn){const f=fixture();try{await fn(f);passed.push(name);}finally{f.close();}}
const stat=async(f,r,e)=> (await f.send(r,e)).status;
const get=async f=>(await (await f.send(f.get())).json());
const ack=async(f,sha)=>(await (await f.send(f.ack(sha))).json());
try{
await test("new_wrapper_v15_passthrough_without_candidate_config_access",async f=>{
 const e=new Proxy(f.env,{get(o,p){if(String(p).startsWith("CANARY_")||String(p).startsWith("R2_"))throw Error("candidate read on production path");return o[p];}});
 for(const path of ["/v3/production/pull","/v3/production/ack","/v3/unknown"]){
  const init=path.endsWith("ack")?{method:"POST",body:"{}",headers:{"Content-Type":"application/json"}}:{};
  const a=await v15.fetch(new Request(url+path,init),e),b=await f.send(new Request(url+path,init),e);
  assert.equal(a.status,b.status);assert.equal(await a.text(),await b.text());assert.deepEqual([...a.headers],[...b.headers]);
 }
 assert.equal(f.calls(),0);
});
await test("disabled_wrong_scope_auth_no_db",async f=>{
 assert.equal(await stat(f,f.ing(),{...f.env,R2_RC34_CANARY_ENABLED:"0"}),404);
 assert.equal(await stat(f,f.ing(),{...f.env,R2_COMBINED_CANARY_ENABLED:"1"}),503);
 assert.equal(await stat(f,f.ing(),{...f.env,CODEC1_MODE:"X"}),503);
 assert.equal(await stat(f,f.ing(diagnostic(),pullToken)),401);
 assert.equal(await stat(f,f.ing(diagnostic(),token,"127.0.0.1")),401);
 assert.equal(await stat(f,f.get(token)),401);
 assert.equal(await stat(f,new Request(url+CP+"/pull?x=1")),404);
 assert.equal(f.calls(),0);
});
await test("window_grid_same_UTC_day",async f=>{
 for(const [a,b] of [[lo+1,hi],[lo,hi+300000],[Date.UTC(2027,0,4,22),Date.UTC(2027,0,4,23,5)],[lo,lo]])
  assert.equal(await stat(f,f.get(),{...f.env,CANARY_FROM_MS:String(a),CANARY_UNTIL_MS:String(b)}),503);
 assert.equal(f.calls(),0);
});
await test("exact_close_grid_and_lag_no_future_or_old",async f=>{
 for(const c of [lo-300000,lo+300000,lo+1,hi])assert.equal(await stat(f,f.ing(diagnostic(c))),400);
 f.time(lo+120001);assert.equal(await stat(f,f.ing()),400);
 f.time(lo+120000);assert.equal(await stat(f,f.ing()),201);
 f.time(hi-1);assert.equal(await stat(f,f.ing(diagnostic(hi))),400);
 f.time(hi);assert.equal(await stat(f,f.ing(diagnostic(hi-300000))),403);
});
await test("realistic_edge_shape_and_strict_integer_timestamp",async f=>{
 assert.equal(await stat(f,f.ing(full())),201); // edge scope only, not full Oracle validation
 const bad=full().replace('"bar_open_ms":'+(lo-300000),'"bar_open_ms":'+(lo-240000));
 assert.equal(await stat(f,f.ing(bad)),400);
 assert.equal(await stat(f,f.ing(diagnostic().replace('"bar_close_ms":'+lo,'"bar_close_ms":'+lo+'.0'))),400);
 assert.equal(await stat(f,f.ing(diagnostic().replace('"symbol":','"symbol":"OANDA:XAUUSD","symbol":'))),400);
 assert.equal(await stat(f,f.ing(diagnostic().replaceAll("rc3.4","rc3.5"))),400);
 assert.equal(f.rows().length,1);
});
await test("legacy_pull_fields_fifo_exact_raw_logical_ack",async f=>{
 const a=diagnostic(),b=diagnostic()+" ";
 assert.equal(await stat(f,f.ing(a)),201);assert.equal(await stat(f,f.ing(b)),201);
 f.reopen();const p=await get(f);assert.equal(p.mode,MODE);
 assert.deepEqual(p.packets.map(x=>x.body),[a,b]);assert.deepEqual(Object.keys(p.packets[0]).sort(),["body","raw_bytes","received_ms","sha"]);
 assert.equal(p.packets[0].raw_bytes,Buffer.byteLength(a));assert.equal(p.packets[0].sha,Buffer.from(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(a))).toString("hex"));
 assert.equal((await ack(f,[p.packets[0].sha])).deleted,1);
 assert.equal((await ack(f,[p.packets[0].sha])).deleted,0);
 f.reopen();assert.equal(f.rows().length,2);assert.equal(f.rows()[0].acked,1);
 assert.deepEqual((await get(f)).packets.map(x=>x.body),[b]);
 const old=f.rows()[0];f.time(lo+2000);assert.equal(await stat(f,f.ing(a)),200);assert.deepEqual(f.rows()[0],old);
});
await test("lifetime_cap_not_recycled_after_ack",async f=>{
 for(let i=0;i<CAP;i++)assert.equal(await stat(f,f.ing(diagnostic()+" ".repeat(i))),201);
 assert.equal((await ack(f,f.rows().slice(0,4).map(x=>x.sha))).deleted,4);
 assert.equal(await stat(f,f.ing(diagnostic()+" ".repeat(CAP))),409);
 assert.equal(f.rows().length,CAP);
 assert.equal(await stat(f,f.ing()),200);
});
await test("entire_meter_budget_persistent_maxima",async f=>{
 for(let i=0;i<CAPS.ing;i++)assert.ok([200,201].includes(await stat(f,f.ing())));
 assert.equal(await stat(f,f.ing()),409);
 for(let i=0;i<CAPS.pull;i++)assert.equal(await stat(f,f.get()),200);
 assert.equal(await stat(f,f.get()),409);
 for(let i=0;i<CAPS.ack;i++)assert.equal(await stat(f,f.ack(["f".repeat(64)])),200);
 f.reopen();assert.equal(await stat(f,f.ack(["f".repeat(64)])),409);
 const b=f.budget();assert.deepEqual([b.reserve_read,b.reserve_write,b.finished],[BUDGET.r,BUDGET.w,BUDGET.calls]);
 assert.equal(b.halted,0);assert.ok(f.actual().w<=BUDGET.w);
});
await test("drain_grace_exclusive_end_and_foreign_ack",async f=>{
 await f.send(f.ing());const key=f.rows()[0].sha;
 assert.equal((await ack(f,["f".repeat(64)])).deleted,0);
 f.time(hi+GRACE-1);assert.equal(await stat(f,f.get()),200);
 assert.equal((await ack(f,[key])).deleted,1);
 f.time(hi+GRACE);assert.equal(await stat(f,f.get()),403);assert.equal(await stat(f,f.ack([key])),403);
});
await test("unprovisioned_or_mismatched_scope_no_admission",async f=>{
 const e={...f.env,CANARY_FROM_MS:String(lo+300000)};f.time(lo+301000);
 assert.equal(await stat(f,f.get(),e),409);assert.equal(f.budget().pull,0);
 f.run("DELETE FROM rc34174_budget");assert.equal(await stat(f,f.get()),409);
});
await test("concurrent_inflight_reject_no_double_reserve",async f=>{
 let release,enter;const wait=new Promise(r=>release=r),entered=new Promise(r=>enter=r);
 f.fail({q:M.reserve("pull"),kind:"pause",wait,enter});
 const first=f.send(f.get());await Promise.race([entered,first.then(()=>{throw Error("reservation not held")})]);
 assert.equal(f.budget().pull,1);assert.equal(f.budget().finished,0);
 assert.equal(await stat(f,f.get()),409);release();assert.equal((await first).status,200);assert.equal(f.budget().pull,1);
});
await test("window_expired_after_reservation_no_late_insert",async f=>{
 let release,enter;const wait=new Promise(r=>release=r),entered=new Promise(r=>enter=r);
 f.fail({q:M.reserve("ing"),kind:"pause",wait,enter});
 const first=f.send(f.ing());await Promise.race([entered,first.then(()=>{throw Error("reservation not held")})]);
 f.time(hi);release();assert.equal((await first).status,403);
 assert.equal(f.rows().length,0);assert.equal(f.budget().ing,1);assert.equal(f.budget().finished,1);
});
await test("digest_conflict_retained_and_halted",async f=>{
 await f.send(f.ing());f.run("UPDATE rc34174_packets SET body=?,raw_bytes=? WHERE id=1","x",1);
 assert.equal(await stat(f,f.ing()),503);
 assert.equal(f.rows()[0].body,"x");assert.equal(f.budget().halted,1);
});
await test("lost_reserve_result_halts_and_no_data_movement",async f=>{
 f.fail({q:M.reserve("ing"),kind:"after"});assert.equal(await stat(f,f.ing()),503);
 assert.equal(f.rows().length,0);assert.equal(f.budget().ing,1);assert.equal(f.budget().finished,0);assert.equal(f.budget().halted,1);
 f.reopen();f.fail(null);assert.equal(await stat(f,f.ing()),409);
});
await test("missing_D1_metric_halts_retains_raw",async f=>{
 f.fail({q:Q.insert,kind:"missing"});assert.equal(await stat(f,f.ing()),503);
 assert.equal(f.rows().length,1);assert.equal(f.budget().halted,1);
 f.reopen();f.fail(null);assert.equal(await stat(f,f.get()),409);
});
await test("lost_ack_retains_raw_and_halts",async f=>{
 await f.send(f.ing());const old=f.rows()[0];
 f.fail({q:Q.ack(1),kind:"after"});assert.equal(await stat(f,f.ack([old.sha])),503);
 assert.equal(f.rows()[0].body,old.body);assert.equal(f.rows()[0].acked,1);assert.equal(f.budget().halted,1);
});
await test("reported_cost_overrun_halts",async f=>{
 f.fail({q:Q.insert,kind:"overrun"});assert.equal(await stat(f,f.ing()),503);
 assert.equal(f.rows().length,1);assert.equal(f.budget().halted,1);
});
await test("ambiguous_finalize_never_retried",async f=>{
 f.fail({q:M.meter,kind:"after"});assert.equal(await stat(f,f.ing()),503);
 assert.equal(f.budget().finished,1);assert.equal(f.budget().halted,1);assert.equal(f.rows().length,1);
 f.fail(null);assert.equal(await stat(f,f.get()),409);
});
await test("pending_reservation_after_crash_fail_closed",async f=>{
 f.run(M.reserve("ing"),ALLOW.ing.r,ALLOW.ing.w,lo,hi,CAPS.ing,ALLOW.ing.r,ALLOW.ing.w);
 f.reopen();assert.equal(await stat(f,f.ing()),409);assert.equal(await stat(f,f.get()),409);assert.equal(f.rows().length,0);
});
await test("invalid_body_and_ack_no_admissions",async f=>{
 assert.equal(await stat(f,f.ing("x".repeat(MAX+1))),413);
 assert.equal(await stat(f,f.ing("x".repeat(36001))),413);
 assert.equal(await stat(f,f.ing("{")),400);
 assert.equal(await stat(f,f.ack(["f".repeat(64),"f".repeat(64)])),400);
 assert.equal(await stat(f,f.ack([])),400);
 assert.equal(f.calls(),0);
});
await test("physical_size_rehearsal_at_SQL_raw_cap",async f=>{
 // Direct synthetic SQL worst-size dummy bodies, not valid chart payloads.
 const q="INSERT INTO rc34174_packets(lo,close_ms,sha,received_ms,body,raw_bytes) VALUES(?,?,?,?,?,?)";
 for(let i=0;i<CAP;i++)f.run(q,lo,lo,i.toString(16).padStart(64,"0"),lo+1,"x".repeat(MAX),MAX);
 assert.throws(()=>f.run(q,lo,lo,"f".repeat(64),lo+1,"x",1));
 localMaxBytes=f.bytes();assert.ok(localMaxBytes<4*1024*1024); // SQLite rehearsal, NOT D1 billing/storage evidence
});
console.log(JSON.stringify({passed:passed.length,names:passed,file_backed_SQLite:true,d1_meta_simulated:true,reservations:BUDGET,raw_bound:CAP*MAX,local_SQLite_allocated_bytes:localMaxBytes}));
}finally{rmSync(root,{recursive:true,force:true});}
