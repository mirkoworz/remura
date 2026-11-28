// REMURA V40.0 | 28/11/2026 Europe/Rome | LAB ONLY — no transport, credentials or network.
// Synthetic fixture uses dummy UUID suffixes; not real Cloudflare evidence.
function controlCenter() {
  const VERSION="V40.0", WORKER="remura-contributors-staging", BUNDLE="dcdad60606fcfd881dec9746666f7013eec1a12c", DRAFT="81f34e5a27affb1ddc3134d1ec1b80650f4d3219";
  const keys=["workersRequests","observability","d1Read","d1Write","d1Storage","d1Databases"];
  const limits=[100000,200000,5000000,100000,5000000000,10];
  const secretNames=["ACCESS_ACCOUNT","ACCESS_AUD","IDENTITY_HMAC_KEY","INTENT_HMAC_KEY","STAGING_ORIGIN","TELEGRAM_BOT_TOKEN","TELEGRAM_CHAT_ID","TEST_EMAIL","TEST_UUID"];
  const vars={CONTRIBUTORS_STAGE_READONLY:"EXPLICIT_STAGING_ONLY",CONTRIBUTORS_V110_WRITE:"EXPLICIT_STAGING_ONLY",PRIVATE_WORKER_V078:"STAGING_AUTHENTICATED_READONLY",STAGING_ENABLED:"D1_CANDIDATE",TELEGRAM_BRIDGE_V3012:"EXPLICIT_STAGING_ONLY",REMURA_V3019_MODE:"STAGING_CANDIDATE_ONLY"};
  const expectedStop={read:1,write:0,recovery:0,telegram:0,approval:"AUTOMATIC",owners:1,contributors:3,slots:3,proposals:0,outbox:0,unresolved:0};
  const isCount=x=>Number.isSafeInteger(x)&&x>=0;
  const uuid=x=>typeof x==="string"&&/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(x);
  const validTime=x=>typeof x==="string"&&/Z$/.test(x)&&Number.isFinite(Date.parse(x));
  const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  const sorted=a=>[...a].sort();
  function quota(q,now){
    if(!q||!validTime(now)||!validTime(q.at)||q.plan!=="FREE_VERIFIED"||q.utcDay!==now.slice(0,10)||q.at.slice(0,10)!==q.utcDay||Date.parse(now)-Date.parse(q.at)<0||Date.parse(now)-Date.parse(q.at)>1800000)return "UNKNOWN_OR_STALE";
    if(!keys.every((k,i)=>q.usage?.[k]?.limit===limits[i]&&isCount(q.usage[k].used)))return "UNKNOWN_OR_STALE";
    return keys.some(k=>q.usage[k].used>=q.usage[k].limit*.8)?"STOP_THRESHOLD":"BELOW_THRESHOLD";
  }
  function state(s){
    if(!s||!Object.entries(expectedStop).every(([k,v])=>s[k]===v)||!isCount(s.history)||!isCount(s.legacyOutbox))return false;
    return true;
  }
  function config(c){
    return !!c&&c.worker===WORKER&&c.database==="remura-contributors-staging"&&c.binding==="CONTRIBUTORS_DB"&&c.accessVerified===true&&c.previewDisabled===true&&c.routeVerified===true&&c.vars&&same(sorted(Object.keys(c.vars)),sorted(Object.keys(vars)))&&Object.entries(vars).every(([k,v])=>c.vars[k]===v)&&Array.isArray(c.secretNames)&&same(sorted(c.secretNames),sorted(secretNames))&&c.singleModule===true&&c.module==="staging_identity_worker.mjs";
  }
  function budget(b,now,needed){
    return !!b&&b.utcDay===now.slice(0,10)&&b.sharedLedgerVerified===true&&b.reservationVerified===true&&isCount(b.remaining)&&b.remaining>=needed&&isCount(needed)&&needed<=18;
  }
  function monitor(s,now){
    const q=quota(s?.quota,now),stop=state(s?.stop),cfg=config(s?.config);
    const current=uuid(s?.active)&&s.active===s.latest&&s.traffic===100;
    return {version:VERSION,mode:"OFFLINE_ONLY",quota:q,stop:stop?"PASS":"STOP",config:cfg?"PASS":"STOP",deployment:current?"PASS":"STOP",billingZeroGuaranteed:false};
  }
  function plan(r,s,now){
    const deny=reason=>({ok:false,reason,mode:"OFFLINE_ONLY",live:false});
    if(!r||r.worker!==WORKER)return deny("TARGET_DENIED");
    if(!["DEPLOY_PINNED","ROLLBACK_READONLY"].includes(r.operation))return deny("OPERATION_DENIED");
    if(r.role!=="OPERATOR"||r.actor!=="mirkoworz"||r.environment!=="remura-v40-operator"||r.approved!==true||r.runAttempt!==1||r.dispatch!=="MANUAL"||r.authorizedOperation!==r.operation)return deny("AUTHORIZATION_DENIED");
    if(!validTime(now)||!validTime(s?.observedAt)||Date.parse(now)-Date.parse(s.observedAt)<0||Date.parse(now)-Date.parse(s.observedAt)>120000)return deny("STATE_STALE");
    if(!budget(s.budget,now,18))return deny("BUDGET_DENIED");
    const m=monitor(s,now);
    if(m.quota!=="BELOW_THRESHOLD")return deny("QUOTA_DENIED");
    if(m.stop!=="PASS")return deny("STOP_DENIED");
    if(m.config!=="PASS")return deny("CONFIG_DENIED");
    if(m.deployment!=="PASS"||r.expectedActive!==s.active)return deny("BASELINE_DENIED");
    if(s.maintenanceExclusive!==true||s.previousAttemptUnresolved!==false)return deny("CONCURRENCY_DENIED");
    if(r.operation==="DEPLOY_PINNED"){
      if(r.bundle!==BUNDLE||r.draftBlob!==DRAFT||s.bundleVerified!==true||!s.active.startsWith("68f880ac-")||s.currentBlob===BUNDLE)return deny("BUNDLE_DENIED");
    }else{
      if(!uuid(r.rollbackTarget)||r.rollbackTarget!==s.verifiedRollback||!r.rollbackTarget.startsWith("a23d59fc-")||s.rollbackConfigVerified!==true||s.currentBlob!==BUNDLE||r.force!==false)return deny("ROLLBACK_DENIED");
    }
    return {ok:true,reason:"SIMULATED_PLAN_ONLY",mode:"OFFLINE_ONLY",live:false,operation:r.operation};
  }
  function simulate(r,before,after,now,scenario="SUCCESS"){
    const p=plan(r,before,now);
    if(!p.ok)return {result:p.reason,simulatedWrites:0,live:false};
    if(scenario!=="SUCCESS")return {result:"UNKNOWN_STOP_NO_RETRY",simulatedWrites:1,live:false};
    const expected=r.operation==="DEPLOY_PINNED"?after?.currentBlob===BUNDLE&&after.active!==before.active:after?.active===r.rollbackTarget;
    // Rollback config may omit only the new mode; baseline config checked by verified separate review.
    const cfgOK=r.operation==="DEPLOY_PINNED"?config(after?.config)&&same(after.config,before.config):after?.rollbackConfigVerified===true;
    if(!after||!expected||!uuid(after.active)||after.active!==after.latest||after.traffic!==100||!state(after.stop)||!same(after.stop,before.stop)||!cfgOK||after.routeFingerprint!==before.routeFingerprint)return {result:"POSTCHECK_STOP_NO_RETRY",simulatedWrites:1,live:false};
    return {result:"SIMULATED_PASS",simulatedWrites:1,live:false};
  }
  return Object.freeze({VERSION,WORKER,BUNDLE,DRAFT,quota,monitor,plan,simulate});
}
function runTests(core){
 const now="2026-11-28T21:45:00Z", base="68f880ac-1111-2222-3333-444444444444", prev="a23d59fc-1111-2222-3333-444444444444", next="99999999-1111-2222-3333-444444444444";
 const fresh=()=>({observedAt:now,quota:{at:now,utcDay:"2026-11-28",plan:"FREE_VERIFIED",usage:Object.fromEntries(["workersRequests","observability","d1Read","d1Write","d1Storage","d1Databases"].map((k,i)=>[k,{used:0,limit:[100000,200000,5000000,100000,5000000000,10][i]}]))},stop:{read:1,write:0,recovery:0,telegram:0,approval:"AUTOMATIC",owners:1,contributors:3,slots:3,proposals:0,outbox:0,unresolved:0,history:17,legacyOutbox:0},config:{worker:core.WORKER,database:"remura-contributors-staging",binding:"CONTRIBUTORS_DB",accessVerified:true,previewDisabled:true,routeVerified:true,vars:{CONTRIBUTORS_STAGE_READONLY:"EXPLICIT_STAGING_ONLY",CONTRIBUTORS_V110_WRITE:"EXPLICIT_STAGING_ONLY",PRIVATE_WORKER_V078:"STAGING_AUTHENTICATED_READONLY",STAGING_ENABLED:"D1_CANDIDATE",TELEGRAM_BRIDGE_V3012:"EXPLICIT_STAGING_ONLY",REMURA_V3019_MODE:"STAGING_CANDIDATE_ONLY"},secretNames:["ACCESS_ACCOUNT","ACCESS_AUD","IDENTITY_HMAC_KEY","INTENT_HMAC_KEY","STAGING_ORIGIN","TELEGRAM_BOT_TOKEN","TELEGRAM_CHAT_ID","TEST_EMAIL","TEST_UUID"],singleModule:true,module:"staging_identity_worker.mjs"},budget:{utcDay:"2026-11-28",sharedLedgerVerified:true,reservationVerified:true,remaining:18},active:base,latest:base,traffic:100,maintenanceExclusive:true,previousAttemptUnresolved:false,bundleVerified:true,currentBlob:"old",routeFingerprint:"synthetic-only",verifiedRollback:prev,rollbackConfigVerified:true});
 const req=()=>({worker:core.WORKER,operation:"DEPLOY_PINNED",role:"OPERATOR",actor:"mirkoworz",environment:"remura-v40-operator",approved:true,runAttempt:1,dispatch:"MANUAL",authorizedOperation:"DEPLOY_PINNED",expectedActive:base,bundle:core.BUNDLE,draftBlob:core.DRAFT});
 const post=s=>({...s,active:next,latest:next,currentBlob:core.BUNDLE});
 const tests=[];
 function t(name,fn){let pass=false;try{pass=fn()===true}catch{}tests.push({name,pass});}
 function deny(name,mut,reason){t(name,()=>{let s=fresh(),r=req();mut(s,r);let a=core.plan(r,s,now);return !a.ok&&a.reason===reason&&a.live===false})}
 t("valid plan only",()=>core.plan(req(),fresh(),now).ok&&core.plan(req(),fresh(),now).live===false);
 t("monitor projection",()=>{let s=fresh();s.config.token="NOT_A_REAL_TOKEN";return !JSON.stringify(core.monitor(s,now)).includes("NOT_A_REAL_TOKEN")});
 deny("other worker",(s,r)=>r.worker="production","TARGET_DENIED");
 deny("arbitrary operation",(s,r)=>r.operation="DELETE","OPERATION_DENIED");
 deny("monitor cannot deploy",(s,r)=>r.role="MONITOR","AUTHORIZATION_DENIED");
 deny("wrong actor",(s,r)=>r.actor="other","AUTHORIZATION_DENIED");
 deny("wrong environment",(s,r)=>r.environment="public","AUTHORIZATION_DENIED");
 deny("approval required",(s,r)=>r.approved=false,"AUTHORIZATION_DENIED");
 deny("no rerun",(s,r)=>r.runAttempt=2,"AUTHORIZATION_DENIED");
 deny("no automatic dispatch",(s,r)=>r.dispatch="PUSH","AUTHORIZATION_DENIED");
 deny("no cross authorization",(s,r)=>r.authorizedOperation="ROLLBACK_READONLY","AUTHORIZATION_DENIED");
 deny("stale state",s=>s.observedAt="2026-11-28T21:42:59Z","STATE_STALE");
 deny("future state",s=>s.observedAt="2026-11-28T21:45:01Z","STATE_STALE");
 deny("shared ledger mandatory",s=>s.budget.sharedLedgerVerified=false,"BUDGET_DENIED");
 deny("reservation mandatory",s=>s.budget.reservationVerified=false,"BUDGET_DENIED");
 deny("budget cap",s=>s.budget.remaining=17,"BUDGET_DENIED");
 deny("UTC budget reset not assumed",s=>s.budget.utcDay="2026-11-27","BUDGET_DENIED");
 deny("unknown free plan",s=>s.quota.plan="UNKNOWN","QUOTA_DENIED");
 deny("old quota",s=>s.quota.at="2026-11-28T21:14:59Z","QUOTA_DENIED");
 deny("quota threshold exactly 80%",s=>s.quota.usage.d1Write.used=80000,"QUOTA_DENIED");
 deny("missing quota",s=>delete s.quota.usage.d1Read,"QUOTA_DENIED");
 deny("limit mismatch",s=>s.quota.usage.d1Read.limit=99999999,"QUOTA_DENIED");
 deny("negative quota",s=>s.quota.usage.d1Read.used=-1,"QUOTA_DENIED");
 deny("write OFF",s=>s.stop.write=1,"STOP_DENIED");
 deny("Telegram OFF",s=>s.stop.telegram=1,"STOP_DENIED");
 deny("recovery OFF",s=>s.stop.recovery=1,"STOP_DENIED");
 deny("identity count",s=>s.stop.contributors=2,"STOP_DENIED");
 deny("unresolved legacy",s=>s.stop.unresolved=1,"STOP_DENIED");
 deny("missing history",s=>delete s.stop.history,"STOP_DENIED");
 deny("wrong D1",s=>s.config.database="other","CONFIG_DENIED");
 deny("no preview exposure",s=>s.config.previewDisabled=false,"CONFIG_DENIED");
 deny("access not verified",s=>s.config.accessVerified=false,"CONFIG_DENIED");
 deny("synthetic flag rejected",s=>s.config.vars.REMURA_V3019_LAB_MODE="SYNTHETIC_ONLY","CONFIG_DENIED");
 deny("real Telegram flag rejected",s=>s.config.vars.REMURA_V3019_REAL_TELEGRAM="EXPLICITLY_AUTHORIZED","CONFIG_DENIED");
 deny("missing secret",s=>s.config.secretNames.pop(),"CONFIG_DENIED");
 deny("multiple modules",s=>s.config.singleModule=false,"CONFIG_DENIED");
 deny("traffic split",s=>s.traffic=50,"BASELINE_DENIED");
 deny("unexpected latest",s=>s.latest=next,"BASELINE_DENIED");
 deny("wrong active ID",(s,r)=>r.expectedActive=next,"BASELINE_DENIED");
 deny("concurrent maintenance",s=>s.maintenanceExclusive=false,"CONCURRENCY_DENIED");
 deny("unresolved previous attempt",s=>s.previousAttemptUnresolved=true,"CONCURRENCY_DENIED");
 deny("wrong bundle",(s,r)=>r.bundle="wrong","BUNDLE_DENIED");
 deny("wrong draft",(s,r)=>r.draftBlob="wrong","BUNDLE_DENIED");
 deny("already deployed",s=>s.currentBlob=core.BUNDLE,"BUNDLE_DENIED");
 t("simulation success",()=>{let s=fresh();return core.simulate(req(),s,post(s),now).result==="SIMULATED_PASS"});
 t("timeout no retry",()=>{let a=core.simulate(req(),fresh(),null,now,"TIMEOUT");return a.result==="UNKNOWN_STOP_NO_RETRY"&&a.simulatedWrites===1});
 t("postcheck history change",()=>{let s=fresh(),a=post(s);a.stop={...a.stop,history:18};return core.simulate(req(),s,a,now).result==="POSTCHECK_STOP_NO_RETRY"});
 t("postcheck route change",()=>{let s=fresh(),a=post(s);a.routeFingerprint="changed";return core.simulate(req(),s,a,now).result==="POSTCHECK_STOP_NO_RETRY"});
 t("postcheck secret change",()=>{let s=fresh(),a=post(s);a.config={...a.config,secretNames:[]};return core.simulate(req(),s,a,now).result==="POSTCHECK_STOP_NO_RETRY"});
 t("denied operation zero simulated writes",()=>{let r=req();r.role="MONITOR";return core.simulate(r,fresh(),null,now).simulatedWrites===0});
 function rollback(){let s=fresh(),r=req();s.active=next;s.latest=next;s.currentBlob=core.BUNDLE;r.operation=r.authorizedOperation="ROLLBACK_READONLY";r.expectedActive=next;r.rollbackTarget=prev;r.force=false;return [s,r]}
 t("rollback explicitly approved",()=>{let [s,r]=rollback();return core.plan(r,s,now).ok});
 t("rollback force forbidden",()=>{let [s,r]=rollback();r.force=true;return core.plan(r,s,now).reason==="ROLLBACK_DENIED"});
 t("rollback wrong target",()=>{let [s,r]=rollback();r.rollbackTarget=base;return core.plan(r,s,now).reason==="ROLLBACK_DENIED"});
 t("rollback no config evidence",()=>{let [s,r]=rollback();s.rollbackConfigVerified=false;return core.plan(r,s,now).reason==="ROLLBACK_DENIED"});
 t("rollback simulation",()=>{let [s,r]=rollback();return core.simulate(r,s,{...s,active:prev,latest:prev},now).result==="SIMULATED_PASS"});
 return {total:tests.length,passed:tests.filter(x=>x.pass).length,failed:tests.filter(x=>!x.pass).map(x=>x.name),tests};
}
export {controlCenter,runTests};
const result=runTests(controlCenter());
console.log(JSON.stringify(result,null,2));
if(result.failed.length)process.exitCode=1;
