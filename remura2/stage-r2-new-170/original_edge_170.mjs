// R2-NEW.170 metered original candidate, not wired to existing production Worker.
// Explicit candidate table/binding, no default export or live deploy.
import {checkWire,hash} from "../stage-r2-new-159/codec_edge_validator_159.mjs";
import {parseStrict,obj} from "../stage-r2-new-159/strict_json_159.mjs";
import {admitted} from "./combined_meter_170.mjs";
import {epoch,validWindow,need} from "../stage-r2-new-168/delayed_validator_168.mjs";
export const PATH="/v3/canary/codec1/xag",CAP=20,BATCH=4,MAX=144000,GRACE=3600000;
const TV_IPS=new Set(["52.89.214.238","34.212.75.30","54.218.53.128","52.32.178.7"]);
const enc=new TextEncoder(),hex64=s=>typeof s==="string"&&s.length===64&&/^[a-f0-9]{64}$/.test(s);
export const SQL=Object.freeze({
  insert:"INSERT OR IGNORE INTO original170_packets(lo,sha,received_ms,body,raw_bytes,row_sha) SELECT ?,?,?,?,?,? WHERE COALESCE((SELECT max(id) FROM original170_packets),0)<20 AND EXISTS(SELECT 1 FROM combined170_budget WHERE slot=1 AND lo=? AND hi=? AND halted=0)",
  prior:"SELECT sha,body,raw_bytes,row_sha FROM original170_packets WHERE sha=? AND lo=?",
  pull:"SELECT sha,received_ms,body,raw_bytes,row_sha FROM original170_packets WHERE acked=0 AND lo=? ORDER BY id LIMIT 4",
  ack:n=>{need(Number.isInteger(n)&&n>=1&&n<=4,"ack_count");return "UPDATE original170_packets SET acked=1 WHERE acked=0 AND lo=? AND sha IN ("+Array(n).fill("?").join(",")+") AND EXISTS(SELECT 1 FROM combined170_budget WHERE slot=1 AND lo=? AND hi=? AND halted=0)";}
});
const resp=(status,body)=>new Response(JSON.stringify(body),{status,headers:{"Content-Type":"application/json","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}});
const jsonBody=r=>(r.headers.get("Content-Type")||"").split(";")[0].trim().toLowerCase()==="application/json"&&!r.headers.get("Content-Encoding");
function window(env){
  if(typeof env.CODEC1_FROM_MS!=="string"||typeof env.CODEC1_UNTIL_MS!=="string"||env.CODEC1_FROM_MS.length!==13||env.CODEC1_UNTIL_MS.length!==13||!/^[0-9]{13}$/.test(env.CODEC1_FROM_MS)||!/^[0-9]{13}$/.test(env.CODEC1_UNTIL_MS))return null;
  const from=Number(env.CODEC1_FROM_MS),until=Number(env.CODEC1_UNTIL_MS);
  return validWindow(from,until)?{from,until,lo:from,hi:until,db:env.COMBINED170_SPOOL}:null;
}
async function match(a,b){
  if(!hex64(a)||!hex64(b))return false;
  const x=await hash(enc.encode(a)),y=await hash(enc.encode(b));let diff=0;
  for(let i=0;i<64;i++)diff|=x.charCodeAt(i)^y.charCodeAt(i);return diff===0;
}
async function bounded(request,max){
  const n=request.headers.get("Content-Length");
  if(n!==null&&(!/^[0-9]+$/.test(n)||Number(n)>max))throw 413;
  if(!request.body)throw 400;
  const reader=request.body.getReader(),out=new Uint8Array(max);let total=0;
  try{
    while(true){const {done,value}=await reader.read();if(done)break;if(total+value.length>max){await reader.cancel();throw 413;}out.set(value,total);total+=value.length;}
  }finally{reader.releaseLock();}
  if(total===0||(n!==null&&Number(n)!==total))throw 400;
  return out.slice(0,total);
}
const inScope=(v,w,now)=>v.raw_symbol==="OANDA:XAGUSD"&&v.symbol==="OANDA:XAGUSD"&&v.profile==="profile-1"&&v.session==="regular"&&v.close_ms>=w.from&&v.close_ms<w.until&&now>=v.close_ms&&now-v.close_ms<=120000;
export function makeHandler(now=()=>Date.now()){
  return async (request,env)=>{
    const url=new URL(request.url),path=url.pathname;
    if(url.search||url.hash)return resp(404,{status:"not_found"});
    if(path!==PATH+"/pull"&&path!==PATH+"/ack"&&!path.startsWith(PATH+"/ingest/"))return resp(404,{status:"not_found"});
    const w=window(env);
    if(env.CODEC1_MODE!=="XAG_RC35_CANARY_159"||!w||!hex64(env.CODEC1_INGEST_TOKEN)||!hex64(env.CODEC1_PULL_TOKEN)||env.CODEC1_INGEST_TOKEN===env.CODEC1_PULL_TOKEN||!env.COMBINED170_SPOOL)return resp(503,{status:"candidate_not_configured"});
    try{
      if(path.startsWith(PATH+"/ingest/")&&request.method==="POST"){
        const token=path.slice((PATH+"/ingest/").length);
        if(!TV_IPS.has(request.headers.get("CF-Connecting-IP"))||!await match(token,env.CODEC1_INGEST_TOKEN))return resp(401,{status:"unauthorized"});
        if(!epoch(now())||now()<w.from||now()>=w.until)return resp(403,{status:"window_closed"});
        if(!jsonBody(request))return resp(415,{status:"content_type"});
        const raw=await bounded(request,MAX);let v;
        try{v=await checkWire(raw);}catch(e){return resp(e?.message==="character_limit"?413:400,{status:"invalid_codec1"});}
        const received=now();
        if(!epoch(received)||received<w.from||received>=w.until)return resp(403,{status:"window_closed"});
        if(!inScope(v,w,received))return resp(400,{status:"scope_required"});
        const body=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(raw);
        return await admitted(w,"original","ing",async run=>{
          const t=now();if(!epoch(t)||t<received||t>=w.until||!inScope(v,w,t))return resp(403,{status:"window_closed"});
          const write=await run(SQL.insert,[w.lo,v.raw_sha,received,body,raw.length,v.row_sha,w.lo,w.hi]);
          if(write.meta.changes===1)return resp(201,{status:"queued",sha:v.raw_sha});
          need(write.meta.changes===0,"insert_changes");
          const r=await run(SQL.prior,[v.raw_sha,w.lo],true);
          need(r.results.length<=1,"prior_shape");
          const prior=r.results[0];
          if(prior&&(prior.body!==body||prior.raw_bytes!==raw.length||prior.row_sha!==v.row_sha))return resp(409,{status:"digest_conflict"});
          return prior?resp(200,{status:"duplicate",sha:v.raw_sha}):resp(409,{status:"window_capacity_or_halt"});
        });
      }
      if((path===PATH+"/pull"&&request.method==="GET")||(path===PATH+"/ack"&&request.method==="POST")){
        const a=request.headers.get("Authorization");
        if(typeof a!=="string"||!a.startsWith("Bearer ")||!await match(a.slice(7),env.CODEC1_PULL_TOKEN))return resp(401,{status:"unauthorized"});
        if(!epoch(now())||now()<w.from||now()>=w.until+GRACE)return resp(403,{status:"drain_window_closed"});
        if(path===PATH+"/pull"){
          return await admitted(w,"original","pull",async run=>{
            const t=now();if(!epoch(t)||t<w.lo||t>=w.hi+GRACE)return resp(403,{status:"drain_window_closed"});
            const r=await run(SQL.pull,[w.lo],true);need(r.results.length<=BATCH,"pull_shape");
            return resp(200,{mode:env.CODEC1_MODE,packets:r.results});
          });
        }
        if(!jsonBody(request))return resp(415,{status:"content_type"});
        let x;try{x=parseStrict(new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(await bounded(request,2048)));}catch(e){if(typeof e==="number")throw e;return resp(400,{status:"invalid_ack"});}
        if(!obj(x)||Object.keys(x).length!==1||!Array.isArray(x.sha)||x.sha.length<1||x.sha.length>BATCH||!x.sha.every(hex64)||new Set(x.sha).size!==x.sha.length)return resp(400,{status:"invalid_ack"});
        if(now()<w.from||now()>=w.until+GRACE)return resp(403,{status:"drain_window_closed"});
        // Caller contract: only post-commit verified SHA. Edge cannot prove Oracle committed.
        return await admitted(w,"original","ack",async run=>{
          const t=now();if(!epoch(t)||t<w.lo||t>=w.hi+GRACE)return resp(403,{status:"drain_window_closed"});
          const r=await run(SQL.ack(x.sha.length),[w.lo,...x.sha,w.lo,w.hi]);
          need(r.meta.changes<=x.sha.length,"ACK_changes");
          return resp(200,{status:"acknowledged",deleted:r.meta.changes});
        });
      }
      return resp(405,{status:"method_not_allowed"});
    }catch(e){return resp(e===413?413:e===400?400:503,{status:e===413?"body_size":e===400?"incomplete_body":"spool_unavailable"});}
  };
}
