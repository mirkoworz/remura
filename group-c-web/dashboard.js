'use strict';
// Private mode is injected only by the local server. No network request to a provider.
const privateView = typeof document!=='undefined' && document.documentElement?.dataset.mode==='private';
const inFlight=new Map(),historyCache=new Map();
let lastPublic=0,desk=null,deskError='',busy=false;
const fmtRome=new Intl.DateTimeFormat('it-IT',{timeZone:'Europe/Rome',day:'2-digit',month:'2-digit',year:'2-digit',hour:'2-digit',minute:'2-digit'});
const rome=t=>t&&Number.isFinite(Date.parse(t))?fmtRome.format(new Date(t)):'—';
const mib=x=>Number.isFinite(x)?f(x/1048576)+' MiB':'—';
const gib=x=>Number.isFinite(x)?f(x/1073741824)+' GiB':'—';
const ageMin=t=>(Date.now()-Date.parse(t))/60000;
const expired=(t,limit=12)=>!t||!Number.isFinite(ageMin(t))||ageMin(t)>limit||ageMin(t)<-1;
const total=(rows,key)=>rows?.length&&rows.every(r=>Number.isFinite(r[key]))?rows.reduce((s,r)=>s+r[key],0):null;
const count=n=>Number.isSafeInteger(n)&&n>=0;
const names={cloud:'Cloudflare MAIN',health:'cTrader',depth:'Level II',planner:'Storico M1',capacity:'Capacità Oracle',tv:'TradingView',tvPartitions:'Copie giornaliere TV',services:'Servizi',science:'Science Lab',fred:'FRED',eia:'EIA',retail:'Myfxbook',backup:'Storico locale',nyfed:'NY Fed · dealer',nyfedHistory:'NY Fed · storico',auctions:'Aste Treasury v2',auctionsV1:'Aste Treasury v1',tic:'Treasury TIC',sec:'SEC · 13F',discovery:'SEC · catalogo'};
const serviceNames={'ctrader-live':'cTrader · quotazioni','ctrader-health':'cTrader · controlli','ctrader-backfill':'Storico M1','tv-science-v3-production':'TradingView · archivio','cot':'CFTC · COT','cot-status':'COT · stato','ecb-fx':'BCE','bitstamp-m15':'Bitstamp M15','fred-daily':'FRED','eia-weekly':'EIA','nyfed-pd-weekly':'NY Fed','sec13f-discovery':'SEC · catalogo','treasury-daily':'Aste Treasury','tic-refresh':'Treasury TIC'};
function readJSON(path,cap=5000000){
 if(inFlight.has(path))return inFlight.get(path);
 const request=(async()=>{
   const signal=typeof AbortSignal!=='undefined'&&AbortSignal.timeout?AbortSignal.timeout(15000):undefined;
   const res=await fetch(path,{cache:privateView?'no-store':'no-cache',credentials:'same-origin',signal});
   if(!res.ok)throw Error('HTTP '+res.status);
   const raw=await res.text();
   if(raw.length>cap)throw Error('Documento troppo grande');
   return JSON.parse(raw);
 })().finally(()=>inFlight.delete(path));
 inFlight.set(path,request);return request;
}
function validateDesk(d){
 if(!d||d.schema!=='remura.desk.v1'||!stamp(d.at)||ageMin(d.at)<-2||!Array.isArray(d.errors))throw Error('Riepilogo non valido');
 const checks={
  cloud:r=>stamp(r.at)&&['requests','errors','reads','writes'].every(k=>count(r[k])),
  health:h=>stamp(h.at)&&Array.isArray(h.flags)&&Array.isArray(h.rows)&&h.rows.length<=64&&h.rows.every(r=>count(r.committed_total)&&r.age&&Array.isArray(r.flags)),
  depth:r=>stamp(r.at)&&count(r.count),planner:r=>stamp(r.at),
  capacity:r=>stamp(r.at)&&r.cpu&&r.ram&&r.disk&&r.storage&&r.growth&&r.quotas&&Array.isArray(r.history)&&Array.isArray(r.flags)&&Object.values(r.quotas).every(q=>count(q.reserved)&&count(q.configured_cap)),
  tv:v=>Array.isArray(v.rows)&&v.rows.every(r=>count(r.count)&&count(r.conflicts)&&r.conflicts<=r.count),
  tvPartitions:v=>v.kind==='manifest_inventory'&&stamp(v.at)&&[v.days,v.revisions,v.bytes].every(count)&&v.revisions>=v.days&&Array.isArray(v.rows)&&v.rows.length<=30&&v.rows.length<=v.days&&v.rows.every((r,i)=>validDate(r.day)&&(!i||r.day>v.rows[i-1].day)&&count(r.revisions)&&r.revisions>0&&count(r.bytes)&&count(r.latest?.rows)&&r.latest.rows>0&&stamp(r.latest.created)),
  retail:r=>count(r.count)&&count(r.snapshots)&&Array.isArray(r.rows),
  science:r=>count(r.windows)&&count(r.common)&&r.common<=r.windows&&r.horizons,
  nyfedHistory:r=>count(r.count)&&Array.isArray(r.regimes)&&r.regimes.length>0&&stamp(r.at)&&r.regimes.every(x=>[x.observations,x.keys,x.described,x.missing_descriptions].every(count)&&x.keys===x.described+x.missing_descriptions)&&total(r.regimes,'observations')===r.count,
  backup:r=>stamp(r.at)&&Array.isArray(r.rows),
  services:r=>r&&typeof r==='object'&&Object.values(r).every(s=>s&&typeof s==='object')
 };
 for(const k of ['fred','eia'])checks[k]=rows=>Array.isArray(rows)&&rows.every(r=>typeof r.id==='string'&&count(r.count)&&Array.isArray(r.points)&&r.points.length<=120&&r.points.every(([day,value])=>validDate(day)&&(value===null||Number.isFinite(Number(value)))));
 for(const k of Object.keys(names)){
   let valid=false;
   try{valid=!!d[k]&&(checks[k]?checks[k](d[k]):count(d[k].count))}catch{}
   if(!valid){d[k]=null;if(!d.errors.includes(k))d.errors.push(k)}
 }
 if(desk&&Date.parse(d.at)<Date.parse(desk.at))throw Error('Riepilogo precedente');
 return d;
}
function validateBars(b){
 if(b?.symbol!=='EURUSD'||b.timeframe!=='M1'||b.kind!=='tick_count'||!Array.isArray(b.rows)||b.rows.length>90)throw Error('Serie M1 non valida');
 let prev=null;
 for(const [t,o,h,l,c,v] of b.rows){
  if(!stamp(t)||(prev!==null&&Date.parse(t)-prev!==60000)||![o,h,l,c].every(x=>Number.isFinite(x)&&x>0)||Math.max(o,c)>h||Math.min(o,c)<l||!count(v))throw Error('Candela non valida');
  prev=Date.parse(t);
 }
 return b.rows;
}
async function loadDesk(){
 if(!privateView)return;
 try{desk=validateDesk(await readJSON('./api/v1/desk',600000));deskError=''}
 catch{deskError=desk?'Aggiornamento fallito. Ultima lettura conservata.':'Riepilogo privato non raggiungibile.'}
}
function historyFor(a){
 if(!privateView||origin!=='published'||!a?.length)return a;
 const r=a.at(-1),key=r.series+':'+r.instrument;
 if(!historyCache.has(key)){
  historyCache.set(key,null);
  readJSON('./api/v1/cot/'+r.instrument,1500000).then(raw=>{
    const hist=validate(raw).rows;
    if(!hist.length||hist.some(x=>x.series!==r.series||x.instrument!==r.instrument))throw Error();
    historyCache.set(key,hist);
  }).catch(()=>historyCache.set(key,false)).finally(()=>{if(location.hash==='#cot'&&selected===key)render()});
 }
 const history=historyCache.get(key);
 if(!history||!history.some(x=>x.report_date===a[0].report_date))return a;
 return [...history.filter(x=>x.report_date<a[0].report_date),...a].sort((x,y)=>x.report_date.localeCompare(y.report_date));
}
function historyNote(rows){
 if(!privateView||origin!=='published')return 'Confronto fra report disponibili';
 const state=historyCache.get(selected);
 return state===null?'Caricamento storico…':!state||rows.length<=groups().get(selected).length?'Storico esteso non disponibile o non allineato':f(rows.length)+' report · dal '+rows[0].report_date;
}
const cotWindows=[26,52,156,260];
let compareWindow=52,comparePair='EURUSD',overviewTask=null,overviewKey='';
function localOverview(){
 return [...groups().values()].map(a=>{
  const r=a.at(-1),state=statusB?.markets.find(x=>'cot_'+x.dataset===r.series&&x.contract_code===r.instrument)?.state||'non verificato';
  return {code:r.instrument,series:r.series,name:r.market_name,observed:r.available_at,state,points:a.slice(-260).map(x=>[x.report_date,...stats(x)])};
 });
}
function validateOverview(d,local,key){
 if(d?.schema!=='remura.cot-overview.v1'||d.generated_at!==key||!Array.isArray(d.reports)||d.reports.length!==local.length)throw Error('Confronto non allineato');
 const seen=new Set();
 for(const r of d.reports){
  const k=r.series+':'+r.code,ref=local.find(x=>x.series===r.series&&x.code===r.code);
  if(seen.has(k)||!ref||r.name!==ref.name||r.state!==ref.state||r.observed!==ref.observed||!Array.isArray(r.points)||r.points.length<ref.points.length||r.points.length>260)throw Error('Contratto non allineato');
  seen.add(k);
  let prev='';
  for(const row of r.points){if(!Array.isArray(row)||row.length!==3||!validDate(row[0])||row[0]<=prev||!row.slice(1).every(v=>Number.isFinite(v)&&Math.abs(v)<=100))throw Error('Serie non valida');prev=row[0]}
  const tail=r.points.slice(-ref.points.length);
  if(!ref.points.every((p,i)=>p[0]===tail[i][0]&&Math.abs(p[1]-tail[i][1])<1e-8&&Math.abs(p[2]-tail[i][2])<1e-8))throw Error('Serie non coerente con export');
 }
 return d.reports;
}
function cotWindowMetrics(points,n){
 const a=points.slice(-n),last=a.at(-1),prev=a.at(-2);
 if(!last)return null;
 const days=prev?(Date.parse(last[0])-Date.parse(prev[0]))/86400000:null;
 return {date:last[0],n:a.length,days,net:last.slice(1),delta:prev?last.slice(1).map((x,i)=>x-prev[i+1]):[null,null],
  index:[1,2].map(i=>a.length===n?minmax(a.map(p=>p[i])):null),percentile:[1,2].map(i=>a.length===n?percentile(a.map(p=>p[i])):null)};
}
function compareCurrency(pair,records){
 if(!fxPairs.includes(pair))return [];
 const b=pair.slice(0,3),q=pair.slice(3),leg=c=>records.find(r=>r.series==='cot_tff'&&r.code===currencies[c])?.points||[];
 const x=new Map(leg(b).map(p=>[p[0],p.slice(1)])),y=new Map(leg(q).map(p=>[p[0],p.slice(1)]));
 const dates=(b==='USD'?[...y.keys()]:q==='USD'?[...x.keys()]:[...x.keys()].filter(k=>y.has(k))).sort();
 return dates.map(d=>[d,...(b==='USD'?[0,0]:x.get(d)).map((v,i)=>v-(q==='USD'?0:y.get(d)[i]))]);
}
function cotComparePanel(){
 const panel=block('Confronto istituzionale','cot','wide'),tools=el('div',null,'chart-toolbar'),out=el('div'),select=el('select'),pair=el('select');
 select.setAttribute('aria-label','Finestra confronto COT');pair.setAttribute('aria-label','Confronto valutario COT');
 for(const n of cotWindows){let o=el('option',n+' report');o.value=String(n);select.append(o)}
 for(const sym of fxPairs){let o=el('option',sym);o.value=sym;pair.append(o)}
 select.value=String(compareWindow);pair.value=comparePair;tools.append(select,pair);panel.append(tools,out);
 const local=localOverview();let records=local,source=privateView?'Snapshot COT corrente · storico esteso in caricamento':'Snapshot CFTC disponibile';
 const show=()=>{
  const n=compareWindow,fmt=(v,unit='')=>v===null||v===undefined?'—':f(v)+unit;
  out.replaceChildren(note(source+' · finestra di '+n+' report osservati. Scala min-max 0–100 e percentile empirico. Frequenza variabile, nessuna probabilità o segnale.'));
  for(const series of ['cot_tff','cot_disagg']){
   const labels=fields[series].slice(0,2),rows=records.filter(r=>r.series===series);
   out.append(el('h3',series==='cot_tff'?'TFF · futures finanziari':'Disaggregated · materie prime'));
   if(!rows.length){out.append(note('Nessuna serie disponibile.'));continue}
   out.append(table(['Contratto','Report','Campioni','Stato',labels[0]+' netto/OI',labels[0]+' Δ pp',labels[0]+' indice',labels[0]+' percentile',labels[1]+' netto/OI',labels[1]+' Δ pp',labels[1]+' indice',labels[1]+' percentile','Giorni Δ'],rows.map(r=>{
    const v=cotWindowMetrics(r.points,n);
    return [r.name,v.date,v.n+'/'+n,stateLabel({state:r.state}),fmt(v.net[0],'%'),fmt(v.delta[0]),fmt(v.index[0]),fmt(v.percentile[0]),fmt(v.net[1],'%'),fmt(v.delta[1]),fmt(v.index[1]),fmt(v.percentile[1]),fmt(v.days)];
   })));
  }
  const points=compareCurrency(comparePair,records),v=cotWindowMetrics(points,n);
  out.append(el('h3','Contesto valutario · '+comparePair),note('Differenza dei netti/OI dei futures valutari su date coincidenti. USD = riferimento zero; nessuna sostituzione con USD Index. Unità punti percentuali; nessuna misura spot.'));
  if(v)out.append(note('Ultimo report comune '+v.date+' · '+v.n+'/'+n+' osservazioni'),table(['Categoria','Differenza pp','Δ pp','Indice','Percentile'],['Asset Manager','Leveraged Funds'].map((k,i)=>[k,fmt(v.net[i]),fmt(v.delta[i]),fmt(v.index[i]),fmt(v.percentile[i])])),spark(points.slice(-n).map(p=>p[1]),comparePair+' · differenziale Asset Manager'));
  else out.append(note('Nessun report comune disponibile.',true));
 };
 select.onchange=()=>{compareWindow=Number(select.value);show()};pair.onchange=()=>{comparePair=pair.value;show()};show();
 if(privateView&&origin==='published'&&statusB&&local.length){
  const key=statusB.generated_at;
  if(overviewKey!==key||!overviewTask){
   overviewKey=key;overviewTask=readJSON('./api/v1/cot-overview',400000).then(d=>validateOverview(d,local,key)).catch(()=>{if(overviewKey===key)overviewTask=null;return null});
  }
  overviewTask.then(r=>{
   if(r){records=r;source='Storico esteso CFTC · revisioni disponibili, non storico point-in-time'}
   else source='Storico esteso non disponibile · ultimo snapshot';
   show();
  });
 }
 return panel;
}
function currentRoute(){return pages.find(p=>'#'+p[0]===location.hash)?.[0]||'home'}
function headerStatus(){
 const errors=[feedError,fxError,deskError].filter(Boolean).join(' · ');
 const lab='CFTC '+(data?f(groups().size)+' contratti':'—')+' · BCE '+(fxData?f(fxData.pairs.filter(p=>p.history.length).length)+' cambi':'—');
 const status=by('status');
 status.textContent=(privateView?(desk?'Lettura '+rome(desk.at)+' · Roma':'Connessione a Oracle…'):lab+' · snapshot al rilascio')+
  (origin==='local'?' · COT importato, origine dichiarata':'')+(errors?' · '+errors:'');
 if(privateView&&desk&&expired(desk.at,3))status.textContent+=' · Dati da verificare';
 if(currentRoute()==='cot'&&data)status.textContent+=' · Dati '+rome(data.generated_at)+' · Stato '+rome(statusB?.generated_at);
 const offline=typeof navigator!=='undefined'&&navigator.onLine===false;
 if(offline)status.textContent+=' · OFFLINE · eventuali dati in memoria non aggiornati';
 status.className=(offline||errors||privateView&&desk&&expired(desk.at,3))?'warn':'';
}
async function refreshDesk(all=false){
 if(busy)return;
 if(typeof navigator!=='undefined'&&navigator.onLine===false){headerStatus();return}
 busy=true;
 const reloadPublic=all||privateView&&(!fxData||!data||Date.now()-lastPublic>=900000);
 try{
  const tasks=[loadDesk()];
  if(reloadPublic){lastPublic=Date.now();tasks.push(loadPublished(),loadFx());for(const [k,v] of historyCache)if(v===false)historyCache.delete(k)}
  // Market charts request one bounded historical projection on demand.
  await Promise.all(tasks);
 }finally{busy=false}
 const route=currentRoute();
 if(reloadPublic||['control','risorse','qualita','tradingview','segnali','science','backtest','retail','macro','mercati','ctrader'].includes(route)){
   const active=document.activeElement;
   if(!all&&by('content').contains(active)&&active?.matches?.('input,select,button')){headerStatus();by('status').textContent+=' · Vista in pausa durante la selezione';return}
   const expanded=[...by('content').querySelectorAll('details')].map(x=>x.open);
   render();by('content').querySelectorAll('details').forEach((x,i)=>{if(expanded[i])x.open=true});
 }else if(route==='home'){
   const values=by('home-summary')?.querySelectorAll('.metric');
   if(values?.length===4){values[0].textContent=f(desk?.health?.rows.length);values[2].textContent=f(total(desk?.tv?.rows,'count'))}
   const part=by('broker-summary');
   if(part)part.replaceChildren(brokerOverview());
   headerStatus();
 }else headerStatus();
}
function bootDashboard(){
 render();refreshDesk(true);bootPwa();
 window.addEventListener('offline',()=>headerStatus());
 window.addEventListener('online',()=>{headerStatus();if(!document.hidden)refreshDesk(true)});
 if(!privateView)return;
 const tick=()=>{if(!document.hidden&&!busy&&(!desk||ageMin(desk.at)>=.9))refreshDesk()};
 window.setInterval(tick,60000);
 document.addEventListener('visibilitychange',tick);
 window.addEventListener('pageshow',tick);
}
let installEvent=null,pwaState='Non verificato';
const standalone=()=>typeof window!=='undefined'&&(window.matchMedia?.('(display-mode: standalone)').matches===true||typeof navigator!=='undefined'&&navigator.standalone===true);
function pwaPanel(root){
 const panel=block('Installa REMURA sul dispositivo','admin','wide'),state=note('');
 const update=()=>{state.textContent=standalone()?'Modalità app autonoma rilevata.':'Service worker: '+pwaState+'.'};
 panel.append(note('iPhone/iPad: apri questa pagina in Safari, tocca Condividi → Aggiungi alla schermata Home → Aggiungi. Mantieni Tailscale connesso per l’area privata.'),note('PC/Android: usa l’opzione di installazione del browser se disponibile.'),state);
 if(installEvent&&!standalone())panel.append(action('Installa REMURA',async()=>{
  const e=installEvent;installEvent=null;
  try{await e.prompt();await e.userChoice}catch{}
  if(currentRoute()==='admin')render();
 }));
 panel.append(note('Nessuna cache persistente dei dati o delle pagine: serve una connessione. Offline il worker mostra solo un avviso, senza dati. Nessuna notifica push o raccolta in background.'));
 update();root.append(panel);
}
function bootPwa(){
 if(typeof window==='undefined'||typeof navigator==='undefined'||window.top!==window||!window.isSecureContext)return;
 window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();installEvent=e;if(currentRoute()==='admin')render()});
 window.addEventListener('appinstalled',()=>{installEvent=null;if(currentRoute()==='admin')render()});
 if(!navigator.serviceWorker){pwaState='Non supportato dal browser';return}
 navigator.serviceWorker.register('./sw.js',{scope:'./',updateViaCache:'none'}).then(()=>{
  pwaState='Registrato';if(currentRoute()==='admin')render()
 }).catch(()=>{pwaState='Registrazione non riuscita';if(currentRoute()==='admin')render()});
}
function action(label,fn,cls=''){
 const b=el('button',label,cls);b.type='button';b.onclick=fn;return b;
}
function jump(label,id){
 const a=el('a',label,'jump');a.href='#'+id;return a;
}
function block(title,icon='qualita',cls=''){
 const n=el('article',null,'card tile '+cls),head=el('h2');
 head.append(navIcon(icon),el('span',title));n.append(head);return n;
}
function line(title,value,cls=''){
 const n=el('div',null,'data-line');n.append(el('span',title),el('strong',value??'—',cls));return n;
}
function note(msg,warn=false){return el('p',msg,warn?'warn':'muted')}
function grid(...items){const n=el('div',null,'desk-grid');n.append(...items);return n}
function metrics(...cards){const n=el('div',null,'home-kpis summary');n.append(...cards);return n}
function unavailable(target,title,description){
 if(!privateView){const n=block(title,'admin','locked');n.append(note(description+' I valori restano nell’area privata.'),jump('Apri Data Center','qualita'));target.append(n);return true}
 if(!desk){target.append(note(deskError||'Connessione a Oracle…'),action('Riprova',()=>refreshDesk(true)));return true}
 return false;
}
function warnings(){
 const a=[];
 if(deskError)a.push(deskError);
 if(feedError)a.push(feedError);if(fxError)a.push(fxError);
 if(statusB&&expired(statusB.generated_at,26*60))a.push('Lo stato COT ha più di 26 ore.');
 if(fxData&&expired(fxData.generated_at,26*60))a.push('Esportazione BCE da verificare.');
 if(!desk)return a;
 if(expired(desk.at,3))a.push('Riepilogo precedente a 3 minuti. Verificare la connessione.');
 for(const k of desk.errors)a.push((names[k]||k)+' · lettura non disponibile');
 for(const k of ['health','depth','capacity'])if(desk[k]&&expired(desk[k].at))a.push(names[k]+' · controllo precedente a 12 minuti o data incoerente');
 for(const [k,v] of Object.entries(desk.capacity?.quotas||{})){
  if(v.cap_mismatch)a.push(k+' · limiti discordanti');
  else if(v.configured_cap&&v.reserved>=.8*v.configured_cap)a.push(k+' · '+v.reserved+' / '+v.configured_cap+' unità riservate');
 }
 for(const v of desk.capacity?.flags||[])if(!v.endsWith('_quota_review'))a.push('Oracle · '+v);
 for(const v of desk.health?.flags||[])a.push('cTrader · '+v);
 for(const m of desk.health?.rows||[])if(m.state!=='streaming'||m.flags.length||m.crossed_quotes||m.timestamp_not_plausible)a.push(m.symbol+' · '+[m.state,...m.flags,m.crossed_quotes?'Bid e Ask incrociati':'',m.timestamp_not_plausible?'Orari da verificare':''].filter(Boolean).join(' · '));
 if(desk.tv?.size>=0.8*2*1024**3)a.push('TradingView · oltre 80% del limite locale di 2 GiB');
 for(const m of desk.tv?.rows||[]){
  if(m.conflicts)a.push(m.symbol+' · '+m.conflicts+' pacchetti in conflitto');
  if(expired(m.received,15))a.push(m.symbol+' · ricezione da verificare, controllare anche la sessione');
 }
 for(const [id,s] of Object.entries(desk.services||{}))if(s.state==='failed'||s.result&&s.result!=='success')a.push((serviceNames[id]||id)+' · esito '+(s.result||s.state));
 return [...new Set(a)];
}
function alertsPanel(){
 const box=block('Verifiche richieste','segnali'),list=warnings();
 if(!list.length)box.append(note(desk?'Nessun avviso nei controlli disponibili.':'In attesa dei controlli.'));
 for(const msg of list)box.append(el('div',msg,'warning-row'));
 box.append(note('Soglie indicative. Le pause di mercato possono produrre intervalli senza dati.'));
 return box;
}
function brokerOverview(){
 const h=desk?.health,p=el('div',null,'broker-inner');
 if(!h){p.append(note(deskError||'Controllo cTrader non disponibile'));return p}
 const stale=expired(h.at)||expired(desk.at,3)||!!deskError;
 for(const r of h.rows){
   const b=action('',()=>{if(!marketUniverse().some(x=>x.symbol===r.symbol)){location.hash='ctrader';return}marketSelection=r.symbol;marketSearch='';marketKind='Tutti';if(currentRoute()==='mercati')render();else location.hash='mercati'},'broker-line');
   const ok=!stale&&r.state==='streaming'&&!r.flags.length&&!r.crossed_quotes&&!r.timestamp_not_plausible;
   b.append(el('strong',r.symbol),el('span',f(r.committed_total)),el('small',stale?'Datato':ok?'Ricevuto':'Verifica',ok?'positive':'warn'));p.append(b);
 }
 p.append(note('Tick cumulativi · controllo '+rome(h.at),stale));return p;
}
function brokerCard(){
 const n=block('cTrader · FP Trading','ctrader','home-watch');const sub=el('div');sub.id='broker-summary';sub.append(brokerOverview());
 n.append(sub,jump('Dettaglio mercati','ctrader'));return n;
}
function plot(label,w,h){
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
 svg.setAttribute('viewBox','0 0 '+w+' '+h);svg.setAttribute('role','img');svg.setAttribute('aria-label',label);
 const draw=(tag,attrs,text)=>{const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(text!=null)n.textContent=text;svg.append(n);return n};
 return {svg,draw};
}
function barChart(rows,label='EURUSD M1 storico'){
 const wrap=el('div',null,'candle-wrap'),info=el('div',null,'candle-hint');
 const {svg,draw}=plot(label+'. Candele storiche e conteggio tick.',660,290);
 const min=Math.min(...rows.map(r=>r[3])),max=Math.max(...rows.map(r=>r[2])),vol=Math.max(1,...rows.map(r=>r[5]));
 const dx=544/rows.length,x=i=>10+dx*(i+.5),y=v=>max===min?110:202-(v-min)/(max-min)*180;
 for(let i=0;i<5;i++){
  const yy=22+i*45;
  draw('line',{x1:8,x2:555,y1:yy,y2:yy,class:'fx-grid'});
  draw('text',{x:563,y:yy+5,class:'fx-axis'},(max-(max-min)*i/4).toFixed(5));
 }
 for(let i=0;i<4;i++){const j=Math.round(i*(rows.length-1)/3);draw('text',{x:x(j),y:281,'text-anchor':i===0?'start':i===3?'end':'middle',class:'fx-axis'},rome(rows[j][0]).slice(-5))}
 rows.forEach(([t,o,h,l,c,v],i)=>{
  const color=c>=o?'var(--rm-chart-up)':'var(--rm-chart-down)';
  draw('line',{x1:x(i),x2:x(i),y1:y(l),y2:y(h),stroke:color,'stroke-width':1.4});
  draw('rect',{x:x(i)-dx*.34,y:Math.min(y(o),y(c)),height:Math.max(1.3,Math.abs(y(c)-y(o))),width:dx*.68,fill:color});
  draw('rect',{x:x(i)-dx*.34,y:253-35*v/vol,height:35*v/vol,width:dx*.68,fill:color,opacity:.65});
 });
 const marker=draw('line',{x1:0,x2:0,y1:10,y2:256,class:'fx-price-line'});
 const cursor=el('input');cursor.type='range';cursor.min='0';cursor.max=String(rows.length-1);cursor.value=cursor.max;cursor.setAttribute('aria-label','Esamina una candela');
 const show=i=>{const [t,o,h,l,c,v]=rows[i];marker.setAttribute('x1',x(i));marker.setAttribute('x2',x(i));cursor.value=String(i);
  info.textContent=rome(t)+' · O '+o.toFixed(5)+'  H '+h.toFixed(5)+'  L '+l.toFixed(5)+'  C '+c.toFixed(5)+' · '+v+' tick';cursor.setAttribute('aria-valuetext',info.textContent)};
 cursor.oninput=()=>show(Number(cursor.value));
 svg.onpointermove=e=>{const b=svg.getBoundingClientRect();show(Math.max(0,Math.min(rows.length-1,Math.floor(((e.clientX-b.left)/b.width*660-10)/dx))))};
 show(rows.length-1);wrap.append(svg,info,cursor);return wrap;
}
const marketHistorySymbols=['EURUSD','GBPUSD','USDJPY','USDCHF','XAUUSD','AUDUSD','NZDUSD','USDCAD'];
const marketHistoryCache=new Map(),marketFrames=new Map();
let homeMarket='EURUSD';
function validateMarketBars(d,symbol){
 if(d?.schema!=='remura.market-bars.v1'||d.symbol!==symbol||d.kind!=='tick_count'||d.snapshot!=='pre-082'||
    d.source!==(symbol==='EURUSD'?'ctrader_fp_history':'ctrader_fp_extra_history')||
    d.basis!=='trendbar_unspecified_quote_side'||!count(d.contiguous_m1)||d.contiguous_m1>1800)throw Error('Storico non valido');
 if(d.contiguous_m1>0&&(!stamp(d.first)||!stamp(d.last)||!stamp(d.received)||Date.parse(d.last)>Date.parse(d.received)||
    Date.parse(d.last)-Date.parse(d.first)!==(d.contiguous_m1-1)*60000))throw Error('Copertura non valida');
 for(const [key,minutes] of [['M1',1],['M5',5],['M15',15]]){
  const rows=d.frames?.[key];if(!Array.isArray(rows)||rows.length>120||rows.length>Math.floor(d.contiguous_m1/minutes))throw Error('Timeframe non valido');
  let prev=null;for(const row of rows){
   if(!Array.isArray(row)||row.length!==6)throw Error('Riga non valida');
   const [t,o,h,l,c,v]=row,ms=Date.parse(t),step=minutes*60000;
   if(!stamp(t)||ms%step||ms>Date.parse(d.last)||ms-(minutes-1)*60000<Date.parse(d.first)||
      (prev!==null&&ms-prev!==step)||![o,h,l,c].every(x=>Number.isFinite(x)&&x>0)||Math.max(o,c)>h||Math.min(o,c)<l||!count(v))throw Error('Candela non valida');
   prev=ms;
  }
 }
 if(!d.contiguous_m1&&(d.first!==null||d.last!==null||d.received!==null))throw Error('Serie vuota incoerente');
 return d;
}
function marketHistory(symbol){
 if(!marketHistoryCache.has(symbol)){
  const request=readJSON('./api/v1/market-bars/'+symbol,120000).then(d=>validateMarketBars(d,symbol)).catch(e=>{marketHistoryCache.delete(symbol);throw e});
  marketHistoryCache.set(symbol,request);
 }
 return marketHistoryCache.get(symbol);
}
function candleCard(fixedSymbol=null){
 const n=block('Grafico cTrader · storico','tradingview','home-chart'),tools=el('div',null,'chart-toolbar'),frame=el('div'),select=el('select');
 let symbol=fixedSymbol||homeMarket,serial=0;
 if(!fixedSymbol){
  select.setAttribute('aria-label','Mercato grafico cTrader');
  for(const name of marketHistorySymbols){const o=el('option',name);o.value=name;select.append(o)}
  select.value=symbol;select.onchange=()=>{symbol=homeMarket=select.value;load()};n.append(select);
 }
 n.append(tools,frame);
 function load(){
  const requested=symbol,id=++serial;
  tools.replaceChildren();frame.replaceChildren(note('Caricamento storico '+requested+'…'));
  marketHistory(requested).then(d=>{
   if(id!==serial)return;
   function draw(){
    const tf=marketFrames.get(requested)||'M1',rows=d.frames[tf];
    tools.replaceChildren();
    for(const key of ['M1','M5','M15']){
     const b=action(key,()=>{marketFrames.set(requested,key);draw()});b.disabled=!d.frames[key].length;b.setAttribute('aria-pressed',String(tf===key));tools.append(b);
    }
    if(!rows.length){frame.replaceChildren(note('Nessuna candela '+tf+' disponibile per '+requested+' nel backup B .082.'));return}
    const last=rows.at(-1),first=rows[0],change=100*(last[4]/first[1]-1);
    const top=el('div',null,'market-price-head');top.append(el('strong',last[4].toFixed(5),'last-price'),el('span',changeLabel(change),change>=0?'positive':'negative'));
    frame.replaceChildren(top,note(requested+' · '+tf+' · '+rows.length+' candele · chiusura '+rome(last[0])),
      barChart(rows,requested+' '+tf+' storico'),
      note('Intervallo '+rome(first[0])+' – '+rome(last[0])+' · acquisizione '+rome(d.received)),
      note('Archivio B .082 · '+d.contiguous_m1+' minuti consecutivi disponibili. M5/M15 derivati da minuti completi UTC. Conteggio tick · lato quotazione non specificato. Storico, non prezzo live.',true));
   }
   draw();
  }).catch(()=>{if(id===serial)frame.replaceChildren(note('Storico non raggiungibile.',true),action('Riprova',load));});
 }
 load();return n;
}
function spark(values,label){
 const {svg,draw}=plot(label,320,86),nums=values.filter(Number.isFinite);
 if(nums.length<2)return note('Serie insufficiente per il grafico.');
 const lo=Math.min(...nums),hi=Math.max(...nums);
 const x=i=>4+312*i/(values.length-1),y=v=>lo===hi?43:77-(v-lo)*68/(hi-lo);
 for(const yy of [9,43,77])draw('line',{x1:4,x2:316,y1:yy,y2:yy,class:'fx-grid'});
 values.forEach((v,i)=>{
  if(!Number.isFinite(v))return;
  if(i&&Number.isFinite(values[i-1]))draw('line',{x1:x(i-1),x2:x(i),y1:y(values[i-1]),y2:y(v),class:'fx-line'});
  draw('circle',{cx:x(i),cy:y(v),r:2.6,class:'fx-point'});
 });
 return svg;
}
function cTrader(root){
 if(unavailable(root,'Quotazioni cTrader','Aggiornamenti Bid e Ask, storico M1 e book parziale del broker.'))return;
 const h=desk.health,depth=desk.depth,p=desk.planner;
 root.append(metrics(card('Mercati rilevati',f(h?.rows.length),rome(h?.at)),card('Tick archiviati',f(total(h?.rows,'committed_total')),'Eventi di quotazione'),card('Eventi nel campione',f(total(h?.rows,'sample_count')),'Tutti i mercati rilevati'),card('Level II',f(depth?.count),'Eventi EURUSD nel campione')));
 const n=block('Ricezione per strumento','ctrader','wide');
 if(h)n.append(table(['Strumento','Tick totali','Eventi/s','Età Bid · s','Età Ask · s','Incroci','Stato'],h.rows.map(r=>[r.symbol,f(r.committed_total),f(r.events_per_second),f(r.age.bid),f(r.age.ask),f(r.crossed_quotes),expired(h.at)?'Datato':r.flags.length||r.crossed_quotes||r.timestamp_not_plausible?'Verifica':r.state])),note('Età alla rilevazione delle '+rome(h.at)+'. Ogni lato può aggiornarsi separatamente. I tick non misurano il volume scambiato.',expired(h.at)));
 else n.append(note('Controllo dei mercati assente.',true));
 const detail=block('Book parziale · EURUSD','qualita','home-watch');
 if(depth)detail.append(line('Controllo',rome(depth.at)),line('Finestra',f(depth.window_seconds)+' s'),line('Intervalli oltre 5 s',f(depth.gaps_over_5s)),line('Salti sequenza locale',f(depth.local_sequence_breaks)),note('Il book del broker non dimostra scambi aggressivi o CVD.',!depth.fresh||expired(depth.at)));
 if(p)detail.append(line('Recupero M1',p.state==='paused_quota'?'Pausa per quota':p.state),note('Stato del piano al '+rome(p.at)));
 root.append(grid(n,candleCard(),detail));
}
function tvFeedNote(symbol){return symbol.startsWith('CME_MINI_DL:')?'Futures continuativo · feed ritardato':symbol==='BATS:QQQ'?'ETF · venue BATS, distinta da NASDAQ': 'Feed identificato · realtime non certificato'}
function tradingView(root){
 if(unavailable(root,'TradingView · archivio M5','Ricezione, copertura e controlli dei pacchetti Science v3.'))return;
 const a=desk.tv?.rows;
 if(!a?.length){root.append(note(a?'Nessun pacchetto in archivio.':'Archivio non leggibile.',!a));return}
 root.append(metrics(card('Pacchetti',f(total(a,'count')),'Ricezioni archiviate'),card('Simboli rilevati',f(a.length),'Identità del feed'),card('Indicati idonei',f(total(a,'claimed')),'Dichiarazione del payload'),card('Conflitti',f(total(a,'conflicts')),'Pacchetti da verificare')));
 const box=block('Ricezione TradingView','tradingview','wide');
 box.append(table(['Simbolo','Provenienza','Pacchetti','Ultima chiusura','Ultima ricezione','Idonei dichiarati','Conflitti','Righe mancanti¹'],a.map(r=>[r.symbol,tvFeedNote(r.symbol),f(r.count),rome(r.close),rome(r.received),f(r.claimed),f(r.conflicts),f(r.missing)])),note('¹ Pacchetti con righe footprint mancanti. Orari di Roma. Un flag di idoneità non equivale a una validazione scientifica.'));
 const plan=block('Copertura','mercati','wide');plan.append(note('Catalogo di raccolta previsto su 48 strumenti. I 9 micro aggiuntivi sono compatibili con Pine. Qui compaiono solo i simboli ricevuti, senza unire ETF, indici o futures.'),jump('Vedi catalogo','mercati'));
 root.append(grid(box,plan,partitionPanel()));
}
const seriesLabels={DGS10:'Treasury a 10 anni',DGS2:'Treasury a 2 anni',T10Y2Y:'Differenziale 10–2 anni',DFF:'Federal funds',CPIAUCSL:'Prezzi al consumo',CPILFESL:'Prezzi al consumo core',PAYEMS:'Occupazione non agricola',ICSA:'Richieste iniziali di sussidio',UNRATE:'Disoccupazione',WALCL:'Attività Fed',M2SL:'Moneta M2',RRPONTSYD:'Reverse repo overnight',WRESBAL:'Riserve bancarie',WTREGEN:'Conto generale del Tesoro',PCE:'Spesa per consumi',PCEC96:'Spesa reale per consumi',PCEPI:'Prezzi PCE',PCEPILFE:'Prezzi PCE core',NFCI:'Condizioni finanziarie',ANFCI:'Condizioni finanziarie corrette',STLFSI4:'Stress finanziario'};
const chosen={fred:'DGS10',eia:'PET.WCESTUS1.W'};
const macroRanges={fred:60,eia:60};
const macroGroups=[
 ['Tassi e curva',['DFF','DGS2','DGS10','T10Y2Y']],
 ['Prezzi e consumi',['CPIAUCSL','CPILFESL','PCEPI','PCEPILFE','PCE','PCEC96']],
 ['Lavoro',['PAYEMS','UNRATE','ICSA']],
 ['Liquidità e condizioni finanziarie',['WALCL','WRESBAL','WTREGEN','RRPONTSYD','M2SL','NFCI','ANFCI','STLFSI4']]
];
function macroOverview(){
 const n=block('Quadro FRED','macro','wide');
 if(!desk?.fred?.length){n.append(note('Serie FRED non disponibili.'));return n}
 for(const [label,keys] of macroGroups){
  const rows=keys.map(k=>desk.fred.find(r=>r.id===k)).filter(Boolean);
  if(!rows.length)continue;
  n.append(el('h3',label),table(['Serie','Periodo','Valore nativo','Variazione precedente','Ricezione'],rows.map(r=>{
   const a=r.points.at(-1),b=r.points.at(-2),delta=a&&b&&a[1]!==null&&b[1]!==null?Number(a[1])-Number(b[1]):null;
   return [seriesLabels[r.id]||r.id,a?.[0]??'—',a?.[1]??'—',f(delta),rome(r.received)];
  })));
 }
 n.append(note('Valori nelle unità native delle singole serie. Variazioni tra periodi adiacenti disponibili; nessuna somma, graduatoria o correlazione tra unità diverse. Revisioni correnti.'));
 return n;
}
function seriesPanel(key,title){
 const rows=desk[key],p=block(title,'macro','half');
 if(!rows?.length){p.append(note(rows?'Nessuna serie acquisita.':'Archivio non leggibile.',!rows));return p}
 const select=el('select');select.setAttribute('aria-label','Serie '+title);
 for(const r of rows){const o=el('option',r.id+(seriesLabels[r.id]?' · '+seriesLabels[r.id]:''));o.value=r.id;select.append(o)}
 const detail=el('div'),range=el('select');range.setAttribute('aria-label','Periodo grafico '+title);for(const n of [24,60,120]){const o=el('option',n+' osservazioni');o.value=String(n);range.append(o)}range.value=String(macroRanges[key]);range.onchange=()=>{macroRanges[key]=Number(range.value);draw()};p.append(select,range,detail);
 function draw(){
  const r=rows.find(x=>x.id===chosen[key])||rows[0];select.value=r.id;
  const last=r.points.at(-1),v=last?.[1],prev=r.points.at(-2)?.[1];
  detail.replaceChildren(el('div',v==null?'—':String(v).replace('.',',')+(r.unit?' '+r.unit:''),'metric'),note(r.description||seriesLabels[r.id]||r.id),
   line('Periodo',last?.[0]),line('Precedente',prev==null?'—':String(prev).replace('.',',')),line('Ricezione',rome(r.received)),line('Periodi distinti',f(r.count)));
  if(r.vintage)detail.append(line('Versione osservazione',r.vintage));
  const visible=r.points.slice(-macroRanges[key]);detail.append(spark(visible.map(x=>x[1]===null?null:Number(x[1])),r.id+' · ultime osservazioni'));
  const d=el('details');d.append(el('summary','Ultimi '+visible.length+' periodi'),table(['Periodo','Valore nativo'],visible.slice().reverse().map(([date,val])=>[date,val??'—'])));detail.append(d);
 }
 select.onchange=()=>{chosen[key]=select.value;draw()};draw();return p;
}
function institutional(){
 const n=block('Altri archivi istituzionali','cot','wide');
 const rows=['nyfed','nyfedHistory','auctions','auctionsV1','tic','sec','discovery'].map(k=>{
  const r=desk[k];return [names[k],f(r?.count),r?.last||'—',rome(r?.received),mib(r?.bytes)]});
 n.append(table(['Fonte','Righe','Ultimo periodo','Ultima acquisizione','File'],rows),note('Serie storiche NY Fed e aste v1/v2 si sovrappongono. TIC distingue posizioni e flussi. Le righe 13F sono partecipazioni dichiarate, anche ripetute.'));
 if(desk.nyfedHistory?.regimes?.length){
  const rr=desk.nyfedHistory.regimes;
  const u=el('details');u.append(el('summary','NY Fed · '+f(total(rr,'described'))+' definizioni su '+f(total(rr,'keys'))+' codici per regime'),
   table(['Regime','Codici','Descritti','Mancanti','Osservazioni','Ultima data'],rr.map(r=>[r.regime,f(r.keys),f(r.described),f(r.missing_descriptions),f(r.observations),r.last])),
   note('Catalogo al '+rome(desk.nyfedHistory.at)+'. Ogni codice usa la definizione del proprio regime. Le definizioni storiche mancanti restano separate.'));n.append(u)
 }
 if(desk.sec?.filings?.length){const d=el('details');d.append(el('summary','Dichiarazioni 13F recenti'),table(['Modulo','Periodo','Deposito','Righe dichiarate'],desk.sec.filings.map(x=>[x.form,x.period,x.filing,f(x.rows)])));n.append(d)}
 return n;
}
function macroDashboard(root){
 if(unavailable(root,'Macroeconomia e istituzionali','FRED, energia EIA, Treasury, NY Fed e dichiarazioni 13F.'))return;
 root.append(metrics(card('Serie FRED',f(desk.fred?.length),'Ultima acquisizione per data'),card('Periodi FRED',f(total(desk.fred,'count')),'Coppie serie e data'),card('Serie EIA',f(desk.eia?.length),'Energia'),card('Periodi EIA',f(total(desk.eia,'count')),'Coppie serie e data')),
 grid(macroOverview(),seriesPanel('fred','FRED'),seriesPanel('eia','EIA'),institutional()),note('Valori nativi. I punti mancanti interrompono la linea. Le revisioni attuali non ricostruiscono ciò che era noto in passato. Product supplied è una proxy della domanda.'));
}
function retailDashboard(root){
 if(unavailable(root,'Myfxbook · sentiment retail','La prova di connessione è separata dai dati archiviati.'))return;
 const r=desk.retail;
 if(!r){root.append(note('Stato Myfxbook non disponibile.',true));return}
 root.append(metrics(card('Snapshot',f(r.snapshots),'Archivio Myfxbook'),card('Righe',f(r.count),'Tutti gli snapshot'),card('Richieste in 24 ore',f(r.attempts),'Tentativi registrati'),card('Simboli',f(r.rows.length),'Ultima acquisizione')));
 const box=block('Community Outlook','retail');
 if(r.rows.length)box.append(note('Ultimo snapshot '+rome(r.at)),table(['Simbolo','Long %','Short %','Qualità'],r.rows.map(x=>[x.symbol,x.long??'—',x.short??'—',x.review?'Verifica':'Nessun flag'])));
 else box.append(note('Prova di connessione riuscita il 18/12/2026. Nessuno storico archiviato. Le percentuali long e short non sono disponibili.'));
 box.append(note('Capital.com non collegato. Fonti e popolazioni restano distinte.'));root.append(box);
}
function scienceDashboard(root){
 if(unavailable(root,'Science Lab · Gruppo A','Solo diagnostica, senza risultati operativi validati.'))return;
 const a=desk.science;
 if(!a){root.append(note('Diagnostica assente o formato scientifico da verificare.',true));return}
 root.append(metrics(card('Finestre',f(a.windows),'Campione storico'),card('Campione comune',f(a.common),'Finestre confrontabili'),card('COT idoneo',f(a.cot_eligible),'Finestre con report disponibile'),card('Prospettiche',f(a.prospective_candidates),'Candidate alla verifica')));
 const box=block('Validazione · '+a.version,'science');
 box.append(note('Dati fino al '+rome(a.at)+' · diagnostica storica. Nessun rendimento reale, probabilità o vantaggio validato.'),
 table(['Orizzonte','Percorso escluso','Interruzione','Entrata assente','Uscita assente','In attesa'],Object.entries(a.horizons).map(([k,v])=>[k+' h',...[v.path_invalid,v.path_session_or_break,v.entry_no_valid_quote,v.exit_no_valid_quote,v.exit_pending].map(f)])),
 note('Le celle vuote indicano categorie senza valore riportato. Orizzonte primario 1 h, esplorativi 4 e 24 h. Le metriche di performance restano in attesa del Gruppo A.'));root.append(box);
}
function meter(parent,label,x,max,fmtValue=f){
 if(!Number.isFinite(x)||!(max>0)||x<0){parent.append(line(label,'—'));return}
 const row=el('div',null,'meter'+(x/max>=.8?' high':'')),p=el('progress');
 p.max=max;p.value=Math.min(x,max);p.setAttribute('aria-label',label);
 row.append(line(label,fmtValue(x)+' / '+fmtValue(max)),p);parent.append(row);
}
// Observed file growth only. No assumed trading schedule or forecast of provider billing.
function growthScenario(delta,seconds,used,cap){
 if(![delta,seconds,used,cap].every(Number.isFinite)||seconds<3600||used<0||cap<=0)return null;
 const rate=delta*86400/seconds,review=Math.max(0,cap*.8-used);
 return {rate,days:rate>0?review/rate:null};
}
function signedMib(x){return Number.isFinite(x)?(x>0?'+':'')+mib(x):'—'}
function growthPanel(){
 const box=block('Crescita e capacità degli archivi','risorse','wide'),c=desk.capacity,h=desk.health;
 const rows=[
 ['Principale',c?.storage?.main_total_bytes,c?.storage?.main_soft_cap_bytes,c?.growth?.main_db_bytes_change,c?.growth?.elapsed_seconds,c?.at,c?.history?.map(x=>x.main_db_bytes)],
 ['Level II',c?.storage?.depth_total_bytes,c?.storage?.depth_soft_cap_bytes,c?.growth?.depth_db_bytes_change,c?.growth?.elapsed_seconds,c?.at,c?.history?.map(x=>x.depth_db_bytes)],
 ['Mercati extra',h?.storage?.extra_total_bytes,h?.storage?.extra_soft_cap_bytes,h?.growth?.db_bytes_change,h?.growth?.elapsed_seconds,h?.at,h?.history?.map(x=>x.db_bytes)]];
 box.append(table(['Archivio','Occupato','Limite locale','Variazione file','Finestra','Ritmo / giorno¹','Giorni a revisione 80%¹'],rows.map(([name,used,cap,delta,sec,at])=>{
  const v=expired(at)?null:growthScenario(delta,sec,used,cap);
  return [name,mib(used),mib(cap),signedMib(delta),Number.isFinite(sec)?f(sec/3600)+' h':'—',v?signedMib(v.rate):'—',used>=cap*.8&&cap>0?'Soglia raggiunta':v?.days!=null?f(v.days):'—'];
 })),note('¹ Proiezione lineare del file DB nel campione B; solo campioni recenti di almeno un’ora. Non è una previsione di mercato, una garanzia di durata o un limite di fatturazione. Non sommare WAL e SHM al ritmo del file.'));
 const graphs=el('div',null,'desk-grid');
 for(const [name,,,,,,values] of rows){const p=block(name,'risorse');p.append(spark(values?.map(x=>Number.isFinite(x)?x/1048576:null)||[],name+' · MiB del file DB'));graphs.append(p)}
 box.append(graphs);return box;
}
function partitionPanel(){
 const box=block('TradingView · archivio e copie UTC','qualita','wide'),v=desk.tv,p=desk.tvPartitions;
 box.append(metrics(card('Archivio live',mib(v?.total_bytes),'DB + WAL + SHM'),card('Copie giornaliere',f(p?.days),'Giorni UTC distinti'),card('Spazio aggiuntivo',mib(p?.bytes),p?f(p.revisions)+' revisioni conservate':'Inventario non disponibile')));
 if(p)box.append(table(['Giorno UTC','Righe ultima copia','Revisioni','Spazio tutte le revisioni','Creazione ultima copia'],p.rows.map(r=>[r.day,f(r.latest.rows),f(r.revisions),mib(r.bytes),rome(r.latest.created)])),note('Manifest del Gruppo B; verifica integrità eseguita da B alla creazione, non ricontrollata dal sito. Le copie non sono nuove ricezioni, non implicano rotazione o liberazione del live. Ultime 30 giornate; spazio totale di tutte le revisioni.'));
 else box.append(note('Inventario delle copie B non disponibile.',true));
 if(v?.daily?.length)box.append(el('h3','Ricezioni nell’archivio live · UTC'),table(['Giorno UTC','Pacchetti','Stato giorno'],v.daily.map(r=>[r.day,f(r.count),r.day===v.utc_day?'Aperto · parziale':'Chiuso'])),note('Ultimi 14 giorni UTC con ricezioni presenti. Le giornate assenti non sono ricostruite; non è una misura di completezza delle sessioni.'));
 return box;
}
function marketCoverage(){
 const box=block('Ricezione e qualità per mercato','ctrader','wide'),h=desk.health,v=desk.tv;
 if(h?.rows?.length)box.append(note('Controllo cTrader al '+rome(h.at)+' · finestra di campionamento B. In assenza di eventi verificare anche la sessione di mercato.'),
 table(['Mercato','Tick cumulativi','Campione','Tick/s','Bid / Ask','Incrociati','Stato controllo'],h.rows.map(r=>[r.symbol,f(r.committed_total),f(r.sample_count)+(Number.isFinite(r.sample_seconds)?' / '+f(r.sample_seconds)+' s':''),f(r.events_per_second),f(r.bid_updates)+' / '+f(r.ask_updates),f(r.crossed_quotes),r.flags.length?r.flags.join(' · '):r.state||'—'])));
 else box.append(note('Ricezione cTrader non disponibile.',true));
 if(v?.rows?.length)box.append(el('h3','TradingView · fonti esatte'),table(['Simbolo','Pacchetti','Prima ricezione','Ultima ricezione','Conflitti','Footprint incompleto'],v.rows.map(r=>[r.symbol,f(r.count),rome(r.first),rome(r.received),f(r.conflicts),f(r.missing)])));
 return box;
}
function controlDesk(root){
 if(!privateView){controlDashboard(root);return}
 if(unavailable(root))return;
 const c=desk.capacity,h=desk.health,s=Object.values(desk.services||{}),timers=s.filter(x=>x.timer==='active').length;
 const stats=metrics(card('Timer attivi',desk.services?f(timers):'—','Programmazioni abilitate'),card('Mercati rilevati',f(h?.rows.length),'cTrader · '+rome(h?.at)),card('Pacchetti TV',f(total(desk.tv?.rows,'count')),'Archivio effettivo'),card('Verifiche',f(warnings().length),'Dati, servizi e soglie'));
 const host=block('Istanza Oracle','risorse'),storage=block('Archiviazione','qualita'),quota=block('Quote interne · UTC','risorse','half');
 if(c){
  const ram=c.ram,d=c.disk,s=c.storage;
  host.append(line('Campione',rome(c.at),expired(c.at)?'warn':''),line('Carico medio · 1 minuto',f(c.cpu.load_average?.[0])),line('CPU logiche',f(c.cpu.logical_count)));
  meter(host,'RAM occupata',ram.MemTotal-ram.MemAvailable,ram.MemTotal,mib);
  meter(host,'Disco usato',d.used_bytes,d.total_bytes,gib);host.append(line('Disponibile',gib(d.available_bytes)));
  meter(storage,'Principale',s.main_total_bytes,s.main_soft_cap_bytes,mib);meter(storage,'Book',s.depth_total_bytes,s.depth_soft_cap_bytes,mib);
  meter(storage,'Mercati extra',h?.storage?.extra_total_bytes,h?.storage?.extra_soft_cap_bytes,mib);
  meter(storage,'TradingView · file DB',desk.tv?.size,2*1024**3,mib);storage.append(note('Limiti locali. Per gli archivi cTrader sono inclusi i file di supporto.'));
  const samples=c.history;
  if(samples?.length>1)storage.append(spark(samples.map(x=>x.main_db_bytes),'Dimensione del database principale'),note('File principale · '+rome(new Date(samples[0].at_us/1000).toISOString())+' – '+rome(new Date(samples.at(-1).at_us/1000).toISOString())+' · Δ '+mib(c.growth.main_db_bytes_change)));
  quota.append(note('Unità riservate il '+c.day+' UTC. La fatturazione Cloudflare e Oracle resta da verificare.',expired(c.at)||c.day!==new Date().toISOString().slice(0,10)));
  const current=c.day===new Date().toISOString().slice(0,10)&&!expired(c.at);
  for(const [key,q] of Object.entries(c.quotas).sort((a,b)=>(b[1].configured_cap?b[1].reserved/b[1].configured_cap:0)-(a[1].configured_cap?a[1].reserved/a[1].configured_cap:0))){
   meter(quota,key.replaceAll('_',' '),q.reserved,q.configured_cap);
   quota.append(note('Residuo registrato: '+f(q.remaining)+' · '+(!current?'Campione non corrente':q.cap_mismatch?'Limiti discordanti: verificare':q.reserved>=q.configured_cap?'Soglia raggiunta':'Quota interna, non chiamate fatturate'),!current||q.cap_mismatch));
  }
 }else for(const n of [host,storage,quota])n.append(note('Campione di capacità non disponibile.',true));
 const collectors=block('Collector e attività','control','half');
 for(const [id,title] of Object.entries(serviceNames)){
  const s=desk.services?.[id],bad=s&&(s.state==='failed'||s.result&&s.result!=='success');
  const row=el('details',null,'unit');const summary=el('summary');
  const label=!s?'—':bad?'Errore':s.state==='active'?'Attivo':s.timer==='active'?(s.result==='success'?'Ultimo esito OK':'Programmata'):'Inattivo';
  summary.append(line(title,label,bad?'warn':s?.state==='active'||s?.result==='success'?'positive':'muted'));
  row.append(summary,note('Timer '+(s?.timer||'—')+' · Ultima esecuzione conclusa '+(s?.last||'—')+' · Esito '+(s?.result||'—')));collectors.append(row);
 }
 const refresh=action('Aggiorna riepilogo',()=>refreshDesk(true));const top=el('div',null,'refresh-row');top.append(note('Lettura ogni minuto a pagina visibile. I controlli del broker sono aggiornati ogni 5 minuti.'),refresh);
 const cloud=block('Cloudflare · MAIN','risorse'),cf=desk.cloud;
 if(cf)cloud.append(note('Misura del Gruppo B al '+rome(cf.at)+' · cumulato UTC. Rilevazione fissa.'),line('Richieste Workers',f(cf.requests)),line('Errori Workers',f(cf.errors)),line('Righe D1 lette',f(cf.reads)),line('Righe D1 scritte',f(cf.writes)));
 else cloud.append(note('Nessuna misura Cloudflare verificata.'));
 const state=block('Versioni e costi','roadmap');state.append(line('Gruppo C','C-R2-NEW.013'),line('Base infrastruttura','R2-NEW.085'),line('Science',desk.science?.version),line('Costi effettivi','Non verificati'),note('Le rilevazioni di utilizzo non certificano la fattura.'),jump('Apri roadmap','roadmap'));
 root.append(stats,top,grid(host,storage,growthPanel(),partitionPanel(),alertsPanel(),collectors,quota,cloud,state,brokerCard()));
}
function dataDesk(root){
 if(!privateView){quality(root);fxQuality(root);return}
 if(unavailable(root))return;
 const b=desk.backup;
 const n=block('Fonti e copertura','qualita','wide');
 const list=[[origin==='local'?'COT · importazione':'CFTC · finestra corrente',f(data?.rows?.length),rome(statusB?.generated_at),'Report COT'],['BCE',f(fxData?.pairs?.reduce((s,x)=>s+x.history.length,0)),rome(fxData?.generated_at),'Cambi giornalieri'],
 ['cTrader',f(total(desk.health?.rows,'committed_total')),rome(desk.health?.at),'Tick cumulativi'],['TradingView',f(total(desk.tv?.rows,'count')),rome(desk.tv?.rows.map(r=>r.received).sort().at(-1)),'Pacchetti M5'],
 ['Myfxbook',f(desk.retail?.count),rome(desk.retail?.at),desk.retail?.count===0?'Nessuno snapshot':'Righe sentiment']];
 for(const k of ['fred','eia'])list.push([names[k],f(total(desk[k],'count')),rome(desk[k]?.map(r=>r.received).sort().at(-1)),'Serie × periodo']);
 n.append(table(['Fonte','Quantità','Ultimo controllo o ricezione','Unità'],list),note('Le quantità hanno unità e frequenze diverse. La ricezione è distinta dalla data del dato.'));
 const history=block('Storico dal backup B','cot','wide');
 if(b)history.append(note('Copia del '+rome(b.at)+' · valori storici fissi, non conteggi correnti. Le tassonomie COT possono sovrapporsi.'),
 table(['Fonte','Serie','Righe','Ultima data'],b.rows.map(r=>[r.source,r.series,f(r.count),r.last?.slice(0,10)])));
 else history.append(note('Backup non disponibile.',true));
 const m1=block('Copertura M1 · backup B .082','ctrader','wide');
 if(b?.markets)m1.append(table(['Mercato','Minuti distinti','Prima chiusura','Ultima chiusura','Ultima acquisizione'],b.markets.map(r=>[r.symbol,f(r.count),rome(r.first),rome(r.last),rome(r.received)])),note('Snapshot storico. Zero minuti indica assenza nel backup, senza conclusioni sul feed live.'));else m1.append(note('Copertura M1 non disponibile.',true));
 const extra=el('details');extra.append(el('summary','Controlli CFTC e BCE'));quality(extra);fxQuality(extra);
 root.append(grid(n,marketCoverage(),m1,partitionPanel(),history,institutional()),extra,jump('Controlla collector e quote','control'));
}

