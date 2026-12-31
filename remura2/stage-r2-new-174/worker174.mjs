// R2-NEW.174 RC3.4 XAG ONLY, STAGING. Production v15 imported unmodified.
import production,{cohort,cohortAllowed} from "../stage-r2-new-172/bundle/tradingview_science_v3_watchlist_131.mjs";
import {canaryAllowed} from "../stage-r2-new-146/tradingview_science_v3_canary_146.mjs";
import {parseStrict,intLex,obj} from "../stage-r2-new-159/strict_json_159.mjs";
import {admitted,response} from "./meter174.mjs";
export {cohort,cohortAllowed};
export const CP="/v3/canary/xag",MODE="XAG_RC34_CANARY_146",CAP=20,BATCH=4,MAX=144000,GRACE=3600000;
const day=86400000,epoch=n=>Number.isSafeInteger(n)&&n>=946684800000&&n<4102444800000;
const hex64=s=>typeof s==="string"&&/^[a-f0-9]{64}$/.test(s);
const TV_IPS=new Set(["52.89.214.238","34.212.75.30","54.218.53.128","52.32.178.7"]);
const enc=new TextEncoder(),hex=b=>Array.from(new Uint8Array(b),n=>n.toString(16).padStart(2,"0")).join("");
const hash=async b=>hex(await crypto.subtle.digest("SHA-256",b));
const jsonBody=r=>(r.headers.get("Content-Type")||"").split(";")[0].trim().toLowerCase()==="application/json"&&!r.headers.get("Content-Encoding");
const decode=b=>new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(b);
async function match(a,b){
 if(!hex64(a)||!hex64(b))return false;
 const x=await hash(enc.encode(a)),y=await hash(enc.encode(b));let diff=0;
 for(let i=0;i<64;i++)diff|=x.charCodeAt(i)^y.charCodeAt(i);
 return diff===0;
}
async function bounded(r,max){
 const len=r.headers.get("Content-Length");
 if(len!==null&&(!/^[0-9]+$/.test(len)||Number(len)>max))throw 413;
 if(!r.body)throw 400;
 const reader=r.body.getReader(),out=new Uint8Array(max);let n=0;
 try{while(true){const {done,value}=await reader.read();if(done)break;if(n+value.length>max){await reader.cancel();throw 413;}out.set(value,n);n+=value.length;}}finally{reader.releaseLock();}
 if(n===0||(len!==null&&Number(len)!==n))throw 400;
 return out.slice(0,n);
}
function getWindow(e){
 if(e.MODE!=="PRODUCTION_INTERCLASS"||e.PILOT_SYMBOL!=="FX:EURUSD"||!e.SPOOL||!hex64(e.INGEST_TOKEN)||!hex64(e.PULL_TOKEN)||e.INGEST_TOKEN===e.PULL_TOKEN||
    e.R2_COMBINED_CANARY_ENABLED==="1"||e.CODEC1_MODE!==undefined||e.DELAYED168_MODE!==undefined)return null;
 if(typeof e.CANARY_FROM_MS!=="string"||typeof e.CANARY_UNTIL_MS!=="string"||!/^\d{13}$/.test(e.CANARY_FROM_MS)||!/^\d{13}$/.test(e.CANARY_UNTIL_MS))return null;
 const lo=Number(e.CANARY_FROM_MS),hi=Number(e.CANARY_UNTIL_MS);
 return epoch(lo)&&epoch(hi)&&lo%300000===0&&hi%300000===0&&hi>lo&&hi-lo<=5400000&&epoch(hi+GRACE-1)&&Math.floor(lo/day)===Math.floor((hi+GRACE-1)/day)?{lo,hi,db:e.SPOOL}:null;
}
const open=(w,t,grace=0)=>epoch(t)&&t>=w.lo&&t<w.hi+grace;
const scoped=(w,t,c)=>open(w,t)&&epoch(c)&&c%300000===0&&c>=w.lo&&c<w.hi&&t>=c&&t-c<=120000;
const gate="EXISTS(SELECT 1 FROM rc34174_budget WHERE slot=1 AND lo=? AND hi=? AND halted=0 AND finished=ing+pull+ack-1)";
export const SQL=Object.freeze({
 insert:"INSERT OR IGNORE INTO rc34174_packets(lo,close_ms,sha,received_ms,body,raw_bytes) SELECT ?,?,?,?,?,? WHERE COALESCE((SELECT max(id) FROM rc34174_packets),0)<20 AND "+gate,
 prior:"SELECT sha,body,raw_bytes FROM rc34174_packets WHERE sha=? AND lo=?",
 pull:"SELECT sha,received_ms,body,raw_bytes FROM rc34174_packets WHERE acked=0 AND lo=? AND "+gate+" ORDER BY id LIMIT 4",
 ack:n=>{if(!Number.isInteger(n)||n<1||n>4)throw Error("ack_count");return "UPDATE rc34174_packets SET acked=1 WHERE acked=0 AND lo=? AND sha IN ("+Array(n).fill("?").join(",")+") AND "+gate;}
});
const fail=(s,status)=>response(s,{status});
export function makeHandler(now=()=>Date.now()){
 return {async fetch(r,e){
   const u=new URL(r.url),p=u.pathname;
   if(p!==CP&&!p.startsWith(CP+"/"))return production.fetch(r,e);
   if(e.R2_RC34_CANARY_ENABLED!=="1"||u.search||u.hash)return fail(404,"not_found");
   if(p!==CP+"/pull"&&p!==CP+"/ack"&&!p.startsWith(CP+"/ingest/"))return fail(404,"not_found");
   const w=getWindow(e);if(!w)return fail(503,"canary_not_configured");
   try{
     if(p.startsWith(CP+"/ingest/")&&r.method==="POST"){
       if(!TV_IPS.has(r.headers.get("CF-Connecting-IP"))||!await match(p.slice((CP+"/ingest/").length),e.INGEST_TOKEN))return fail(401,"unauthorized");
       if(!open(w,now()))return fail(403,"canary_window_closed");
       if(!jsonBody(r))return fail(415,"content_type");
       const raw=await bounded(r,MAX);let body,x,lex;
       try{body=decode(raw);if(body.length>36000)return fail(413,"character_limit");lex=parseStrict(body);x=JSON.parse(body);}catch{return fail(400,"invalid_json");}
       if(!canaryAllowed(x))return fail(400,"canary_cohort_required");
       const close=x.snapshot?.bar_close_ms??x.bar_close_ms,lc=lex.snapshot?.bar_close_ms??lex.bar_close_ms;
       if(!intLex(lc))return fail(400,"canary_cohort_required");
       if(x.schema==="remura.tv.flow.science.v3"&&(!intLex(lex.snapshot?.bar_open_ms)||x.snapshot.bar_open_ms!==close-300000||
          !intLex(lex.clock?.bar_duration_ms)||x.clock.bar_duration_ms!==300000))return fail(400,"canary_cohort_required");
       const sha=await hash(raw),received=now();
       if(!open(w,received))return fail(403,"canary_window_closed");
       if(!scoped(w,received,close))return fail(400,"canary_close_cohort_required");
       return admitted(w,"ing",async run=>{
         const t=now();if(t<received||!scoped(w,t,close))return fail(403,"canary_window_closed");
         const z=await run(SQL.insert,[w.lo,close,sha,received,body,raw.length,w.lo,w.hi]);
         if(z.meta.changes===1)return response(201,{status:"queued",sha});
         if(z.meta.changes!==0)throw Error("insert_changes");
         const v=await run(SQL.prior,[sha,w.lo],true);
         if(v.results.length>1)throw Error("prior_shape");
         const old=v.results[0];
         if(old&&(old.body!==body||old.raw_bytes!==raw.length))throw Error("digest_conflict");
         return old?response(200,{status:"duplicate",sha}):fail(409,"window_capacity_or_halt");
       });
     }
     if((p===CP+"/pull"&&r.method==="GET")||(p===CP+"/ack"&&r.method==="POST")){
       const a=r.headers.get("Authorization");
       if(typeof a!=="string"||!a.startsWith("Bearer ")||!await match(a.slice(7),e.PULL_TOKEN))return fail(401,"unauthorized");
       if(!open(w,now(),GRACE))return fail(403,"drain_window_closed");
       if(p===CP+"/pull")return admitted(w,"pull",async run=>{
         if(!open(w,now(),GRACE))return fail(403,"drain_window_closed");
         const z=await run(SQL.pull,[w.lo,w.lo,w.hi],true);
         if(z.results.length>BATCH)throw Error("pull_shape");
         return response(200,{mode:MODE,packets:z.results});
       });
       if(!jsonBody(r))return fail(415,"content_type");
       let x;try{x=parseStrict(decode(await bounded(r,2048)));}catch(err){if(typeof err==="number")throw err;return fail(400,"invalid_ack");}
       if(!obj(x)||Object.keys(x).length!==1||!Array.isArray(x.sha)||x.sha.length<1||x.sha.length>BATCH||!x.sha.every(hex64)||new Set(x.sha).size!==x.sha.length)return fail(400,"invalid_ack");
       if(!open(w,now(),GRACE))return fail(403,"drain_window_closed");
       return admitted(w,"ack",async run=>{
         if(!open(w,now(),GRACE))return fail(403,"drain_window_closed");
         const z=await run(SQL.ack(x.sha.length),[w.lo,...x.sha,w.lo,w.hi]);
         if(z.meta.changes>x.sha.length)throw Error("ack_changes");
         // Logical ACK only. Caller .146 guarantees durable verified archive first.
         return response(200,{status:"acknowledged",deleted:z.meta.changes});
       });
     }
     return fail(405,"method_not_allowed");
   }catch(err){return fail(err===413?413:err===400?400:503,err===413?"body_size":err===400?"incomplete_body":"canary_spool_unavailable");}
 }};
}
export default makeHandler();
