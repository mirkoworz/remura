// REMURA V40.5 — 29/11/2026 Europe/Rome — offline only
// Caller must acquire evidence directly from authenticated GitHub.
function normalize(e){
 const req=(ok,code)=>{if(!ok)throw Error(code)};
 const {run,job,log,workflow}=e;
 const repo="mirkoworz/remura",path=".github/workflows/remura-cloudflare-budget-daily.yml",pin="3388b464d8e4f9cd070ef8d047cd92cee32bb84c";
 req(run.repository?.full_name===repo&&run.head_repository?.full_name===repo&&run.workflow_id===417134780&&run.path===path&&run.head_branch==="main","RUN_SCOPE");
 req(["schedule","workflow_dispatch"].includes(run.event)&&run.run_attempt===1&&run.status==="completed"&&run.conclusion==="success","RUN_STATUS");
 req(Number.isSafeInteger(run.id)&&run.id>0&&/^[a-f0-9]{40}$/.test(run.head_sha),"RUN_ID");
 req(workflow.sha===pin&&workflow.ref===run.head_sha&&workflow.path===path,"WORKFLOW_PIN");
 req(job.run_id===run.id&&Number.isSafeInteger(job.id)&&job.id>0&&job.name==="budget-readonly"&&job.status==="completed"&&job.conclusion==="success"&&(job.run_attempt===undefined||job.run_attempt===1),"JOB_SCOPE");
 req(Array.isArray(job.steps)&&job.steps.filter(s=>s.name==="Read-only Cloudflare daily quotas and generate safe GitHub summary"&&s.status==="completed"&&s.conclusion==="success").length===1,"STEP");
 const ms=s=>{req(typeof s==="string"&&/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z$/.test(s),"TIMESTAMP");const t=Date.parse(s);req(Number.isFinite(t),"TIMESTAMP");return t};
 const start=ms(run.run_started_at),end=ms(run.updated_at);req(start<=end&&end-start<=300000,"RUN_WINDOW");
 req(typeof log==="string"&&log.length<=2000000,"LOG_SIZE");
 const rows=log.split(/\r?\n/).map(l=>l.match(/^(\S+) ([A-Z][A-Z0-9_]*)=(.*)$/)).filter(Boolean);
 const one=(key,pattern,skip=[])=>{const hits=rows.filter(x=>x[2]===key&&!skip.includes(x[3]));req(hits.length===1&&pattern.test(hits[0][3]),"MISSING_OR_AMBIGUOUS_"+key);const h=hits[0],t=ms(h[1]);req(t>=start&&t<=end+1000,"LOG_WINDOW");return {value:h[3],t}};
 const status={account_quota:one("REMURA_CF_ACCOUNT_QUOTA",/^(OK|WARNING|CRITICAL)$/,["SKIPPED_NO_ANALYTICS_READ_TOKEN"]),workers_usage:one("REMURA_CF_WORKERS_USAGE",/^(OK|WARNING|CRITICAL)$/,["SKIPPED_MISSING_ANALYTICS_TOKEN"]),test_storage:one("REMURA_D1_TEST_STORAGE",/^(OK|WARNING|CRITICAL)$/),account_storage:one("REMURA_D1_ACCOUNT_STORAGE",/^(OK|WARNING|CRITICAL)$/)};
 const d=one("UTC_DAY",/^\d{4}-\d\d-\d\d; SOURCE=ADAPTIVE_GRAPHQL_ESTIMATE; NOT_EXACT_BILLING$/),w=one("WORKERS_UTC_DAY",/^\d{4}-\d\d-\d\d; SOURCE=ADAPTIVE_GRAPHQL_ESTIMATE; NOT_EXACT_BILLING$/),storage=one("D1_ACCOUNT_SOURCE",/^GET_METADATA_ONLY; NOT_EXACT_BILLING$/),complete=one("REMURA_DAILY_BUDGET",/^READ_ONLY_COMPLETE$/),summary=one("REMURA_BUDGET_REPORT",/^GENERATED_NO_SECRETS$/);
 const day=d.value.slice(0,10);req(w.value.slice(0,10)===day,"UTC_DAY_MISMATCH");
 const spec={workers:["WORKERS_ACCOUNT_REQUESTS_ESTIMATE","WORKERS_FREE_DAILY_REQUEST_LIMIT",100000],d1_reads:["D1_ACCOUNT_ROWS_READ_ESTIMATE","D1_FREE_READ_LIMIT",5000000],d1_writes:["D1_ACCOUNT_ROWS_WRITTEN_ESTIMATE","D1_FREE_WRITE_LIMIT",100000],d1_storage:["D1_ACCOUNT_STORAGE_BYTES","D1_ACCOUNT_FREE_STORAGE_LIMIT_BYTES",5000000000],d1_largest:["D1_ACCOUNT_LARGEST_DB_BYTES","D1_ACCOUNT_FREE_SINGLE_DB_LIMIT_BYTES",500000000],d1_test_storage:["REMURA_D1_TEST_STORAGE_BYTES","REMURA_D1_TEST_STORAGE_LIMIT_BYTES",500000000],d1_count:["D1_ACCOUNT_DATABASE_COUNT","D1_ACCOUNT_FREE_DB_COUNT_LIMIT",10]};
 const metrics={},stamps=[d.t,w.t,storage.t,summary.t,...Object.values(status).map(x=>x.t)];
 for(const [k,[key,lk,limit]] of Object.entries(spec)){const h=one(key,/^(0|[1-9]\d*)$/),l=one(lk,/^(0|[1-9]\d*)$/);const n=Number(h.value);req(Number.isSafeInteger(n)&&Number(l.value)===limit,"METRIC_OR_LIMIT_"+k);metrics[k]=n;stamps.push(h.t,l.t)}
 req(stamps.every(t=>new Date(t).toISOString().slice(0,10)===day&&t<=complete.t)&&new Date(complete.t).toISOString().slice(0,10)===day,"SAMPLE_DAY_OR_ORDER");
 return {oldest_sample_at:new Date(Math.min(...stamps)).toISOString(),utc_day:day,completion:"READ_ONLY_COMPLETE",source:"ADAPTIVE_GRAPHQL_ESTIMATE",statuses:Object.fromEntries(Object.entries(status).map(([k,v])=>[k,v.value])),metrics,provenance:{run_id:run.id,job_id:job.id,head_sha:run.head_sha,workflow_blob:pin,verification:"MATCHED_METADATA_NOT_SIGNATURE"}};
}
function diagnose(report,now){
 const limits={workers:100000,d1_reads:5000000,d1_writes:100000,d1_storage:5000000000,d1_largest:500000000,d1_test_storage:500000000,d1_count:10},reasons=[],t=Date.parse(report?.oldest_sample_at);
 if(!Number.isFinite(now)||!Number.isFinite(t)||now<t||now-t>1800000||new Date(now).toISOString().slice(0,10)!==report?.utc_day||new Date(t).toISOString().slice(0,10)!==report?.utc_day)reasons.push("STALE_OR_WRONG_UTC_DAY");
 if(report?.completion!=="READ_ONLY_COMPLETE"||report?.source!=="ADAPTIVE_GRAPHQL_ESTIMATE")reasons.push("INCOMPLETE");
 for(const k of ["account_quota","workers_usage","test_storage","account_storage"])if(!["OK","WARNING"].includes(report?.statuses?.[k]))reasons.push("STATUS_"+k);
 for(const [k,v] of Object.entries(limits)){const n=report?.metrics?.[k];if(!Number.isSafeInteger(n)||n<0||n>=v*0.8)reasons.push("LIMIT_"+k)}
 if(report?.metrics?.d1_test_storage>report?.metrics?.d1_largest||report?.metrics?.d1_largest>report?.metrics?.d1_storage)reasons.push("INCONSISTENT_STORAGE");
 return {metrics_status:reasons.length?"STOP":"BELOW_80_FRESH_ESTIMATE_ONLY",reasons,live_authorized:false,monitor_calls_reserved:0,oracle_shared_budget:"UNKNOWN_NOT_CONNECTED",observability:"UNKNOWN_NOT_MEASURED",required_external_gates:["authenticated_acquisition","free_plan_and_billing","observability","oracle_shared_quota_and_storage","atomic_shared_reservation_with_bounded_d1_rows","protected_environment","owner_approval"]};
}
function inspect(e,now){try{const report=normalize(e);return {report,...diagnose(report,now)}}catch(err){return {metrics_status:"STOP",reasons:[String(err.message)],live_authorized:false,monitor_calls_reserved:0,oracle_shared_budget:"UNKNOWN_NOT_CONNECTED",observability:"UNKNOWN_NOT_MEASURED"}}}
export {normalize,diagnose,inspect};
