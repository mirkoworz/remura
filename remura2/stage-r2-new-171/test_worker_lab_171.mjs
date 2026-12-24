// R2-NEW.171 lab-harness preflight on SQLite, NOT actual D1 metrics.
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {readFileSync} from "node:fs";
import W from "./worker_lab_171.mjs";
const db=new DatabaseSync(":memory:");db.exec(readFileSync(new URL("../stage-r2-new-170/combined_queue_170.sql",import.meta.url),"utf8"));
db.exec("CREATE TABLE lab171_run(slot INTEGER PRIMARY KEY CHECK(slot=1), phase INTEGER NOT NULL CHECK(phase BETWEEN 0 AND 3), expires_ms INTEGER NOT NULL)");
const now=Date.now(),expiry=now+600000,lo=1798106400000,hi=lo+3600000,token="f".repeat(64);
db.prepare("INSERT INTO combined170_budget(slot,lo,hi) VALUES(1,?,?)").run(lo,hi);db.prepare("INSERT INTO lab171_run VALUES(1,0,?)").run(expiry);
const wrap={prepare(q){const stmt=db.prepare(q);function bound(args=[]){return {async run(){const x=stmt.run(...args);return {success:true,meta:{changes:Number(x.changes),rows_read:1,rows_written:Number(x.changes)}}},async all(){const x=stmt.all(...args);return {success:true,results:x,meta:{changes:0,rows_read:Math.max(1,x.length),rows_written:0}}}}}return {bind:(...args)=>bound(args),...bound()};}};
const env={LAB171_MODE:"SYNTHETIC_LAB_ONLY",LAB171_RUN_TOKEN:token,LAB171_EXPIRES_MS:String(expiry),COMBINED170_SPOOL:wrap};
function req(path,auth=token,method="POST"){return new Request("https://offline.invalid"+path,{method,headers:{Authorization:"Bearer "+auth}});}
for(const [path,auth,code] of [["/v3/canary/codec1/xag/pull",token,404],["/__lab/phase/1","a".repeat(64),401],["/__lab/phase/2",token,409]]){
 const r=await W.fetch(req(path,auth),env);assert.equal(r.status,code);
}
let n=0;
for(let i=1;i<=3;i++){const r=await W.fetch(req("/__lab/phase/"+i),env),x=await r.json();assert.equal(r.status,200,JSON.stringify(x));n+=x.passed;}
const replay=await W.fetch(req("/__lab/phase/1"),env);assert.equal(replay.status,409);
assert.equal(db.prepare("SELECT phase FROM lab171_run").get().phase,3);
assert.equal(db.prepare("SELECT halted FROM combined170_budget").get().halted,1);
console.log(JSON.stringify({harness_cases:n,external_guard_checks:4,sqlite_actual:true,D1_meta_simulated:true}));db.close();
