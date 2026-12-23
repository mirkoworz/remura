// R2-NEW.159 offline edge validation. Oracle remains authoritative for config SHA/science.
import {decode,ENCODING,MAX_ROWS,MAX_TOKEN} from "./footprint_decoder_156.mjs";
import {parseStrict,Num,intLex,obj} from "./strict_json_159.mjs";
import {COHORT,ALIASES} from "./cohort_159.mjs";
export const SCHEMA="remura.tv.flow.science.v3.codec1",ERROR=SCHEMA+".error",VERSION="1.0.0-rc3.5";
const MODEL="D08_SEGMENT_MULTIMARKET_RC3.4",MAX_BODY=144000,MAX_CHARS=36000;
const SECTIONS="snapshot configuration cvd clock chart delta_qa level_state cvd_quality vwap_configuration vwap_day vwap_week m1 footprint_bounds footprint_detail".split(" ");
const M1="open_ms close_ms open high low close volume".split(" "),FP="price_low price_high buy sell delta total buy_imbalance sell_imbalance".split(" ");
const ROOTS=new Set("NQ ES YM GC SI CL 6E 6B 6J MNQ MES MYM MGC SIL MCL M6E M6B MJY".split(" "));
const TOKEN=/^(?:null|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)$/;
const enc=new TextEncoder();
export const hash=async b=>Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",b)),x=>x.toString(16).padStart(2,"0")).join("");
function req(v,msg="contract"){if(!v)throw Error(msg);}
function sameKeys(o,ks){return obj(o)&&Object.keys(o).sort().join("\0")===ks.slice().sort().join("\0")&&Object.keys(o).length===ks.length;}
function sameArray(a,b){return Array.isArray(a)&&a.length===b.length&&a.every((v,i)=>v===b[i]);}
function str(x,max=512){req(typeof x==="string"&&[...x].length>=1&&[...x].length<=max&&!/[\x00-\x1f\x7f]/.test(x));return x;}
function epoch(x){req(intLex(x));const n=Number(x.raw);req(Number.isSafeInteger(n)&&n>=946684800000&&n<4102444800000);return n;}
function count(x){req(intLex(x));const n=Number(x.raw);req(Number.isSafeInteger(n)&&n>=0&&n<=2147483647);return n;}
const numeric=x=>x===null||x instanceof Num;
function symbolOf(s){const c=Object.hasOwn(ALIASES,s)?ALIASES[s]:s;req(Object.hasOwn(COHORT,c));return c;}
function identity(s,close,event){
  str(s);str(event,1500);const p=event.split("|");
  req(p.length===6&&p[0]===s&&p[2]==="5"&&p[3]===String(close)&&p[5]===VERSION);
  str(p[1],128);req(/^profile-[1-9][0-9]{0,6}$/.exec(p[4])?.[0]===p[4]&&Number(p[4].slice(8))<=1000000);return p;
}
function exactToken(s){return typeof s==="string"&&s.length>0&&s.length<=MAX_TOKEN&&TOKEN.exec(s)?.[0]===s;}
function canonicalRows(rows){
  const parts=[];
  for(const r of rows){
    req(Array.isArray(r)&&r.length===8&&r.slice(0,6).every(exactToken)&&r.slice(6).every(v=>typeof v==="boolean"));
    for(const token of r.slice(0,6))if(token!=="null"&&/[.eE]/.test(token))req(Number.isFinite(Number(token)),"nonfinite_token");
    parts.push("["+r.slice(0,6).join(",")+","+r.slice(6).join(",")+"]");
  }
  const b=enc.encode("["+parts.join(",")+"]");req(b.length<=MAX_ROWS*410+2);return b;
}
export async function checkWire(raw,expectedSha=undefined){
  req(raw instanceof Uint8Array&&raw.length>0&&raw.length<=MAX_BODY,"body_size");
  const actual=await hash(raw);if(expectedSha!==undefined)req(typeof expectedSha==="string"&&expectedSha===actual,"wire_sha_mismatch");
  const text=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(raw);
  req([...text].length<=MAX_CHARS,"character_limit");
  const x=parseStrict(text);req(obj(x));
  if(x.schema===ERROR){
    req(sameKeys(x,["schema","reason","symbol","event_id","bar_close_ms"])&&x.reason==="CORE_SIZE_LIMIT");
    const close=epoch(x.bar_close_ms),p=identity(x.symbol,close,x.event_id);
    return {raw_sha:actual,raw_bytes:raw.length,row_sha:null,row_bytes:0,sent_rows:0,encoding:"none",event:x.event_id,symbol:symbolOf(x.symbol),raw_symbol:x.symbol,session:p[1],profile:p[4],close_ms:close,sent_ms:null,schema:ERROR,footprint_status:"CORE_SIZE_LIMIT",missing_rows:null,science_claim:null};
  }
  req(x.schema===SCHEMA&&sameKeys(x,["schema",...SECTIONS])&&SECTIONS.every(k=>obj(x[k])));
  const {snapshot:s,configuration:c,chart:ch,clock,delta_qa:q,m1:m,footprint_detail:f}=x;
  req(s.version===VERSION&&s.schema==="remura.tv.flow.science.snapshot.v3"&&s.source==="TRADINGVIEW_INTRABAR_ESTIMATE"&&s.indicator==="REMURA_ALL_IN_ONE_PREMIUM"&&x.cvd.model===MODEL);
  req(s.confirmed===true&&s.realtime===true&&["BAR_EVENT","HEARTBEAT"].includes(s.event_type)&&s.timeframe==="5");
  const raw_symbol=str(s.symbol),symbol=symbolOf(raw_symbol);str(s.feed,128);
  const close=epoch(s.bar_close_ms),opened=epoch(s.bar_open_ms),sent=epoch(s.sent_clock_ms);
  req(close-opened>0&&close-opened<=300000&&clock.bar_duration_ms instanceof Num&&Number(clock.bar_duration_ms.raw)===close-opened);
  const p=identity(raw_symbol,close,s.event_id);req(p[1]===clock.chart_session&&p[4]===s.profile);
  req(c.symbol===raw_symbol&&c.timeframe==="5"&&c.indicator_version===VERSION&&c.profile===s.profile&&c.lower_tf==="1"&&c.telemetry_enabled===true&&c.telemetry_heartbeat===true);
  req(str(ch.ticker_standard)===symbol&&s.feed===symbol.split(":")[0]&&COHORT[symbol].includes(ch.instrument_type));
  if(ch.instrument_type==="futures")req(ch.futures_continuous===true&&ROOTS.has(ch.futures_root)&&symbol.split(":").at(-1)===ch.futures_root+"1!");
  else req(ch.futures_continuous===false);
  req(ch.futures_roll_history_verified===false&&typeof q.science_eligible==="boolean");
  req(sameKeys(s.ohlc,["open","high","low","close","prev_close","atr14"])&&Object.values(s.ohlc).every(numeric));
  req(["footprint","levels","level_scores","level_origin_ms","events","quality"].every(k=>obj(s[k])));
  const n=count(q.m1_count);
  req(sameKeys(m,["status","columns","rows"])&&sameArray(m.columns,M1)&&Array.isArray(m.rows)&&m.rows.length<=16&&["SHAPE_MISMATCH","COUNT_LIMIT","EMPTY","COMPLETE_ARRAY"].includes(m.status));
  if(m.status==="COMPLETE_ARRAY")req(n>0&&n<=16&&m.rows.length===n);
  else {req(m.rows.length===0);if(m.status==="EMPTY")req(n===0);if(m.status==="COUNT_LIMIT")req(n>16);}
  for(const r of m.rows)req(Array.isArray(r)&&r.length===7&&r.every(numeric)&&r.slice(0,2).every(t=>t===null||intLex(t)));
  const total=count(f.total_rows),nrows=count(f.sent_rows),status=f.status;req(nrows<=Math.min(total,MAX_ROWS));
  if(status==="ENVELOPE_SIZE_LIMIT")req(sameKeys(f,["status","total_rows","sent_rows","rows"])&&nrows===0&&f.rows===null);
  else {
    req(sameKeys(f,["status","total_rows","sent_rows","rows","columns"])&&sameArray(f.columns,FP));
    if(status==="COMPLETE_ARRAY")req(total===nrows&&nrows>0);
    else if(["PARTIAL_COUNT_LIMIT","PARTIAL_SIZE_LIMIT"].includes(status)){req(nrows<total);if(status==="PARTIAL_COUNT_LIMIT")req(nrows===MAX_ROWS);}
    else if(["EMPTY","UNAVAILABLE","DISABLED"].includes(status)){req(nrows===0);if(status!=="DISABLED")req(total===0);}
    else throw Error("status");
  }
  let encoding="none",row_sha=null,row_bytes=0;
  if(nrows){
    let rows;
    if(Array.isArray(f.rows)){
      req(f.rows.length===nrows);encoding="legacy";
      rows=f.rows.map(r=>{req(Array.isArray(r)&&r.length===8&&r.slice(0,6).every(numeric)&&r.slice(6).every(v=>typeof v==="boolean"));return [...r.slice(0,6).map(t=>t===null?"null":t.raw),...r.slice(6)];});
    }else{req(obj(f.rows));encoding=ENCODING;rows=decode(f.rows,nrows);}
    const bytes=canonicalRows(rows);row_bytes=bytes.length;row_sha=await hash(bytes);
  }else req(f.rows===null);
  return {raw_sha:actual,raw_bytes:raw.length,row_sha,row_bytes,sent_rows:nrows,encoding,event:s.event_id,symbol,raw_symbol,session:p[1],profile:p[4],close_ms:close,sent_ms:sent,schema:SCHEMA,footprint_status:status,missing_rows:total-nrows,science_claim:q.science_eligible};
}
