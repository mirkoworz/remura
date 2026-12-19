'use strict';
const iconPaths={ctrader:'M4 20V4 M10 17V7 M16 20V3 M22 16V9 M1 9h6 M7 12h6 M13 6h6 M19 13h5',home:'M3 11 12 3 21 11 M5 10v11h14V10 M10 21v-7h4v7',radar:'M3 21C6 10 13 5 21 3c-3 6-5 12-4 18z',mercati:'M4 20v-6 M9 20V9 M14 20V4 M19 20V12',cot:'M3 9 12 3 21 9 M4 10h16 M6 10v9 M10 10v9 M14 10v9 M18 10v9 M3 21h18',tradingview:'M5 3v18 M3 8h4v8H3z M12 2v20 M10 5h4v7h-4z M19 3v18 M17 11h4v7h-4z',prezzi:'M3 17 8 11 13 14 21 5 M15 5h6v6',science:'M9 3h6 M10 3v7L4 20h16l-6-10V3 M8 16h8',segnali:'M4 17h16l-2-3V9a6 6 0 0 0-12 0v5z M10 21h4',backtest:'M3 12a9 9 0 1 1 3 7 M3 5v7h7 M12 7v5l4 2',macro:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18 M3 12h18 M12 3c-5 5-5 13 0 18 M12 3c5 5 5 13 0 18',control:'M12 2v4 M12 18v4 M2 12h4 M18 12h4 M5 5l3 3 M16 16l3 3 M19 5l-3 3 M8 16l-3 3 M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10',risorse:'M3 4h18v7H3z M3 14h18v7H3z M6 7h1 M6 17h1',qualita:'M12 3 21 8 12 13 3 8z M3 12l9 5 9-5 M3 16l9 5 9-5',admin:'M12 3 21 7v6c0 4-5 7-9 9-4-2-9-5-9-9V7z M8 12l3 3 5-6',roadmap:'M5 3v19 M5 4c5-4 9 4 15 0v11c-6 4-10-4-15 0',retail:'M8 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M2 21v-3a6 6 0 0 1 12 0v3 M16 4a4 4 0 0 1 0 8 M17 15a5 5 0 0 1 5 5'};
function navIcon(id){const ns='http://www.w3.org/2000/svg',s=document.createElementNS(ns,'svg'),p=document.createElementNS(ns,'path');s.setAttribute('viewBox','0 0 24 24');s.setAttribute('class','nav-icon');s.setAttribute('aria-hidden','true');s.setAttribute('fill','none');s.setAttribute('stroke','currentColor');s.setAttribute('stroke-width','1.65');s.setAttribute('stroke-linecap','round');s.setAttribute('stroke-linejoin','round');p.setAttribute('d',iconPaths[id]||iconPaths.mercati);s.append(p);return s}
function panel(title,link,cls){const n=el('article',null,'card '+cls),h=el('div',null,'panel-head');const heading=el('h2');heading.append(navIcon(link||'qualita'),el('span',title));h.append(heading);if(link){const a=el('a','Apri scheda →');a.href='#'+link;h.append(a)}n.append(h);return n}
function changeRate(p){const a=p.history.at(-1),b=p.history.at(-2);return a&&b?100*(Number(a.rate)/Number(b.rate)-1):null}
function changeLabel(v){return v===null?'—':(v>0?'+':'')+f(v)+'%'}
const watchKey='remura.watch.bce.v1',watchAllowed=['EURUSD','EURGBP','EURJPY','EURCHF','EURCAD','EURAUD','EURNZD'];
function normalizeWatch(v){return Array.isArray(v)?[...new Set(v.filter(x=>watchAllowed.includes(x)))]:watchAllowed.slice()}
let favoritePairs=watchAllowed.slice(),chartWindow=30;
try{const saved=localStorage.getItem(watchKey);if(saved!==null)favoritePairs=normalizeWatch(JSON.parse(saved))}catch(e){}
function setFavorite(pair){if(!watchAllowed.includes(pair))return;favoritePairs=favoritePairs.includes(pair)?favoritePairs.filter(x=>x!==pair):[...favoritePairs,pair];try{localStorage.setItem(watchKey,JSON.stringify(favoritePairs))}catch(e){}render()}
function homeDashboard(root){
 const m=groups(),g=el('div',null,'home-grid'),k=el('div',null,'home-kpis'),pairs=fxData?.pairs||[],covered=pairs.filter(p=>p.history.length);
 k.append(privateView?card('Mercati cTrader',f(desk?.health?.rows.length),'Controllo broker'):card('Cambi BCE',fxData?String(covered.length):'—','Serie giornaliere'),card('Contratti COT',data?String(m.size):'—','Report CFTC'),privateView?card('Pacchetti TV',f(total(desk?.tv?.rows,'count')),'TradingView M5'):card('Mercati previsti','48','Piano di raccolta'),card('Segnali validati','—','Ricerca in corso, nessuna stima'));k.id='home-summary';g.append(k);
 const chart=panel('Riferimenti giornalieri BCE','prezzi','home-chart'),watch=panel('Watchlist BCE','prezzi','home-watch'),heat=panel('Variazioni BCE','prezzi','home-panel'),radar=panel('Shark Radar · contesto COT','radar','home-panel'),cotPanel=panel('Institutional · COT','cot','home-institutional');
 if(covered.length){
 const sel=el('select');sel.setAttribute('aria-label','Mercato grafico BCE');for(const p of covered){const o=el('option',p.pair);o.value=p.pair;sel.append(o)}if(!covered.some(p=>p.pair===fxPriceSelected))fxPriceSelected=covered[0].pair;sel.value=fxPriceSelected;sel.onchange=()=>{fxPriceSelected=sel.value;render()};const p=covered.find(p=>p.pair===fxPriceSelected),r=p.history.at(-1);const toolbar=el('div',null,'chart-toolbar');toolbar.append(sel);const range=el('select');range.setAttribute('aria-label','Intervallo storico BCE');for(const n of [10,30,90]){const o=el('option',n===90?'Tutto lo storico':n+' rilevazioni');o.value=String(n);range.append(o)}range.value=String(chartWindow);range.onchange=()=>{chartWindow=Number(range.value);render()};toolbar.append(range);chart.append(toolbar,el('div',r.rate,'metric'),el('p',p.pair+' · '+r.date+' · '+changeLabel(changeRate(p))+' vs precedente','muted'),fxChart(p.history.slice(-chartWindow)),el('p','European Central Bank · dati giornalieri, non quotazione live','muted'));const age=(Date.now()-Date.parse(fxData.generated_at))/3600000;if(fxError||age>26||age<0||fxAge(r.date)>4||fxAge(r.date)<0||p.state==='review_required')chart.append(el('p','Attenzione: verificare freschezza dello snapshot BCE. '+(fxError||''),'muted'));
 const w=el('div',null,'watch-rows');for(const p of covered.filter(p=>favoritePairs.includes(p.pair))){const row=el('div',null,'watch-row'),star=el('button','★','star');star.type='button';star.setAttribute('aria-label','Rimuovi '+p.pair+' dai preferiti');star.onclick=()=>setFavorite(p.pair);const select=el('button',p.pair,'watch-symbol');select.type='button';select.onclick=()=>{fxPriceSelected=p.pair;render()};const v=changeRate(p);row.append(star,select,el('span',p.history.at(-1).rate,'watch-rate'),el('span',changeLabel(v),v>0?'positive':v<0?'negative':'muted'));w.append(row)}if(!w.children.length)w.append(el('p','Nessun preferito. Aggiungi un mercato dal menu sotto.','muted'));const add=el('details');add.append(el('summary','Personalizza watchlist'));for(const p of covered){const b=el('button',(favoritePairs.includes(p.pair)?'★ ':'☆ ')+p.pair,'favorite-option');b.type='button';b.setAttribute('aria-pressed',String(favoritePairs.includes(p.pair)));b.onclick=()=>setFavorite(p.pair);add.append(b)}watch.append(w,add,el('p','Preferenze salvate solo nel browser, se disponibile.','muted'));const grid=el('div',null,'heatmap');for(const p of covered){const v=changeRate(p);const cell=el('div',null,'heat-cell '+(v>0?'up':v<0?'down':'flat'));cell.append(el('span',p.pair),el('strong',changeLabel(v)));grid.append(cell)}heat.append(grid,el('p','Variazione rispetto alla precedente rilevazione disponibile, non performance intraday.','muted'));
 }else{for(const n of [chart,watch,heat])n.append(el('p',fxError||'Snapshot BCE non ancora disponibile.','muted'))}
 const latest=[...m.values()].filter(a=>a.length).map(a=>{const r=a.at(-1),q=stats(r),p=a.length>1?stats(a.at(-2)):null;return {r,q,delta:p?q.map((v,i)=>v-p[i]):null}});
 const ranked=latest.filter(x=>x.delta).sort((a,b)=>Math.max(...b.delta.map(Math.abs))-Math.max(...a.delta.map(Math.abs))).slice(0,5);
 if(ranked.length){const list=el('div',null,'signal-list');for(const x of ranked.slice(0,3))list.append(cotMovementCard(x,false));radar.append(list,el('p','Movimenti COT descrittivi; non segnali validati.','muted'));}else radar.append(el('p','Nessun movimento disponibile.','muted'));
 if(latest.length){const list=el('div',null,'signal-list');for(const x of latest.slice(0,4)){const item=el('div',null,'signal-row');item.append(el('h3',x.r.market_name),el('p',fields[x.r.series][0]+' '+f(x.q[0])+'% · '+fields[x.r.series][1]+' '+f(x.q[1])+'%'),el('p','Report '+x.r.report_date));list.append(item)}cotPanel.append(list,el('p','Anteprima di 4 contratti; elenco completo nella scheda COT.','muted'));}else cotPanel.append(el('p','Nessun report disponibile.','muted'));
 if(privateView){g.append(candleCard(),brokerCard(),heat,radar,cotPanel,chart,watch)}else g.append(chart,watch,heat,radar,cotPanel);root.append(g);const imp=el('details');imp.append(el('summary','Importa snapshot COT locale'));sourceControls(imp);root.append(imp);
}
function initShell(){
 const sidebar=by('sidebar'),toggle=by('menu-toggle'),links=[...by('nav').querySelectorAll('a')],bottom=[...by('bottom-nav').querySelectorAll('a')],input=by('page-find'),options=by('page-options');
 for(const a of [...links,...bottom])a.prepend(navIcon(a.hash.slice(1)));
 for(const [,name] of pages){const o=el('option');o.value=name;options.append(o)}
 const searchToggle=by('search-toggle'),box=by('search-box');
 const showSearch=()=>{box?.classList.toggle('is-open');searchToggle?.setAttribute('aria-expanded',String(box?.className.includes('is-open')));input.focus()};
 if(searchToggle)searchToggle.onclick=showSearch;
 window.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();if(!box?.className.includes('is-open'))showSearch();else input.focus()}if(e.key==='Escape')close()});
 const close=()=>{box?.classList.remove('is-open');searchToggle?.setAttribute('aria-expanded','false');sidebar.classList.remove('is-open');toggle.setAttribute('aria-expanded','false')};
 const update=()=>{const id=pages.some(p=>'#'+p[0]===location.hash)?location.hash:'#home';for(const a of bottom){if(a.hash===id)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current')}close()};
 const closeButton=by('menu-close');if(closeButton)closeButton.onclick=()=>{close();toggle.focus()};
 toggle.onclick=()=>{const open=sidebar.classList.toggle('is-open');toggle.setAttribute('aria-expanded',String(open));if(open&&closeButton)closeButton.focus()};
 for(const a of [...links,...bottom])a.addEventListener('click',close);
 function search(){const v=input.value.trim().toLocaleLowerCase('it');if(!v)return;const sym=marketUniverse().find(x=>x.symbol.toLowerCase()===v.replace('/',''));if(sym){marketSearch='';marketKind='Tutti';marketSelection=sym.symbol;location.hash='mercati';input.value='';close();render();return}const exact=pages.find(p=>p[1].toLocaleLowerCase('it')===v||p[0]===v),matches=pages.filter(p=>p[1].toLocaleLowerCase('it').includes(v));const target=exact||(matches.length===1?matches[0]:null);if(target){location.hash=target[0];input.value='';input.setCustomValidity('')}else{input.setCustomValidity('Seleziona una scheda dai suggerimenti');input.reportValidity()}}
 input.addEventListener('input',()=>input.setCustomValidity(''));input.addEventListener('change',()=>{if(pages.some(p=>p[1]===input.value))search()});input.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();search()}});
 const skip=document.querySelector('.skip');skip.addEventListener('click',e=>{e.preventDefault();by('main').focus();by('main').scrollIntoView({block:'start'})});
 window.addEventListener('hashchange',update);update();
}
if(typeof document!=='undefined')document.addEventListener('DOMContentLoaded',initShell);