// On-demand preview of the same public routes. Private HTML forbids frames.
function previewLayout(root){
 const p=block('Anteprima su altri schermi','mercati'),bar=el('div',null,'chart-toolbar');
 const sizes=[[320,640],[375,667],[390,844],[768,1024],[844,390],[1024,768],[1280,800],[1440,900],[1920,1080]];
 const size=el('select'),route=el('select'),box=el('div',null,'screen-preview'),status=note('');
 size.setAttribute('aria-label','Dimensioni dello schermo');route.setAttribute('aria-label','Pagina in anteprima');
 for(const [w,h] of sizes){const o=el('option',w+' × '+h+' px');o.value=String(w);size.append(o)}
 for(const [key,name] of pages)if(key!=='admin'){const o=el('option',name);o.value=key;route.append(o)}
 size.value='390';route.value='home';
 function show(){
  const [w,h]=sizes.find(pair=>String(pair[0])===size.value)||sizes[2];
  if(!pages.some(([k])=>k===route.value&&k!=='admin'))return;
  const frame=el('iframe');frame.title='Anteprima REMURA';frame.width=String(w);frame.height=String(h);
  frame.src='./#'+route.value;status.textContent=w+' × '+h+' px · trascina per esplorare gli schermi più grandi.';
  box.replaceChildren(frame);
 }
 bar.append(size,route,action('Mostra anteprima',show));p.append(note('Verifica la disposizione delle schede pubbliche a diverse larghezze. La simulazione mantiene il browser in uso.'),bar,status,box);
 root.append(p);
}
