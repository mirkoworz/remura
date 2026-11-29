// REMURA V40.6 — offline only; 29/11/2026 CET
import {collectLatest} from '../v405/budget_source.mjs';
function oracleDiagnostic(x,now){
 const reasons=[],int=n=>Number.isSafeInteger(n)&&n>=0;
 const age=now-Date.parse(x?.sampled_at),utc=Number.isFinite(now)?new Date(now).toISOString().slice(0,10):"";
 if(!Number.isFinite(age)||age<0||age>1800000||x?.utc_day!==utc||typeof x?.sampled_at!=="string"||x.sampled_at.slice(0,10)!==utc)reasons.push("ORACLE_STALE");
 if(x?.schema!=="remura.v406.oracle.budget.diagnostic.v1")reasons.push("ORACLE_SCHEMA");
 if(x?.free_plan_verified!==true||!Number.isFinite(Date.parse(x?.free_plan_expires_at))||Date.parse(x.free_plan_expires_at)<=now)reasons.push("ORACLE_FREE_UNKNOWN");
 if(!int(x?.graphql_used)||x.graphql_used>=48||!int(x?.get_used)||x.get_used>=12)reasons.push("ORACLE_LOCAL_CAP");
 if(!int(x?.storage_used_bytes)||!int(x?.storage_limit_bytes)||x.storage_limit_bytes<=0||x.storage_used_bytes>=x.storage_limit_bytes*0.8)reasons.push("ORACLE_STORAGE");
 if(x?.stop_state!=="CLEAR")reasons.push("ORACLE_STOP_UNKNOWN_OR_ACTIVE");
 if(x?.timers_observed!==5)reasons.push("ORACLE_TIMER_COUNT");
 return {status:reasons.length?"STOP":"DIAGNOSTIC_ONLY",reasons,shared_reservation:false,live_authorized:false};
}
async function monitorPlan(reader,oracle,now){
 const cf=await collectLatest(reader,now),oc=oracleDiagnostic(oracle,now);
 // Deliberate hard stop: a fresh report alone cannot reserve a shared quota.
 return {mode:"OFFLINE_NO_IO",target:"remura-contributors-staging",routes:["GET_WORKER_DEPLOYMENTS","GET_D1_METADATA","POST_FIXED_SELECT_STOP"],cloudflare_calls_planned:3,cloudflare_calls_reserved:0,cloudflare_calls_made:0,graphql_calls_planned:0,cf_status:cf.metrics_status,cf_reasons:cf.reasons,oracle_status:oc.status,oracle_reasons:oc.reasons,live_authorized:false,decision:"STOP",blockers:["NO_SHARED_ATOMIC_RESERVATION","D1_READ_BOUND_UNVERIFIED","OBSERVABILITY_AND_BILLING_UNVERIFIED","PROTECTED_ENVIRONMENT_UNVERIFIED","OWNER_APPROVAL_REQUIRED"]};
}
function journalTransition(previous,event){
 // Pure offline state transition. Persistence, transactional compare-and-swap and authentication are outside this module.
 const req=(ok,code)=>{if(!ok)throw Error(code)};
 req(event&&typeof event==="object"&&typeof event.id==="string"&&/^[a-f0-9]{64}$/.test(event.id),"ID");
 req(event.target==="remura-contributors-staging"&&event.bundle==="dcdad60606fcfd881dec9746666f7013eec1a12c"&&typeof event.expectedActive==="string"&&/^68f880ac-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(event.expectedActive),"SCOPE");
 req(event.mode==="SIMULATION_ONLY","LIVE_DISABLED");
 const identity={id:event.id,target:event.target,bundle:event.bundle,expectedActive:event.expectedActive,mode:"SIMULATION_ONLY"};
 if(previous===null){req(event.kind==="PREPARE","NO_PREPARE");return {...identity,state:"PREPARED",attempts:0,live_authorized:false};}
 req(Object.entries(identity).every(([k,v])=>previous[k]===v)&&previous.live_authorized===false,"IDENTITY_CHANGED");
 if(event.kind==="ATTEMPT"){req(previous.state==="PREPARED"&&previous.attempts===0,"NO_RETRY");return {...previous,state:"ATTEMPTED",attempts:1};}
 if(event.kind==="UNKNOWN"||event.kind==="FAILED"||event.kind==="VERIFIED"){req(previous.state==="ATTEMPTED"&&previous.attempts===1,"INVALID_TRANSITION");return {...previous,state:event.kind};}
 throw Error("NO_RETRY_OR_INVALID_TRANSITION");
}
export {oracleDiagnostic,monitorPlan,journalTransition};