function publicSourceHealth(now=Date.now()){
 const age=t=>t&&Number.isFinite(Date.parse(t))?(now-Date.parse(t))/3600000:null;
 const ca=age(statusB?.generated_at),fa=age(fxData?.generated_at);
 const cotRows=origin==='published'?(data?.rows||[]):[];
 const markets=origin==='published'?(statusB?.markets||[]):[];
 const pairs=fxData?.pairs||[];
 const state=(n,a,error)=>error?'Errore di caricamento':!n?'Non disponibile':a===null||a<0||a>26?'Da verificare':'Snapshot disponibile';
 return {cotRows,markets,pairs,cotAge:ca,fxAge:fa,cotState:state(cotRows.length,ca,feedError),fxState:state(pairs.filter(p=>p.history.length).length,fa,fxError)};
}
function healthBar(parent,label,done,total,note){
 const row=el('div',null,'health-row'),head=el('div',null,'health-head');head.append(el('span',label),el('strong',total?done+' / '+total:'—'));row.append(head);
 if(total){const progress=el('progress');progress.max=total;progress.value=done;progress.setAttribute('aria-label',label+' '+done+' su '+total);row.append(progress)}
 row.append(el('p',note,'muted'));parent.append(row);
}
function controlDashboard(root){
 const s=publicSourceHealth(),g=el('div',null,'control-grid'),k=el('div',null,'home-kpis');
 const nfx=s.pairs.reduce((n,p)=>n+p.history.length,0),nc=s.cotRows.length;
 k.append(card('Fonti pubbliche caricate',String(Number(nc>0)+Number(nfx>0))+' / 2','Caricamento snapshot nel browser, non stato dei collector'),
 card('Osservazioni pubbliche',nc||nfx?String(nc+nfx):'—','COT + BCE, unità e frequenze differenti'),
 card('Telemetria privata','—','Non collegata al LAB pubblico'),card('Costi effettivi','—','Fatturazione non verificata'));g.append(k);
 const sources=panel('Stato delle fonti','qualita','control-half');
 const items=[['CFTC',s.cotState,statusB?.generated_at||'—',s.cotAge],['BCE',s.fxState,fxData?.generated_at||'—',s.fxAge]];
 for(const [name,state,t,a] of items){const row=el('div',null,'source-health'),title=el('div',null,'health-head');title.append(el('strong',name),el('span',state,state==='Snapshot disponibile'?'health-ok':'health-warn'));row.append(title,el('p','Esportazione · '+rome(t),'muted'),el('p',a===null?'Età non disponibile':a<0?'Orologio non coerente':'Età export: '+f(a)+' ore','muted'));sources.append(row)}
 const refresh=el('button','Ricarica fonti pubbliche');refresh.type='button';refresh.onclick=()=>refreshDesk(true);sources.append(refresh,el('p','Soglia di 26 ore diagnostica: non è un SLA o un controllo del calendario di mercato.','muted'));
 const coverage=panel('Copertura dati pubblici','qualita','control-half');
 healthBar(coverage,'Contratti COT con report',s.markets.filter(m=>m.state!=='missing').length,s.markets.length,'Stato al momento dell’export');
 healthBar(coverage,'Contratti allineati al calendario atteso',s.markets.filter(m=>m.state==='up_to_expected').length,s.markets.length,'Calendario provvisorio; non certifica qualità globale');
 healthBar(coverage,'Coppie BCE con storico',s.pairs.filter(p=>p.history.length).length,s.pairs.length,'Riferimenti giornalieri, non prezzi negoziabili');
 const infra=panel('Infrastruttura e collector','risorse','control-half');
 infra.append(table(['Componente','Disponibilità in LAB'],[['Oracle / CPU / RAM / Disco','Telemetria privata'],['Database / crescita / backup','Telemetria privata'],['Collector cTrader / Level II','Feed privato non pubblicato'],['TradingView','Non collegato al LAB'],['Cloudflare / quote / fatturazione','Non verificate in tempo reale'],['GitHub / SentinelX','Amministrazione nativa']]),el('p','Il report capacità del Gruppo B resta su Oracle. Nessuna percentuale inventata.','muted'));
 const dep=panel('Deployment e sincronizzazione','roadmap','control-half');
 dep.append(table(['Voce','Stato'],[['Ambiente','Cloudflare LAB · asset statici'],['Pubblicatore nativo','Programmato · test isolati'],['Sincronizzazione periodica','Non attivata'],['Credenziale LAB dedicata','Da configurare'],['Versione software','Vedi barra superiore']]),el('p','La ricarica delle fonti legge gli snapshot già pubblicati: non lancia i collector.','muted'));
 g.append(sources,coverage,infra,dep);root.append(g);
}

