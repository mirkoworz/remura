// R2-NEW.168 Worker handler factory. No default router, live deploy or credentials.
import {hash} from "../stage-r2-new-159/codec_edge_validator_159.mjs";
import {parseStrict,obj} from "../stage-r2-new-159/strict_json_159.mjs";
import {checkDelayed,MAX_BODY,MODE,LANES,GRACE,epoch,validWindow,hex64,need} from "./delayed_validator_168.mjs";
export const PATH="/v3/canary/delayed/xag",BATCH=4,CAP=32;
// Revalidate TradingView's official list at deployment, not an assurance of provider identity.
const TV_IPS=new Set(["52.89.214.238","34.212.75.30","54.218.53.128","52.32.178.7"]);
const enc=new TextEncoder(),dec=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true});
export const ALLOW=Object.freeze({
  ing:Object.freeze({calls:48,r:96,w:8}), // 24 nominal observations + bounded retries
  pull:Object.freeze({calls:132,r:48,w:4}),
  ack:Object.freeze({calls:40,r:48,w:16})
});
export const RESERVE_R=20000,RESERVE_W=2000;
// Includes estimated allowance for the accounting UPDATE itself (one singleton row).
const METER_R=4,METER_W=2;
export const SQL=Object.freeze({
  reserve:k=>{
    need(Object.hasOwn(ALLOW,k),"reserve_kind");
    return "UPDATE delayed168_budget SET "+k+"="+k+"+1, reserve_read=reserve_read+?, reserve_write=reserve_write+? WHERE slot=1 AND lo=? AND hi=? AND halted=0 AND "+k+"<? AND reserve_read+?<=20000 AND reserve_write+?<=2000";
  },
  meter:"UPDATE delayed168_budget SET observed_read=observed_read+?, observed_write=observed_write+?, finished=finished+1, halted=CASE WHEN ?=1 THEN 1 ELSE halted END WHERE slot=1 AND lo=? AND hi=?",
  halt:"UPDATE delayed168_budget SET halted=1 WHERE slot=1 AND lo=? AND hi=? AND halted=0",
  insert:"INSERT OR IGNORE INTO delayed168_packets(lo,sha,lane,close_ms,source_ms,received_ms,body,raw_bytes) SELECT ?,?,?,?,?,?,?,? WHERE COALESCE((SELECT max(id) FROM delayed168_packets),0)<32 AND EXISTS(SELECT 1 FROM delayed168_budget WHERE slot=1 AND lo=? AND hi=? AND halted=0)",
  prior:"SELECT sha,lane,close_ms,source_ms,received_ms,body,raw_bytes,acked FROM delayed168_packets WHERE sha=? AND lo=?",
  pull:"SELECT sha,lane,received_ms,body,raw_bytes FROM delayed168_packets WHERE acked=0 AND lo=? ORDER BY id LIMIT 4",
  ack:n=>{
    need(Number.isInteger(n)&&n>=1&&n<=4,"ack_count");
    return "UPDATE delayed168_packets SET acked=1 WHERE acked=0 AND lo=? AND sha IN ("+Array(n).fill("?").join(",")+") AND EXISTS(SELECT 1 FROM delayed168_budget WHERE slot=1 AND lo=? AND hi=? AND halted=0)";
  }
});
const response=(status,body)=>new Response(JSON.stringify(body),{status,headers:{
  "Content-Type":"application/json","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}});
const fail=(status,s)=>response(status,{status:s});
const jsonBody=r=>(r.headers.get("Content-Type")||"").split(";")[0].trim().toLowerCase()==="application/json"&&!r.headers.get("Content-Encoding");
function config(env){
  const a=env.DELAYED168_FROM_MS,b=env.DELAYED168_UNTIL_MS;
  const tokens=[env.DELAYED168_SHIFT_TOKEN,env.DELAYED168_M1_TOKEN,env.DELAYED168_PULL_TOKEN];
  if(env.DELAYED168_MODE!==MODE||typeof a!=="string"||typeof b!=="string"||
     a.length!==13||b.length!==13||!/^[0-9]{13}$/.test(a)||!/^[0-9]{13}$/.test(b)||
     !tokens.every(hex64)||new Set(tokens).size!==3||!validWindow(Number(a),Number(b))||!env.DELAYED168_SPOOL)return null;
  return {lo:Number(a),hi:Number(b),tokens,db:env.DELAYED168_SPOOL};
}
async function match(a,b){
  if(!hex64(a)||!hex64(b))return false;
  const x=await hash(enc.encode(a)),y=await hash(enc.encode(b));let diff=0;
  for(let i=0;i<64;i++)diff|=x.charCodeAt(i)^y.charCodeAt(i);
  return diff===0;
}
async function bounded(request,max){
  const n=request.headers.get("Content-Length");
  if(n!==null&&(!/^[0-9]+$/.test(n)||Number(n)>max))throw 413;
  if(!request.body)throw 400;
  const reader=request.body.getReader(),out=new Uint8Array(max);let total=0;
  try{
    while(true){
      const {done,value}=await reader.read();if(done)break;
      if(total+value.length>max){await reader.cancel();throw 413;}
      out.set(value,total);total+=value.length;
    }
  }finally{reader.releaseLock();}
  if(total===0||(n!==null&&Number(n)!==total))throw 400;
  return out.slice(0,total);
}
const metric=n=>Number.isSafeInteger(n)&&n>=0;
function meta(r) {
  need(r?.success===true&&metric(r.meta?.rows_read)&&metric(r.meta?.rows_written)&&
       metric(r.meta?.changes),"D1 metadata unavailable");
  return {r:r.meta.rows_read,w:r.meta.rows_written,changes:r.meta.changes};
}
function add(sum,x){
  need(Number.isSafeInteger(sum.r+x.r)&&Number.isSafeInteger(sum.w+x.w),"D1 metric overflow");
  sum.r+=x.r;sum.w+=x.w;
}
async function emergency(w){
  // At most one emergency write per metered failure; if DB is down the
  // reserved admission remains debited. Owner can inspect/export natively.
  try{await w.db.prepare(SQL.halt).bind(w.lo,w.hi).run();}catch{}
}
async function admitted(w,kind,operation){
  const limit=ALLOW[kind],sum={r:0,w:0};
  let reserved=false,finalized=false;
  try{
    const r=await w.db.prepare(SQL.reserve(kind)).bind(limit.r,limit.w,w.lo,w.hi,limit.calls,limit.r,limit.w).run();
    // In a malformed response the reservation may have committed; fail closed.
    reserved=r?.meta?.changes===1;
    const m=meta(r);
    if(m.changes===0)return fail(409,"window_budget_or_halt");
    need(m.changes===1,"reserve_changes");reserved=true;add(sum,m);
    const run=async(sql,args,select=false)=>{
      // Leave measured allowance for the accounting UPDATE. No unbounded loops.
      need(sum.r+METER_R<=limit.r&&sum.w+METER_W<=limit.w,"reservation_exhausted");
      const stmt=w.db.prepare(sql).bind(...args),res=select?await stmt.all():await stmt.run();
      const p=meta(res);add(sum,p);
      need(sum.r+METER_R<=limit.r&&sum.w+METER_W<=limit.w,"measured_budget_overrun");
      if(select)need(Array.isArray(res.results),"D1 results");
      return res;
    };
    const result=await operation(run);
    const done=await w.db.prepare(SQL.meter).bind(sum.r,sum.w,0,w.lo,w.hi).run();
    finalized=done?.meta?.changes===1;
    const md=meta(done);need(md.changes===1,"meter_window");
    // Its own metrics are not written recursively; reserve accounts for it.
    need(md.r<=METER_R&&md.w<=METER_W,"meter_overhead");
    return result;
  }catch{
    // Do not return queued/ACK success when measurement failed, even if an
    // earlier DB mutation committed. No raw deletion. Persistent stop if possible.
    if(reserved&&!finalized){
      try{
        const r=await w.db.prepare(SQL.meter).bind(sum.r,sum.w,1,w.lo,w.hi).run();
        finalized=r?.meta?.changes===1;
      }catch{}
    }
    await emergency(w);
    return fail(503,"candidate_budget_or_storage_review");
  }
}
function route(url){
  if(url.search||url.hash)return null;
  if(url.pathname===PATH+"/pull")return {k:"pull"};
  if(url.pathname===PATH+"/ack")return {k:"ack"};
  const m=new RegExp("^"+PATH+"/ingest/(154B|152)/([a-f0-9]{64})$").exec(url.pathname);
  return m?{k:"ing",lane:m[1],token:m[2]}:null;
}
export function makeHandler(now=()=>Date.now()){
  return async(request,env)=>{
    const rt=route(new URL(request.url));
    if(!rt)return fail(404,"not_found");
    if((rt.k==="pull"&&request.method!=="GET")||(rt.k!=="pull"&&request.method!=="POST"))return fail(405,"method_not_allowed");
    const w=config(env);if(!w)return fail(503,"candidate_not_configured");
    try{
      if(rt.k==="ing"){
        if(!TV_IPS.has(request.headers.get("CF-Connecting-IP"))||!await match(rt.token,w.tokens[LANES.indexOf(rt.lane)]))return fail(401,"unauthorized");
        const t=now();
        if(!epoch(t)||t<w.lo||t>=w.hi+360000)return fail(403,"observation_window_closed");
        if(!jsonBody(request))return fail(415,"content_type");
        const raw=await bounded(request,MAX_BODY),received=now();
        if(!epoch(received)||received<w.lo||received>=w.hi+360000)return fail(403,"observation_window_closed");
        let p;
        try{p=await checkDelayed(raw,rt.lane,w.lo,w.hi,received);}catch{return fail(400,"invalid_delayed_observation");}
        if(now()>=w.hi+360000)return fail(403,"observation_window_closed");
        return await admitted(w,"ing",async run=>{
          const check=now();if(!epoch(check)||check<received||check>=w.hi+360000)return fail(403,"observation_window_closed");
          const write=await run(SQL.insert,[w.lo,p.sha,p.lane,p.close_ms,p.source_ms,p.received_ms,p.body,p.raw_bytes,w.lo,w.hi]);
          if(write.meta.changes===1)return response(201,{status:"queued",sha:p.sha});
          need(write.meta.changes===0,"insert_changes");
          const r=await run(SQL.prior,[p.sha,w.lo],true);
          need(r.results.length<=1,"prior_shape");
          const prior=r.results[0];
          if(prior&&(prior.body!==p.body||prior.raw_bytes!==p.raw_bytes||prior.lane!==p.lane||
             prior.close_ms!==p.close_ms||prior.source_ms!==p.source_ms))return fail(409,"digest_conflict");
          // First receiver timestamp remains immutable, including after ACK.
          return prior?response(200,{status:"duplicate",sha:p.sha}):fail(409,"window_capacity_or_halt");
        });
      }
      const auth=request.headers.get("Authorization");
      if(typeof auth!=="string"||!auth.startsWith("Bearer ")||!await match(auth.slice(7),w.tokens[2]))return fail(401,"unauthorized");
      if(!epoch(now())||now()<w.lo||now()>=w.hi+GRACE)return fail(403,"drain_window_closed");
      if(rt.k==="pull"){
        return await admitted(w,"pull",async run=>{
          const check=now();if(!epoch(check)||check<w.lo||check>=w.hi+GRACE)return fail(403,"drain_window_closed");
          const r=await run(SQL.pull,[w.lo],true);need(r.results.length<=BATCH,"pull_shape");
          // Caller revalidates exact body and SHA before durability and ACK.
          return response(200,{mode:MODE,packets:r.results});
        });
      }
      if(!jsonBody(request))return fail(415,"content_type");
      let x;
      try{x=parseStrict(dec.decode(await bounded(request,2048)));}catch(e){if(typeof e==="number")throw e;return fail(400,"invalid_ack");}
      if(!obj(x)||Object.keys(x).length!==1||!Array.isArray(x.sha)||x.sha.length<1||x.sha.length>BATCH||
         !x.sha.every(hex64)||new Set(x.sha).size!==x.sha.length)return fail(400,"invalid_ack");
      if(now()>=w.hi+GRACE)return fail(403,"drain_window_closed");
      return await admitted(w,"ack",async run=>{
        const check=now();if(!epoch(check)||check<w.lo||check>=w.hi+GRACE)return fail(403,"drain_window_closed");
        // "deleted" is the logical pending-count decrement, for .164 compatibility.
        // Raw rows remain, not physically deleted; this also makes lost ACK safe.
        const r=await run(SQL.ack(x.sha.length),[w.lo,...x.sha,w.lo,w.hi]);
        need(r.meta.changes<=x.sha.length,"ACK_changes");
        return response(200,{status:"acknowledged",deleted:r.meta.changes});
      });
    }catch(e){return fail(e===413?413:e===400?400:503,e===413?"body_size":e===400?"incomplete_body":"candidate_unavailable");}
  };
}
