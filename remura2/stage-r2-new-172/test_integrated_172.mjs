// Integration only. SQLite is real; D1 response metadata is simulated.
// Fixtures and credentials are synthetic and never sent to any external service.
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {readFileSync} from "node:fs";
import base,{cohort as baseC,cohortAllowed as baseA} from "./bundle/tradingview_science_v3_watchlist_131.mjs";
import integrated,{cohort,cohortAllowed} from "./bundle/worker_integrated_172.mjs";
const O="/v3/canary/codec1/xag",D="/v3/canary/delayed/xag",P="/v3/production";
const lo=Date.UTC(2026,11,24,10),hi=lo+3600000,close=lo+300000;
const t=["a","b","c","d","e","f","0"].map(x=>x.repeat(64));
const savedNow=Date.now;Date.now=()=>close+70000;
const original=JSON.stringify({schema:"remura.tv.flow.science.v3.codec1.error",reason:"CORE_SIZE_LIMIT",symbol:"OANDA:XAGUSD",event_id:"OANDA:XAGUSD|regular|5|"+close+"|profile-1|1.0.0-rc3.5",bar_close_ms:close});
const primary=JSON.stringify({schema:"remura.tv.flow.science.v3.error",reason:"CORE_SIZE_LIMIT",symbol:"FX:EURUSD",event_id:"FX:EURUSD|regular|5|"+close+"|profile-1|1.0.0-rc3.3",bar_close_ms:close});
const full=JSON.stringify({schema:"remura.tv.flow.science.v3",
 snapshot:{symbol:"OANDA:XAUUSD",feed:"OANDA",version:"1.0.0-rc3.3",timeframe:"5",confirmed:true,realtime:true,bar_close_ms:close,event_id:"OANDA:XAUUSD|regular|5|"+close+"|profile-1|1.0.0-rc3.3",profile:"profile-1"},
 chart:{ticker_standard:"OANDA:XAUUSD",instrument_type:"forex",futures_continuous:false,futures_roll_history_verified:false},
 configuration:{symbol:"OANDA:XAUUSD",timeframe:"5",indicator_version:"1.0.0-rc3.3",profile:"profile-1",lower_tf:"1",telemetry_enabled:true,telemetry_heartbeat:true}});