function marketUniverse(){
 const core=fxPairs.map(symbol=>({symbol,kind:'Forex',scope:'Core'}));
 for(const [id,code] of others){const symbol=id==='GER30'?'DAX40':id;const kind=['XAUUSD','XAGUSD'].includes(symbol)?'Metalli':['US500','NAS100','US30','DAX40'].includes(symbol)?'Indici':'Complementari';core.push({symbol,kind,scope:kind==='Complementari'?'Complementare':'Core',cot:code})}
 core.push({symbol:'QQQ',kind:'ETF',scope:'Piano 48'});
 for(const root of ['NQ','ES','YM','GC','SI','CL','6E','6B','6J'])core.push({symbol:root+'1!',kind:'Future continuo',scope:'Piano 48'});
 for(const root of ['MNQ','MES','MYM','MGC','SIL','MCL','M6E','M6B','MJY'])core.push({symbol:root+'1!',kind:'Micro future continuo',scope:'Compatibilità Pine · verificare ricezione'});
 return core;
}
let marketSelection='EURUSD',marketSearch='',marketKind='Tutti';
function marketDashboard(root){
 const universe=marketUniverse(),g=el('div',null,'market-grid'),counts=el('div',null,'home-kpis');
 counts.append(card('Universo raccolta previsto','48','Non equivale a feed attivi'),card('Catalogo core e extra','38','34 core + 4 complementari'),card('Micro futures candidati','9','Compatibilità Pine · MNQ1! ammesso al test'),card('Prezzi pubblici BCE',fxData?String(fxData.pairs.filter(p=>p.history.length).length):'—','Riferimenti giornalieri, non live'));g.append(counts);
 const list=panel('Seleziona mercato',null,'market-wide');
 const filter=el('input');filter.type='search';filter.value=marketSearch;filter.placeholder='EURUSD, QQQ, MNQ1!…';filter.setAttribute('aria-label','Cerca mercato');
 const kind=el('select');kind.setAttribute('aria-label','Tipo mercato');for(const v of ['Tutti',...new Set(universe.map(x=>x.kind))]){const o=el('option',v);o.value=v;kind.append(o)}kind.value=marketKind;
 const select=el('select');select.setAttribute('aria-label','Strumento selezionato');
 function fill(){const items=universe.filter(x=>(marketKind==='Tutti'||x.kind===marketKind)&&x.symbol.toLowerCase().includes(marketSearch.toLowerCase()));select.replaceChildren();if(!items.length){const o=el('option','Nessun risultato');o.value='';select.append(o);select.disabled=true;return}select.disabled=false;for(const x of items){const o=el('option',x.symbol+' · '+x.kind);o.value=x.symbol;select.append(o)}select.value=items.some(x=>x.symbol===marketSelection)?marketSelection:items[0].symbol}
 const open=el('button','Apri scheda');open.type='button';open.onclick=()=>{if(select.value&&universe.some(x=>x.symbol===select.value)){marketSelection=select.value;render()}};
 filter.oninput=()=>{marketSearch=filter.value;fill()};kind.onchange=()=>{marketKind=kind.value;fill()};fill();
 const tools=el('div',null,'chart-toolbar');tools.append(filter,kind,select,open);list.append(tools);g.append(list);
 const m=universe.find(x=>x.symbol===marketSelection)||universe[0],title=panel(m.symbol+' · '+m.kind,null,'market-wide');
 title.append(note(m.scope+' · mercato e fonte sono indicati separatamente.'));
 const p=fxData?.pairs.find(x=>x.pair===m.symbol),last=p?.history.at(-1),price=panel('Prezzi e storico','prezzi','market-half'),cotPanel=panel('Posizionamento COT','cot','market-half');
 if(last){price.append(el('div',last.rate,'metric'),el('p','BCE · '+last.date+' · '+changeLabel(changeRate(p))+' vs precedente','muted'),fxChart(p.history),el('p','Esportazione · '+rome(fxData.generated_at)+' · riferimento giornaliero, non prezzo negoziabile.','muted'));if(fxError||fxAge(last.date)>4||fxAge(last.date)<0||p.state==='review_required'||(Date.now()-Date.parse(fxData.generated_at))/3600000>26)price.append(el('p','Verificare freschezza BCE.','muted'))}else price.append(el('p','Nessun prezzo pubblico disponibile per questo strumento. Non sostituito con altri mercati.','muted'));
 if(m.kind==='Forex'){const v=pairSeries(m.symbol,data?.rows||[]);if(v.length)cotPanel.append(table(['Report','Asset Manager · pp','Leveraged Funds · pp'],v.slice().reverse().map(x=>[x.date,...x.net.map(f)])));else cotPanel.append(el('p','Nessun report comune disponibile.'));cotPanel.append(el('p','Differenza dei netti/OI dei futures valutari; USD riferimento zero. Non flusso spot, non segnale.','muted'))}
 else if(m.cot){const a=[...groups().values()].find(x=>x.at(-1)?.instrument===m.cot);if(a?.length){const r=a.at(-1),k=fields[r.series];cotPanel.append(el('p','Contratto di riferimento: '+r.market_name+' · '+r.instrument,'muted'),table(['Report',k[0]+' netto %',k[1]+' netto %'],a.slice().reverse().map(x=>[x.report_date,...stats(x).map(f)])));}else cotPanel.append(el('p','Report non disponibile.'));cotPanel.append(el('p','Riferimento futures distinto dal mercato selezionato.','muted'))}
 else cotPanel.append(el('p','Nessun mapping COT verificato per questo strumento. Non ereditato da indice, ETF, future standard o micro.','muted'));
 const live=panel('Order Flow e prezzi intraday','tradingview','market-wide');
 if(privateView){
  const r=desk?.health?.rows.find(x=>x.symbol===m.symbol);
  if(r)live.append(line('Tick cTrader',f(r.committed_total)),line('Aggiornamenti Bid / Ask',f(r.bid_updates)+' / '+f(r.ask_updates)),note('Campione di '+f(r.sample_seconds)+' secondi al '+rome(desk.health.at),expired(desk.health.at)),jump('Dettaglio cTrader','ctrader'));
  else live.append(note('Nessun controllo cTrader disponibile per questo mercato.'));
  if(marketHistorySymbols.includes(m.symbol))live.append(candleCard(m.symbol));
  else live.append(note('Storico cTrader non collegato per questo mercato.'));
  const tvId={EURUSD:'FX:EURUSD',GBPUSD:'FX:GBPUSD',AUDUSD:'FX:AUDUSD',NZDUSD:'FX:NZDUSD',USDJPY:'FX:USDJPY',USDCAD:'FX:USDCAD',USDCHF:'FX:USDCHF',QQQ:'BATS:QQQ','NQ1!':'CME_MINI_DL:NQ1!','MNQ1!':'CME_MINI_DL:MNQ1!'}[m.symbol];
  const tv=desk?.tv?.rows.find(x=>tvId&&x.symbol===tvId);
  const tvBox=block('TradingView · M5','tradingview');
  if(tv)tvBox.append(line('Identità feed',tv.symbol),line('Pacchetti',f(tv.count)),line('Ultima chiusura',rome(tv.close)),line('Ultima ricezione',rome(tv.received)),note(tvFeedNote(tv.symbol)),line('Conflitti',f(tv.conflicts)),note('Feed distinto da cTrader. Idoneità dichiarata, nessun segnale validato.'),jump('Dettaglio TradingView','tradingview'));
  else tvBox.append(note('Nessuna ricezione con mapping verificato per questo mercato.'));
  live.append(tvBox);
  const links=el('div',null,'chart-toolbar');
  for(const code of (m.kind==='Forex'?[currencies[m.symbol.slice(0,3)],currencies[m.symbol.slice(3)]]:[m.cot]).filter(Boolean)){
   const a=[...groups().values()].find(x=>x.at(-1)?.instrument===code);
   if(a?.length){const r=a.at(-1),link=jump(r.market_name+' · storico COT','cot');link.onclick=()=>{selected=r.series+':'+r.instrument};links.append(link)}
  }
  cotPanel.append(links);
 }else live.append(table(['Metrica','Stato'],[['Bid / Ask / spread','Feed privato non collegato'],['M1 / M5 / M15 / H1','Non disponibili nel LAB'],['Volume / CVD / delta','Non disponibili'],['VWAP / sessioni / volatilità','Non disponibili'],['Level II','Nessun book pubblico'],['Anomalie validate','Nessun risultato pubblicato']]),el('p','I campi mancanti non sono zero. Micro e standard, ETF, CFD e indici restano serie distinte.','muted'));
 g.append(title,price,cotPanel,live);root.append(g);
}

