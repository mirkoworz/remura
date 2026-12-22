// R2-NEW.131 — exact 49 markets / 60 feed variants; .127 FIFO cap unchanged. No secrets.
const MAX=144000, CAP=2048, BATCH=8;
const COHORTS={"PRODUCTION_PILOT":{"FX:EURUSD":["forex"]},"PRODUCTION_INTERCLASS":{"FX:EURUSD":["forex"],"NASDAQ:QQQ":["fund","stock"],"CME_MINI:NQ1!":["futures"],"CME_MINI:MNQ1!":["futures"],"BATS:QQQ":["fund","stock"],"CME_MINI_DL:NQ1!":["futures"],"CME_MINI_DL:MNQ1!":["futures"],"FX:GBPUSD":["forex"],"FX:AUDUSD":["forex"],"FX:NZDUSD":["forex"],"FX:USDJPY":["forex"],"FX:USDCAD":["forex"],"FX:USDCHF":["forex"],"FX:EURGBP":["forex"],"FX:EURJPY":["forex"],"FX:EURCHF":["forex"],"FX:EURCAD":["forex"],"FX:EURAUD":["forex"],"FX:EURNZD":["forex"],"FX:GBPJPY":["forex"],"FX:GBPCHF":["forex"],"FX:GBPCAD":["forex"],"FX:GBPAUD":["forex"],"FX:GBPNZD":["forex"],"FX:AUDJPY":["forex"],"FX:AUDCAD":["forex"],"FX:AUDCHF":["forex"],"FX:AUDNZD":["forex"],"FX:NZDJPY":["forex"],"FX:NZDCAD":["forex"],"FX:NZDCHF":["forex"],"FX:CADJPY":["forex"],"FX:CADCHF":["forex"],"FX:CHFJPY":["forex"],"OANDA:NAS100USD":["cfd","index"],"OANDA:SPX500USD":["cfd","index"],"OANDA:US30USD":["cfd","index"],"FOREXCOM:GER40":["cfd","index"],"OANDA:XAUUSD":["forex","cfd","commodity"],"OANDA:XAGUSD":["forex","cfd","commodity"],"TVC:DXY":["index"],"TVC:VIX":["index"],"TVC:USOIL":["cfd","commodity","index"],"TVC:UKOIL":["cfd","commodity","index"],"CME_MINI:ES1!":["futures"],"CBOT_MINI:YM1!":["futures"],"COMEX:GC1!":["futures"],"COMEX:SI1!":["futures"],"NYMEX:CL1!":["futures"],"CME:6E1!":["futures"],"CME:6B1!":["futures"],"CME:6J1!":["futures"],"CME_MINI_DL:ES1!":["futures"],"CBOT_MINI_DL:YM1!":["futures"],"COMEX_DL:GC1!":["futures"],"COMEX_DL:SI1!":["futures"],"NYMEX_DL:CL1!":["futures"],"CME_DL:6E1!":["futures"],"CME_DL:6B1!":["futures"],"CME_DL:6J1!":["futures"]}};
const WATCHLIST_IDENTITIES=new Map(Object.entries({"={\"settlement-as-close\":true,\"symbol\":\"CME_MINI_DL:NQ1!\"}":"CME_MINI_DL:NQ1!","={\"settlement-as-close\":true,\"symbol\":\"CME_MINI:NQ1!\"}":"CME_MINI:NQ1!","={\"settlement-as-close\":true,\"symbol\":\"CME_MINI:ES1!\"}":"CME_MINI:ES1!","={\"settlement-as-close\":true,\"symbol\":\"CME_MINI_DL:ES1!\"}":"CME_MINI_DL:ES1!","={\"settlement-as-close\":true,\"symbol\":\"CBOT_MINI:YM1!\"}":"CBOT_MINI:YM1!","={\"settlement-as-close\":true,\"symbol\":\"CBOT_MINI_DL:YM1!\"}":"CBOT_MINI_DL:YM1!","={\"settlement-as-close\":true,\"symbol\":\"COMEX:GC1!\"}":"COMEX:GC1!","={\"settlement-as-close\":true,\"symbol\":\"COMEX_DL:GC1!\"}":"COMEX_DL:GC1!","={\"settlement-as-close\":true,\"symbol\":\"COMEX:SI1!\"}":"COMEX:SI1!","={\"settlement-as-close\":true,\"symbol\":\"COMEX_DL:SI1!\"}":"COMEX_DL:SI1!","={\"settlement-as-close\":true,\"symbol\":\"NYMEX:CL1!\"}":"NYMEX:CL1!","={\"settlement-as-close\":true,\"symbol\":\"NYMEX_DL:CL1!\"}":"NYMEX_DL:CL1!","={\"settlement-as-close\":true,\"symbol\":\"CME:6E1!\"}":"CME:6E1!","={\"settlement-as-close\":true,\"symbol\":\"CME_DL:6E1!\"}":"CME_DL:6E1!","={\"settlement-as-close\":true,\"symbol\":\"CME:6B1!\"}":"CME:6B1!","={\"settlement-as-close\":true,\"symbol\":\"CME_DL:6B1!\"}":"CME_DL:6B1!","={\"settlement-as-close\":true,\"symbol\":\"CME:6J1!\"}":"CME:6J1!","={\"settlement-as-close\":true,\"symbol\":\"CME_DL:6J1!\"}":"CME_DL:6J1!","={\"settlement-as-close\":true,\"symbol\":\"CME_MINI_DL:MNQ1!\"}":"CME_MINI_DL:MNQ1!","={\"settlement-as-close\":true,\"symbol\":\"CME_MINI:MNQ1!\"}":"CME_MINI:MNQ1!","={\"session\":\"24h\",\"symbol\":\"BATS:QQQ\"}":"BATS:QQQ","={\"session\":\"24h\",\"symbol\":\"NASDAQ:QQQ\"}":"NASDAQ:QQQ"}));
function archiveSymbol(s){return WATCHLIST_IDENTITIES.get(s)??s}
function cohort(mode){return Object.hasOwn(COHORTS,mode)?COHORTS[mode]:null}
function validEventId(symbol,close,event){
  if(typeof event!=="string"||!Number.isSafeInteger(close)||close<946684800000||close>=4102444800000)return false;
  const p=event.split("|");
  return p.length===6&&p[0]===symbol&&p[1].length>0&&p[1].length<=128&&p[2]==="5"&&p[3]===String(close)&&/^profile-[1-9][0-9]{0,6}$/.test(p[4])&&Number(p[4].slice(8))<=1000000&&p[5]==="1.0.0-rc3.3";
}
function cohortAllowed(x,allowed){
  if(!x||!allowed)return false;
  const s=x.snapshot,ch=x.chart,c=x.configuration;
  if(x.schema==="remura.tv.flow.science.v3.error"){
    return Object.keys(x).length===5&&Object.hasOwn(allowed,archiveSymbol(x.symbol))&&x.reason==="CORE_SIZE_LIMIT"&&validEventId(x.symbol,x.bar_close_ms,x.event_id);
  }
  if(x.schema!=="remura.tv.flow.science.v3"||!s||!ch||!c)return false;
  const symbol=archiveSymbol(s.symbol);
  if(typeof symbol!=="string"||!Object.hasOwn(allowed,symbol))return false;
  if(s.version!=="1.0.0-rc3.3"||s.timeframe!=="5"||s.confirmed!==true||s.realtime!==true||!validEventId(s.symbol,s.bar_close_ms,s.event_id)||ch.ticker_standard!==symbol||s.feed!==symbol.split(":")[0]||!allowed[symbol].includes(ch.instrument_type))return false;
  if(c.symbol!==s.symbol||c.timeframe!=="5"||c.indicator_version!==s.version||c.profile!==s.profile||c.lower_tf!=="1"||c.telemetry_enabled!==true||c.telemetry_heartbeat!==true)return false;
  if(ch.futures_roll_history_verified!==false)return false;
  return ch.instrument_type==="futures"?ch.futures_continuous===true&&ch.futures_root===symbol.split(":")[1].slice(0,-2):ch.futures_continuous===false;
}
export {cohort,cohortAllowed};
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
const TV_IPS=new Set(['52.89.214.238','34.212.75.30','54.218.53.128','52.32.178.7']);
async function ingestAuthorized(request,path,secret){
  if(!TV_IPS.has(request.headers.get('CF-Connecting-IP'))||typeof secret!=='string'||! /^[a-f0-9]{64}$/.test(secret))return false;
  const match=/^\/v3\/production\/ingest\/([a-f0-9]{64})$/.exec(path);
  if(!match)return false;
  const enc=new TextEncoder(),a=new Uint8Array(await crypto.subtle.digest('SHA-256',enc.encode(match[1]))),b=new Uint8Array(await crypto.subtle.digest('SHA-256',enc.encode(secret)));
  let diff=0;for(let i=0;i<a.length;i++)diff|=a[i]^b[i];return diff===0;
}
function decode(raw){return new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(raw)}
function jsonBody(request){return (request.headers.get("Content-Type")||"").split(";")[0].trim().toLowerCase()==="application/json"&&!request.headers.get("Content-Encoding")}
const productionWorker={async fetch(request,env){
  const path=new URL(request.url).pathname;
  try{
    const allowed=cohort(env.MODE);
    if(!allowed||env.PILOT_SYMBOL!=="FX:EURUSD"||! /^[a-f0-9]{64}$/.test(env.INGEST_TOKEN||"")||! /^[a-f0-9]{64}$/.test(env.PULL_TOKEN||"")||env.INGEST_TOKEN===env.PULL_TOKEN)return response(503,{status:"production_not_configured"});
    if(path.startsWith("/v3/production/ingest/")&&request.method==="POST"){
      if(!await ingestAuthorized(request,path,env.INGEST_TOKEN))return response(401,{status:"unauthorized"});
      if(!jsonBody(request))return response(415,{status:"content_type"});
      const raw=await bounded(request,MAX);let body,x;
      try{body=decode(raw);x=JSON.parse(body)}catch{return response(400,{status:"invalid_json"})}
      if(body.length>36000)return response(413,{status:"character_limit"});
      // Exact cohort at the edge; full structural validation is performed on Oracle.
      if(!cohortAllowed(x,allowed))return response(400,{status:"pilot_cohort_required"});
      const sha=await hash(raw),received_ms=Date.now();
      const write=await env.SPOOL.prepare("INSERT OR IGNORE INTO packets(sha,received_ms,body,raw_bytes) SELECT ?,?,?,? WHERE COALESCE((SELECT max(id) FROM packets)-(SELECT min(id) FROM packets)+1,0) < CAST(? AS INTEGER) AND COALESCE((SELECT max(id) FROM packets),0)<9223372036854775807").bind(sha,received_ms,body,raw.length,CAP).run();
      if(write.meta.changes===1)return response(201,{status:"queued",sha});
      const prior=await env.SPOOL.prepare("SELECT sha FROM packets WHERE sha=?").bind(sha).first();
      return prior?response(200,{status:"duplicate",sha}):response(503,{status:"spool_full"});
    }
    if(path==="/v3/production/pull"&&request.method==="GET"){
      if(!await authorized(request,env.PULL_TOKEN))return response(401,{status:"unauthorized"});
      const r=await env.SPOOL.prepare("SELECT sha,received_ms,body,raw_bytes FROM packets ORDER BY id LIMIT ?").bind(BATCH).all();
      return response(200,{mode:env.MODE,packets:r.results});
    }
    if(path==="/v3/production/ack"&&request.method==="POST"){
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
/* R2-NEW.146 isolated XAG canary. Original production handler above unchanged.
 * Same Worker and D1 binding, separate bounded FIFO and distinct URL.
 * No RC3.4 on production path. No canary ingestion without a bounded window. */
const XAG="OANDA:XAGUSD",RC34="1.0.0-rc3.4",CCAP=64,CBATCH=4;
const CP="/v3/canary/xag";
function canaryWindow(env,now){
  if(!/^[0-9]{13}$/.test(env.CANARY_FROM_MS??"")||! /^[0-9]{13}$/.test(env.CANARY_UNTIL_MS??""))return false;
  const start=Number(env.CANARY_FROM_MS),end=Number(env.CANARY_UNTIL_MS);
  return end>start&&end-start<=5400000&&now>=start&&now<end;
}
function canaryId(event,close){
  return Number.isSafeInteger(close)&&close>=946684800000&&close<4102444800000&&event===XAG+"|regular|5|"+close+"|profile-1|"+RC34;
}
function canaryAllowed(x){
  if(!x||typeof x!=="object")return false;
  if(x.schema==="remura.tv.flow.science.v3.error")return Object.keys(x).length===5&&x.reason==="CORE_SIZE_LIMIT"&&x.symbol===XAG&&canaryId(x.event_id,x.bar_close_ms);
  const s=x.snapshot,c=x.configuration,ch=x.chart;
  return x.schema==="remura.tv.flow.science.v3"&&s?.symbol===XAG&&s.version===RC34&&s.profile==="profile-1"&&s.feed==="OANDA"&&s.confirmed===true&&s.realtime===true&&s.timeframe==="5"&&canaryId(s.event_id,s.bar_close_ms)&&
      c?.symbol===XAG&&c.indicator_version===RC34&&c.timeframe==="5"&&c.profile==="profile-1"&&c.lower_tf==="1"&&c.telemetry_enabled===true&&c.telemetry_heartbeat===true&&
      ch?.ticker_standard===XAG&&COHORTS.PRODUCTION_INTERCLASS[XAG].includes(ch.instrument_type)&&ch.futures_continuous===false&&ch.futures_roll_history_verified===false&&
      x.clock?.chart_session==="regular"&&x.cvd?.model==="D08_SEGMENT_MULTIMARKET_RC3.4";
}
async function canaryFetch(request,env,path){
  try{
    if(env.MODE!=="PRODUCTION_INTERCLASS"||env.PILOT_SYMBOL!=="FX:EURUSD"||! /^[a-f0-9]{64}$/.test(env.INGEST_TOKEN||"")||! /^[a-f0-9]{64}$/.test(env.PULL_TOKEN||"")||env.INGEST_TOKEN===env.PULL_TOKEN)return response(503,{status:"canary_not_configured"});
    if(path.startsWith(CP+"/ingest/")&&request.method==="POST"){
      if(!await ingestAuthorized(request,path.replace(CP,"/v3/production"),env.INGEST_TOKEN))return response(401,{status:"unauthorized"});
      if(!canaryWindow(env,Date.now()))return response(403,{status:"canary_window_closed"});
      if(!jsonBody(request))return response(415,{status:"content_type"});
      const raw=await bounded(request,MAX);let body,x;
      try{body=decode(raw);x=JSON.parse(body)}catch{return response(400,{status:"invalid_json"})}
      if(body.length>36000)return response(413,{status:"character_limit"});
      if(!canaryAllowed(x)||Math.abs(Date.now()-(x.snapshot?.bar_close_ms??x.bar_close_ms))>86400000)return response(400,{status:"canary_cohort_required"});
      const sha=await hash(raw),received_ms=Date.now();
      if(!canaryWindow(env,received_ms))return response(403,{status:"canary_window_closed"});
      const write=await env.SPOOL.prepare("INSERT OR IGNORE INTO canary_xag_146(sha,received_ms,body,raw_bytes) SELECT ?,?,?,? WHERE COALESCE((SELECT max(id) FROM canary_xag_146)-(SELECT min(id) FROM canary_xag_146)+1,0) < CAST(? AS INTEGER) AND COALESCE((SELECT max(id) FROM canary_xag_146),0)<9223372036854775807").bind(sha,received_ms,body,raw.length,CCAP).run();
      if(write.meta.changes===1)return response(201,{status:"queued",sha});
      const prior=await env.SPOOL.prepare("SELECT sha FROM canary_xag_146 WHERE sha=?").bind(sha).first();
      return prior?response(200,{status:"duplicate",sha}):response(503,{status:"canary_spool_full"});
    }
    if(path===CP+"/pull"&&request.method==="GET"){
      if(!await authorized(request,env.PULL_TOKEN))return response(401,{status:"unauthorized"});
      const r=await env.SPOOL.prepare("SELECT sha,received_ms,body,raw_bytes FROM canary_xag_146 ORDER BY id LIMIT ?").bind(CBATCH).all();
      return response(200,{mode:"XAG_RC34_CANARY_146",packets:r.results});
    }
    if(path===CP+"/ack"&&request.method==="POST"){
      if(!await authorized(request,env.PULL_TOKEN))return response(401,{status:"unauthorized"});
      if(!jsonBody(request))return response(415,{status:"content_type"});
      let x;try{x=JSON.parse(decode(await bounded(request,2048)))}catch(e){if(typeof e==="number")throw e;return response(400,{status:"invalid_json"})}
      if(!Array.isArray(x?.sha)||x.sha.length<1||x.sha.length>CBATCH||!x.sha.every(s=>typeof s==="string"&&/^[a-f0-9]{64}$/.test(s)))return response(400,{status:"invalid_ack"});
      const ids=[...new Set(x.sha)];
      const r=await env.SPOOL.prepare("DELETE FROM canary_xag_146 WHERE sha IN ("+ids.map(()=>"?").join(",")+")").bind(...ids).run();
      return response(200,{status:"acknowledged",deleted:r.meta.changes});
    }
    return response(404,{status:"not_found"});
  }catch(e){return response(e===413?413:e===400?400:503,{status:e===413?"body_size":e===400?"incomplete_body":"canary_spool_unavailable"})}
}
export {canaryAllowed,canaryWindow};
export default {fetch(request,env){
  const path=new URL(request.url).pathname;
  return path.startsWith(CP+"/")?canaryFetch(request,env,path):productionWorker.fetch(request,env);
}};
