// R2-NEW.172 — staged integration; never enable candidate routes by default.
// Production is the exact archived Worker v15 module, not the latest uploaded v18.
import production, {cohort,cohortAllowed} from "../tradingview_science_v3_watchlist_131.mjs";
import {makeCandidateRouter} from "../stage-r2-new-170/candidate_router_170.mjs";
import {hex64,validWindow,GRACE} from "../stage-r2-new-168/delayed_validator_168.mjs";
export {cohort,cohortAllowed};
const original="/v3/canary/codec1/xag",delayed="/v3/canary/delayed/xag";
const candidate=makeCandidateRouter();
const reserved=(p,prefix)=>p===prefix||p.startsWith(prefix+"/");
const reply=(status,message)=>new Response(JSON.stringify({status:message}),{
  status,headers:{"Content-Type":"application/json","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}
});
function safeScope(env){
  const tokens=[env.INGEST_TOKEN,env.PULL_TOKEN,env.CODEC1_INGEST_TOKEN,
    env.CODEC1_PULL_TOKEN,env.DELAYED168_SHIFT_TOKEN,env.DELAYED168_M1_TOKEN,env.DELAYED168_PULL_TOKEN];
  if(!tokens.every(hex64)||new Set(tokens).size!==tokens.length||
     !cohort(env.MODE)||env.PILOT_SYMBOL!=="FX:EURUSD"||!env.SPOOL||!env.COMBINED170_SPOOL||
     env.CANARY_FROM_MS!==undefined||env.CANARY_UNTIL_MS!==undefined||
     env.CODEC1_MODE!=="XAG_RC35_CANARY_159"||env.DELAYED168_MODE!=="XAG_DELAYED_CANARY_168")return false;
  const from=env.CODEC1_FROM_MS,until=env.CODEC1_UNTIL_MS;
  if(typeof from!=="string"||typeof until!=="string"||!/^\d{13}$/.test(from)||!/^\d{13}$/.test(until)||
     from!==env.DELAYED168_FROM_MS||until!==env.DELAYED168_UNTIL_MS)return false;
  const lo=Number(from),hi=Number(until),day=86400000;
  // Same UTC quota day including the full drain grace, matching the .170 controller.
  return validWindow(lo,hi)&&Math.floor(lo/day)===Math.floor((hi+GRACE-1)/day);
}
export default {async fetch(request,env){
  const path=new URL(request.url).pathname;
  // Deliberately do not read any candidate binding/configuration on the production path.
  if(!reserved(path,original)&&!reserved(path,delayed))return production.fetch(request,env);
  if(env.R2_COMBINED_CANARY_ENABLED!=="1")return reply(404,"not_found");
  if(!safeScope(env))return reply(503,"candidate_not_configured");
  return candidate(request,env);
}};
