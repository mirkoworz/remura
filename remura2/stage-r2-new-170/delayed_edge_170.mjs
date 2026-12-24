// R2-NEW.170 shared-meter delayed Worker handler factory. No default router, live deploy or credentials.
import {hash} from "../stage-r2-new-159/codec_edge_validator_159.mjs";
import {parseStrict,obj} from "../stage-r2-new-159/strict_json_159.mjs";
import {checkDelayed,MAX_BODY,MODE,LANES,GRACE,epoch,validWindow,hex64,need} from "../stage-r2-new-168/delayed_validator_168.mjs";
import {admitted} from "./combined_meter_170.mjs";
export const PATH="/v3/canary/delayed/xag",BATCH=4,CAP=32;
// Revalidate TradingView's official list at deployment, not an assurance of provider identity.
const TV_IPS=new Set(["52.89.214.238","34.212.75.30","54.218.53.128","52.32.178.7"]);
const enc=new TextEncoder(),dec=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true});
export const SQL=Object.freeze({
  insert:"INSERT OR IGNORE INTO delayed170_packets(lo,sha,lane,close_ms,source_ms,received_ms,body,raw_bytes) SELECT ?,?,?,?,?,?,?,? WHERE COALESCE((SELECT max(id) FROM delayed170_packets),0)<32 AND EXISTS(SELECT 1 FROM combined170_budget WHERE slot=1 AND lo=? AND hi=? AND halted=0)",
  prior:"SELECT sha,lane,close_ms,source_ms,received_ms,body,raw_bytes,acked FROM delayed170_packets WHERE sha=? AND lo=?",
  pull:"SELECT sha,lane,received_ms,body,raw_bytes FROM delayed170_packets WHERE acked=0 AND lo=? ORDER BY id LIMIT 4",
  ack:n=>{
    need(Number.isInteger(n)&&n>=1&&n<=4,"ack_count");
    return "UPDATE delayed170_packets SET acked=1 WHERE acked=0 AND lo=? AND sha IN ("+Array(n).fill("?").join(",")+") AND EXISTS(SELECT 1 FROM combined170_budget WHERE slot=1 AND lo=? AND hi=? AND halted=0)";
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
     !tokens.every(hex64)||new Set(tokens).size!==3||!validWindow(Number(a),Number(b))||!env.COMBINED170_SPOOL)return null;
  return {lo:Number(a),hi:Number(b),tokens,db:env.COMBINED170_SPOOL};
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
        return await admitted(w,"delayed","ing",async run=>{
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
        return await admitted(w,"delayed","pull",async run=>{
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
      return await admitted(w,"delayed","ack",async run=>{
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
