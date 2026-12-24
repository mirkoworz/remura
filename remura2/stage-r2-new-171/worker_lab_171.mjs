// R2-NEW.171 LAB ONLY runtime harness. No real ingress or production deployment.
import {makeCandidateRouter} from "../stage-r2-new-170/candidate_router_170.mjs";
import {hash} from "../stage-r2-new-159/codec_edge_validator_159.mjs";
const LO=1798106400000,HI=LO+3600000,CLOSE=LO+300000,OBS=CLOSE+65000;
const O="/v3/canary/codec1/xag",D="/v3/canary/delayed/xag",BASE="https://synthetic.invalid";
const A=["a","b","c","d","e"].map(x=>x.repeat(64)),enc=new TextEncoder();
const need=(v,msg)=>{if(!v)throw Error(msg);};
const metric=m=>m&&["rows_read","rows_written","changes"].every(k=>Number.isSafeInteger(m[k])&&m[k]>=0);
const rows=Array.from({length:5},(_,i)=>[CLOSE-300000+i*60000,CLOSE-240000+i*60000,1,1,1,1,1]);
function original(){
  return JSON.stringify({schema:"remura.tv.flow.science.v3.codec1",
    snapshot:{version:"1.0.0-rc3.5",schema:"remura.tv.flow.science.snapshot.v3",source:"TRADINGVIEW_INTRABAR_ESTIMATE",indicator:"REMURA_ALL_IN_ONE_PREMIUM",confirmed:true,realtime:true,event_type:"BAR_EVENT",timeframe:"5",symbol:"OANDA:XAGUSD",feed:"OANDA",bar_close_ms:CLOSE,bar_open_ms:CLOSE-300000,sent_clock_ms:CLOSE+1000,profile:"profile-1",event_id:"OANDA:XAGUSD|regular|5|"+CLOSE+"|profile-1|1.0.0-rc3.5",ohlc:{open:1,high:1,low:1,close:1,prev_close:1,atr14:null},footprint:{},levels:{},level_scores:{},level_origin_ms:{},events:{},quality:{}},
    configuration:{symbol:"OANDA:XAGUSD",timeframe:"5",indicator_version:"1.0.0-rc3.5",profile:"profile-1",lower_tf:"1",telemetry_enabled:true,telemetry_heartbeat:true},
    cvd:{model:"D08_SEGMENT_MULTIMARKET_RC3.4"},clock:{bar_duration_ms:300000,chart_session:"regular"},
    chart:{ticker_standard:"OANDA:XAGUSD",instrument_type:"forex",futures_continuous:false,futures_roll_history_verified:false},
    delta_qa:{science_eligible:false,m1_count:5},level_state:{},cvd_quality:{},vwap_configuration:{},vwap_day:{},vwap_week:{},
    m1:{status:"COMPLETE_ARRAY",columns:["open_ms","close_ms","open","high","low","close","volume"],rows},
    footprint_bounds:{},footprint_detail:{status:"COMPLETE_ARRAY",total_rows:2,sent_rows:2,columns:["price_low","price_high","buy","sell","delta","total","buy_imbalance","sell_imbalance"],rows:{encoding:"stream-dict-prefix-v1",rows:"!1,!2,!3,!4,!-1,!7,1;1,!5,2,3,4,5,2"}}});
}
function delayed(lane){
  const shift=lane==="154B",x={schema:shift?"remura.qa.m5shift.reconcile.v1":"remura.qa.m1.reconcile.v1",symbol:"OANDA:XAGUSD",session:"regular",bar_open_ms:CLOSE-300000,bar_close_ms:CLOSE,observed_ms:OBS,mintick:0.00001,contiguous:true,m1:rows};
  x[shift?"m5_previous_chart":"m5"]=[1,1,1,1,5];
  x[shift?"first_next_m1_ms":"capture_close_ms"]=shift?CLOSE:CLOSE+60000;
  return JSON.stringify(x);
}
function instrument(db){
  const trace=[];
  return {trace,binding:{prepare(sql){const stmt=db.prepare(sql);return {bind(...args){const bound=stmt.bind(...args);const traced=async(method)=>{const r=await bound[method]();need(r?.success===true&&metric(r.meta),"worker_binding_metadata");
      trace.push({op:sql.startsWith("UPDATE combined170_budget SET observed_")?"meter":sql.startsWith("UPDATE combined170_budget SET halted")?"halt":sql.startsWith("UPDATE combined170_budget")?"reserve":sql.startsWith("INSERT")?"insert":sql.startsWith("SELECT")?"select":sql.startsWith("UPDATE")?"ack":"other",read:r.meta.rows_read,write:r.meta.rows_written,changes:r.meta.changes});return r;};return {run:()=>traced("run"),all:()=>traced("all")};}};}}};
}
function envFor(binding){return {COMBINED170_SPOOL:binding,CODEC1_MODE:"XAG_RC35_CANARY_159",CODEC1_FROM_MS:String(LO),CODEC1_UNTIL_MS:String(HI),CODEC1_INGEST_TOKEN:A[0],CODEC1_PULL_TOKEN:A[1],DELAYED168_MODE:"XAG_DELAYED_CANARY_168",DELAYED168_FROM_MS:String(LO),DELAYED168_UNTIL_MS:String(HI),DELAYED168_SHIFT_TOKEN:A[2],DELAYED168_M1_TOKEN:A[3],DELAYED168_PULL_TOKEN:A[4]};}
const ing=(lane,body,token)=>new Request(BASE+(lane==="original"?O+"/ingest/"+(token??A[0]):D+"/ingest/"+lane+"/"+(token??(lane==="154B"?A[2]:A[3]))),{method:"POST",headers:{"CF-Connecting-IP":"52.89.214.238","Content-Type":"application/json"},body});
const get=(lane,token)=>new Request(BASE+(lane==="original"?O:D)+"/pull",{headers:{Authorization:"Bearer "+(token??(lane==="original"?A[1]:A[4]))}});
const ack=(lane,sha)=>new Request(BASE+(lane==="original"?O:D)+"/ack",{method:"POST",headers:{Authorization:"Bearer "+(lane==="original"?A[1]:A[4]),"Content-Type":"application/json"},body:JSON.stringify({sha})});
const sum=trace=>trace.reduce((a,x)=>({read:a.read+x.read,write:a.write+x.write,statements:a.statements+1}),{read:0,write:0,statements:0});
const json=(status,body)=>new Response(JSON.stringify(body),{status,headers:{"Content-Type":"application/json","Cache-Control":"no-store"}});
async function equalSecret(a,b){
  if(typeof a!=="string"||typeof b!=="string"||!/^[a-f0-9]{64}$/.test(a)||!/^[a-f0-9]{64}$/.test(b))return false;
  const x=await hash(enc.encode(a)),y=await hash(enc.encode(b));let diff=0;for(let i=0;i<64;i++)diff|=x.charCodeAt(i)^y.charCodeAt(i);return diff===0;
}
async function phase(db,n){
  const {binding,trace}=instrument(db),env=envFor(binding),H=makeCandidateRouter(()=>CLOSE+70000);
  const a=original(),b=delayed("154B"),c=delayed("152"),shas=await Promise.all([a,b,c].map(x=>hash(enc.encode(x))));
  const row=await hash(enc.encode("[[1,2,3,4,-1,7,true,false],[2,5,3,4,-1,7,false,true]]"));
  let results=[];
  const request=async(label,req,status,check,override=env)=>{
    const from=trace.length,r=await H(req,override),body=await r.json();need(r.status===status,label+"_status_"+r.status);
    if(check)need(check(body),label+"_body");
    const tr=trace.slice(from);results.push({label,status,meta:sum(tr),trace:tr});
    return body;
  };
  if(n===1){
    await request("internal_wrong_token",get("original",A[4]),401,x=>x.status==="unauthorized");
    need(trace.length===0,"unauthorized_meter");
    await request("mismatched_window",get("original"),503,x=>x.status==="unified_scope_or_token_config",{...env,DELAYED168_FROM_MS:String(LO+1)});
    need(trace.length===0,"config_meter");
    await request("original_stream_ingest",ing("original",a),201,x=>x.sha===shas[0]);
    await request("original_duplicate",ing("original",a),200,x=>x.sha===shas[0]);
    await request("delayed_shift_ingest",ing("154B",b),201,x=>x.sha===shas[1]);
    await request("delayed_independent_ingest",ing("152",c),201,x=>x.sha===shas[2]);
    await request("original_pull_exact",get("original"),200,x=>x.mode==="XAG_RC35_CANARY_159"&&x.packets.length===1&&x.packets[0].body===a&&x.packets[0].sha===shas[0]&&x.packets[0].row_sha===row&&x.packets[0].raw_bytes===enc.encode(a).length&&x.packets[0].received_ms===CLOSE+70000);
    await request("delayed_pull_exact_FIFO",get("delayed"),200,x=>x.mode==="XAG_DELAYED_CANARY_168"&&x.packets.length===2&&x.packets.every((p,i)=>p.body===[b,c][i]&&p.sha===shas[i+1]&&p.received_ms===CLOSE+70000&&p.lane===["154B","152"][i]));
  }else if(n===2){
    await request("original_logical_ack",ack("original",[shas[0]]),200,x=>x.deleted===1);
    await request("delayed_logical_ack",ack("delayed",shas.slice(1)),200,x=>x.deleted===2);
    await request("original_retry_ack",ack("original",[shas[0]]),200,x=>x.deleted===0);
    await request("original_duplicate_after_ack",ing("original",a),200,x=>x.sha===shas[0]);
    await request("delayed_duplicate_after_ack",ing("154B",b),200,x=>x.sha===shas[1]);
    await request("original_empty_after_ack",get("original"),200,x=>x.packets.length===0);
    await request("delayed_empty_after_ack",get("delayed"),200,x=>x.packets.length===0);
  }else{
    // Native LAB-only test fixture: simulate abandoned reservations at combined pull cap.
    const before=await db.prepare("SELECT * FROM combined170_budget WHERE slot=1 AND lo=? AND hi=?").bind(LO,HI).all();
    need(before.success&&metric(before.meta)&&before.results.length===1,"budget_before");const m=before.results[0];
    const rawO=await db.prepare("SELECT sha,body,raw_bytes,row_sha,received_ms,acked FROM original170_packets ORDER BY id").all();
    const rawD=await db.prepare("SELECT sha,body,raw_bytes,lane,received_ms,acked FROM delayed170_packets ORDER BY id").all();
    need(rawO.success&&rawD.success&&metric(rawO.meta)&&metric(rawD.meta),"raw_read");
    need(rawO.results.length===1&&rawO.results[0].body===a&&rawO.results[0].sha===shas[0]&&rawO.results[0].row_sha===row&&rawO.results[0].acked===1&&rawO.results[0].received_ms===CLOSE+70000,"raw_original_after_ack");
    need(rawD.results.length===2&&rawD.results.every((x,i)=>x.body===[b,c][i]&&x.sha===shas[i+1]&&x.acked===1&&x.received_ms===CLOSE+70000),"raw_delayed_after_ack");
    need(m.original_ing===3&&m.delayed_ing===3&&m.original_pull===2&&m.delayed_pull===2&&m.original_ack===2&&m.delayed_ack===1&&m.finished===13&&m.halted===0,"meter_counts");
    results.push({label:"raw_retained_exact_and_meter_counts",status:200,raw_original:rawO.results.length,raw_delayed:rawD.results.length,budget:m});
    const add=120-m.original_pull-m.delayed_pull;
    const seed=await db.prepare("UPDATE combined170_budget SET original_pull=60,delayed_pull=60,reserve_read=reserve_read+?,reserve_write=reserve_write+? WHERE slot=1 AND lo=? AND hi=? AND original_pull=? AND delayed_pull=? AND halted=0").bind(add*48,add*4,LO,HI,m.original_pull,m.delayed_pull).run();
    need(seed.success&&metric(seed.meta)&&seed.meta.changes===1,"synthetic_cap_seed");
    await request("both_lanes_share_exhausted_pull_original",get("original"),409,x=>x.status==="window_budget_or_halt");
    await request("both_lanes_share_exhausted_pull_delayed",get("delayed"),409,x=>x.status==="window_budget_or_halt");
    const halt=await db.prepare("UPDATE combined170_budget SET halted=1 WHERE slot=1 AND lo=? AND hi=? AND halted=0").bind(LO,HI).run();
    need(halt.success&&metric(halt.meta)&&halt.meta.changes===1,"synthetic_stop_seed");
    await request("halt_blocks_ack_without_delete",ack("original",[shas[0]]),409,x=>x.status==="window_budget_or_halt");
    const post=await db.prepare("SELECT original_pull,delayed_pull,halted,finished FROM combined170_budget WHERE slot=1").all();
    need(post.success&&post.results.length===1&&post.results[0].original_pull+post.results[0].delayed_pull===120&&post.results[0].halted===1&&post.results[0].finished===13,"post_limit_state");
    results.push({label:"limit_and_stop_persistent",status:200,budget:post.results[0]});
  }
  return {phase:n,passed:results.length,results,actual_binding:sum(trace),synthetic_only:true};
}
export default {async fetch(request,env){
  const p=new URL(request.url),m=/^\/__lab\/phase\/([123])$/.exec(p.pathname);
  if(!m||p.search||request.method!=="POST")return json(404,{status:"not_found"});
  if(env.LAB171_MODE!=="SYNTHETIC_LAB_ONLY"||!env.COMBINED170_SPOOL)return json(503,{status:"lab_not_configured"});
  const auth=request.headers.get("Authorization");
  if(!auth?.startsWith("Bearer ")||!await equalSecret(auth.slice(7),env.LAB171_RUN_TOKEN))return json(401,{status:"unauthorized"});
  const now=Date.now(),expiry=Number(env.LAB171_EXPIRES_MS);
  if(!Number.isSafeInteger(expiry)||now>=expiry)return json(403,{status:"expired"});
  const db=env.COMBINED170_SPOOL,n=Number(m[1]);
  try{
    const claim=await db.prepare("UPDATE lab171_run SET phase=phase+1 WHERE slot=1 AND phase=? AND expires_ms=? AND expires_ms>?").bind(n-1,expiry,now).run();
    if(!claim?.success||!metric(claim.meta))return json(503,{status:"claim_metadata"});
    if(claim.meta.changes!==1)return json(409,{status:"phase_claimed_or_expired"});
    return json(200,await phase(db,n));
  }catch(e){return json(503,{status:"lab_test_failed",reason:String(e?.message??"unknown").slice(0,100),phase:n});}
}};
