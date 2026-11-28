// REMURA V40.1 | 28/11/2026 23:03 CET | offline transport candidate only.
// Exact V40.0 policy imported; no real HTTP implementation, no secrets.
import {controlCenter} from '../v400/control-center-offline.mjs';
function adapter(core){
 const ENV="remura-v30191-worker-once", HOST="https://api.cloudflare.com/client/v4", GH="https://api.github.com/repos/mirkoworz/remura";
 const uid=x=>typeof x==="string"&&/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(x);
 const hash=x=>typeof x==="string"&&/^[a-f0-9]{40}$/.test(x);
 const ok=(x)=>{if(!x)throw Error("INVALID_OR_DENIED")};
 const stable=x=>x&&typeof x==="object"?Array.isArray(x)?x.map(stable):Object.fromEntries(Object.keys(x).sort().map(k=>[k,stable(x[k])])):x;
 const same=(a,b)=>JSON.stringify(stable(a))===JSON.stringify(stable(b));
 const sql="SELECT read_enabled AS read,write_enabled AS write,recovery_enabled AS recovery,(SELECT enabled FROM lab_telegram_policy_v3012 WHERE id=1) AS telegram,(SELECT mode FROM lab_approval_policy_v3019 WHERE id=1) AS approval,(SELECT COUNT(*) FROM lab_owner WHERE revoked=0) AS owners,(SELECT COUNT(*) FROM lab_identities WHERE revoked=0) AS contributors,(SELECT COUNT(*) FROM lab_identities WHERE revoked=0 AND slot IN ('friend-a','friend-b','friend-c')) AS slots,(SELECT COUNT(*) FROM lab_proposals_v3019) AS proposals,(SELECT COUNT(*) FROM lab_proposal_outbox_v3019) AS outbox,(SELECT COUNT(*) FROM lab_telegram_outbox_v3012 WHERE state IN ('PENDING','SENDING','UNKNOWN')) AS unresolved,(SELECT COUNT(*) FROM lab_level_attempts_v110) AS history,(SELECT COUNT(*) FROM lab_telegram_outbox_v3012) AS legacyOutbox FROM lab_state WHERE id=1";
 function makeClient(io,ids){
  ok(/^[a-f0-9]{32}$/.test(ids.account)&&uid(ids.database)&&ids.database.startsWith("c11f04c8-8835-4729-"));
  const w=HOST+"/accounts/"+ids.account+"/workers/scripts/"+core.WORKER,d=HOST+"/accounts/"+ids.account+"/d1/database/"+ids.database;
  const routes={active:["MONITOR","GET",w+"/deployments"],latest:["MONITOR","GET",w+"/versions?per_page=1"],settings:["OPERATOR_READ","GET",w+"/settings"],subdomain:["MONITOR","GET",w+"/subdomain"],database:["MONITOR","GET",d],stop:["MONITOR","POST",d+"/query"],content:["OPERATOR_READ","GET",w+"/content/v2"],deploy:["OPERATOR_WRITE","PUT",w+"/content"]};
  let calls=0,writeAttempted=false;
  async function call(name,payload){
   ok(Object.hasOwn(routes,name)&&calls<18);
   const [role,method,url]=routes[name];
   if(name==="deploy"){ok(!writeAttempted&&payload?.blob===core.BUNDLE&&payload?.module==="staging_identity_worker.mjs");writeAttempted=true}
   else if(name==="stop"){ok(payload===undefined);payload={sql}}
   else ok(payload===undefined);
   calls++;
   const r=await io({role,method,url,payload,redirect:"error",timeoutMs:15000,maxBytes:8388608});
   ok(r&&r.status===200&&r.redirected===false&&Number.isSafeInteger(r.bytes)&&r.bytes>=0&&r.bytes<=8388608);
   if(name==="content"){ok(r.multipart===true&&r.module==="staging_identity_worker.mjs"&&r.moduleCount===1&&hash(r.blob));return r.blob}
   ok(r.body?.success===true&&Array.isArray(r.body.errors)&&r.body.errors.length===0&&r.body.result!==undefined);
   return r.body.result;
  }
  return {call,stats:()=>({calls,writeAttempted})};
 }
 async function journalGate(io,ctx){
  ok(/^\d+$/.test(ctx.runId)&&hash(ctx.commit)&&ctx.environment===ENV);
  const url=GH+"/deployments?environment="+ENV+"&per_page=100";
  const r=await io({role:"GITHUB_READ",method:"GET",url,redirect:"error",timeoutMs:15000,maxBytes:8388608});
  ok(r?.status===200&&r.redirected===false&&r.hasNextPage===false&&Array.isArray(r.body)&&r.body.length===1);
  const d=r.body[0];ok(d.environment===ENV&&d.original_environment===ENV&&d.sha===ctx.commit&&Number.isSafeInteger(d.id)&&d.id>0);
  const s=await io({role:"GITHUB_READ",method:"GET",url:GH+"/deployments/"+d.id+"/statuses?per_page=100",redirect:"error",timeoutMs:15000,maxBytes:8388608});
  ok(s?.status===200&&s.redirected===false&&s.hasNextPage===false&&Array.isArray(s.body)&&s.body.length>0);
  const logBase="https://github.com/mirkoworz/remura/actions/runs/"+ctx.runId;
  ok(s.body[0].state==="in_progress"&&s.body.every(x=>typeof x.log_url==="string"&&(x.log_url===logBase||new RegExp("^"+logBase+"/job/[0-9]+$").test(x.log_url))&&["queued","pending","in_progress"].includes(x.state)));
  return d.id;
 }
 async function readState(client,ctx){
  const c=client.call;
  const a=await c("active"), v=await c("latest"), settings=await c("settings"), sub=await c("subdomain"), db=await c("database"), stop=await c("stop"), blob=await c("content");
  const versions=a?.deployments?.[0]?.versions;
  ok(Array.isArray(versions)&&versions.length===1&&versions[0].percentage===100&&uid(versions[0].version_id)&&uid(v?.items?.[0]?.id));
  ok(db?.name==="remura-contributors-staging"&&db?.uuid===ctx.ids.database);
  ok(Array.isArray(settings?.bindings)&&Array.isArray(stop)&&stop.length===1&&stop[0].success===true&&Array.isArray(stop[0].results)&&stop[0].results.length===1);
  const bs=settings.bindings,b=Object.fromEntries(bs.map(x=>[x.name,x]));
  ok(Object.keys(b).length===bs.length&&b.CONTRIBUTORS_DB?.type==="d1"&&(b.CONTRIBUTORS_DB.id??b.CONTRIBUTORS_DB.database_id)===ctx.ids.database);
  ok(bs.every(x=>["plain_text","secret_text","d1"].includes(x.type))&&bs.filter(x=>x.type==="d1").length===1);
  const vars=Object.fromEntries(bs.filter(x=>x.type==="plain_text").map(x=>[x.name,x.text]));
  const secretNames=bs.filter(x=>x.type==="secret_text").map(x=>x.name).sort();
  const config={worker:core.WORKER,database:db.name,binding:"CONTRIBUTORS_DB",accessVerified:ctx.attestation.accessVerified,routeVerified:ctx.attestation.routeVerified,previewDisabled:sub?.previews_enabled===false,vars,secretNames,singleModule:true,module:"staging_identity_worker.mjs"};
  return {observedAt:ctx.now,quota:ctx.attestation.quota,budget:ctx.attestation.budget,maintenanceExclusive:ctx.attestation.maintenanceExclusive,previousAttemptUnresolved:false,bundleVerified:ctx.bundleVerified,active:versions[0].version_id,latest:v.items[0].id,traffic:100,currentBlob:blob,config,stop:stop[0].results[0],routeFingerprint:ctx.attestation.routeFingerprint,rawSettings:settings,rawSubdomain:sub};
 }
 async function run(io,ctx){
  let phase="PRECHECK",client,record;
  const result=(status)=>({version:"V40.1",mode:"OFFLINE_ADAPTER",status,phase,cloudflareRequests:client?.stats().calls??0,mutationAttempted:client?.stats().writeAttempted??false});
  try{
   ok(ctx.mode==="SYNTHETIC_ONLY"&&ctx.attestation?.source==="SYNTHETIC_ATTESTATION"&&ctx.environment===ENV&&ctx.role==="OPERATOR"&&ctx.approved===true&&ctx.actor==="mirkoworz"&&ctx.runAttempt===1&&ctx.dispatch==="MANUAL"&&ctx.operation==="DEPLOY_PINNED"&&ctx.bundleVerified===true&&ctx.bundle?.blob===core.BUNDLE&&ctx.bundle?.module==="staging_identity_worker.mjs");
   record=await journalGate(io,ctx);
   client=makeClient(io,ctx.ids);
   const before=await readState(client,ctx);
   const r={worker:core.WORKER,operation:"DEPLOY_PINNED",role:"OPERATOR",actor:"mirkoworz",environment:"remura-v40-operator",approved:true,runAttempt:1,dispatch:"MANUAL",authorizedOperation:"DEPLOY_PINNED",expectedActive:ctx.expectedActive,bundle:ctx.bundle.blob,draftBlob:core.DRAFT};
   const p=core.plan(r,before,ctx.now);if(!p.ok)return result(p.reason);
   const a=await client.call("active"),v=await client.call("latest");
   ok(a.deployments[0].versions.length===1&&a.deployments[0].versions[0].percentage===100&&a.deployments[0].versions[0].version_id===before.active&&v.items[0].id===before.latest);
   ok(await journalGate(io,ctx)===record);
   phase="MUTATION_ATTEMPTED";
   await client.call("deploy",ctx.bundle);
   phase="POSTCHECK";
   const after=await readState(client,ctx);
   // V40.0 policy + stronger comparison of metadata; no output of raw payloads.
   const verify=core.simulate(r,before,after,ctx.now);
   ok(verify.result==="SIMULATED_PASS"&&same(before.rawSettings,after.rawSettings)&&same(before.rawSubdomain,after.rawSubdomain));
   phase="DONE";
   return result("SIMULATED_PASS");
  }catch{return result(phase==="PRECHECK"?"PRECHECK_STOP":phase==="MUTATION_ATTEMPTED"?"UNKNOWN_STOP_NO_RETRY":"POSTCHECK_STOP_NO_RETRY")}
 }
 return {run,makeClient,journalGate,sql,ENV};
}
async function tests(core,api){
 const now="2026-11-28T22:03:00Z",base="68f880ac-1111-2222-3333-444444444444",next="99999999-1111-2222-3333-444444444444",db="c11f04c8-8835-4729-1111-222222222222",commit="a".repeat(40),old="b".repeat(40);
 const vars={CONTRIBUTORS_STAGE_READONLY:"EXPLICIT_STAGING_ONLY",CONTRIBUTORS_V110_WRITE:"EXPLICIT_STAGING_ONLY",PRIVATE_WORKER_V078:"STAGING_AUTHENTICATED_READONLY",STAGING_ENABLED:"D1_CANDIDATE",TELEGRAM_BRIDGE_V3012:"EXPLICIT_STAGING_ONLY",REMURA_V3019_MODE:"STAGING_CANDIDATE_ONLY"};
 const secrets=["ACCESS_ACCOUNT","ACCESS_AUD","IDENTITY_HMAC_KEY","INTENT_HMAC_KEY","STAGING_ORIGIN","TELEGRAM_BOT_TOKEN","TELEGRAM_CHAT_ID","TEST_EMAIL","TEST_UUID"];
 const initial={read:1,write:0,recovery:0,telegram:0,approval:"AUTOMATIC",owners:1,contributors:3,slots:3,proposals:0,outbox:0,unresolved:0,history:17,legacyOutbox:0};
 const ctx=()=>({mode:"SYNTHETIC_ONLY",environment:api.ENV,role:"OPERATOR",actor:"mirkoworz",approved:true,runAttempt:1,dispatch:"MANUAL",operation:"DEPLOY_PINNED",runId:"123",commit,now,expectedActive:base,ids:{account:"0".repeat(32),database:db},bundleVerified:true,bundle:{blob:core.BUNDLE,module:"staging_identity_worker.mjs"},attestation:{source:"SYNTHETIC_ATTESTATION",accessVerified:true,routeVerified:true,routeFingerprint:"synthetic",maintenanceExclusive:true,quota:{at:now,utcDay:"2026-11-28",plan:"FREE_VERIFIED",usage:Object.fromEntries(["workersRequests","observability","d1Read","d1Write","d1Storage","d1Databases"].map((k,i)=>[k,{used:0,limit:[100000,200000,5000000,100000,5000000000,10][i]}]))},budget:{utcDay:"2026-11-28",sharedLedgerVerified:true,reservationVerified:true,remaining:18}}});
 function mock(fault="",prior=false){
  let mutated=false,puts=0,requests=[],journalChecks=0;
  const envelope=result=>({status:200,redirected:false,bytes:100,body:{success:true,errors:[],result}});
  const gh=body=>({status:200,redirected:false,hasNextPage:false,body});
  const dep={id:1,environment:api.ENV,original_environment:api.ENV,sha:commit};
  async function io(q){
   requests.push({method:q.method,role:q.role,url:q.url});
   const path=q.url;
   if(q.role==="GITHUB_READ"){
    if(path.includes("?environment=")){journalChecks++;if(fault==="journal_error")throw Error("SYNTHETIC_SECRET");return gh(prior||fault==="duplicate"||(fault==="race_journal"&&journalChecks===2)?[dep,{...dep,id:2}]:[dep])}
    if(path.includes("/statuses"))return gh([{state:fault==="old_status"?"success":"in_progress",log_url:"https://github.com/mirkoworz/remura/actions/runs/"+(fault==="wrong_run"?"999":"123")}]);
   }
   if(fault==="redirect")return {status:302,redirected:true};
   if(fault==="http429")return {status:429,redirected:false};
   if(fault==="http401")return {status:401,redirected:false};
   if(fault==="oversized")return {...envelope({}),bytes:9000000};
   if(fault==="invalid_json")return {...envelope({}),body:null};
   if(fault==="api_error")return {...envelope({}),body:{success:false,errors:[{message:"SYNTHETIC_SECRET"}]}};
   if(path.endsWith("/deployments"))return envelope({deployments:[{versions:[{version_id:mutated?next:(fault==="race_version"&&requests.filter(x=>x.url.endsWith("/deployments")).length>1?next:base),percentage:fault==="split"?50:100}]}]});
   if(path.includes("/versions?"))return envelope({items:[{id:mutated?next:base}]});
   if(path.endsWith("/settings"))return envelope({bindings:[...Object.entries(vars).map(([name,text])=>({name,type:"plain_text",text})),...secrets.map(name=>({name,type:"secret_text"})),{name:"CONTRIBUTORS_DB",type:"d1",id:fault==="wrong_db"?"wrong":db},...(fault==="extra_flag"?[{name:"REMURA_V3019_REAL_TELEGRAM",type:"plain_text",text:"EXPLICITLY_AUTHORIZED"}]:[]),...(fault==="extra_d1"?[{name:"UNEXPECTED_DB",type:"d1",id:db}]:[])],compatibility_date:mutated&&fault==="changed_settings"?"2026-01-02":"2026-01-01"});
   if(path.endsWith("/subdomain"))return envelope({previews_enabled:fault==="preview",enabled:true});
   if(path.endsWith("/query")){if(q.role!=="MONITOR"||q.payload.sql!==api.sql)throw Error("bad query");return envelope([{success:true,results:[{...initial,write:fault==="write_on"?1:0,telegram:fault==="telegram_on"?1:0,history:mutated&&fault==="history_changed"?18:17}]}])}
   if(path.endsWith("/content/v2"))return {status:200,redirected:false,bytes:100,multipart:true,module:"staging_identity_worker.mjs",moduleCount:fault==="multiple_modules"?2:1,blob:mutated&&fault!=="wrong_post_blob"?core.BUNDLE:old};
   if(path.endsWith("/content")&&q.method==="PUT"){puts++;if(q.role!=="OPERATOR_WRITE"||q.payload.blob!==core.BUNDLE)throw Error("bad mutation");if(fault==="timeout")throw Error("SYNTHETIC_SECRET");mutated=fault!=="not_active";return envelope({id:core.WORKER})}
   if(path.endsWith(db))return envelope({name:"remura-contributors-staging",uuid:db});
   throw Error("unexpected route");
  }
  return {io,stats:()=>({puts,requests})};
 }
 const rows=[];
 async function t(name,fn){try{rows.push({name,pass:await fn()===true})}catch{rows.push({name,pass:false})}}
 async function f(fault,status,puts=0,mutate){let c=ctx(),m=mock(fault);if(mutate)mutate(c);let r=await api.run(m.io,c);return r.status===status&&m.stats().puts===puts&&!JSON.stringify(r).includes("SYNTHETIC_SECRET")}
 await t("integrated deploy success 17 CF calls",async()=>{let m=mock(),r=await api.run(m.io,ctx());return r.status==="SIMULATED_PASS"&&r.cloudflareRequests===17&&m.stats().puts===1});
 for(const x of ["redirect","http429","http401","oversized","invalid_json","api_error","split","wrong_db","extra_d1","multiple_modules","journal_error","duplicate","race_journal","race_version","old_status","wrong_run"])await t(x,()=>f(x,"PRECHECK_STOP"));
 for(const x of ["write_on","telegram_on"])await t(x,()=>f(x,"STOP_DENIED"));
 for(const x of ["preview","extra_flag"])await t(x,()=>f(x,"CONFIG_DENIED"));
 await t("timeout redacted no retry",()=>f("timeout","UNKNOWN_STOP_NO_RETRY",1));
 for(const x of ["changed_settings","history_changed","wrong_post_blob","not_active"])await t(x,()=>f(x,"POSTCHECK_STOP_NO_RETRY",1));
 await t("denied live mode",()=>f("","PRECHECK_STOP",0,c=>c.mode="LIVE"));
 await t("wrong role",()=>f("","PRECHECK_STOP",0,c=>c.role="MONITOR"));
 await t("quota stale",()=>f("","QUOTA_DENIED",0,c=>c.attestation.quota.at="2026-11-28T21:00:00Z"));
 await t("budget missing",()=>f("","BUDGET_DENIED",0,c=>c.attestation.budget.reservationVerified=false));
 await t("wrong baseline",()=>f("","BASELINE_DENIED",0,c=>c.expectedActive=next));
 await t("unverified access",()=>f("","CONFIG_DENIED",0,c=>c.attestation.accessVerified=false));
 await t("no approval",()=>f("","PRECHECK_STOP",0,c=>c.approved=false));
 await t("second distinct run denied by retained deployments",async()=>{let first=mock();await api.run(first.io,ctx());let second=mock("",true);let c=ctx();c.runId="124";let r=await api.run(second.io,c);return first.stats().puts===1&&second.stats().puts===0&&r.status==="PRECHECK_STOP"});
 await t("monitor SQL and single write route",async()=>{let m=mock();await api.run(m.io,ctx());return m.stats().requests.every(x=>x.method==="GET"||x.method==="POST"&&x.role==="MONITOR"&&x.url.endsWith("/query")||x.method==="PUT"&&x.role==="OPERATOR_WRITE"&&x.url.endsWith("/content"))});
 await t("arbitrary route denied",async()=>{let m=mock(),c=api.makeClient(m.io,ctx().ids);try{await c.call("delete")}catch{return m.stats().requests.length===0}return false});
 await t("arbitrary D1 SQL denied",async()=>{let m=mock(),c=api.makeClient(m.io,ctx().ids);try{await c.call("stop",{sql:"DELETE FROM lab_state"})}catch{return m.stats().requests.length===0}return false});
 await t("duplicate PUT denied in same client",async()=>{let m=mock(),c=api.makeClient(m.io,ctx().ids);await c.call("deploy",ctx().bundle);try{await c.call("deploy",ctx().bundle)}catch{return m.stats().puts===1}return false});
 return {total:rows.length,passed:rows.filter(x=>x.pass).length,failed:rows.filter(x=>!x.pass).map(x=>x.name),rows};
}
export {adapter,tests};
const core=controlCenter();
const result=await tests(core,adapter(core));
console.log(JSON.stringify({version:'V40.1',...result},null,2));
if(result.failed.length)process.exitCode=1;
