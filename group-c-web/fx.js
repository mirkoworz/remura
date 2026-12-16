'use strict';
let fxData=null,fxError='',fxPriceSelected='EURUSD';
function validateFx(d){
 const pairs=['EURUSD','EURGBP','EURJPY','EURCHF','EURCAD','EURAUD','EURNZD'];
 const ts=x=>typeof x==='string'&&/(Z|[+-]\d\d:\d\d)$/.test(x)&&Number.isFinite(Date.parse(x));
 const day=x=>typeof x==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(x)&&Number.isFinite(Date.parse(x))&&new Date(x).toISOString().slice(0,10)===x;
 if(!d||d.schema!=='remura.public.fx.v1'||d.data_kind!=='official_reference_rate'||d.attribution!=='European Central Bank'||!ts(d.generated_at)||!Array.isArray(d.pairs)||d.pairs.length!==7)throw Error('Schema BCE non valido');
 const seen=new Set();
 for(const p of d.pairs){
  if(!pairs.includes(p.pair)||seen.has(p.pair)||!['available','missing','review_required'].includes(p.state)||!Array.isArray(p.history)||p.history.length>90||Boolean(p.history.length)!==(p.state!=='missing'))throw Error('Coppia BCE non valida');
  seen.add(p.pair);let prev='';
  for(const r of p.history){
   if(!day(r.date)||r.date<=prev||typeof r.rate!=='string'||r.rate.length>32||!/^[0-9]+(?:\.[0-9]+)?$/.test(r.rate)||!Number.isFinite(Number(r.rate))||Number(r.rate)<=0||!ts(r.first_observed_at)||Date.parse(r.first_observed_at)<Date.parse(r.date)||Date.parse(r.first_observed_at)>Date.parse(d.generated_at)||!Number.isSafeInteger(r.revision)||r.revision<0)throw Error('Rilevazione BCE non valida');
   prev=r.date;
  }
 }
 return d;
}
function fxAge(date,now=Date.now()){return Math.floor((Date.parse(new Date(now).toISOString().slice(0,10))-Date.parse(date))/86400000)}
function fxChart(rows){
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 640 220');svg.setAttribute('role','img');svg.setAttribute('aria-label','Storico tassi BCE giornalieri; valori esatti nella tabella');
 if(rows.length<2)return svg;
 const v=rows.map(r=>Number(r.rate)),lo=Math.min(...v),hi=Math.max(...v),span=Date.parse(rows.at(-1).date)-Date.parse(rows[0].date);
 const line=document.createElementNS(ns,'polyline');line.setAttribute('fill','none');line.setAttribute('stroke','#5eead4');line.setAttribute('stroke-width','3');line.setAttribute('points',rows.map((r,i)=>(25+590*(Date.parse(r.date)-Date.parse(rows[0].date))/span)+','+(hi===lo?110:195-170*(v[i]-lo)/(hi-lo))).join(' '));svg.append(line);return svg;
}
function fxQuality(root){
 if(!fxData){root.append(el('p',fxError||'Snapshot BCE in caricamento.'));return;}
 const age=(Date.now()-Date.parse(fxData.generated_at))/3600000;
 root.append(card('Export BCE',age<0?'Orologio incoerente':f(age)+' ore','Generato '+fxData.generated_at+' · '+(age>26?'verificare aggiornamento export':'età entro 26 ore; soglia diagnostica')+(fxError?' · '+fxError:'')));
 root.append(table(['Coppia','Ultima data','Osservazioni','Stato'],fxData.pairs.map(p=>{const r=p.history.at(-1);return [p.pair,r?.date||'—',String(p.history.length),!r?'Mancante':fxAge(r.date)<0?'Data futura':fxAge(r.date)>4||p.state==='review_required'?'Da verificare':'Disponibile'];})));
}
function fxRender(root){
 root.append(el('h2','Riferimenti giornalieri BCE'),el('p','Fonte: European Central Bank. Tassi informativi, non prezzi negoziabili, non intraday. Nessun volume o CVD associato.','muted'));
 const refresh=el('button','Ricarica snapshot pubblicato');refresh.type='button';refresh.onclick=loadFx;root.append(refresh);
 if(!fxData){root.append(el('p',fxError||'Caricamento…'));return;}
 const select=el('select');select.setAttribute('aria-label','Coppia BCE');for(const p of fxData.pairs){const o=el('option',p.pair);o.value=p.pair;select.append(o);}select.value=fxPriceSelected;select.onchange=()=>{fxPriceSelected=select.value;render();};root.append(select);
 const p=fxData.pairs.find(x=>x.pair===fxPriceSelected),rows=p.history,r=rows.at(-1),prev=rows.at(-2);
 if(r){const cards=el('div',null,'cards');cards.append(card('Ultimo riferimento',r.rate,'Data '+r.date+' · '+p.pair),card('Variazione precedente',prev?f(100*(Number(r.rate)/Number(prev.rate)-1))+'%':'—',prev?'vs '+prev.date:'Storico insufficiente'),card('Copertura',String(rows.length),'Prima osservazione ultima riga: '+r.first_observed_at));root.append(cards,fxChart(rows),table(['Data','Tasso BCE','Prima osservazione UTC','Revisione'],rows.slice().reverse().map(x=>[x.date,x.rate,x.first_observed_at,String(x.revision)])));}else root.append(el('p','Nessun riferimento disponibile.'));
 fxQuality(root);root.append(el('p','Snapshot statico. Una ricarica del browser non acquisisce nuovi dati dal provider. Età >4 giorni: verifica diagnostica, non prova di mancata pubblicazione.','muted'));
}
async function loadFx(){
 try{const res=await fetch('./fx-public.json',{cache:'no-cache'});if(!res.ok)throw Error('HTTP '+res.status);const raw=await res.text();if(raw.length>1000000)throw Error('Snapshot troppo grande');const next=validateFx(JSON.parse(raw));if(fxData&&Date.parse(next.generated_at)<Date.parse(fxData.generated_at))throw Error('Snapshot precedente');fxData=next;fxError='';}
 catch(e){fxError='BCE: '+e.message+(fxData?' · ultimo snapshot conservato':'');}render();
}
if(typeof module!=='undefined')module.exports={validateFx,fxAge};
