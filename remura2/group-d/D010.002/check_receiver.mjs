// New cross-version contract check only, no endpoints, credentials or market data.
// Argument is directory of the pinned .159 modules.
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const root=resolve(process.argv[2]??'');
const pins={
"codec_edge_validator_159.mjs":"6b31a02e7f273c30ba0e42e036f912e9a8858eb8f8842503366a5b71bb3be6ac",
"cohort_159.mjs":"6e4b777dc3b67637416d4bbece5c853abef70247511a6581544b780c97eb5f41",
"footprint_decoder_156.mjs":"f3da9ab1ed53536715cf14bda688dd13da706cff5cf69def18ff1f5a5ea43df5",
"strict_json_159.mjs":"bb654092df4de09e51a0dcdb10eb44252cea19a73721cc089ef4970aa8e2f921"};
for(const [f,h] of Object.entries(pins))assert.equal(createHash("sha256").update(readFileSync(resolve(root,f))).digest("hex"),h);
const {checkWire,VERSION,SCHEMA}=await import(pathToFileURL(resolve(root,"codec_edge_validator_159.mjs")));
assert.equal(VERSION,"1.0.0-rc3.5");
const symbol="OANDA:XAGUSD",t=1800000000000,profile="profile-1";
const event=v=>[symbol,"regular","5",t,profile,v].join("|");
function body(v,error=false){
  if(error)return {schema:SCHEMA+".error",reason:"CORE_SIZE_LIMIT",symbol,event_id:event(v),bar_close_ms:t};
  const s={schema:"remura.tv.flow.science.snapshot.v3",source:"TRADINGVIEW_INTRABAR_ESTIMATE",indicator:"REMURA_ALL_IN_ONE_PREMIUM",version:v,
    confirmed:true,realtime:true,event_type:"HEARTBEAT",timeframe:"5",symbol,feed:"OANDA",bar_open_ms:t-300000,bar_close_ms:t,sent_clock_ms:t+5,event_id:event(v),profile,
    ohlc:{open:1,high:2,low:1,close:2,prev_close:1,atr14:1},footprint:{},levels:{},level_scores:{},level_origin_ms:{},events:{},quality:{}};
  return {schema:SCHEMA,snapshot:s,configuration:{symbol,timeframe:"5",indicator_version:v,profile,lower_tf:"1",telemetry_enabled:true,telemetry_heartbeat:true},
    cvd:{model:"D08_SEGMENT_MULTIMARKET_RC3.4"},clock:{bar_duration_ms:300000,chart_session:"regular"},
    chart:{ticker_standard:symbol,instrument_type:"forex",futures_continuous:false,futures_roll_history_verified:false},
    delta_qa:{science_eligible:false,m1_count:0},level_state:{},cvd_quality:{},vwap_configuration:{},
    vwap_day:{z_close:null,zone:"N/D"},vwap_week:{z_close:null,zone:"N/D"},m1:{status:"EMPTY",columns:["open_ms","close_ms","open","high","low","close","volume"],rows:[]},footprint_bounds:{},
    footprint_detail:{status:"UNAVAILABLE",total_rows:0,sent_rows:0,columns:["price_low","price_high","buy","sell","delta","total","buy_imbalance","sell_imbalance"],rows:null}};
}
const enc=new TextEncoder();
for(const error of [false,true]){
  const raw=v=>enc.encode(JSON.stringify(body(v,error)));
  const ok=await checkWire(raw("1.0.0-rc3.5"));
  assert.equal(ok.event,event("1.0.0-rc3.5"));
  await assert.rejects(checkWire(raw("1.0.0-rc3.6")),/contract/);
  console.log(error?"CORE_SIZE_LIMIT":"Envelope shape","RC3.5 accepted; RC3.6 rejected as expected.");
}
console.log("2 paired synthetic cases. No receiver change or HTTP call.");
