// Isolated candidate router ONLY. Not exported as a deployed Worker.
import {makeHandler as original} from "./original_edge_170.mjs";
import {makeHandler as delayed,PATH} from "./delayed_edge_170.mjs";
import {hex64} from "../stage-r2-new-168/delayed_validator_168.mjs";
const reply=(status,message)=>new Response(JSON.stringify({status:message}),{status,headers:{
  "Content-Type":"application/json","Cache-Control":"no-store"}});
export function makeCandidateRouter(now=()=>Date.now()){
  const a=original(now),b=delayed(now),p="/v3/canary/codec1/xag";
  return (request,env)=>{
    const path=new URL(request.url).pathname;
    const isOriginal=path===p+"/pull"||path===p+"/ack"||path.startsWith(p+"/ingest/");
    const isDelayed=path===PATH+"/pull"||path===PATH+"/ack"||path.startsWith(PATH+"/ingest/");
    if(!isOriginal&&!isDelayed)return reply(404,"not_found");
    const tokens=[env.CODEC1_INGEST_TOKEN,env.CODEC1_PULL_TOKEN,env.DELAYED168_SHIFT_TOKEN,env.DELAYED168_M1_TOKEN,env.DELAYED168_PULL_TOKEN];
    if(!env.COMBINED170_SPOOL||!tokens.every(hex64)||new Set(tokens).size!==5||
       env.CODEC1_FROM_MS!==env.DELAYED168_FROM_MS||env.CODEC1_UNTIL_MS!==env.DELAYED168_UNTIL_MS)
      return reply(503,"unified_scope_or_token_config");
    return isOriginal?a(request,env):b(request,env);
  };
}
