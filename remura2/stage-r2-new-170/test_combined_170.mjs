// R2-NEW.170 integration of both candidate handlers with real SQLite, synthetic D1 metrics.
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {readFileSync,mkdtempSync,rmSync,writeFileSync} from "node:fs";
import {join} from "node:path";
import {tmpdir} from "node:os";
import {makeCandidateRouter} from "./candidate_router_170.mjs";
import {SQL as M,admitted,ALLOW,TOTAL,RESERVED} from "./combined_meter_170.mjs";
import {PATH as O,SQL as OS} from "./original_edge_170.mjs";
import {PATH as D,SQL as DS} from "./delayed_edge_170.mjs";
import {hash} from "../stage-r2-new-159/codec_edge_validator_159.mjs";
const enc=new TextEncoder(),lo=1798106400000,hi=lo+3600000,close=lo+300000;
const tokens=["a","b","c","d","e"].map(x=>x.repeat(64)),url="https://offline.invalid";
const orig=JSON.stringify({schema:"remura.tv.flow.science.v3.codec1.error",reason:"CORE_SIZE_LIMIT",symbol:"OANDA:XAGUSD",event_id:"OANDA:XAGUSD|regular|5|"+close+"|profile-1|1.0.0-rc3.5",bar_close_ms:close});
function delayed(lane="154B"){
  const shift=lane==="154B",x={schema:shift?"remura.qa.m5shift.reconcile.v1":"remura.qa.m1.reconcile.v1",symbol:"OANDA:XAGUSD",session:"regular",bar_open_ms:close-300000,bar_close_ms:close,observed_ms:close+65000,mintick:0.00001,contiguous:true,m1:Array.from({length:5},(_,i)=>[close-300000+i*60000,close-240000+i*60000,1,1,1,1,1])};
  x[shift?"m5_previous_chart":"m5"]=[1,1,1,1,5];
  x[shift?"first_next_m1_ms":"capture_close_ms"]=shift?close:close+60000;
  return JSON.stringify(x);
}
const sql=readFileSync(new URL("./combined_queue_170.sql",import.meta.url),"utf8");
const root=mkdtempSync(join(tmpdir(),"remura-170-"));let serial=0,passed=[];
function fixture(l=lo,h=hi,t0=close+70000){
  const path=join(root,"db"+(++serial));let db,t=t0,inject=null,calls=0,actual={r:0,w:0};
  const open=()=>{db=new DatabaseSync(path);db.exec("PRAGMA foreign_keys=ON;PRAGMA synchronous=FULL;PRAGMA journal_mode=DELETE");};open();db.exec(sql);db.prepare("INSERT INTO combined170_budget(slot,lo,hi) VALUES(1,?,?)").run(l,h);
  const binding={prepare(q){return {bind(...args){const s=db.prepare(q);return {
    async run(){
      calls++;if(inject?.q===q&&inject.kind==="before")throw Error("injected");
      const x=s.run(...args);let n=Number(x.changes),r=1,w=n;
      if(q===OS.insert||q===DS.insert){r=4;w=n*3;}
      if(q.startsWith("UPDATE original170_packets SET acked")||q.startsWith("UPDATE delayed170_packets SET acked")){r=Math.max(2,n+1);w=n*3;}
      actual.r+=r;actual.w+=w;
      const meta={changes:n,rows_read:r,rows_written:w};
      if(inject?.q===q){if(inject.kind==="missing")delete meta.rows_written;if(inject.kind==="overrun")meta.rows_read=99999;if(inject.kind==="after")throw Error("lost result");}
      return {success:true,meta};
    },
    async all(){
      calls++;if(inject?.q===q&&inject.kind==="before")throw Error("injected");
      const results=s.all(...args),n=Math.max(1,results.length);actual.r+=n;
      const meta={changes:0,rows_read:n,rows_written:0};if(inject?.q===q&&inject.kind==="missing")delete meta.rows_read;
      return {success:true,results,meta};
    }
  };}};}};
  const env={COMBINED170_SPOOL:binding,CODEC1_MODE:"XAG_RC35_CANARY_159",CODEC1_FROM_MS:String(l),CODEC1_UNTIL_MS:String(h),CODEC1_INGEST_TOKEN:tokens[0],CODEC1_PULL_TOKEN:tokens[1],DELAYED168_MODE:"XAG_DELAYED_CANARY_168",DELAYED168_FROM_MS:String(l),DELAYED168_UNTIL_MS:String(h),DELAYED168_SHIFT_TOKEN:tokens[2],DELAYED168_M1_TOKEN:tokens[3],DELAYED168_PULL_TOKEN:tokens[4]};
  const H=makeCandidateRouter(()=>t),send=(r,e=env)=>H(r,e);
  const ing=(lane,body=lane==="original"?orig:delayed(lane),tok=lane==="original"?tokens[0]:lane==="154B"?tokens[2]:tokens[3])=>new Request(url+(lane==="original"?O+"/ingest/"+tok:D+"/ingest/"+lane+"/"+tok),{method:"POST",headers:{"CF-Connecting-IP":"52.89.214.238","Content-Type":"application/json"},body});
  const get=(lane,tok=lane==="original"?tokens[1]:tokens[4])=>new Request(url+(lane==="original"?O:D)+"/pull",{headers:{Authorization:"Bearer "+tok}});
  const ack=(lane,sha)=>new Request(url+(lane==="original"?O:D)+"/ack",{method:"POST",headers:{Authorization:"Bearer "+(lane==="original"?tokens[1]:tokens[4]),"Content-Type":"application/json"},body:JSON.stringify({sha})});
  return {env,send,ing,get,ack,now:()=>t,time:n=>t=n,budget:()=>db.prepare("SELECT * FROM combined170_budget").get(),
    rows:lane=>db.prepare("SELECT * FROM "+lane+"170_packets ORDER BY id").all(),run:(q,...a)=>db.prepare(q).run(...a),calls:()=>calls,actual:()=>({...actual}),fail:x=>inject=x,
    reopen:()=>{db.close();open();},close:()=>db.close()};
}
async function test(name,fn){const f=fixture();try{await fn(f);passed.push(name);}finally{f.close();}}
const stat=async(f,r,e)=> (await f.send(r,e)).status;
const ids=async(f,l)=> (await (await f.send(f.get(l))).json()).packets.map(x=>x.sha);
const key=async x=>hash(enc.encode(x));
try{
await test("combined_raw_exact_FIFO_and_logical_ack",async f=>{
  assert.equal(await stat(f,f.ing("original")),201);
  assert.equal(await stat(f,f.ing("154B")),201);
  assert.equal(await stat(f,f.ing("152")),201);
  f.reopen();
  const a=await (await f.send(f.get("original"))).json(),b=await (await f.send(f.get("delayed"))).json();
  assert.equal(a.mode,"XAG_RC35_CANARY_159");assert.equal(b.mode,"XAG_DELAYED_CANARY_168");
  assert.deepEqual(a.packets.map(x=>x.body),[orig]);assert.deepEqual(b.packets.map(x=>x.body),[delayed(),delayed("152")]);
  assert.equal(a.packets[0].sha,await key(orig));assert.equal(a.packets[0].row_sha,null);
  assert.equal((await (await f.send(f.ack("original",[a.packets[0].sha]))).json()).deleted,1);
  assert.equal((await (await f.send(f.ack("delayed",b.packets.map(x=>x.sha)))).json()).deleted,2);
  f.reopen();assert.equal(f.rows("original")[0].acked,1);assert.equal(f.rows("delayed").length,2);
  assert.deepEqual(await ids(f,"original"),[]);assert.deepEqual(await ids(f,"delayed"),[]);
  const m=f.budget();assert.equal(m.original_ing,1);assert.equal(m.delayed_ing,2);assert.equal(m.original_ack,1);assert.equal(m.delayed_ack,1);
  assert.equal(m.finished,9);assert.equal(m.halted,0);
});
await test("original_duplicate_after_ack_preserves_receipt",async f=>{
  await f.send(f.ing("original"));const k=await key(orig);await f.send(f.ack("original",[k]));const before=f.rows("original")[0];f.time(f.now()+1000);
  assert.equal(await stat(f,f.ing("original")),200);assert.deepEqual(f.rows("original")[0],before);
  assert.equal((await (await f.send(f.ack("original",[k]))).json()).deleted,0);
});
await test("original_lifetime_capacity_not_recycled",async f=>{
  for(let i=0;i<20;i++){const raw=orig+" ".repeat(i);assert.equal(await stat(f,f.ing("original",raw)),201);}
  const sha=f.rows("original").slice(0,4).map(x=>x.sha);assert.equal(await stat(f,f.ack("original",sha)),200);
  assert.equal(await stat(f,f.ing("original",orig+" ".repeat(20))),409);assert.equal(f.rows("original").length,20);
});
await test("original_conflict_keeps_data",async f=>{
  await f.send(f.ing("original"));f.run("UPDATE original170_packets SET body=?,raw_bytes=? WHERE id=1","x",1);
  assert.equal(await stat(f,f.ing("original")),409);assert.equal(f.rows("original")[0].body,"x");
});
await test("shared_pull_cap_and_restart",async f=>{
  for(let i=0;i<120;i++)assert.equal(await stat(f,f.get(i%2?"original":"delayed")),200);
  f.reopen();assert.equal(await stat(f,f.get("original")),409);assert.equal(await stat(f,f.get("delayed")),409);
  assert.equal(f.budget().original_pull+f.budget().delayed_pull,120);
});
await test("shared_ack_cap",async f=>{
  const k="f".repeat(64);
  for(let i=0;i<56;i++)assert.equal(await stat(f,f.ack(i%2?"original":"delayed",[k])),200);
  assert.equal(await stat(f,f.ack("original",[k])),409);
  assert.equal(await stat(f,f.ack("delayed",[k])),409);
});
await test("per_lane_ack_cap",async f=>{
  const k="f".repeat(64);for(let i=0;i<40;i++)assert.equal(await stat(f,f.ack("original",[k])),200);
  assert.equal(await stat(f,f.ack("original",[k])),409);assert.equal(await stat(f,f.ack("delayed",[k])),200);
});
await test("shared_budget_all_operations_exact",async f=>{
  for(let i=0;i<24;i++)assert.ok([200,201].includes(await stat(f,f.ing("original"))));
  for(let i=0;i<48;i++)assert.ok([200,201].includes(await stat(f,f.ing("154B"))));
  assert.equal(await stat(f,f.ing("original")),409);assert.equal(await stat(f,f.ing("154B")),409);
  for(let i=0;i<120;i++)assert.equal(await stat(f,f.get(i%2?"original":"delayed")),200);
  for(let i=0;i<56;i++)assert.equal(await stat(f,f.ack(i%2?"original":"delayed",["f".repeat(64)])),200);
  const m=f.budget();assert.deepEqual([m.reserve_read,m.reserve_write,m.finished],[RESERVED.r,RESERVED.w,RESERVED.calls]);
  assert.equal(m.halted,0);assert.ok(f.actual().w<=RESERVED.w);
});
await test("concurrent_last_shared_slot",async f=>{
  for(let i=0;i<119;i++)assert.equal(await stat(f,f.get(i%2?"original":"delayed")),200);
  const rs=await Promise.all([stat(f,f.get("original")),stat(f,f.get("delayed"))]);
  assert.deepEqual(rs.sort(),[200,409]);assert.equal(f.budget().original_pull+f.budget().delayed_pull,120);
});
await test("missing_D1_metadata_halts_both_and_raw_retained",async f=>{
  f.fail({q:OS.insert,kind:"missing"});assert.equal(await stat(f,f.ing("original")),503);
  assert.equal(f.rows("original").length,1);assert.equal(f.budget().halted,1);
  f.reopen();f.fail(null);assert.equal(await stat(f,f.ing("154B")),409);assert.equal(await stat(f,f.get("original")),409);
});
await test("lost_ack_result_preserves_raw_and_halts",async f=>{
  await f.send(f.ing("original"));f.fail({q:OS.ack(1),kind:"after"});
  assert.equal(await stat(f,f.ack("original",[await key(orig)])),503);assert.equal(f.rows("original")[0].acked,1);assert.equal(f.budget().halted,1);
});
await test("overrun_delayed_stops_original",async f=>{
  f.fail({q:DS.insert,kind:"overrun"});assert.equal(await stat(f,f.ing("154B")),503);
  assert.equal(f.budget().halted,1);assert.equal(await stat(f,f.ing("original")),409);
});
await test("lost_reservation_result_no_data_movement",async f=>{
  f.fail({q:M.reserve("original","ing"),kind:"after"});assert.equal(await stat(f,f.ing("original")),503);
  assert.equal(f.rows("original").length,0);assert.equal(f.budget().original_ing,1);assert.equal(f.budget().halted,1);
});
await test("failed_meter_overhead_stops_lanes",async f=>{
  f.fail({q:M.meter,kind:"overrun"});assert.equal(await stat(f,f.ing("original")),503);
  assert.equal(f.rows("original").length,1);assert.equal(f.budget().halted,1);
});
await test("wrong_token_and_scope_no_db",async f=>{
  assert.equal(await stat(f,f.get("original",tokens[4])),401);
  assert.equal(await stat(f,f.ing("154B",undefined,tokens[0])),401);
  assert.equal(await stat(f,f.get("original"),{...f.env,DELAYED168_FROM_MS:String(lo+1)}),503);
  assert.equal(await stat(f,f.get("original"),{...f.env,DELAYED168_PULL_TOKEN:tokens[1]}),503);
  assert.equal(await stat(f,new Request(url+O+"/pull?x=1",{headers:{Authorization:"Bearer "+tokens[1]}})),404);
  assert.equal(f.calls(),0);
});
await test("misconfigured_binding_and_window_no_db",async f=>{
  assert.equal(await stat(f,f.get("original"),{...f.env,COMBINED170_SPOOL:undefined}),503);
  f.time(hi+3600000);assert.equal(await stat(f,f.get("delayed")),403);assert.equal(await stat(f,f.get("original")),403);assert.equal(f.calls(),0);
});
await test("no_payload_reconstruction_or_cross_lane_ack",async f=>{
  await f.send(f.ing("original"));await f.send(f.ing("154B"));
  assert.equal((await (await f.send(f.ack("original",[await key(delayed())]))).json()).deleted,0);
  assert.equal((await (await f.send(f.ack("delayed",[await key(orig)]))).json()).deleted,0);
  assert.equal(f.rows("original")[0].acked,0);assert.equal(f.rows("delayed")[0].acked,0);
});
await test("unprovisioned_scope_cannot_rearm",async f=>{
  f.run("DELETE FROM combined170_budget");assert.equal(await stat(f,f.get("original")),409);assert.equal(await stat(f,f.get("delayed")),409);
});
if(process.argv[2]){
  const sample=JSON.parse(readFileSync(process.argv[2],"utf8")),e=sample.expected;
  const f=fixture(e.close_ms,e.close_ms+3600000,e.close_ms+2000);
  try{
    assert.equal(await stat(f,f.ing("original",sample.wire)),201);
    const p=(await (await f.send(f.get("original"))).json()).packets[0];
    assert.equal(p.body,sample.wire);assert.equal(p.sha,e.raw_sha);assert.equal(p.row_sha,e.row_sha);
    assert.equal((await (await f.send(f.ack("original",[p.sha]))).json()).deleted,1);
    f.reopen();assert.equal(f.rows("original")[0].body,sample.wire);assert.equal(f.rows("original")[0].acked,1);
    passed.push("private_existing_codec1_sample_metered_raw_and_row_sha");
  }finally{f.close();}
}
console.log(JSON.stringify({passed:passed.length,names:passed,sqlite_actual:true,D1_meta_simulated:true,reservations:RESERVED,raw_body_bound:20*144000+32*4096}));
}finally{rmSync(root,{recursive:true,force:true});}
