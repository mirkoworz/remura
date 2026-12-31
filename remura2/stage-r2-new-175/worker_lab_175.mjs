// R2-NEW.175 synthetic-only temporary LAB runner. Never deploy to MAIN.
// Candidate imports normalized only at multipart assembly.
import {makeHandler,CP,MODE,SQL as Q} from "../stage-r2-new-174/worker174.mjs";
import {SQL as M,ALLOW,CAPS} from "../stage-r2-new-174/meter174.mjs";
import v15 from "../stage-r2-new-172/bundle/tradingview_science_v3_watchlist_131.mjs";
const LO=Date.UTC(2027,0,4,10),HI=LO+5400000,BASE="https://synthetic.invalid";
const A="a".repeat(64),B="b".repeat(64),enc=new TextEncoder();
const need=(v,msg)=>{if(!v)throw Error(msg)};
const meta=m=>m&&["rows_read","rows_written","changes"].every(k=>Number.isSafeInteger(m[k])&&m[k]>=0);
const hash=async b=>Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",b)),x=>x.toString(16).padStart(2,"0")).join("");
const close=i=>LO+Math.min(i,17)*300000;
const eid=c=>"OANDA:XAGUSD|regular|5|"+c+"|profile-1|1.0.0-rc3.4";
function fixture(i){
 const c=close(i);
 const x={schema:"remura.tv.flow.science.v3",snapshot:{symbol:"OANDA:XAGUSD",version:"1.0.0-rc3.4",profile:"profile-1",feed:"OANDA",confirmed:true,realtime:true,timeframe:"5",bar_close_ms:c,bar_open_ms:c-300000,event_id:eid(c)},configuration:{symbol:"OANDA:XAGUSD",indicator_version:"1.0.0-rc3.4",timeframe:"5",profile:"profile-1",lower_tf:"1",telemetry_enabled:true,telemetry_heartbeat:true},chart:{ticker_standard:"OANDA:XAGUSD",instrument_type:"forex",futures_continuous:false,futures_roll_history_verified:false},clock:{chart_session:"regular",bar_duration_ms:300000},cvd:{model:"D08_SEGMENT_MULTIMARKET_RC3.4"},lab_padding:"",lab_fixture:i};
 // Max permitted UTF-16 length, 3-byte BMP padding, no actual market values.
 const len=36000-JSON.stringify(x).length;x.lab_padding="ࠀ".repeat(len);
 const s=JSON.stringify(x);need(s.length===36000,"fixture_char_cap");return s;
}
function diagnostic(){return JSON.stringify({schema:"remura.tv.flow.science.v3.error",reason:"CORE_SIZE_LIMIT",symbol:"OANDA:XAGUSD",event_id:eid(LO),bar_close_ms:LO})}
const ing=(body=diagnostic(),token=A)=>new Request(BASE+CP+"/ingest/"+token,{method:"POST",headers:{"CF-Connecting-IP":"52.89.214.238","Content-Type":"application/json"},body});
const pull=(token=B)=>new Request(BASE+CP+"/pull",{headers:{Authorization:"Bearer "+token}});
const ack=s=>new Request(BASE+CP+"/ack",{method:"POST",headers:{Authorization:"Bearer "+B,"Content-Type":"application/json"},body:JSON.stringify({sha:s})});
const envFor=b=>({SPOOL:b,MODE:"PRODUCTION_INTERCLASS",PILOT_SYMBOL:"FX:EURUSD",INGEST_TOKEN:A,PULL_TOKEN:B,R2_RC34_CANARY_ENABLED:"1",CANARY_FROM_MS:String(LO),CANARY_UNTIL_MS:String(HI)});
function instrument(db){
 const trace=[];let inject=null;
 const op=sql=>sql===M.meter?"meter":sql===M.halt?"halt":sql.startsWith("UPDATE rc34174_budget")?"reserve":sql===Q.insert?"insert":sql===Q.prior?"prior":sql===Q.pull?"pull":sql.startsWith("UPDATE rc34174_packets SET acked")?"ack":"v15";
 return {trace,set:f=>inject=f,binding:{prepare(sql){const stmt=db.prepare(sql);return {bind(...args){const bound=stmt.bind(...args);const invoke=async method=>{
  const r=await bound[method]();need(r?.success===true&&meta(r.meta),"worker_binding_metadata");
  trace.push({op:op(sql),r:r.meta.rows_read,w:r.meta.rows_written,changes:r.meta.changes,size:Number.isSafeInteger(r.meta.size_after)?r.meta.size_after:null});
  const f=inject;if(f)await f(sql,r);return r;};return {run:()=>invoke("run"),all:()=>invoke("all")};}};}}};
}
const sum=t=>t.reduce((a,x)=>({r:a.r+x.r,w:a.w+x.w,n:a.n+1,max_size:Math.max(a.max_size,x.size??0)}),{r:0,w:0,n:0,max_size:0});
const json=(status,body)=>new Response(JSON.stringify(body),{status,headers:{"Content-Type":"application/json","Cache-Control":"no-store"}});
async function equalSecret(a,b){if(typeof a!=="string"||typeof b!=="string"||! /^[a-f0-9]{64}$/.test(a)||! /^[a-f0-9]{64}$/.test(b))return false;
 const x=await hash(enc.encode(a)),y=await hash(enc.encode(b));let diff=0;for(let i=0;i<64;i++)diff|=x.charCodeAt(i)^y.charCodeAt(i);return diff===0;}
