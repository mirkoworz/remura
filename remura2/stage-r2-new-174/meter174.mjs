// Adapted from combined_meter_170.mjs (one RC3.4 lane; no changes to .170).
// Nonrefundable reservations; one outstanding scoped operation so even a lost
// reservation/finalization response cannot silently reopen the session.
export const CAPS=Object.freeze({ing:30,pull:160,ack:40});
export const ALLOW=Object.freeze({ing:Object.freeze({r:96,w:8}),pull:Object.freeze({r:48,w:4}),ack:Object.freeze({r:48,w:16})});
export const BUDGET=Object.freeze({r:12480,w:1520,calls:230});
export const METER_R=4,METER_W=2;
const invariant=(ok)=>{if(!ok)throw Error("meter_invariant");};
export const SQL=Object.freeze({
 reserve(k){
   invariant(Object.hasOwn(CAPS,k));
   return "UPDATE rc34174_budget SET "+k+"="+k+"+1, reserve_read=reserve_read+?, reserve_write=reserve_write+? WHERE slot=1 AND lo=? AND hi=? AND halted=0 AND finished=ing+pull+ack AND "+k+"<CAST(? AS INTEGER) AND reserve_read+?<=12480 AND reserve_write+?<=1520";
 },
 meter:"UPDATE rc34174_budget SET observed_read=observed_read+?,observed_write=observed_write+?,finished=finished+1,halted=CASE WHEN ?=1 THEN 1 ELSE halted END WHERE slot=1 AND lo=? AND hi=? AND finished=ing+pull+ack-1",
 halt:"UPDATE rc34174_budget SET halted=1 WHERE slot=1 AND lo=? AND hi=? AND halted=0"
});
export function response(status,body){return new Response(JSON.stringify(body),{status,headers:{"Content-Type":"application/json","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}});}
const metric=n=>Number.isSafeInteger(n)&&n>=0;
function meta(r){invariant(r?.success===true&&metric(r.meta?.rows_read)&&metric(r.meta?.rows_written)&&metric(r.meta?.changes));return {r:r.meta.rows_read,w:r.meta.rows_written,changes:r.meta.changes};}
function add(sum,x){invariant(Number.isSafeInteger(sum.r+x.r)&&Number.isSafeInteger(sum.w+x.w));sum.r+=x.r;sum.w+=x.w;}
async function halt(w){try{await w.db.prepare(SQL.halt).bind(w.lo,w.hi).run();}catch{}}
export async function admitted(w,k,operation){
 invariant(Object.hasOwn(CAPS,k));
 const lim=ALLOW[k],sum={r:0,w:0};
 let reserved=false,finalized=false,completionAttempted=false;
 try{
   const r=await w.db.prepare(SQL.reserve(k)).bind(lim.r,lim.w,w.lo,w.hi,CAPS[k],lim.r,lim.w).run();
   reserved=r?.meta?.changes===1;
   const m=meta(r);
   if(m.changes===0)return response(409,{status:"budget_busy_or_closed"});
   invariant(m.changes===1);reserved=true;add(sum,m);
   const check=()=>invariant(sum.r+METER_R<=lim.r&&sum.w+METER_W<=lim.w);
   check();
   const run=async(sql,args,select=false)=>{
     check();
     const stmt=w.db.prepare(sql).bind(...args),res=select?await stmt.all():await stmt.run();
     add(sum,meta(res));check();
     if(select)invariant(Array.isArray(res.results));
     return res;
   };
   const reply=await operation(run);
   completionAttempted=true;
   const d=await w.db.prepare(SQL.meter).bind(sum.r,sum.w,0,w.lo,w.hi).run();
   finalized=d?.meta?.changes===1;
   const md=meta(d);invariant(md.changes===1&&md.r<=METER_R&&md.w<=METER_W);
   return reply;
 }catch{
   // Never retry an ambiguous completion UPDATE: it might finalize another
   // operation if its previous response was lost. Halt only, preserve raw.
   if(reserved&&!finalized&&!completionAttempted){
     try{await w.db.prepare(SQL.meter).bind(sum.r,sum.w,1,w.lo,w.hi).run();}catch{}
   }
   await halt(w);
   return response(503,{status:"canary_budget_or_storage_review"});
 }
}
