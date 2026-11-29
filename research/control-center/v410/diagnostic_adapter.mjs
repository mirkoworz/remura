// V41.0 offline diagnostic adapter; trusted caller must acquire directly from SentinelX.
function oracleReport(envelope,now){
 const reasons=[], d=envelope?.bridge?.data,q=d?.quota, caps={graphql:48,quota_get:12,collector_get:300,select:300};
 const isint=x=>Number.isSafeInteger(x)&&x>=0;
 const gen=Date.parse(envelope?.generated_at),snap=Date.parse(d?.snapshot_at),valid=Date.parse(d?.valid_until);
 if(envelope?.schema!=="remura.v409.diagnostic.v1"||envelope?.live_authorized!==false||envelope?.bridge?.status!=="PROJECTION_OK"||d?.schema!=="remura.v392.owner.view.v1")reasons.push("SCHEMA");
 if(!Number.isFinite(now)||!Number.isFinite(gen)||now<gen||now-gen>300000)reasons.push("DIAGNOSTIC_STALE");
 if(!Number.isFinite(snap)||!Number.isFinite(valid)||!Number.isFinite(gen)||snap>gen||now-snap>1800000||valid<=now||d?.snapshot_accepted!==true||!isint(d?.age_seconds)||Math.abs(d.age_seconds-(gen-snap)/1000)>5)reasons.push("SNAPSHOT_STALE_OR_INVALID");
 const day=Number.isFinite(now)?new Date(now).toISOString().slice(0,10):null;
 if(q?.budget_day_current!==true||q?.snapshot_utc_day!==day||!Number.isFinite(snap)||new Date(snap).toISOString().slice(0,10)!==day)reasons.push("UTC_DAY");
 const counters={};
 for(const [k,cap] of Object.entries(caps)){const x=q?.http_budget?.[k];counters[k]={used:isint(x?.used)?x.used:null,limit:cap};if(!isint(x?.used)||x?.limit!==cap||x.used>=cap)reasons.push("COUNTER_"+k);}
 if(q?.attestation_valid!==true)reasons.push("FREE_ATTESTATION");
 if(q?.sample_usable_at_snapshot!==true)reasons.push("QUOTE_UNUSABLE");
 if(q?.recovery_consumed_at_snapshot!==false)reasons.push("RECOVERY_CONSUMED_OR_UNKNOWN");
 if(q?.billing_zero_guaranteed!==true)reasons.push("BILLING_UNVERIFIED");
 if(envelope?.evidence?.stop?.present!==false||d?.services?.collector?.local_stop_or_inflight_now!==false||d?.services?.quote?.local_stop_or_inflight_now!==false)reasons.push("STOP_OR_INFLIGHT");
 const capsStorage={custody:268435456,science:268435456,multifactor:134217728,radar:33554432,evidence:16777216};
 for(const [k,cap] of Object.entries(capsStorage)){const x=d?.storage?.archives?.[k];if(!isint(x?.bytes)||!isint(x?.sidecar_bytes)||x?.cap!==cap||x.bytes+x.sidecar_bytes>=cap*.8)reasons.push("STORAGE_"+k);}
 if(d?.atomic_across_sources!==true)reasons.push("NONATOMIC_SOURCES");
 return {status:reasons.length?"STOP":"DIAGNOSTIC_ONLY",reasons,counters,live_authorized:false,real_reserved:0};
}
function releasePlan(oracle,cloudflare,bundleBlob){
 const blockers=["SHARED_LEDGER_NOT_CONNECTED","D1_ROW_BOUND_UNVERIFIED","ENVIRONMENT_AND_OWNER_APPROVAL_REQUIRED","FULL_METADATA_PREFLIGHT_NOT_EXECUTED","NO_LIVE_OPERATOR_ADMISSION"];
 if(oracle?.status!=="DIAGNOSTIC_ONLY")blockers.push("ORACLE_STOP");
 if(cloudflare?.metrics_status!=="BELOW_80_FRESH_ESTIMATE_ONLY")blockers.push("CLOUDFLARE_BUDGET_STOP");
 if(bundleBlob!=="dcdad60606fcfd881dec9746666f7013eec1a12c")blockers.push("BUNDLE_PIN");
 return {version:"V41.0",target:"remura-contributors-staging",decision:"STOP",monitor:{read_requests:3,graphql:0},operator:{preflight_reads:7,mutations_planned:1,postflight_reads:7,real_calls_reserved:0},blockers,live_authorized:false};
}
export {oracleReport,releasePlan};