async function phase(db,n){
 const it=instrument(db),e=envFor(it.binding);let now=LO+1000;const H=makeHandler(()=>now),checks=[],admin=[];
 async function verify(label,req,status,check,override=e){
  const start=it.trace.length,r=await H.fetch(req,override),b=await r.json();need(r.status===status,label+"_status_"+r.status+"_"+b.status);if(check)need(await check(b),label+"_body");
  const t=it.trace.slice(start);checks.push({label,status,meta:sum(t),trace:t});return b;
 }
 async function native(sql,args=[],select=true){const stmt=db.prepare(sql).bind(...args),z=select?await stmt.all():await stmt.run();need(z.success&&meta(z.meta),"native_meta");
  admin.push({r:z.meta.rows_read,w:z.meta.rows_written,changes:z.meta.changes,size:z.meta.size_after??null});return z;}
 async function checkPacket(p,i){const s=fixture(i);return Object.keys(p).sort().join(",")==="body,raw_bytes,received_ms,sha"&&p.body===s&&p.raw_bytes===enc.encode(s).length&&p.sha===await hash(enc.encode(s))&&p.received_ms===close(i)+1000;}
 if(n===1){
  await verify("cold_gate",pull(),404,null,{...e,R2_RC34_CANARY_ENABLED:"0"});
  await verify("rc35_conflict",pull(),503,null,{...e,R2_COMBINED_CANARY_ENABLED:"1"});
  await verify("internal_unauthorized",pull(A),401);
  need(it.trace.length===0,"guard_touched_db");
  const ep=new Proxy(e,{get(o,p){if(String(p).startsWith("CANARY_")||String(p).startsWith("R2_"))throw Error("candidate_config_read_on_v15");return o[p];}});
  const req=()=>new Request(BASE+"/v3/production/pull",{headers:{Authorization:"Bearer "+B}});
  const a=await v15.fetch(req(),ep),b=await H.fetch(req(),ep),ta=await a.text(),tb=await b.text();
  need(a.status===200&&b.status===a.status&&ta===tb&&JSON.parse(tb).packets.length===0&&JSON.stringify([...a.headers])===JSON.stringify([...b.headers]),"v15_passthrough");
  checks.push({label:"pinned_v15_passthrough_real_empty_spool",status:200,meta:sum(it.trace),trace:it.trace.slice()});
 }else if(n>=2&&n<=21){
  const i=n-2,s=fixture(i);now=close(i)+1000;const sha=await hash(enc.encode(s));await verify("max_valid_ingress_"+i,ing(s),201,b=>b.sha===sha);
  checks[0].raw_bytes=enc.encode(s).length;checks[0].chars=s.length;checks[0].sha=sha;
 }else if(n>=22&&n<=26){
  now=close(19)+1000;const start=(n-22)*4;
  const p=await verify("pull_FIFO_4_"+start,pull(),200,async b=>b.mode===MODE&&b.packets.length===4&&(await Promise.all(b.packets.map((p,j)=>checkPacket(p,start+j)))).every(Boolean));
  if(n<26)await verify("logical_ACK_4_"+start,ack(p.packets.map(x=>x.sha)),200,b=>b.deleted===4);
 }else if(n===27){
  now=LO+2000;const s=fixture(0),sha=await hash(enc.encode(s));
  await verify("duplicate_after_ack_full_capacity",ing(s),200,b=>b.sha===sha);
  await verify("retry_ACK_zero",ack([sha]),200,b=>b.deleted===0);
 }else if(n===28){
  await verify("lifetime_cap_no_recycle",ing(),409,b=>b.status==="window_capacity_or_halt");
  const r=await native("SELECT count(*) n,sum(acked) a,sum(raw_bytes) bytes,max(raw_bytes) max_bytes,min(length(body)) min_chars,max(length(body)) max_chars FROM rc34174_packets");
  need(r.results[0].n===20&&r.results[0].a===16&&r.results[0].min_chars===36000&&r.results[0].max_chars===36000,"raw_capacity_state");
  checks.push({label:"native_capacity_and_raw_storage",status:200,state:r.results[0]});
 }else if(n===29){
  now=close(19)+1000;let release,enter;const wait=new Promise(r=>release=r),entered=new Promise(r=>enter=r);
  it.set(async(sql,r)=>{if(sql===M.reserve("pull")&&r.meta.changes===1){enter();await wait;}});
  const first=H.fetch(pull(),e);await Promise.race([entered,first.then(()=>{throw Error("reservation_not_held")})]);
  const r=await H.fetch(pull(),e);need(r.status===409,"concurrent_not_denied");release();const out=await first;need(out.status===200&&(await out.json()).packets.length===4,"concurrent_first_failed");it.set(null);
  checks.push({label:"real_reservation_concurrent_409_one_admitted",status:200,meta:sum(it.trace),trace:it.trace.slice()});
 }else if(n===30){
  const pre=(await native("SELECT * FROM rc34174_budget WHERE slot=1")).results[0];
  need(pre.halted===0&&pre.finished===pre.ing+pre.pull+pre.ack,"pre_seed_budget");
  const delta=CAPS.pull-pre.pull;
  const r=await native("UPDATE rc34174_budget SET pull=160,reserve_read=reserve_read+?,reserve_write=reserve_write+?,finished=finished+? WHERE slot=1 AND pull=? AND halted=0 AND finished=ing+pull+ack",[delta*ALLOW.pull.r,delta*ALLOW.pull.w,delta,pre.pull],false);
  need(r.meta.changes===1,"seed_pull_cap");
  await verify("synthetic_seeded_pull_cap_denies",pull(),409,b=>b.status==="budget_busy_or_closed");
  checks.push({label:"native_seeded_not_actual_calls",status:200,delta,pre});
 }else if(n===31){
  const pre=(await native("SELECT sha FROM rc34174_packets WHERE acked=0 ORDER BY id")).results;need(pre.length===4,"four_pending");
  it.set(async(sql,r)=>{if(sql===Q.ack(4)&&r.meta.changes===4)throw Error("synthetic_loss_after_real_D1_commit")});
  await verify("lost_real_ACK_result_injected",ack(pre.map(x=>x.sha)),503,b=>b.status==="canary_budget_or_storage_review");it.set(null);
  const post=(await native("SELECT * FROM rc34174_budget WHERE slot=1")).results[0];
  const rows=(await native("SELECT count(*) n,sum(acked) a,sum(raw_bytes) bytes FROM rc34174_packets")).results[0];
  const one=(await native("SELECT body,sha,raw_bytes,received_ms FROM rc34174_packets WHERE id=20")).results[0];
  need(post.halted===1&&rows.n===20&&rows.a===20&&await checkPacket(one,19),"halt_raw_retained");
  await verify("halt_blocks_next_ACK",ack(pre.map(x=>x.sha)),409);
  checks.push({label:"native_halt_and_raw_preserved_after_lost_ACK",status:200,budget:post,rows});
 }
 return {phase:n,passed:checks.length,checks,actual_binding:sum(it.trace),native_admin:sum(admin),synthetic_only:true};
}
export default {async fetch(request,env){
 const u=new URL(request.url),m=/^\/__lab\/phase\/([1-9]|[12][0-9]|3[01])$/.exec(u.pathname);
 if(!m||u.search||request.method!=="POST")return json(404,{status:"not_found"});
 if(env.LAB175_MODE!=="SYNTHETIC_LAB_ONLY"||!env.LAB175_SPOOL)return json(503,{status:"lab_not_configured"});
 const auth=request.headers.get("Authorization");
 if(!auth?.startsWith("Bearer ")||!await equalSecret(auth.slice(7),env.LAB175_RUN_TOKEN))return json(401,{status:"unauthorized"});
 const now=Date.now(),expiry=Number(env.LAB175_EXPIRES_MS),db=env.LAB175_SPOOL,n=Number(m[1]);
 if(!Number.isSafeInteger(expiry)||now>=expiry)return json(403,{status:"expired"});
 try{
 const claim=await db.prepare("UPDATE lab175_run SET phase=phase+1 WHERE slot=1 AND phase=? AND expires_ms=? AND expires_ms>?").bind(n-1,expiry,now).run();
 if(!claim?.success||!meta(claim.meta))return json(503,{status:"claim_metadata"});
 if(claim.meta.changes!==1)return json(409,{status:"phase_claimed_or_expired"});
 return json(200,{...await phase(db,n),claim:{r:claim.meta.rows_read,w:claim.meta.rows_written}});
 }catch(err){return json(503,{status:"lab_test_failed",reason:String(err?.message??"unknown").slice(0,160),phase:n});}
}};
