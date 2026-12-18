'use strict';
// Exact deployed sources + real public snapshots; lightweight DOM emulator.
// This is NOT a layout, browser or device test.
async function runDesignTests(src){
 class N{
 constructor(tag="div"){this.tag=tag;this.children=[];this.attrs={};this.events={};this.value="";this._text="";this._class="";this.classList={toggle:x=>{const a=this._class.split(" ").filter(Boolean),on=!a.includes(x);this._class=(on?[...a,x]:a.filter(t=>t!==x)).join(" ");return on},remove:x=>this._class=this._class.split(" ").filter(t=>t!==x).join(" ")}}
 set textContent(t){this._text=String(t);this.children=[]}get textContent(){return this._text+this.children.map(c=>c.textContent||"").join(" ")}
 set className(v){this._class=v}get className(){return this._class}
 get hash(){return this.href?.startsWith("#")?this.href:""}
 setAttribute(k,v){this.attrs[k]=String(v)}removeAttribute(k){delete this.attrs[k]}getAttribute(k){return this.attrs[k]??null}
 append(...c){this.children.push(...c)}prepend(...c){this.children.unshift(...c)}replaceChildren(...c){this._text="";this.children=c}querySelectorAll(tag){return this.children.filter(n=>n.tag===tag)}
 addEventListener(k,f){(this.events[k]??=[]).push(f)}dispatch(k,e={}){for(const f of this.events[k]||[])f(e)}
 setCustomValidity(v){this.validity=v}reportValidity(){}focus(){}scrollIntoView(){}
 }
 const ids={};for(const id of ["nav","heading","subtitle","status","content","main","sidebar","menu-toggle","bottom-nav","page-find","page-options"])ids[id]=new N();
 for(const id of ["home","radar","mercati","segnali","control"]){let a=new N("a");a.href="#"+id;a.textContent=id;ids["bottom-nav"].append(a)}
 const doc=new N(),skip=new N("a");doc.createElement=t=>new N(t);doc.createElementNS=(ns,t)=>new N(t);doc.getElementById=id=>ids[id];doc.querySelector=()=>skip;
 const win=new N(),loc={hash:"#home"};let failFx=false;
 const fetch=async path=>failFx&&path.includes("fx-public")?{ok:false,status:503}:{ok:true,text:async()=>src[path.replace("./","")]};
 const boot=new Function("document","window","location","fetch",src["fx.js"]+"\n"+src["dashboard.js"]+"\n"+src["shell.js"]+"\n"+src["app.js"]+"\nreturn {pages,render,loadPublished,loadFx,homeDashboard,validateFx,fxAge,normalizeWatch};");
 const app=boot(doc,win,loc,fetch);doc.dispatch("DOMContentLoaded");
 await app.loadPublished();await app.loadFx();
 const fx=JSON.parse(src["fx-public.json"]),cot=JSON.parse(src["cot-public.json"]),latest=fx.pairs.find(p=>p.pair==="EURUSD").history.at(-1).rate,total=cot.rows.length+fx.pairs.reduce((n,p)=>n+p.history.length,0);
 const passed=[];function check(name,v){if(!v)throw Error(name);passed.push(name)}
 check("17 sidebar links",ids.nav.children.length===17);check("5 mobile links",ids["bottom-nav"].children.length===5);check("22 vector icons",[...ids.nav.children,...ids["bottom-nav"].children].every(a=>a.children[0]?.tag==="svg"));
 check("home real BCE",ids.content.textContent.includes(latest));check("home real COT",ids.content.textContent.includes("Institutional"));check("home planned markets",ids.content.textContent.includes("48"));check("home no fake signals",ids.content.textContent.includes("nessuna stima"));
 check("watch rejects duplicate and unknown",JSON.stringify(app.normalizeWatch(["EURUSD","EURUSD","INVALID","EURJPY"]))==='["EURUSD","EURJPY"]');check("watch accepts empty list",app.normalizeWatch([]).length===0);check("watch default list",app.normalizeWatch(null).length===7);
 const watch=()=>ids.content.children[0].children.find(n=>n.className.includes("home-watch")).children.find(n=>n.className==="watch-rows");
 check("watch seven initial rows",watch().children.length===7);watch().children[0].children[0].onclick();check("watch removes a favorite",watch().children.length===6);
 const hg=ids.content.children[0],hp=hg.children.find(n=>n.className.includes("home-chart")),frame=hp.children.find(n=>n.className==="chart-frame");check("daily chart with axes and line",frame.children[0].children.some(n=>n.getAttribute("class")==="fx-axis")&&frame.children[0].children.some(n=>n.getAttribute("class")==="fx-line"));
 check("home institutional third panel",hg.children.some(n=>n.className.includes("home-institutional")));check("home movement cards",hg.children.some(n=>n.children.some(q=>q.className==="signal-list")));
 check("home heatmap from 7 pairs",ids.content.children[0].children.find(n=>n.className.includes("home-panel"))?.children.find(n=>n.className==="heatmap")?.children.length===7);
 ids["menu-toggle"].onclick();check("menu opens",ids.sidebar.className.includes("is-open")&&ids["menu-toggle"].getAttribute("aria-expanded")==="true");ids.nav.children[1].dispatch("click");check("menu closes",!ids.sidebar.className.includes("is-open"));
 for(const [id,title] of app.pages){loc.hash="#"+id;win.dispatch("hashchange");check("route "+id,ids.heading.textContent===title&&ids.content.children.length>0&&ids.nav.children.find(a=>a.hash==="#"+id).getAttribute("aria-current")==="page")}
 loc.hash="#home";win.dispatch("hashchange");check("mobile current",ids["bottom-nav"].children[0].getAttribute("aria-current")==="page");
 loc.hash="#radar";win.dispatch("hashchange");const rg=ids.content.children[0],rf=rg.children[1].children.find(n=>n.className==="chart-toolbar"),stream=rg.children.find(n=>n.className.includes("radar-stream")),list=stream.children.find(n=>n.className==="signal-list");check("radar 14 real cards",list.children.length===14);rf.children[1].value="Disaggregated";rf.children[1].onchange();check("radar taxonomy filter",list.children.length===3);rf.children[3].onclick();check("radar reset",list.children.length===14);check("radar calibrated confidence not invented",ids.content.textContent.includes("Non ancora calibrata")&&ids.content.textContent.includes("Descrittivo"));
 loc.hash="#control";win.dispatch("hashchange");
 check("control coverage",ids.content.textContent.includes(String(total))&&ids.content.textContent.includes("14 / 14")&&ids.content.textContent.includes("7 / 7"));
 check("control private telemetry not claimed",ids.content.textContent.includes("Telemetria privata")&&ids.content.textContent.includes("Fatturazione non verificata"));
 check("control publisher inactive",ids.content.textContent.includes("Non attivata"));
 loc.hash="#mercati";win.dispatch("hashchange");check("market 48 plus 9",ids.content.textContent.includes("48")&&ids.content.textContent.includes("Micro futures candidati"));const mg=ids.content.children[0],mt=mg.children[1].children.find(n=>n.className==="chart-toolbar"),mf=mt.children[0],ms=mt.children[2],mo=mt.children[3];check("57 distinct instruments",ms.children.length===57&&new Set(ms.children.map(o=>o.value)).size===57);check("market excludes expiry and Russell",!ms.children.some(o=>/^(RTY|M2K)|2!$/.test(o.value)));check("EURUSD actual daily",ids.content.textContent.includes(latest));mf.value="MNQ1!";mf.oninput();check("micro filter",ms.children.length===1&&ms.value==="MNQ1!");mo.onclick();check("micro distinct and no invented data",ids.content.textContent.includes("MNQ1!")&&ids.content.textContent.includes("Nessun prezzo pubblico")&&ids.content.textContent.includes("Nessun mapping COT verificato"));
 loc.hash="#home";win.dispatch("hashchange");
 ids["page-find"].value="Prezzi";ids["page-find"].dispatch("keydown",{key:"Enter",preventDefault(){}});check("search navigates",loc.hash==="prezzi"||loc.hash==="#prezzi");check("suggestions",ids["page-options"].children.length===17);
 loc.hash="#home";win.dispatch("hashchange");failFx=true;await app.loadFx();check("last valid data retained on HTTP error",ids.content.textContent.includes(latest)&&ids.content.textContent.includes("Attenzione"));
 const rgb=h=>h.match(/../g).map(x=>parseInt(x,16)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);const lum=h=>rgb(h).reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);const contrast=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
 const pairs=[["F1F5F9","071219"],["94AAB8","10252D"],["94AAB8","0B1C24"],["00E5D1","10252D"],["071219","00E5D1"]];const ratios=pairs.map(([a,b])=>({a,b,ratio:Number(contrast(a,b).toFixed(2))}));check("core contrast >=4.5",ratios.every(x=>x.ratio>=4.5));
 check("CSS shared tokens",src["tokens.css"].includes("--rm-primary:#00E5D1")&&src["style.css"].includes("var(--rm-primary)"));
 check("CSS mobile and reduced motion",src["style.css"].includes("@media(max-width:900px)")&&src["style.css"].includes("prefers-reduced-motion")&&src["style.css"].includes("safe-area-inset-bottom"));
 check("CSP and local assets",src["index.html"].includes("script-src 'self'")&&!src["index.html"].includes("https://"));
 return {passed:passed.length,tests:passed,ratios,scope:"isolated DOM emulator; no browser rendering"};
}
if(typeof module!=="undefined")module.exports={runDesignTests};
if(typeof require!=="undefined"&&require.main===module){const fs=require("node:fs"),path=require("node:path"),names=["fx.js","shell.js","dashboard.js","app.js","cot-public.json","fx-public.json","tokens.css","style.css","index.html"];const src=Object.fromEntries(names.map(n=>[n,fs.readFileSync(path.join(__dirname,n),"utf8")]));runDesignTests(src).then(r=>console.log(JSON.stringify(r,null,2))).catch(e=>{console.error(e);process.exitCode=1});}