function delayed(lane){
  const shift=lane==="154B",x={schema:shift?"remura.qa.m5shift.reconcile.v1":"remura.qa.m1.reconcile.v1",symbol:"OANDA:XAGUSD",session:"regular",bar_open_ms:close-300000,bar_close_ms:close,observed_ms:close+65000,mintick:0.00001,contiguous:true,m1:Array.from({length:5},(_,i)=>[close-300000+i*60000,close-240000+i*60000,1,1,1,1,1])};
  x[shift?"m5_previous_chart":"m5"]=[1,1,1,1,5];
  x[shift?"first_next_m1_ms":"capture_close_ms"]=shift?close:close+60000;
  return JSON.stringify(x);
}
const sql=readFileSync(new URL("../stage-r2-new-170/combined_queue_170.sql",import.meta.url),"utf8");
const manifest=JSON.parse(readFileSync(new URL("./bundle/release-manifest-172.json",import.meta.url)));
const metadata=JSON.parse(readFileSync(new URL("./bundle/metadata-disabled.json",import.meta.url)));
const req=(path,method="GET",body,token,content="application/json",ip="52.89.214.238")=>new Request("https://offline.invalid"+path,{method,headers:{...(token?{Authorization:"Bearer "+token}:{}),"Content-Type":content,"CF-Connecting-IP":ip},...(body===undefined?{}:{body})});
const pin=(body=primary,token=t[5],content,ip)=>req(P+"/ingest/"+token,"POST",body,undefined,content,ip);
const pull=(path,token)=>req(path+"/pull","GET",undefined,token);
const ack=(path,token,sha)=>req(path+"/ack","POST",JSON.stringify({sha}),token);
const cin=(lane,token)=>lane==="original"?req(O+"/ingest/"+(token??t[0]),"POST",original):req(D+"/ingest/"+lane+"/"+(token??t[lane==="154B"?2:3]),"POST",delayed(lane));
const hash=async s=>Buffer.from(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s))).toString("hex");
function fixture(candidateTable=true){
 const db=new DatabaseSync(":memory:");db.exec("CREATE TABLE packets(id INTEGER PRIMARY KEY AUTOINCREMENT,sha TEXT UNIQUE,received_ms INTEGER,body TEXT,raw_bytes INTEGER)");
 if(candidateTable){db.exec(sql);db.prepare("INSERT INTO combined170_budget(slot,lo,hi) VALUES(1,?,?)").run(lo,hi);}
 const trace=[];
 const binding=label=>({prepare(q){return {bind(...args){const s=db.prepare(q);return {
   async run(){trace.push([label,q,args]);const n=Number(s.run(...args).changes);return {success:true,meta:{changes:n,rows_read:1,rows_written:n}}},
   async all(){trace.push([label,q,args]);const results=s.all(...args);return {success:true,results,meta:{changes:0,rows_read:Math.max(1,results.length),rows_written:0}}},
   async first(){trace.push([label,q,args]);return s.get(...args)??null}
 };}};}});
 const env={MODE:"PRODUCTION_INTERCLASS",PILOT_SYMBOL:"FX:EURUSD",INGEST_TOKEN:t[5],PULL_TOKEN:t[6],SPOOL:binding("prod"),
   R2_COMBINED_CANARY_ENABLED:"1",COMBINED170_SPOOL:binding("candidate"),CODEC1_MODE:"XAG_RC35_CANARY_159",CODEC1_FROM_MS:String(lo),CODEC1_UNTIL_MS:String(hi),
   CODEC1_INGEST_TOKEN:t[0],CODEC1_PULL_TOKEN:t[1],DELAYED168_MODE:"XAG_DELAYED_CANARY_168",DELAYED168_FROM_MS:String(lo),DELAYED168_UNTIL_MS:String(hi),
   DELAYED168_SHIFT_TOKEN:t[2],DELAYED168_M1_TOKEN:t[3],DELAYED168_PULL_TOKEN:t[4]};
 return {env,trace,rows:table=>db.prepare("SELECT * FROM "+table+" ORDER BY id").all(),call:(request,e=env)=>integrated.fetch(request,e),close:()=>db.close()};
}
const result=async r=>({status:r.status,headers:[...r.headers.entries()],body:await r.text()});
const stat=async r=>(await r).status;
const primaryHash=await hash(primary),fullHash=await hash(full);
let passed=[],compared=0;
const test=async(name,fn)=>{await fn();passed.push(name);};
async function withFixture(fn,table=true){const f=fixture(table);try{await fn(f)}finally{f.close()}}
try{
 await test("metadata_pins_active_v15_no_stale_binding_or_live_secret",()=>{
  assert.equal(cohort,baseC);assert.equal(cohortAllowed,baseA);
  assert.equal(Object.keys(manifest.modules).length,11);
  assert.equal(metadata.main_module,"worker_integrated_172.mjs");
  assert.deepEqual(metadata.bindings.map(b=>b.name),["INGEST_TOKEN","MODE","PILOT_SYMBOL","PULL_TOKEN","SPOOL","R2_COMBINED_CANARY_ENABLED"]);
  assert.ok(metadata.bindings.slice(0,5).every(b=>b.type==="inherit"&&b.version_id===manifest.active_version));
  assert.equal(metadata.bindings[5].text,"0");
 });
 for(const flag of [undefined,"0","1"]){
  await test("v15_exact_http_sql_and_rows_flag_"+flag,async()=>{
   const a=fixture(),b=fixture();try{
    b.env.R2_COMBINED_CANARY_ENABLED=flag;
    const cases=[
      ()=>pin(),()=>pin(),()=>pin(full),()=>pin(primary,t[0]),()=>pin(primary,t[5],"text/plain"),()=>pin(primary,t[5],undefined,"127.0.0.1"),
      ()=>pin("{"),()=>pin(original),()=>pin(primary.replaceAll("FX:EURUSD","UNKNOWN:PAIR")),
      ()=>pull(P,t[6]),()=>pull(P,t[1]),()=>req(P+"/ack","POST","{",t[6]),()=>ack(P,t[6],["bad"]),
      ()=>ack(P,t[6],[]),()=>ack(P,t[6],["1".repeat(64)]),()=>req("/v3/canary/xag/pull"),()=>req("/unknown"),
      ()=>req(P+"/ingest/"+t[5]),()=>req(P+"/pull","POST","{}",t[6]),
      ()=>pull(P+"?unexpected",t[6]),()=>req(P+"/pull?unexpected=1","GET",undefined,t[6]),
      ()=>pin("x".repeat(144001)),()=>pin(primary+" ".repeat(36001)),
      ()=>ack(P,t[6],[primaryHash,fullHash]),()=>pull(P,t[6])
    ];
    for(const make of cases){assert.deepEqual(await result(await integrated.fetch(make(),b.env)),await result(await base.fetch(make(),a.env)));compared++;}
    assert.deepEqual(a.trace,b.trace);assert.deepEqual(a.rows("packets"),b.rows("packets"));assert.equal(b.rows("packets").length,0);
    assert.ok(b.trace.every(x=>x[0]==="prod"));
   }finally{a.close();b.close()}
  });
 }
 await test("production_never_reads_candidate_config",()=>withFixture(async f=>{
  const e=new Proxy(f.env,{get(target,key){if(typeof key==="string"&&/^(CODEC1|DELAYED168|COMBINED170|R2_COMBINED|CANARY_)/.test(key))throw Error("candidate config touched");return target[key]}});
  assert.equal(await stat(f.call(pin(),e)),201);assert.equal(await stat(f.call(pull(P,t[6]),e)),200);
  assert.equal(await stat(f.call(ack(P,t[6],[primaryHash]),e)),200);
 }));
 await test("disabled_all_reserved_routes_zero_sql_even_with_missing_table",()=>withFixture(async f=>{
  for(const flag of [undefined,"0","true"," 1",1,"ARMED"]){
   for(const r of [cin("original"),cin("154B"),pull(O,t[1]),pull(D,t[4]),ack(O,t[1],[primaryHash]),ack(D,t[4],[primaryHash]),req(O),req(D+"/bad")])
    assert.equal(await stat(f.call(r,{...f.env,R2_COMBINED_CANARY_ENABLED:flag})),404);
  }
  assert.equal(f.trace.length,0);
 },false));
 await test("candidate_guards_zero_sql",()=>withFixture(async f=>{
  const patches=[{CODEC1_INGEST_TOKEN:t[5]},{DELAYED168_PULL_TOKEN:t[6]},{DELAYED168_SHIFT_TOKEN:t[0]},{CANARY_FROM_MS:String(lo)},
   {CANARY_UNTIL_MS:String(hi)},{SPOOL:undefined},{COMBINED170_SPOOL:undefined},{CODEC1_MODE:"bad"},{MODE:"bad"},
   {DELAYED168_FROM_MS:String(lo+1)},{CODEC1_FROM_MS:"not epoch"}];
  const late=Date.UTC(2026,11,24,23,30),end=late+3600000;
  patches.push({CODEC1_FROM_MS:String(late),DELAYED168_FROM_MS:String(late),CODEC1_UNTIL_MS:String(end),DELAYED168_UNTIL_MS:String(end)});
  for(const patch of patches)assert.equal(await stat(f.call(pull(O,t[1]),{...f.env,...patch})),503);
  assert.equal(f.trace.length,0);
 }));
 await test("armed_wrong_auth_and_path_no_sql",()=>withFixture(async f=>{
   for(const r of [cin("original",t[5]),cin("154B",t[5]),pull(O,t[6]),pull(D,t[6])])assert.equal(await stat(f.call(r)),401);
   for(const r of [req(O+"/bad"),req(D),req(O+"/pull?x=1","GET",undefined,t[1]),req("/v3/canary/xag/pull")])assert.equal(await stat(f.call(r)),404);
   assert.equal(f.trace.length,0);
 }));
 await test("same_database_isolated_queues_and_ack_raw",()=>withFixture(async f=>{
   assert.equal(await stat(f.call(pin())),201);
   assert.equal(await stat(f.call(cin("original"))),201);
   assert.equal(await stat(f.call(cin("154B"))),201);
   assert.equal(await stat(f.call(cin("152"))),201);
   const p=(await (await f.call(pull(P,t[6]))).json()).packets;
   const o=(await (await f.call(pull(O,t[1]))).json()).packets;
   const d=(await (await f.call(pull(D,t[4]))).json()).packets;
   assert.deepEqual(p.map(x=>x.body),[primary]);assert.deepEqual(o.map(x=>x.body),[original]);assert.deepEqual(d.map(x=>x.body),[delayed("154B"),delayed("152")]);
   assert.equal(o[0].sha,await hash(original));assert.equal(d[0].sha,await hash(delayed("154B")));assert.equal(d[1].sha,await hash(delayed("152")));
   assert.equal((await (await f.call(ack(P,t[6],[o[0].sha,d[0].sha]))).json()).deleted,0);
   assert.equal((await (await f.call(ack(O,t[1],[p[0].sha,d[0].sha]))).json()).deleted,0);
   assert.equal((await (await f.call(ack(D,t[4],[p[0].sha,o[0].sha]))).json()).deleted,0);
   assert.equal((await (await f.call(ack(P,t[6],[p[0].sha]))).json()).deleted,1);
   assert.equal((await (await f.call(ack(O,t[1],[o[0].sha]))).json()).deleted,1);
   assert.equal((await (await f.call(ack(D,t[4],d.map(x=>x.sha)))).json()).deleted,2);
   assert.equal(f.rows("packets").length,0);
   assert.deepEqual(f.rows("original170_packets").map(x=>[x.acked,x.body]),[[1,original]]);
   assert.deepEqual(f.rows("delayed170_packets").map(x=>[x.acked,x.body]),[[1,delayed("154B")],[1,delayed("152")]]);
   // All production SQL exclusively accesses packets; candidate SQL exclusively candidate tables.
   assert.ok(f.trace.filter(x=>x[0]==="prod").every(x=>!x[1].includes("170_")));
   assert.ok(f.trace.filter(x=>x[0]==="candidate").every(x=>!/(?:FROM|INTO|UPDATE) packets\b/.test(x[1])));
 }));
 await test("candidate_missing_table_failure_does_not_break_primary",()=>withFixture(async f=>{
  assert.equal(await stat(f.call(cin("original"))),503);
  assert.equal(await stat(f.call(cin("154B"))),503);
  assert.equal(await stat(f.call(pin())),201);
  assert.equal(await stat(f.call(pull(P,t[6]))),200);
  assert.equal(await stat(f.call(ack(P,t[6],[primaryHash]))),200);
 },false));
 await test("rollback_exact_old_handler_with_candidate_raw_retained",()=>withFixture(async f=>{
  assert.equal(await stat(f.call(cin("original"))),201);
  const old=await base.fetch(pin(),f.env);assert.equal(old.status,201);
  assert.equal((await base.fetch(pull(O,t[1]),f.env)).status,404);
  assert.equal((await base.fetch(ack(P,t[6],[primaryHash]),f.env)).status,200);
  assert.equal(f.rows("original170_packets")[0].body,original);
 }));
 console.log(JSON.stringify({version:"R2-NEW.172",passed:passed.length,names:passed,v15_comparison_cases:compared,sqlite_actual:true,D1_meta_simulated:true,external_calls:0}));
}finally{Date.now=savedNow}
