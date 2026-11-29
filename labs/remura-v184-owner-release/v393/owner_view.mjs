// REMURA V39.3 / V41.0 OWNER view candidate only.
function ownerView(envelope,now){
 const unknown=()=>({version:"V39.3 LAB",status:"UNAVAILABLE",snapshotAt:null,ageSeconds:null,observations:null,outcomeRows:null,horizons:[],sources:[],cot:null,prospectiveAdmitted:null,edgeEstablished:null});
 const d=envelope?.bridge?.data;
 if(envelope?.schema!=="remura.v409.diagnostic.v1"||envelope.live_authorized!==false||envelope?.bridge?.status!=="PROJECTION_OK"||d?.schema!=="remura.v392.owner.view.v1"||!Number.isFinite(now))return unknown();
 const stamp=Date.parse(d.snapshot_at),valid=Date.parse(d.valid_until),generated=Date.parse(envelope.generated_at);
 if(!Number.isFinite(stamp)||!Number.isFinite(valid)||!Number.isFinite(generated)||stamp>generated||generated>now||valid<=stamp)return unknown();
 const integer=v=>Number.isSafeInteger(v)&&v>=0?v:null;
 const bool=v=>typeof v==="boolean"?v:null;
 const age=Math.floor((now-stamp)/1000),accepted=d.snapshot_accepted===true&&now<=valid&&now-generated<=300000;
 const status=accepted?"SNAPSHOT_AVAILABLE_NOT_LIVE":"STALE";
 const sources=["custody","science","radar","guardian","statistics","cot_capture","quote"].map(name=>{const x=integer(d.freshness?.[name]);return {name,ageSeconds:x===null?null:x+age,state:x===null?"UNKNOWN":"AGE_ONLY_NOT_CERTIFIED"}});
 const horizons=["1","4","24"].map(hours=>{const x=d.statistics?.horizons?.[hours];return {hours:Number(hours),complete:integer(x?.complete),nonoverlapComplete:integer(x?.nonoverlap_complete),missingAllCosts:integer(x?.missing_all_costs)}});
 return {version:"V39.3 LAB",status,snapshotAt:new Date(stamp).toISOString(),ageSeconds:age,observations:integer(d.statistics?.observations),outcomeRows:integer(d.statistics?.outcome_rows),horizons,sources,cot:{factors:integer(d.cot?.factors),crosses:integer(d.cot?.crosses),liveOrderFlow:bool(d.cot?.live_order_flow)},prospectiveAdmitted:bool(d.prospective_admitted),edgeEstablished:bool(d.edge_established)};
}
function renderOwnerView(root,view){
 // Candidate only: never read local archives, never fetch a diagnostic socket.
 // Only feed a future authenticated, whitelisted server response.
 const doc=root.ownerDocument;
 const el=(tag,text)=>{const n=doc.createElement(tag);n.textContent=text;return n};
 const value=x=>x===null||x===undefined?"Non disponibile":String(x);
 root.replaceChildren();
 root.append(el("h2",view.version+" — Intelligence Hub"));
 root.append(el("p","Snapshot: "+value(view.snapshotAt)+" | "+view.status));
 root.append(el("p","Osservazioni: "+value(view.observations)+" · Righe esiti: "+value(view.outcomeRows)));
 root.append(el("p","Vantaggio statistico: "+(view.edgeEstablished===false?"Non certificato":view.edgeEstablished===true?"Segnalato dal report, da verificare":"Non disponibile")));
 for(const x of view.horizons)root.append(el("p",x.hours+"h — completi: "+value(x.complete)+" · non sovrapposti: "+value(x.nonoverlapComplete)+" · mancanti per tutti i costi: "+value(x.missingAllCosts)));
 for(const x of view.sources)root.append(el("p",x.name+" — età in secondi: "+value(x.ageSeconds)+" · "+x.state));
}
export {ownerView,renderOwnerView};
