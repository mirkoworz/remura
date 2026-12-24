// Real local SQLite SQL and Node WebCrypto; synthetic D1 result metrics.
// Native late fixture passed privately; no HTTP or Cloudflare requests.
import assert from "node:assert/strict";
import {readFileSync,writeFileSync,mkdtempSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {DatabaseSync} from "node:sqlite";
import {performance} from "node:perf_hooks";
import {hash} from "../stage-r2-new-159/codec_edge_validator_159.mjs";
import {checkDelayed,MODE} from "./delayed_validator_168.mjs";
import {makeHandler,PATH,SQL,ALLOW} from "./delayed_edge_168.mjs";
import {makeCandidateRouter} from "./candidate_router_168.mjs";

const input=JSON.parse(readFileSync(process.argv[2],"utf8"));
const native=input["154B"],independent=input["152"],x=JSON.parse(native),e=x.bar_close_ms,lo=e,hi=e+3600000;
const A="a".repeat(64),B="b".repeat(64),C="c".repeat(64),enc=new TextEncoder(),base="https://offline.invalid"+PATH;
const tmp=mkdtempSync(join(tmpdir(),"remura-168-"));let seq=0,passed=[],start=performance.now();
const sql=readFileSync(new URL("./delayed_queue_168.sql",import.meta.url),"utf8"),
 origSQL=readFileSync(new URL("../stage-r2-new-159/candidate_queue_159.sql",import.meta.url),"utf8");
const check=async(name,fn)=>{await fn();passed.push(name);};
function fixture({l=lo,h=hi}={}){
  const filename=join(tmp,"spool-"+(++seq)+".sqlite");
  let db,fail=null,calls=0,metrics={r:0,w:0},t=Math.max(JSON.parse(native).observed_ms,JSON.parse(independent).observed_ms)+1000;
  function open(){db=new DatabaseSync(filename);db.exec("PRAGMA foreign_keys=ON;PRAGMA synchronous=FULL;PRAGMA journal_mode=DELETE");}
  open();db.exec(sql);db.exec(origSQL);db.prepare("INSERT INTO delayed168_budget(slot,lo,hi) VALUES(1,?,?)").run(l,h);
  const binding={prepare(q){return {bind(...args){const stmt=db.prepare(q);return {
    async run(){
      calls++;if(fail?.kind==="before"&&fail.sql===q)throw Error("injected");
      const v=stmt.run(...args),n=Number(v.changes);
      // SQLite actually mutates rows; D1 metering values are synthetic estimates.
      let rr=1,ww=n;
      if(q===SQL.insert){rr=3;ww=n*3;}
      if(q.startsWith("UPDATE delayed168_packets SET acked")){rr=Math.max(1,n+1);ww=n*3;}
      if(q===SQL.halt)rr=1;
      metrics.r+=rr;metrics.w+=ww;
      const m={changes:n,rows_read:rr,rows_written:ww};
      if(fail?.sql===q){if(fail.kind==="missing")delete m.rows_written;if(fail.kind==="overrun")m.rows_read=1000;if(fail.kind==="after")throw Error("lost result");}
      return {success:true,meta:m};
    },
    async all(){
      calls++;if(fail?.kind==="before"&&fail.sql===q)throw Error("injected");
      const results=stmt.all(...args),n=Math.max(1,results.length);
      metrics.r+=n;return {success:true,results,meta:{changes:0,rows_read:n,rows_written:0}};
    },
    async first(){return stmt.get(...args)??null;}
  };}};}};
  const H=makeHandler(()=>t),env={DELAYED168_MODE:MODE,DELAYED168_FROM_MS:String(l),DELAYED168_UNTIL_MS:String(h),
    DELAYED168_SHIFT_TOKEN:A,DELAYED168_M1_TOKEN:B,DELAYED168_PULL_TOKEN:C,DELAYED168_SPOOL:binding};
  const request=(lane="154B",wire=native,token=lane==="154B"?A:B,ip="52.89.214.238",ct="application/json")=>
    new Request(base+"/ingest/"+lane+"/"+token,{method:"POST",headers:{"CF-Connecting-IP":ip,"Content-Type":ct},body:wire});
  const get=(token=C)=>new Request(base+"/pull",{headers:{Authorization:"Bearer "+token}});
  const ack=(ids,token=C)=>new Request(base+"/ack",{method:"POST",headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:JSON.stringify({sha:ids})});
  return {binding,env,request,get,ack,send:(r,override)=>H(r,override??env),time:n=>{t=n;},now:()=>t,
    setFail:v=>fail=v,calls:()=>calls,metrics:()=>({...metrics}),rows:()=>db.prepare("SELECT * FROM delayed168_packets ORDER BY id").all(),
    budget:()=>db.prepare("SELECT * FROM delayed168_budget").get(),reopen:()=>{db.close();open();},close:()=>db.close(),
    run:(sql,...a)=>db.prepare(sql).run(...a),query:(sql)=>db.prepare(sql).all()};
}
const status=async(f,r,env)=> (await f.send(r,env)).status;
const compact=v=>JSON.stringify(v);
const modify=(s,fn)=>{const a=JSON.parse(s);fn(a);return compact(a);};
const synthetic=(i)=>modify(native,a=>a.observed_ms=e+65000+i);
try{
  await check("native_validator_and_SQL_pull_byte_exact",async()=>{
    const f=fixture();try{
      const first=await checkDelayed(enc.encode(native),"154B",lo,hi,f.now()),second=await checkDelayed(enc.encode(independent),"152",lo,hi,f.now());
      assert.equal(first.sha,await hash(enc.encode(native)));assert.equal(second.sha,await hash(enc.encode(independent)));
      assert.equal(await status(f,f.request()),201);assert.equal(await status(f,f.request("152",independent)),201);
      f.reopen();
      const p=await (await f.send(f.get())).json();assert.equal(p.mode,MODE);assert.equal(p.packets.length,2);
      assert.deepEqual(p.packets.map(r=>r.body),[native,independent]);
      assert.deepEqual(p.packets.map(r=>r.sha),[first.sha,second.sha]);
      assert.equal(p.packets[0].received_ms,f.now());
      writeFileSync(process.argv[3],JSON.stringify({lo,hi,batch:p,expected:[first.sha,second.sha],simulated:true}),{mode:0o600});
      const ids=p.packets.map(r=>r.sha);
      const ack=await (await f.send(f.ack(ids))).json();assert.equal(ack.deleted,2);
      f.reopen();assert.equal(f.rows().length,2);assert.ok(f.rows().every(r=>r.acked===1));
      assert.equal((await (await f.send(f.get())).json()).packets.length,0);
      assert.equal((await (await f.send(f.ack(ids))).json()).deleted,0);
      const before=f.rows()[0].received_ms;f.time(f.now()+1000);
      assert.equal(await status(f,f.request()),200);assert.equal(f.rows()[0].received_ms,before);
      assert.equal((await (await f.send(f.get())).json()).packets.length,0);
    }finally{f.close();}
  });
  const invalid=[
    ["wrong_lane",native,"152"],["wrong_symbol",modify(native,a=>a.symbol="OANDA:XAUUSD"),"154B"],
    ["wrong_session",modify(native,a=>a.session="extended"),"154B"],
    ["noncontiguous",modify(native,a=>a.contiguous=false),"154B"],
    ["invalid_price",modify(native,a=>a.m1[0][3]=0),"154B"],
    ["negative_volume",modify(native,a=>a.m1[0][6]=-1),"154B"],
    ["missing_M1",modify(native,a=>a.m1.pop()),"154B"],
    ["timestamp",modify(native,a=>a.m1[0][1]++),"154B"],
    ["wrong_successor",modify(native,a=>a.first_next_m1_ms++),"154B"],
    ["early",modify(native,a=>a.observed_ms=e+59999),"154B"],
    ["late",modify(native,a=>a.observed_ms=e+240001),"154B"],
    ["wrong_tick",modify(native,a=>a.mintick=0.01),"154B"],
    ["unknown_field",modify(native,a=>a.extra=true),"154B"],
    ["duplicate_field",native.replace("{","{\"schema\":\"shadow\","),"154B"],
    ["integer_clock_float",native.replace(/"bar_open_ms":(\d+)/,'"bar_open_ms":$1.0'),"154B"],
    ["nonfinite",native.replace(/"mintick":[^,]+/,'"mintick":1e999'),"154B"],
    ["numeric_precision",native.replace(/"m5_previous_chart":\[[^\]]+\]/,'"m5_previous_chart":[20.0000000000000000001,20,19,20,5]'),"154B"],
    ["decimal_bound",native.replace(/"m5_previous_chart":\[[^\]]+\]/,'"m5_previous_chart":[20,20,19,20,1e-41]'),"154B"]
  ];
  for(const [name,wire,lane] of invalid)await check(name,async()=>{
    const f=fixture();try{assert.equal(await status(f,f.request(lane,wire)),400);assert.equal(f.calls(),0);}
    finally{f.close();}
  });
  await check("auth_scope_and_body_boundary",async()=>{
    const f=fixture();try{
      assert.equal(await status(f,f.request("154B",native,B)),401);
      assert.equal(await status(f,f.request("154B",native,A,"192.0.2.1")),401);
      assert.equal(await status(f,f.request("154B",native,A,"52.89.214.238","text/plain")),415);
      assert.equal(await status(f,f.get(A)),401);
      assert.equal(await status(f,f.get(),{...f.env,DELAYED168_M1_TOKEN:A}),503);
      assert.equal(await status(f,f.request("154B",native+" ".repeat(4096))),413);
      assert.equal(await status(f,f.ack(["0".repeat(64),"0".repeat(64)])),400);
      assert.equal(await status(f,f.ack(["0".repeat(64)+"\n"])),400);
      assert.equal(await status(f,new Request(base+"/pull?x=1")),404);
      assert.equal(await status(f,new Request(base+"/ack")),405);
      assert.equal(f.calls(),0);
    }finally{f.close();}
  });
  await check("source_receipt_bounds_and_final_delayed_bar",async()=>{
    const f=fixture({h:e+1});try{
      // The target bar is in the window, the valid observation follows its end.
      assert.ok(f.now()>e+1);assert.equal(await status(f,f.request()),201);
      f.time(JSON.parse(native).observed_ms+120001);assert.equal(await status(f,f.request()),400);
      f.time(e+1+360000);assert.equal(await status(f,f.request()),403);
      f.time(e+1+3600000);assert.equal(await status(f,f.get()),403);
      assert.equal(f.rows().length,1);
    }finally{f.close();}
  });
  await check("scope_bound_to_database_window",async()=>{
    const f=fixture();try{
      assert.equal(await status(f,f.get(),{...f.env,DELAYED168_FROM_MS:String(lo+1)}),409);
      assert.equal(f.budget().pull,0);assert.equal(f.rows().length,0);
    }finally{f.close();}
  });
  await check("lifetime_cap_and_conflict_retention",async()=>{
    const f=fixture();try{
      f.time(e+100000);
      for(let i=0;i<32;i++)assert.equal(await status(f,f.request("154B",synthetic(i))),201);
      assert.equal(f.rows().length,32);assert.equal(await status(f,f.request("154B",synthetic(32))),409);
      const p=(await (await f.send(f.get())).json()).packets;
      assert.equal(p.length,4);assert.equal((await (await f.send(f.ack(p.map(y=>y.sha)))).json()).deleted,4);
      assert.equal(await status(f,f.request("154B",synthetic(32))),409);
      assert.equal(f.rows().length,32);assert.equal(f.rows().filter(y=>y.acked===1).length,4);
      assert.equal(await status(f,f.request("154B",synthetic(0))),200);
    }finally{f.close();}
  });
  await check("bounded_persistent_budget_and_drain_reserve",async()=>{
    const f=fixture();try{
      for(let i=0;i<ALLOW.ing.calls;i++)assert.equal(await status(f,f.request()),i?200:201);
      assert.equal(await status(f,f.request()),409);
      const id=f.rows()[0].sha;
      for(let i=0;i<ALLOW.pull.calls;i++)assert.equal(await status(f,f.get()),200);
      assert.equal(await status(f,f.get()),409);
      for(let i=0;i<ALLOW.ack.calls;i++)assert.equal(await status(f,f.ack([id])),200);
      assert.equal(await status(f,f.ack([id])),409);
      f.reopen();const b=f.budget();
      assert.equal(b.ing,48);assert.equal(b.pull,132);assert.equal(b.ack,40);
      assert.equal(b.reserve_read,12864);assert.equal(b.reserve_write,1552);assert.equal(b.finished,220);
      assert.equal(b.halted,0);assert.equal(f.rows()[0].acked,1);
      console.log("BUDGET_SIM",JSON.stringify({reserve_read:b.reserve_read,reserve_write:b.reserve_write,
        admitted:b.finished,observed_read:b.observed_read,observed_write:b.observed_write,facade_meta:f.metrics()}));
    }finally{f.close();}
  });
  await check("ACK_loss_retry_persisted",async()=>{
    const f=fixture();try{
      assert.equal(await status(f,f.request()),201);const id=f.rows()[0].sha;
      // ACK SQL committed; its return was lost. Fail closed, preserve rows.
      f.setFail({sql:SQL.ack(1),kind:"after"});assert.equal(await status(f,f.ack([id])),503);
      f.reopen();assert.equal(f.rows()[0].acked,1);assert.equal(f.budget().halted,1);
      assert.equal(await status(f,f.request()),409);
    }finally{f.close();}
  });
  for(const kind of ["missing","overrun","after"])await check("fail_closed_after_insert_"+kind,async()=>{
    const f=fixture();try{
      f.setFail({sql:SQL.insert,kind});
      assert.equal(await status(f,f.request()),503);
      f.reopen();assert.equal(f.rows().length,1);assert.equal(f.budget().halted,1);
      assert.equal(await status(f,f.get()),409);
    }finally{f.close();}
  });
  await check("failed_final_meter_retains_raw",async()=>{
    const f=fixture();try{
      f.setFail({sql:SQL.meter,kind:"before"});
      assert.equal(await status(f,f.request()),503);
      f.reopen();assert.equal(f.rows().length,1);assert.equal(f.budget().halted,1);
    }finally{f.close();}
  });
  await check("integrated_router_isolation_and_old_original",async()=>{
    const f=fixture();try{
      let now=e+1000;const H=makeCandidateRouter(()=>now);
      const O="d".repeat(64),P="e".repeat(64),root="https://offline.invalid/v3/canary/codec1/xag";
      const env={...f.env,CODEC1_MODE:"XAG_RC35_CANARY_159",CODEC1_FROM_MS:String(lo),CODEC1_UNTIL_MS:String(hi),CODEC1_INGEST_TOKEN:O,CODEC1_PULL_TOKEN:P,CODEC1_SPOOL:f.binding};
      const diag=compact({schema:"remura.tv.flow.science.v3.codec1.error",reason:"CORE_SIZE_LIMIT",symbol:"OANDA:XAGUSD",event_id:"OANDA:XAGUSD|regular|5|"+e+"|profile-1|1.0.0-rc3.5",bar_close_ms:e});
      const r=await H(new Request(root+"/ingest/"+O,{method:"POST",headers:{"CF-Connecting-IP":"52.89.214.238","Content-Type":"application/json"},body:diag}),env);
      assert.equal(r.status,201);assert.equal(f.query("SELECT count(*) n FROM codec1_xag_159")[0].n,1);
      now=f.now();assert.equal((await H(f.request(),env)).status,201);
      assert.equal(f.rows().length,1);assert.equal(f.query("SELECT count(*) n FROM codec1_xag_159")[0].n,1);
      assert.equal((await H(new Request("https://offline.invalid/v3/production/pull"),env)).status,404);
      assert.equal((await H(new Request(root+"/pull",{headers:{Authorization:"Bearer "+C}}),env)).status,401);
      assert.equal((await H(f.get(P),env)).status,401);
      assert.equal((await H(f.get(),{...env,CODEC1_PULL_TOKEN:C})).status,503);
      assert.equal((await H(f.get(),{...env,CODEC1_UNTIL_MS:String(hi-1)})).status,503);
    }finally{f.close();}
  });
  console.log("RESULT",JSON.stringify({tests:passed.length,passed,milliseconds:Math.round(performance.now()-start),
    scope:"Node WebCrypto + file-backed SQLite exact SQL; D1 meta simulated, no live Cloudflare"}));
}finally{rmSync(tmp,{recursive:true,force:true});}
