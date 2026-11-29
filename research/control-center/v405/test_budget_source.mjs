import {acquireLatest,collectLatest} from './budget_source.mjs';
async function suite(){
 const path=".github/workflows/remura-cloudflare-budget-daily.yml", sha="a".repeat(40), old={id:1,created_at:"2026-11-28T00:00:00Z",head_sha:sha,workflow_id:417134780,path,head_branch:"main",status:"completed",conclusion:"success",run_attempt:1}, newer={...old,id:2,created_at:"2026-11-29T00:00:00Z"};
 let count=0;
 const check=(name,ok)=>{if(!ok)throw Error("FAIL "+name);count++};
 const mock=(mut,runMut,jobMut)=>{const a=JSON.parse(JSON.stringify([old,newer]));if(mut)mut(a);const calls=[];return {calls,reader:{listRuns:async()=>({workflow_runs:a}),getRun:async id=>{calls.push(["run",id]);const x={...newer};if(runMut)runMut(x);return x},getJobs:async id=>{calls.push(["jobs",id]);const j=[{id:10,name:"budget-readonly",run_id:id,status:"completed",conclusion:"success"}];if(jobMut)jobMut(j);return j},getWorkflow:async(ref,path)=>{calls.push(["workflow",ref]);return {ref,path,sha:"3388b464d8e4f9cd070ef8d047cd92cee32bb84c"}},getLogs:async id=>{calls.push(["log",id]);return "synthetic placeholder"}}}};
 let m=mock();const e=await acquireLatest(m.reader);check("select latest",e.run.id===2&&m.calls.length===4&&m.calls[0][1]===2);
 for(const [name,mut] of [["failed",a=>a[1].conclusion="failure"],["running",a=>a[1].status="in_progress"],["rerun",a=>a[1].run_attempt=2],["empty",a=>a.splice(0)],["duplicate",a=>a.push(a[1])],["wrong branch",a=>a[1].head_branch="lab"],["tie",a=>a[1].created_at=a[0].created_at],["wrong workflow path",a=>a[1].path="other"]]){
  m=mock(mut);const x=await collectLatest(m.reader,0);check(name,x.metrics_status==="STOP"&&!x.live_authorized&&m.calls.length===0);
 }
 m=mock(null,x=>x.head_sha="b".repeat(40));check("run race",(await collectLatest(m.reader,0)).metrics_status==="STOP"&&m.calls.length===1);
 m=mock(null,null,j=>j.push(j[0]));check("duplicate jobs",(await collectLatest(m.reader,0)).metrics_status==="STOP"&&m.calls.length===2);
 m=mock();m.reader.getLogs=async()=>{throw Error("private transport error")};const x=await collectLatest(m.reader,0);check("redact transport error",x.reasons[0]==="GITHUB_ACQUISITION_FAILED"&&!x.live_authorized);
 return count;
}
console.log('PASS '+await suite()+' offline cases');
