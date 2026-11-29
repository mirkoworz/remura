// REMURA V40.5 — offline orchestration with injected GitHub read-only adapter
import {inspect} from './budget_adapter.mjs';
async function acquireLatest(reader){
 const req=(ok,code)=>{if(!ok)throw Error(code)};
 const path=".github/workflows/remura-cloudflare-budget-daily.yml";
 const listing=await reader.listRuns();
 req(Array.isArray(listing?.workflow_runs)&&listing.workflow_runs.length<=50,"LIST_SHAPE");
 const candidates=listing.workflow_runs.filter(x=>x.workflow_id===417134780);
 req(candidates.length>0,"LATEST_DAILY_NOT_IN_PAGE");
 req(candidates.every(x=>Number.isSafeInteger(x.id)&&x.id>0&&typeof x.created_at==="string"&&Number.isFinite(Date.parse(x.created_at))),"LIST_METADATA");
 req(new Set(candidates.map(x=>x.id)).size===candidates.length,"LIST_DUPLICATE");
 candidates.sort((a,b)=>Date.parse(b.created_at)-Date.parse(a.created_at));
 req(candidates.length===1||Date.parse(candidates[0].created_at)>Date.parse(candidates[1].created_at),"LATEST_AMBIGUOUS");
 const listed=candidates[0];
 req(listed.path===path&&listed.head_branch==="main"&&listed.status==="completed"&&listed.conclusion==="success"&&listed.run_attempt===1,"LATEST_NOT_SUCCESS");
 const run=await reader.getRun(listed.id);
 req(["id","created_at","head_sha","workflow_id","path","head_branch","status","conclusion","run_attempt"].every(k=>run?.[k]===listed[k]),"RUN_CHANGED");
 const jobs=await reader.getJobs(run.id);
 req(Array.isArray(jobs)&&jobs.length===1&&jobs[0].name==="budget-readonly"&&jobs[0].run_id===run.id&&jobs[0].status==="completed"&&jobs[0].conclusion==="success","JOB_NOT_UNIQUE");
 const job=jobs[0];
 req(Number.isSafeInteger(job.id)&&job.id>0&&/^[a-f0-9]{40}$/.test(run.head_sha),"READ_IDENTIFIERS");
 const [workflow,log]=await Promise.all([reader.getWorkflow(run.head_sha,path),reader.getLogs(job.id)]);
 req(workflow?.ref===run.head_sha&&workflow?.path===path,"WORKFLOW_REFERENCE");
 return {run,job,workflow,log};
}
async function collectLatest(reader,now){
 try{return inspect(await acquireLatest(reader),now)}
 catch(err){const code=String(err?.message);return {metrics_status:"STOP",reasons:[/^[A-Z_]{3,80}$/.test(code)?code:"GITHUB_ACQUISITION_FAILED"],live_authorized:false,monitor_calls_reserved:0,oracle_shared_budget:"UNKNOWN_NOT_CONNECTED",observability:"UNKNOWN_NOT_MEASURED"}}
}
export {acquireLatest,collectLatest};
