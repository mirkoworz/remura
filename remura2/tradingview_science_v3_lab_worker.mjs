// REMURA R2-NEW.038 — synthetic HTTPS spool, LAB ONLY. No real TradingView alerts.
const MAX=144000, CAP=256, BATCH=8;
const hex=b=>Array.from(new Uint8Array(b),x=>x.toString(16).padStart(2,"0")).join("");
const hash=async b=>hex(await crypto.subtle.digest("SHA-256",b));
function response(status,body){return new Response(JSON.stringify(body),{status,headers:{"Content-Type":"application/json","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}})}
async function authorized(request,secret){
  const value=request.headers.get("Authorization");
  if(typeof secret!=="string"||! /^[a-f0-9]{64}$/.test(secret)||!value||! /^Bearer [a-f0-9]{64}$/.test(value))return false;
  const e=new TextEncoder(),a=new Uint8Array(await crypto.subtle.digest("SHA-256",e.encode(value))),b=new Uint8Array(await crypto.subtle.digest("SHA-256",e.encode("Bearer "+secret)));
  let diff=0;for(let i=0;i<a.length;i++)diff|=a[i]^b[i];return diff===0;
}
async function bounded(request,max){
  const length=request.headers.get("Content-Length");
  if(length!==null&&(!/^[0-9]+$/.test(length)||Number(length)>max))throw 413;
  if(!request.body)throw 400;
  const reader=request.body.getReader(),chunks=[];let n=0;
  try{while(true){const {done,value}=await reader.read();if(done)break;n+=value.length;if(n>max){await reader.cancel();throw 413;}chunks.push(value);}}
  finally{reader.releaseLock();}
  if(n===0||(length!==null&&Number(length)!==n))throw 400;
  const raw=new Uint8Array(n);let offset=0;for(const c of chunks){raw.set(c,offset);offset+=c.length;}
  return raw;
}
function decode(raw){return new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(raw)}
function jsonBody(request){return (request.headers.get("Content-Type")||"").split(";")[0].trim().toLowerCase()==="application/json"&&!request.headers.get("Content-Encoding")}
export default {async fetch(request,env){
  const path=new URL(request.url).pathname;
  try{
    if(env.MODE!=="SYNTHETIC_LAB")return response(503,{status:"lab_not_configured"});
    if(path==="/v3/lab/ingest"&&request.method==="POST"){
      if(!await authorized(request,env.INGEST_TOKEN)||request.headers.get("X-REMURA-LAB")!=="synthetic")return response(401,{status:"unauthorized"});
      if(!jsonBody(request))return response(415,{status:"content_type"});
      const raw=await bounded(request,MAX);let body,x;
      try{body=decode(raw);x=JSON.parse(body)}catch{return response(400,{status:"invalid_json"})}
      if(body.length>36000)return response(413,{status:"character_limit"});
      // This lab accepts ONLY the reserved synthetic test cohort, never a normal Pine alert.
      if(x?.schema!=="remura.tv.flow.science.v3"||x?.snapshot?.symbol!=="LAB:EURUSD"||x?.snapshot?.version!=="1.0.0-rc3.3")return response(400,{status:"synthetic_cohort_required"});
      const sha=await hash(raw),received_ms=Date.now();
      const write=await env.SPOOL.prepare("INSERT OR IGNORE INTO packets(sha,received_ms,body,raw_bytes) SELECT ?,?,?,? WHERE (SELECT count(*) FROM packets) < ?").bind(sha,received_ms,body,raw.length,CAP).run();
      if(write.meta.changes===1)return response(201,{status:"queued",sha});
      const prior=await env.SPOOL.prepare("SELECT sha FROM packets WHERE sha=?").bind(sha).first();
      return prior?response(200,{status:"duplicate",sha}):response(503,{status:"spool_full"});
    }
    if(path==="/v3/lab/pull"&&request.method==="GET"){
      if(!await authorized(request,env.PULL_TOKEN))return response(401,{status:"unauthorized"});
      const r=await env.SPOOL.prepare("SELECT sha,received_ms,body,raw_bytes FROM packets ORDER BY id LIMIT ?").bind(BATCH).all();
      return response(200,{mode:"SYNTHETIC_LAB",packets:r.results});
    }
    if(path==="/v3/lab/ack"&&request.method==="POST"){
      if(!await authorized(request,env.PULL_TOKEN))return response(401,{status:"unauthorized"});
      if(!jsonBody(request))return response(415,{status:"content_type"});
      let x;try{x=JSON.parse(decode(await bounded(request,2048)))}catch(e){if(typeof e==="number")throw e;return response(400,{status:"invalid_json"})}
      if(!Array.isArray(x?.sha)||x.sha.length<1||x.sha.length>BATCH||!x.sha.every(s=>typeof s==="string"&&/^[a-f0-9]{64}$/.test(s)))return response(400,{status:"invalid_ack"});
      const ids=[...new Set(x.sha)];
      const r=await env.SPOOL.prepare("DELETE FROM packets WHERE sha IN ("+ids.map(()=>"?").join(",")+")").bind(...ids).run();
      return response(200,{status:"acknowledged",deleted:r.meta.changes});
    }
    return response(404,{status:"not_found"});
  }catch(e){return response(e===413?413:e===400?400:503,{status:e===413?"body_size":e===400?"incomplete_body":"spool_unavailable"})}
}};
