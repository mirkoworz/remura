// R2-NEW.159 isolated, not wired to existing production Worker.
// Explicit candidate table/binding, no default export or live deploy.
import {checkWire,hash} from "./codec_edge_validator_159.mjs";
import {parseStrict,obj} from "./strict_json_159.mjs";
const PATH="/v3/canary/codec1/xag",CAP=32,BATCH=4,MAX=144000,GRACE=3600000;
const TV_IPS=new Set(["52.89.214.238","34.212.75.30","54.218.53.128","52.32.178.7"]);
const enc=new TextEncoder(),hex64=s=>typeof s==="string"&&s.length===64&&/^[a-f0-9]{64}$/.test(s);
export const SQL=Object.freeze({
  insert:"INSERT OR IGNORE INTO codec1_xag_159(sha,received_ms,body,raw_bytes,row_sha) SELECT ?,?,?,?,? WHERE COALESCE((SELECT max(id) FROM codec1_xag_159)-(SELECT min(id) FROM codec1_xag_159)+1,0) < CAST(? AS INTEGER) AND COALESCE((SELECT max(id) FROM codec1_xag_159),0)<9223372036854775807",
  prior:"SELECT sha,body,raw_bytes,row_sha FROM codec1_xag_159 WHERE sha=?",
  pull:"SELECT sha,received_ms,body,raw_bytes,row_sha FROM codec1_xag_159 ORDER BY id LIMIT ?",
  ack:n=>"DELETE FROM codec1_xag_159 WHERE sha IN ("+Array(n).fill("?").join(",")+")"
});
const resp=(status,body)=>new Response(JSON.stringify(body),{status,headers:{"Content-Type":"application/json","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}});
const jsonBody=r=>(r.headers.get("Content-Type")||"").split(";")[0].trim().toLowerCase()==="application/json"&&!r.headers.get("Content-Encoding");
function window(env){
  if(typeof env.CODEC1_FROM_MS!=="string"||typeof env.CODEC1_UNTIL_MS!=="string"||env.CODEC1_FROM_MS.length!==13||env.CODEC1_UNTIL_MS.length!==13||!/^[0-9]{13}$/.test(env.CODEC1_FROM_MS)||!/^[0-9]{13}$/.test(env.CODEC1_UNTIL_MS))return null;
  const from=Number(env.CODEC1_FROM_MS),until=Number(env.CODEC1_UNTIL_MS);
  return until>from&&until-from<=3600000?{from,until}:null;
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
    const path=new URL(request.url).pathname;
    if(path!==PATH+"/pull"&&path!==PATH+"/ack"&&!path.startsWith(PATH+"/ingest/"))return resp(404,{status:"not_found"});
    const w=window(env);
    if(env.CODEC1_MODE!=="XAG_RC35_CANARY_159"||!w||!hex64(env.CODEC1_INGEST_TOKEN)||!hex64(env.CODEC1_PULL_TOKEN)||env.CODEC1_INGEST_TOKEN===env.CODEC1_PULL_TOKEN||!env.CODEC1_SPOOL)return resp(503,{status:"candidate_not_configured"});
    try{
      if(path.startsWith(PATH+"/ingest/")&&request.method==="POST"){
        const token=path.slice((PATH+"/ingest/").length);
        if(!TV_IPS.has(request.headers.get("CF-Connecting-IP"))||!await match(token,env.CODEC1_INGEST_TOKEN))return resp(401,{status:"unauthorized"});
        if(now()<w.from||now()>=w.until)return resp(403,{status:"window_closed"});
        if(!jsonBody(request))return resp(415,{status:"content_type"});
        const raw=await bounded(request,MAX);let v;
        try{v=await checkWire(raw);}catch(e){return resp(e?.message==="character_limit"?413:400,{status:"invalid_codec1"});}
        const received=now();
        if(received<w.from||received>=w.until)return resp(403,{status:"window_closed"});
        if(!inScope(v,w,received))return resp(400,{status:"scope_required"});
        const body=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(raw);
        const write=await env.CODEC1_SPOOL.prepare(SQL.insert).bind(v.raw_sha,received,body,raw.length,v.row_sha,CAP).run();
        if(write?.success!==true)return resp(503,{status:"spool_unavailable"});
        if(write.meta?.changes===1)return resp(201,{status:"queued",sha:v.raw_sha});
        const prior=await env.CODEC1_SPOOL.prepare(SQL.prior).bind(v.raw_sha).first();
        if(prior&&(prior.body!==body||prior.raw_bytes!==raw.length||prior.row_sha!==v.row_sha))return resp(409,{status:"digest_conflict"});
        return prior?resp(200,{status:"duplicate",sha:v.raw_sha}):resp(503,{status:"spool_full"});
      }
      if((path===PATH+"/pull"&&request.method==="GET")||(path===PATH+"/ack"&&request.method==="POST")){
        const a=request.headers.get("Authorization");
        if(typeof a!=="string"||!a.startsWith("Bearer ")||!await match(a.slice(7),env.CODEC1_PULL_TOKEN))return resp(401,{status:"unauthorized"});
        if(now()<w.from||now()>=w.until+GRACE)return resp(403,{status:"drain_window_closed"});
        if(path===PATH+"/pull"){
          const r=await env.CODEC1_SPOOL.prepare(SQL.pull).bind(BATCH).all();
          if(r?.success!==true||!Array.isArray(r.results))return resp(503,{status:"spool_unavailable"});
          return resp(200,{mode:env.CODEC1_MODE,packets:r.results});
        }
        if(!jsonBody(request))return resp(415,{status:"content_type"});
        let x;try{x=parseStrict(new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(await bounded(request,2048)));}catch(e){if(typeof e==="number")throw e;return resp(400,{status:"invalid_ack"});}
        if(!obj(x)||Object.keys(x).length!==1||!Array.isArray(x.sha)||x.sha.length<1||x.sha.length>BATCH||!x.sha.every(hex64)||new Set(x.sha).size!==x.sha.length)return resp(400,{status:"invalid_ack"});
        if(now()<w.from||now()>=w.until+GRACE)return resp(403,{status:"drain_window_closed"});
        // Caller contract: only post-commit verified SHA. Edge cannot prove Oracle committed.
        const r=await env.CODEC1_SPOOL.prepare(SQL.ack(x.sha.length)).bind(...x.sha).run();
        if(r?.success!==true)return resp(503,{status:"spool_unavailable"});
        return resp(200,{status:"acknowledged",deleted:r.meta.changes});
      }
      return resp(405,{status:"method_not_allowed"});
    }catch(e){return resp(e===413?413:e===400?400:503,{status:e===413?"body_size":e===400?"incomplete_body":"spool_unavailable"});}
  };
}
