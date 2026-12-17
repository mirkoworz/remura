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
 const frame=el('div',null,'chart-frame'),ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
 svg.setAttribute('viewBox','0 0 640 265');svg.setAttribute('class','fx-plot');svg.setAttribute('role','img');svg.setAttribute('aria-label','Storico tassi BCE giornalieri; valori esatti nella tabella');
 frame.append(svg);if(rows.length<2){frame.append(el('p','Storico insufficiente per un grafico.','muted'));return frame}
 const values=rows.map(r=>Number(r.rate)),lo=Math.min(...values),hi=Math.max(...values),pad=(hi-lo||Math.max(Math.abs(hi)*.002,1e-8))*.12,min=lo-pad,max=hi+pad,t0=Date.parse(rows[0].date),span=Math.max(1,Date.parse(rows.at(-1).date)-t0);
 const left=15,right=530,top=18,bottom=222,x=r=>left+(right-left)*(Date.parse(r.date)-t0)/span,y=v=>bottom-(bottom-top)*(v-min)/(max-min);
 const precision=Math.min(8,Math.max(...rows.map(r=>(r.rate.split('.')[1]||'').length),2));
 const fmt=v=>new Intl.NumberFormat('it-IT',{minimumFractionDigits:precision,maximumFractionDigits:precision}).format(v);
 function draw(tag,attrs,txt){const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(txt!==undefined)n.textContent=txt;svg.append(n);return n}
 for(let i=0;i<5;i++){const value=max-(max-min)*i/4,yy=y(value);draw('line',{x1:left,x2:right,y1:yy,y2:yy,class:'fx-grid'});draw('text',{x:540,y:yy+5,class:'fx-axis'},fmt(value))}
 for(let i=0;i<4;i++){const xx=left+(right-left)*i/3;draw('line',{x1:xx,x2:xx,y1:top,y2:bottom,class:'fx-grid'});const dt=new Date(t0+span*i/3);draw('text',{x:xx,y:250,class:'fx-axis','text-anchor':i===0?'start':i===3?'end':'middle'},new Intl.DateTimeFormat('it-IT',{day:'2-digit',month:'short',timeZone:'UTC'}).format(dt))}
 const pts=rows.map((r,i)=>x(r)+','+y(values[i])).join(' '),last=values.at(-1),endY=y(last);
 draw('polygon',{points:left+','+bottom+' '+pts+' '+right+','+bottom,class:'fx-area'});
 draw('polyline',{points:pts,class:'fx-line'});
 draw('line',{x1:left,x2:right,y1:endY,y2:endY,class:'fx-price-line'});
 draw('circle',{cx:right,cy:endY,r:4,class:'fx-point'});
 return frame;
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
