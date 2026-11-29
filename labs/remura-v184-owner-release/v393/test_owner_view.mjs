import {ownerView,renderOwnerView} from './owner_view.mjs';
function suite(){
 let n=0;const check=(name,ok)=>{if(!ok)throw Error(name);n++};
 const now=Date.parse("2026-11-29T10:10:00Z");
 const f=()=>({schema:"remura.v409.diagnostic.v1",live_authorized:false,generated_at:"2026-11-29T10:09:59Z",bridge:{status:"PROJECTION_OK",data:{schema:"remura.v392.owner.view.v1",snapshot_at:"2026-11-29T10:00:00Z",valid_until:"2026-11-29T12:00:00Z",snapshot_accepted:true,statistics:{observations:3,outcome_rows:0,horizons:{"1":{complete:2,nonoverlap_complete:1,missing_all_costs:1}}},freshness:{science:120,quote:null},cot:{factors:7,crosses:28,live_order_flow:false},prospective_admitted:false,edge_established:false,private:"NEVER_RETURN"}}});
 let x=ownerView(f(),now);check("available",x.status==="SNAPSHOT_AVAILABLE_NOT_LIVE");check("zero preserved",x.outcomeRows===0);check("null preserved",x.sources.find(x=>x.name==="quote").ageSeconds===null);check("age adds elapsed",x.sources.find(x=>x.name==="science").ageSeconds===720);check("missing horizon",x.horizons[2].complete===null);check("no edge",x.edgeEstablished===false);check("no raw fields",!JSON.stringify(x).includes("NEVER_RETURN"));check("no live flow",x.cot.liveOrderFlow===false);
 check("expired",ownerView(f(),Date.parse("2026-11-29T12:01:00Z")).status==="STALE");
 check("future",ownerView(f(),now-2000).status==="UNAVAILABLE");
 check("missing envelope",ownerView(null,now).status==="UNAVAILABLE");
 let a=f();a.bridge.data.statistics.observations="3";check("no coercion",ownerView(a,now).observations===null);
 let nodes=[];const root={ownerDocument:{createElement:tag=>({tag,textContent:""})},replaceChildren:()=>{nodes=[]},append:n=>nodes.push(n)};
 renderOwnerView(root,x);check("render text",nodes.some(n=>n.textContent.includes("Non certificato"))&&nodes.some(n=>n.textContent.includes("Non disponibile")));
 return n;
}
console.log('PASS '+suite()+' synthetic tests');
