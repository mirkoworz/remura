import {oracleDiagnostic,monitorPlan,journalTransition} from './control_offline.mjs';
async function suite(){
 let n=0;const check=(name,ok)=>{if(!ok)throw Error("FAIL "+name);n++};
 const now=Date.parse("2026-11-29T08:00:00Z"),oc={schema:"remura.v406.oracle.budget.diagnostic.v1",sampled_at:"2026-11-29T07:55:00Z",utc_day:"2026-11-29",free_plan_verified:true,free_plan_expires_at:"2026-12-04T13:25:00Z",graphql_used:10,get_used:2,storage_used_bytes:1,storage_limit_bytes:100,stop_state:"CLEAR",timers_observed:5};
 check("oracle diagnostic",oracleDiagnostic(oc,now).status==="DIAGNOSTIC_ONLY"&&!oracleDiagnostic(oc,now).shared_reservation);
 for(const [k,v] of [["sampled_at","2026-11-28T08:00:00Z"],["sampled_at","2026-11-29T09:00:00Z"],["utc_day","2026-11-28"],["free_plan_verified",false],["free_plan_expires_at","bad"],["graphql_used",48],["get_used",12],["storage_used_bytes",80],["storage_limit_bytes",0],["stop_state","STOP"],["timers_observed",4],["schema","bad"]])check("oracle "+k,oracleDiagnostic({...oc,[k]:v},now).status==="STOP");
 check("oracle absent",oracleDiagnostic(null,now).status==="STOP");
 const m=await monitorPlan({listRuns:async()=>({workflow_runs:[]})},oc,now);check("monitor denied",m.decision==="STOP"&&!m.live_authorized&&m.cloudflare_calls_made===0&&m.cloudflare_calls_reserved===0);
 check("monitor fixed scope",m.routes.length===3&&m.graphql_calls_planned===0&&m.target==="remura-contributors-staging");
 const e={id:"a".repeat(64),target:"remura-contributors-staging",bundle:"dcdad60606fcfd881dec9746666f7013eec1a12c",expectedActive:"68f880ac-1111-2222-3333-444444444444",mode:"SIMULATION_ONLY",kind:"PREPARE"};
 const prepared=journalTransition(null,e);check("prepare",prepared.state==="PREPARED"&&prepared.attempts===0);
 const attempt=journalTransition(prepared,{...e,kind:"ATTEMPT"});check("attempt",attempt.state==="ATTEMPTED"&&attempt.attempts===1);
 for(const kind of ["UNKNOWN","FAILED","VERIFIED"]){const terminal=journalTransition(attempt,{...e,kind});check("terminal "+kind,terminal.state===kind&&!terminal.live_authorized);let denied=false;try{journalTransition(terminal,{...e,kind:"ATTEMPT"})}catch{denied=true}check("no retry "+kind,denied)}
 for(const [name,old,change] of [["duplicate",attempt,{kind:"ATTEMPT"}],["no prepare",null,{kind:"ATTEMPT"}],["wrong target",null,{target:"other"}],["wrong bundle",null,{bundle:"bad"}],["live",null,{mode:"LIVE"}],["changed identity",prepared,{id:"b".repeat(64),kind:"ATTEMPT"}],["bad version",null,{expectedActive:"68f880ac"}]]){let denied=false;try{journalTransition(old,{...e,...change})}catch{denied=true}check(name,denied)}
 return n;
}
console.log('PASS '+await suite()+' offline cases');
