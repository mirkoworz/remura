// R2-NEW.170: common durable admission and accounting; candidate only.
import {need} from "../stage-r2-new-168/delayed_validator_168.mjs";
const LANE_CAP=Object.freeze({original:Object.freeze({ing:24,pull:120,ack:40}),delayed:Object.freeze({ing:48,pull:120,ack:40})});
export const ALLOW=Object.freeze({ing:Object.freeze({r:96,w:8}),pull:Object.freeze({r:48,w:4}),ack:Object.freeze({r:48,w:16})});
export const TOTAL=Object.freeze({ing:72,pull:120,ack:56});
export const RESERVED=Object.freeze({r:15360,w:1952,calls:248});
export const METER_R=4,METER_W=2;
export const SQL=Object.freeze({
  reserve:(lane,k)=>{
    need(Object.hasOwn(LANE_CAP,lane)&&Object.hasOwn(ALLOW,k),"reserve_kind");
    const a=lane+"_"+k,b=(lane==="original"?"delayed":"original")+"_"+k;
    return "UPDATE combined170_budget SET "+a+"="+a+"+1, reserve_read=reserve_read+?, reserve_write=reserve_write+? WHERE slot=1 AND lo=? AND hi=? AND halted=0 AND "+a+"<CAST(? AS INTEGER) AND "+a+"+"+b+"<CAST(? AS INTEGER) AND reserve_read+?<=15360 AND reserve_write+?<=1952";
  },
  meter:"UPDATE combined170_budget SET observed_read=observed_read+?, observed_write=observed_write+?, finished=finished+1, halted=CASE WHEN ?=1 THEN 1 ELSE halted END WHERE slot=1 AND lo=? AND hi=?",
  halt:"UPDATE combined170_budget SET halted=1 WHERE slot=1 AND lo=? AND hi=? AND halted=0"
});
const response=(status,body)=>new Response(JSON.stringify(body),{status,headers:{
  "Content-Type":"application/json","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}});
const fail=(status,s)=>response(status,{status:s});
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
  try{await w.db.prepare(SQL.halt).bind(w.lo,w.hi).run();}catch{}
}
export async function admitted(w,lane,kind,operation){
  need(Object.hasOwn(LANE_CAP,lane)&&Object.hasOwn(ALLOW,kind),"lane/action");
  const limit=ALLOW[kind],sum={r:0,w:0};
  let reserved=false,finalized=false;
  try{
    const r=await w.db.prepare(SQL.reserve(lane,kind)).bind(limit.r,limit.w,w.lo,w.hi,LANE_CAP[lane][kind],TOTAL[kind],limit.r,limit.w).run();
    reserved=r?.meta?.changes===1;
    const m=meta(r);
    if(m.changes===0)return fail(409,"window_budget_or_halt");
    need(m.changes===1,"reserve_changes");reserved=true;add(sum,m);
    const run=async(sql,args,select=false)=>{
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
    need(md.r<=METER_R&&md.w<=METER_W,"meter_overhead");
    return result;
  }catch{
    if(reserved&&!finalized){
      try{await w.db.prepare(SQL.meter).bind(sum.r,sum.w,1,w.lo,w.hi).run();}catch{}
    }
    await emergency(w);
    return fail(503,"candidate_budget_or_storage_review");
  }
}