function cotMovementCard(x,withChart){
 const item=el('article',null,'signal-row'),body=el('div'),meta=el('div',null,'signal-meta'),r=x.r,k=fields[r.series];
 meta.append(el('span',r.report_date+' · CFTC'),el('span','Descrittivo','signal-chip'));
 body.append(el('h3',r.market_name),meta);
 const moves=el('div',null,'signal-moves');
 for(let i=0;i<2;i++){const a=el('div'),v=x.delta?.[i];a.append(el('small',k[i]),el('strong',v==null?'—':(v>0?'+':'')+f(v)+' pp',v>0?'positive':v<0?'negative':'muted'));moves.append(a)}
 body.append(moves);const link=el('a','Approfondisci COT →');link.href='#cot';link.onclick=()=>{selected=r.series+':'+r.instrument};body.append(link);item.append(body);
 if(withChart&&x.a?.length>1){const spark=el('div',null,'sparkline');spark.append(chart(x.a.slice(-9)),el('p','Netto / OI · ultimi report','dashboard-note'));item.append(spark)}
 return item;
}
let radarCategory='Tutti',radarOrder='Variazione assoluta';
function radarDashboard(root){
 const all=[...groups().values()].filter(a=>a.length).map(a=>{const r=a.at(-1),q=stats(r),p=a.length>1?stats(a.at(-2)):null;return {r,q,a,delta:p?q.map((v,i)=>v-p[i]):null}});
 const g=el('div',null,'radar-grid'),k=el('div',null,'home-kpis');
 k.append(card('Contratti COT',data?String(all.length):'—','Ultimo report disponibile'),card('Confronti disponibili',data?String(all.filter(x=>x.delta).length):'—','Report precedenti disponibili'),card('Segnali validati','—','Nessun risultato pubblicato'),card('Affidabilità','—','Non ancora calibrata'));g.append(k);
 const filters=panel('Filtri Shark Radar',null,'radar-wide'),toolbar=el('div',null,'chart-toolbar'),search=el('input');search.type='search';search.placeholder='Cerca contratto…';search.value=radarFilter;search.setAttribute('aria-label','Filtra contratti');
 const category=el('select');category.setAttribute('aria-label','Categoria COT');for(const v of ['Tutti','TFF','Disaggregated']){const o=el('option',v);o.value=v;category.append(o)}category.value=radarCategory;
 const order=el('select');order.setAttribute('aria-label','Ordina movimenti');for(const v of ['Variazione assoluta','Data report','Nome']){const o=el('option',v);o.value=v;order.append(o)}order.value=radarOrder;
 const reset=el('button','Reimposta');reset.type='button';toolbar.append(search,category,order,reset);filters.append(toolbar,el('p','Fonte CFTC · report disponibili, non stream intraday. Nessuna inferenza sull’identità degli operatori.','muted'));g.append(filters);
 const stream=panel('Movimenti COT osservati',null,'radar-stream'),out=el('div',null,'signal-list');stream.append(out);
 const side=panel('Distribuzione e validazione',null,'radar-side');
 healthBar(side,'Contratti TFF',all.filter(x=>x.r.series==='cot_tff').length,all.length,'Asset Manager e Leveraged Funds');
 healthBar(side,'Contratti Disaggregated',all.filter(x=>x.r.series==='cot_disagg').length,all.length,'Managed Money e Producer/Merchant');
 side.append(el('h2','Segnali intraday'),el('p','Non collegati. Divergenze CVD, assorbimenti, sweep e anomalie di volume saranno mostrati soltanto con evidenze verificabili.','muted'),el('h2','Conferme scientifiche'),el('p','Nessun segnale validato. Le variazioni COT descrivono il posizionamento.','muted'));
 const rank=x=>x.delta?Math.max(...x.delta.map(Math.abs)):-1;
 function update(){radarFilter=search.value;radarCategory=category.value;radarOrder=order.value;const rows=all.filter(x=>(radarCategory==='Tutti'||x.r.series===(radarCategory==='TFF'?'cot_tff':'cot_disagg'))&&(x.r.market_name+' '+x.r.instrument).toLowerCase().includes(radarFilter.toLowerCase()));rows.sort(radarOrder==='Nome'?(a,b)=>a.r.market_name.localeCompare(b.r.market_name):radarOrder==='Data report'?(a,b)=>b.r.report_date.localeCompare(a.r.report_date):(a,b)=>rank(b)-rank(a));out.replaceChildren();if(!rows.length)out.append(el('p','Nessun movimento disponibile per i filtri selezionati.','muted'));for(const x of rows)out.append(cotMovementCard(x,true))}
 search.oninput=update;category.onchange=update;order.onchange=update;reset.onclick=()=>{search.value='';category.value='Tutti';order.value='Variazione assoluta';update()};update();g.append(stream,side);root.append(g);
}
