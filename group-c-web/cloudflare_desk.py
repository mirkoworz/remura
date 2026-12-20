"""Role-limited read-only dashboard origin for Cloudflare Worker VPC.
Independent listener; no Tailscale identity impersonation, no direct database writes."""
import hmac
import json
from functools import lru_cache
from datetime import datetime, timezone
import os
import re
from pathlib import Path
from http.server import ThreadingHTTPServer
import desk_server as web

RELEASE = "C-SEC.013"
RELEASE_AT = "20/12/2026 · 13:23 CET"
PUBLIC = {"/cot-public.json", "/fx-public.json"}
PRIVATE = {"/api/v1/desk", "/api/v1/desk-lite", "/api/v1/macro-history", "/api/v1/cot-overview", "/api/v1/eurusd-m1"}

def route(path,role):
    if path == "/": return "/index.html"
    if path in PUBLIC or path[1:] in web.STATIC and path.startswith("/"): return path
    if role != "owner": return None
    if path in PRIVATE: return path
    if re.fullmatch(r"/api/v1/cot/[0-9A-Z]{6}",path) and path.rsplit("/",1)[1] in web.CODES: return path
    if re.fullmatch(r"/api/v1/market-bars/[A-Z]{6}",path) and path.rsplit("/",1)[1] in web.src.MARKET_SYMBOLS: return path
    return None

# Only the Google portal receives these role-specific views. The native and LAB
# source assets are untouched. Exact markers are checked to surface future drift.
BASE_RELEASE = "C-R2-NEW.013"
BASE_AT = "19/12/2026 · 07:26 CET"
B_CHECKPOINT = "R2-NEW.114"
COLLAB_PAGES = ("home","radar","cot","prezzi","mercati","qualita","admin")

def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("unexpected frontend version")
    return text.replace(old, new, 1)

def asset_for_role(file, body, role):
    if role not in ("owner","collaborator"):
        raise ValueError("unknown role")
    if file not in ("index.html","app.js","dashboard.js","shell.js","sw.js"):
        return body
    text=body.decode("utf-8")
    release=RELEASE+" · "+RELEASE_AT
    if file=="index.html":
        text=replace_once(text,BASE_RELEASE+" · "+BASE_AT,release)
        mode="private" if role=="owner" else "public"
        text=replace_once(text,'data-mode="public"',f'data-mode="{mode}" data-access="{role}"')
        text=replace_once(text,"LAB pubblico","Area proprietario" if role=="owner" else "Area collaboratore · COT e BCE")
        text=replace_once(text,"REMURA LAB","REMURA")
        if role=="owner":
            text=replace_once(text,"Snapshot pubblici","Oracle privato")
        else:
            text=replace_once(text,'<a href="#segnali">Alert</a><a href="#control">Control</a>','<a href="#cot">COT</a><a href="#qualita">Dati</a>')
        text=replace_once(text,'<a class="install-link"','<a href="/">Portale accessi</a> <a class="install-link"')
    elif file=="app.js":
        if role=="owner":
            text=replace_once(text,"['B · Infrastruttura','R2-NEW.085','Quattro feed TV verificati; copie UTC manuali, nessuna rotazione attiva.','Verificare sei nuovi FX, archiviazione e copertura M1 aggiornata.']","['B · Infrastruttura','"+B_CHECKPOINT+"','Inventario capacità archivio .114 validato in anteprima privata; archivio live intatto.','Integrazione publisher B e QA di mercato prima dell’attivazione.']")
            text=replace_once(text,"['C · Sito','C-R2-NEW.013','PWA installabile, icona proprietaria, gestione online/offline senza cache dati.','Collaudo su iPhone fisico e aggiornamento export B.']","['C · Sito','"+RELEASE+"','Dashboard Google con viste per ruolo e accesso proprietario verificato.','Proiezioni archivio B in sola lettura; collaudo collaboratore su dispositivo reale.']")
        if role=="collaborator":
            start=text.index("if(page[0]==='roadmap'){")
            end=text.index("if(page[0]==='risorse'){",start)
            text=text[:start]+text[end:]
            allowed=",".join('"'+x+'"' for x in COLLAB_PAGES)
            text=replace_once(text,"const fields=",f'const visiblePages=new Set([{allowed}]);\nfor(let i=pages.length-1;i>=0;i--)if(!visiblePages.has(pages[i][0]))pages.splice(i,1);\nconst installPage=pages.find(p=>p[0]==="admin");installPage[1]="Installa app";installPage[2]="REMURA su iPhone, tablet e desktop";\nconst fields=')
            text=replace_once(text,"if(page[0]==='admin'){pwaPanel(root);root.append(note('Gestione nativa tramite GitHub, Oracle e Cloudflare. Questa interfaccia è in sola lettura.'),jump('Stato del progetto','roadmap'));if(!privateView&&typeof window!=='undefined'&&window.top===window.self&&window.self)previewLayout(root)}","if(page[0]==='admin'){pwaPanel(root);return}")
    elif file=="dashboard.js":
        text=replace_once(text,"Mantieni Tailscale connesso per l’area privata.","Accedi con Google per usare REMURA.")
        text=replace_once(text,"C-R2-NEW.013",RELEASE)
        text=replace_once(text,"'Base infrastruttura','R2-NEW.085'","'Ultimo checkpoint B consultato','"+(B_CHECKPOINT if role=="owner" else "—")+"'")
        text=replace_once(text,"snapshot al rilascio","snapshot pubblici · accesso Google")
        if role=="owner":
            text=replace_once(text,"function marketCoverage(){","let monthlyEiaChoice='PET.RWTC.M',monthlyEiaRange=60;\nfunction monthlyEiaPoints(r,limit){\n if(!r||!Array.isArray(r.points)||r.points.length<1||r.points.length>120||r.points.length!==Math.min(r.count,120)||![12,36,60,120].includes(limit))return null;\n const month=s=>typeof s==='string'&&/^[0-9]{4}-(0[1-9]|1[0-2])$/.test(s)?Number(s.slice(0,4))*12+Number(s.slice(5)):NaN;\n let prev=null;\n for(const p of r.points){\n  if(!Array.isArray(p)||p.length!==2||!Number.isFinite(month(p[0]))||(prev!==null&&month(p[0])!==prev+1)||!(p[1]===null||typeof p[1]==='string'&&p[1].trim()!==''&&Number.isFinite(Number(p[1]))))return null;\n  prev=month(p[0]);\n }\n if(r.points.at(-1)[0]!==r.last||r.points.at(-1)[1]!==r.value)return null;\n return r.points.slice(-limit);\n}\nfunction monthlyEiaPlot(points,label,unit){\n const vals=points.map(p=>p[1]===null?null:Number(p[1])),nums=vals.filter(Number.isFinite);\n if(nums.length<2)return note('Meno di due valori disponibili: grafico non rappresentabile.');\n const lo=Math.min(...nums),hi=Math.max(...nums),span=hi-lo;\n if(!Number.isFinite(span))return note('Intervallo numerico non rappresentabile.',true);\n const {svg,draw}=plot(label+' · '+unit+' · '+points[0][0]+' – '+points.at(-1)[0]+'. Interruzioni nei mesi privi di valore.',360,150);\n svg.setAttribute('class','fx-plot');\n const x=i=>12+336*i/(points.length-1),y=v=>span===0?68:128-120*(v-lo)/span;\n for(const yy of [8,68,128])draw('line',{x1:12,x2:348,y1:yy,y2:yy,class:'fx-grid'});\n let path='',prior=false;\n vals.forEach((v,i)=>{if(v===null){prior=false;return}path+=(prior?' L':' M')+x(i).toFixed(2)+' '+y(v).toFixed(2);prior=true});\n draw('path',{d:path,class:'fx-line'});\n vals.forEach((v,i)=>{if(v!==null&&(i===0||vals[i-1]===null)&&(i===vals.length-1||vals[i+1]===null))draw('circle',{cx:x(i),cy:y(v),r:3,class:'fx-point'})});\n draw('text',{x:12,y:145,class:'fx-axis','text-anchor':'start'},points[0][0]);draw('text',{x:348,y:145,class:'fx-axis','text-anchor':'end'},points.at(-1)[0]);\n const box=el('div',null,'chart-frame');box.append(svg);return box;\n}\nfunction monthlyEiaChart(){\n const p=block('EIA · storico mensile','macro','wide'),rows=desk?.eiaMonthly?.rows;\n if(!Array.isArray(rows)||!rows.length){p.append(note('Archivio mensile non disponibile.',true));return p}\n const toolbar=el('div',null,'chart-toolbar'),selector=el('select'),range=el('select'),detail=el('div');\n selector.setAttribute('aria-label','Serie mensile EIA');range.setAttribute('aria-label','Intervallo temporale EIA');\n for(const r of rows){const o=el('option',r.description+' · '+r.unit);o.value=r.id;selector.append(o)}\n for(const n of [12,36,60,120]){const o=el('option',n/12+' anni'+(n===12?' (12 mesi)':''));o.value=String(n);range.append(o)}\n range.options[0].textContent='1 anno (12 mesi)';\n range.value=String(monthlyEiaRange);toolbar.append(selector,range);p.append(toolbar,detail);\n function renderMonth(){\n  const r=rows.find(x=>x.id===monthlyEiaChoice)||rows[0];selector.value=r.id;\n  const points=monthlyEiaPoints(r,monthlyEiaRange);\n  if(!points){detail.replaceChildren(note('Serie mensile incompleta o incoerente.',true));return}\n  const nums=points.map(x=>x[1]===null?null:Number(x[1])).filter(Number.isFinite),n=nums.length;\n  const fmt=v=>v===null?'—':String(v).replace('.',',');\n  detail.replaceChildren(line('Ultimo mese · '+r.last,fmt(r.value)+' '+r.unit),line('Intervallo disponibile',points[0][0]+' – '+points.at(-1)[0]),\n   line('Minimo / massimo nel grafico',n?f(Math.min(...nums))+' / '+f(Math.max(...nums))+' '+r.unit:'—'),\n   line('Mesi senza valore',f(points.length-n)+' / '+f(points.length)),monthlyEiaPlot(points,r.description,r.unit),\n   note('Ricezione: '+rome(r.received)+' · archivio totale '+f(r.count)+' mesi. Ultimo snapshot, non dati live né vintage storico point-in-time. Fino a 120 mesi, senza interpolazione.'));\n  const d=el('details');d.append(el('summary','Valori mensili · '+points.length+' mesi'),table(['Mese','Valore ('+r.unit+')'],points.slice().reverse().map(([m,v])=>[m,fmt(v)])));detail.append(d);\n }\n selector.onchange=()=>{monthlyEiaChoice=selector.value;renderMonth()};range.onchange=()=>{monthlyEiaRange=Number(range.value);renderMonth()};renderMonth();return p;\n}\nlet ticTreasuryGroup='99996',ticTreasuryMetric=0,ticTreasuryRange=137;\nfunction ticTreasuryPoints(rows,metric,limit){\n if(!Array.isArray(rows)||rows.length!==137||![0,1,2].includes(metric)||![36,60,120,137].includes(limit))return null;\n const month=s=>typeof s==='string'&&/^[0-9]{4}-(0[1-9]|1[0-2])$/.test(s)?Number(s.slice(0,4))*12+Number(s.slice(5)):NaN;\n const selected=[];\n let prev=null;\n for(const p of rows){\n  if(!Array.isArray(p)||p.length!==4||!Number.isFinite(month(p[0]))||(prev!==null&&month(p[0])!==prev+1)||p.slice(1).some(v=>v!==null&&(typeof v!=='string'||!/^[0-9]{1,15}$/.test(v))))return null;\n  if((p[0]==='2011-10'||p[0]==='2011-11')?p.slice(1).some(v=>v!==null):p.slice(1).some(v=>v===null))return null;\n  selected.push([p[0],p[metric+1]]);prev=month(p[0]);\n }\n if(rows[0][0]!=='2011-09'||rows.at(-1)[0]!=='2023-01')return null;\n return selected.slice(-limit);\n}\nfunction ticTreasuryChart(){\n const p=block('Treasury TIC · posizioni mensili','macro','wide'),d=desk?.ticHistory?.treasury;\n if(!d||d.unit!=='USD millions'||!Array.isArray(d.geography?.groups)||!d.geography.groups.length||!d.worldwide){p.append(note('Serie Treasury storiche non disponibili o non riconciliate.',true));return p}\n const toolbar=el('div',null,'chart-toolbar'),holder=el('select'),metric=el('select'),range=el('select'),detail=el('div');\n holder.setAttribute('aria-label','Paese o gruppo detentore Treasury');metric.setAttribute('aria-label','Tipo di posizione Treasury');range.setAttribute('aria-label','Intervallo storico Treasury');\n for(const g of d.geography.groups){const o=el('option',g.label);o.value=g.id;holder.append(o)}\n const official=el('option','Mondo · ufficiali e privati');official.value='split';holder.append(official);\n for(const [n,label] of [[36,'3 anni'],[60,'5 anni'],[120,'10 anni'],[137,'Tutto lo storico']]){const o=el('option',label);o.value=String(n);range.append(o)}\n range.value=String(ticTreasuryRange);toolbar.append(holder,metric,range);p.append(toolbar,detail);\n const geoNames=['Treasury totali','Treasury a lungo termine','Treasury a breve termine'];\n const splitNames=['Treasury a lungo termine · totale','Treasury a lungo termine · ufficiali esteri','Treasury a lungo termine · privati esteri'];\n function drawTreasury(){\n  const split=ticTreasuryGroup==='split',g=d.geography.groups.find(x=>x.id===ticTreasuryGroup)||d.geography.groups[0];\n  const labels=split?splitNames:geoNames,r=split?d.worldwide:g,source=split?d.worldwide:d.geography;\n  holder.value=split?'split':g.id;metric.replaceChildren();\n  labels.forEach((v,i)=>{const o=el('option',v);o.value=String(i);metric.append(o)});metric.value=String(ticTreasuryMetric);\n  const pts=ticTreasuryPoints(r.points,ticTreasuryMetric,ticTreasuryRange);\n  if(!pts){detail.replaceChildren(note('Serie Treasury non coerente.',true));return}\n  const nums=pts.map(x=>x[1]===null?null:Number(x[1])).filter(Number.isFinite),n=nums.length,label=labels[ticTreasuryMetric],unit='milioni USD',last=pts.at(-1);\n  detail.replaceChildren(line('Posizione al '+last[0],last[1]===null?'—':f(Number(last[1]))+' '+unit),\n   line('Minimo / massimo',n?f(Math.min(...nums))+' / '+f(Math.max(...nums))+' '+unit:'—'),\n   line('Fonte / acquisizione',source.source+' · '+rome(source.received)),\n   line('Mesi senza osservazione',f(pts.length-n)+' / '+f(pts.length)),monthlyEiaPlot(pts,(split?'Mondo':g.label)+' · '+label,unit),\n   note('Valori di posizione, non flussi o ordini. Dati di custodia: il paese segnalato può differire dalla residenza del beneficiario finale. Classi ufficiali e private riferite all’aggregato mondiale, non una distinzione istituzionali/retail.'),\n   note('Archivio congelato settembre 2011 – gennaio 2023; non live, nessuna fusione con vintage corrente. Selezione di 11 giurisdizioni oltre al totale mondiale, non graduatoria.'));\n  const t=el('details');t.append(el('summary','Valori mensili · '+pts.length+' mesi'),table(['Mese','Posizione (milioni USD)'],pts.slice().reverse().map(([m,v])=>[m,v===null?'—':f(Number(v))])));detail.append(t);\n }\n holder.onchange=()=>{ticTreasuryGroup=holder.value;ticTreasuryMetric=0;drawTreasury()};metric.onchange=()=>{ticTreasuryMetric=Number(metric.value);drawTreasury()};range.onchange=()=>{ticTreasuryRange=Number(range.value);drawTreasury()};drawTreasury();return p;\n}\nfunction historicalMacroPanel(){\n const p=block('Archivi macro storici','macro','wide'),e=desk.eiaMonthly,t=desk.ticHistory;\n p.append(note('Acquisizioni storiche B in sola lettura. Non sono quotazioni live né vintage point-in-time. Gli archivi correnti restano separati.'));\n if(e&&Array.isArray(e.rows)){\n  p.append(el('h3','EIA · mensile'),note(e.version+' · fonte: tabelle mensili storiche ufficiali EIA · ultima acquisizione '+rome(e.received)),\n   line('Serie / periodi',f(e.rows.length)+' / '+f(e.count)),line('Valori mancanti',f(e.missing)),\n   table(['Serie','Primo mese','Ultimo mese','Ultimo valore','Unità','Periodi','Mancanti','Ricezione'],e.rows.map(r=>[r.description+' · '+r.id,r.first,r.last,r.value??'—',r.unit,f(r.count),f(r.missing),rome(r.received)])),\n   note('Ultima acquisizione per serie, nessun accorpamento con EIA settimanale. Stock, flussi, prezzi e media giornaliera hanno unità diverse; aggiornamento mensile non automatizzato.'));\n }else p.append(note('Archivio EIA mensile non disponibile.',true));\n if(t&&Array.isArray(t.rows)){\n  p.append(el('h3','Treasury TIC · storico'),note(t.version+' · archivio ufficiale Securities B · ultima acquisizione '+rome(t.received)),\n   line('Righe storiche / prima del 2020',f(t.count)+' / '+f(t.pre2020)),\n   table(['Tabella sorgente','Primo periodo','Ultimo periodo','Codici','Righe','Ante 2020','Ricezione'],t.rows.map(r=>[r.table,r.first,r.last,f(r.codes),f(r.count),f(r.pre2020),rome(r.received)])),\n   note('Posizioni in titoli, non flussi. Tabelle e vintage sovrapposti: le righe non equivalgono a osservazioni indipendenti. Nessuna fusione con il TIC corrente.'));\n }else p.append(note('Archivio TIC storico non disponibile.',true));\n return p;\n}\nfunction sourceCoveragePanel(){\n const panel=block('Copertura e freschezza delle fonti','qualita','wide');\n const maxDate=items=>items.filter(x=>typeof x==='string'&&Number.isFinite(Date.parse(x))).sort((a,b)=>Date.parse(a)-Date.parse(b)).at(-1)||null;\n const fmtAt=x=>x?rome(x):'—';\n const age=x=>{const t=Date.parse(x);return !Number.isFinite(t)?'—':t>Date.now()+60000?'Orologio da verificare':f(Math.max(0,(Date.now()-t)/60000))+' min';};\n const state=(n,threshold=null,stamp=null,issue=false)=>!count(n)?'Non disponibile':n===0?'Archivio vuoto':issue?'Verifica richiesta':threshold!==null&&!stamp?'Orario non disponibile':threshold!==null&&expired(stamp,threshold)?'Età da verificare':'Dati presenti';\n const rows=[];\n const sumRows=(a,k)=>Array.isArray(a)&&a.every(r=>count(r[k]))?a.reduce((n,r)=>n+r[k],0):null;\n const push=(name,n,unit,period,receipt,threshold=null,issue=false,kind='Ricezione')=>rows.push([name,count(n)?f(n)+' '+unit:'—',period||'—',fmtAt(receipt),age(receipt),state(n,threshold,receipt,issue),kind]);\n const h=desk.health,t=desk.tv;\n push('cTrader',sumRows(h?.rows,'committed_total'),'tick cumulativi',null,h?.at,12,h?.rows?.some(r=>r.flags.length||r.state!=='streaming'),'Campione controllo');\n push('TradingView',sumRows(t?.rows,'count'),'pacchetti',fmtAt(maxDate((t?.rows||[]).map(r=>r.close))),maxDate((t?.rows||[]).map(r=>r.received)),15,t?.rows?.some(r=>r.conflicts||r.missing));\n push('Level II',desk.depth?.count,'eventi campione',null,desk.depth?.at,12,desk.depth?.fresh===false,'Campione controllo');\n const cr=origin==='published'?data?.rows:null;\n push('CFTC COT',cr?.length,'righe snapshot',maxDate((cr||[]).map(r=>r.report_date))?.slice(0,10),statusB?.generated_at,1560,!!feedError||statusB?.markets?.some(x=>x.state==='late_or_missing'||x.state==='missing'),'Export stato');\n const fx=fxData?.pairs?.flatMap(p=>p.history);\n push('BCE',fx?.length,'riferimenti giornalieri',maxDate((fx||[]).map(r=>r.date))?.slice(0,10),fxData?.generated_at,1560,!!fxError,'Export snapshot');\n for(const k of ['fred','eia']){const a=desk[k];push(names[k],sumRows(a,'count'),'periodi × serie',maxDate((a||[]).flatMap(r=>r.points.map(p=>p[0])))?.slice(0,10),maxDate((a||[]).map(r=>r.received)));}\n for(const k of ['nyfed','nyfedHistory','auctions','tic','sec','discovery']){const r=desk[k];push(names[k],r?.count,'righe',r?.last,r?.received);}\n for(const [k,label] of [['eiaMonthly','EIA mensile'],['ticHistory','TIC storico']]){const r=desk[k];push(label,r?.count,'righe archivio',r?.last,r?.received);}\n push('Myfxbook',desk.retail?.count,'righe',null,desk.retail?.at);\n panel.append(note('Ultimo periodo ≠ ricezione ≠ orario di controllo. Le età indicative non attestano un ritardo del provider; verificare calendario e sessione. Le unità delle fonti non sono sommabili.'),table(['Fonte','Copertura','Ultimo periodo','Ultimo orario','Età','Stato diagnostico','Tipo orario'],rows));\n if(h?.rows?.length){\n  const validAge=x=>Number.isFinite(x)&&x>=0?f(x)+' s':'Non disponibile';\n  panel.append(el('h3','cTrader · freschezza del campione'),note('Età calcolate da B al '+rome(h.at)+'. Valore mancante non equivale a zero; in pausa di mercato non indica automaticamente un guasto.'),\n   table(['Simbolo','Ultimo evento','Bid','Ask','Verifica'],h.rows.map(r=>[r.symbol,validAge(r.age?.event),validAge(r.age?.bid),validAge(r.age?.ask),r.flags.length?r.flags.join(' · '):r.state])));\n }\n if(t?.rows?.length)panel.append(el('h3','TradingView · identità osservate'),table(['Feed esatto','Ultima chiusura','Ultima ricezione','Età ricezione','Stato'],t.rows.map(r=>[r.symbol,fmtAt(r.close),fmtAt(r.received),age(r.received),state(r.count,15,r.received,!!(r.conflicts||r.missing))])),note('Identità del feed ricevuto; non equivale a mercato attivo o copertura completa del piano 48. I futures ritardati restano distinti.'));\n return panel;\n}\nfunction nyfedSemanticPanel(){\n const n=block('NY Fed · copertura semantica v2','cot','wide'),d=desk?.nyfedSemantic;\n if(!d||!Array.isArray(d.regimes)||!count(d.keys)||!d.keys){n.append(note('Catalogo v2 assente o incoerente. Il catalogo precedente resta disponibile.',true));return n}\n const cls=['full_catalog_description','official_menu_exact_leaf','ambiguous_menu_paths','unavailable'];\n const sum=k=>d.regimes.reduce((a,r)=>a+r.classes[k],0),obs=k=>d.regimes.reduce((a,r)=>a+r.observations_by_class[k],0);\n const full=sum(cls[0]),menu=sum(cls[1]),amb=sum(cls[2]),missing=sum(cls[3]);\n n.append(note('Catalogo B '+d.version+' · '+rome(d.at)+' · menu ufficiali distinti dalle definizioni complete; nessuna unità o definizione inventata.'),\n metrics(card('Definizioni complete',f(full)+' / '+f(d.keys),'Catalogo ufficiale per regime'),card('Contesto menu univoco',f(menu),'Non equivale a definizione FR2004'),card('Non risolte',f(amb+missing),f(amb)+' ambigue · '+f(missing)+' mancanti')),\n line('Codici con definizione o contesto',f(full+menu)+' / '+f(d.keys)+' · '+f(100*(full+menu)/d.keys)+'%'),\n line('Osservazioni con definizione o contesto',f(obs(cls[0])+obs(cls[1]))+' / '+f(d.observations)),\n table(['Regime','Codici','Descrizioni complete','Menu univoco','Ambigue','Mancanti','Osservazioni'],d.regimes.map(r=>[r.regime,f(r.keys),...cls.map(k=>f(r.classes[k])),f(r.observations)])),\n note('I codici restano distinti per regime. Il catalogo attuale non ricostruisce le informazioni disponibili in passato.'));\n return n;\n}\nfunction marketCoverage(){")
            text=replace_once(text,"function controlDesk(root){","function archiveCatalogPanel(){\n const p=block('Archivio pluriennale · avanzamento B','risorse','wide'),d=desk?.archiveCatalogRehearsals;\n p.append(note('Tutte le prove sono su copie e non certificano la capacità pluriennale in produzione. Nessuna rotazione live o risparmio reale attribuiti a queste prove.'));\n if(!d){p.append(note('Ricevute di collaudo non disponibili.',true));return p}\n const rows=[];\n const a=d.consolidation,b=d.periods,c=d.concurrent,g=d.global;\n if(a)rows.push([a.version,'Consolidamento',f(a.records)+' record',mib(a.input_bytes)+' → '+mib(a.output_bytes),'Nessuno spazio live liberato']);\n if(b)rows.push([b.version,'Catalogo per periodi',f(b.records)+' record',f(b.periods)+' periodi tra spot/depth','Manifest precedente conservato']);\n if(c)rows.push([c.version,'Switch/rollback concorrente',f(c.base_records)+' record base',f(c.simulated_writes)+' scritture simulate','Commit '+f(c.commits)+' · retry busy '+f(c.busy_retries)]);\n if(g)rows.push([g.version,'Audit globale e ricerca per intervallo',f(g.records)+' record audit',f(g.range_records)+' nel range','Picco scratch '+mib(g.scratch_peak_bytes)+' · '+f(g.real_packs_per_read)+' pack reale/lettura']);\n if(rows.length)p.append(table(['Versione','Prova su copie','Copertura','Dettaglio','Esito'],rows));\n if(rows.length<4)p.append(note('Una o più ricevute mancanti o incoerenti: nessun risultato inventato.',true));\n if(g)p.append(note('Il range è verificato solo nello scope selezionato e non certifica la completezza del provider. I 49 pack del test di stress B.107 erano sintetici; il test reale ha riutilizzato un pack per lettura.'));\n return p;\n}\nfunction archiveRehearsalPanel(){\n const panel=block('Archiviazione cTrader · prove B','risorse','wide'),a=desk?.archiveRehearsals,r=a?.rotation,m=a?.multipack;\n panel.append(note('Collaudi storici su copie isolate. Non è in corso una rotazione automatica; i dati live restano autorevoli.'));\n if(r&&r.live_rotation===false&&r.live_saved_bytes===0&&count(r.before_bytes)&&r.before_bytes>0&&count(r.combined_candidate_bytes)&&count(r.candidate_saved_bytes)&&Array.isArray(r.roles)){\n   panel.append(el('h3','Rotazione fisica · '+r.version),note(rome(r.at)+' · '+f(r.tests)+' test mirati'),\n    line('Copie native',mib(r.before_bytes)),line('Copie ruotate + pack',mib(r.combined_candidate_bytes)),line('Risparmio potenziale su copie',mib(r.candidate_saved_bytes)+' · '+f(100*r.candidate_saved_bytes/r.before_bytes)+'%'),\n    meterResult(r),line('Spazio realmente liberato sul live',mib(r.live_saved_bytes),'muted'),\n    table(['Archivio','Record','Cold','Hot','Prima','Dopo VACUUM'],r.roles.map(x=>[x.role,f(x.rows),f(x.deleted_copy),f(x.tail),mib(x.before_bytes),mib(x.rotated_bytes)])));\n }else panel.append(note('Report rotazione B assente o non coerente.',true));\n if(m&&m.live_rotation===false&&m.live_saved_bytes===0&&count(m.pack_count)&&count(m.total_pack_bytes)&&Array.isArray(m.roles)){\n   panel.append(el('h3','Lettore multipack · '+m.version),note(rome(m.at)+' · '+f(m.tests)+' test mirati · pack temporanei rimossi'),line('Pack verificati',f(m.pack_count)),line('Dimensione totale dei pack di prova',mib(m.total_pack_bytes)),line('Differenza rispetto ai pack precedenti',mib(m.total_pack_bytes-m.previous_pack_bytes)),line('Record verificati',f(total(m.roles,'rows'))),\n    table(['Archivio','Record','Cold','Hot','Pre-cutoff non archiviati'],m.roles.map(x=>[x.role,f(x.rows),f(x.cold_only),f(x.hot_tail),f(x.hot_pre_cutoff_unpacked)])),note('Questo report precede le prove WAL successive; nessuna certificazione live.'));\n }else panel.append(note('Report multipack B assente o non coerente.',true));\n return panel;\n}\nfunction meterResult(r){\n const box=el('div',null,'source-health');\n meter(box,'Dimensione candidata rispetto alle copie native',r.combined_candidate_bytes,r.before_bytes,mib);\n return box;\n}\nfunction controlDesk(root){")
            text=replace_once(text,"grid(host,storage,growthPanel()","grid(host,storage,sourceCoveragePanel(),historicalMacroPanel(),archiveRehearsalPanel(),archiveCatalogPanel(),growthPanel()")
            text=replace_once(text,"grid(n,marketCoverage(),m1,partitionPanel()","grid(n,sourceCoveragePanel(),historicalMacroPanel(),nyfedSemanticPanel(),archiveRehearsalPanel(),archiveCatalogPanel(),marketCoverage(),m1,partitionPanel()")
            text=replace_once(text,"function bootDashboard(){","function deskRefreshMinutes(route=currentRoute()){return ['macro','cot','prezzi','admin','roadmap'].includes(route)?5:1}\nfunction deskTickDue(route,age){return !Number.isFinite(age)||age>=deskRefreshMinutes(route)-.1}\nfunction bootDashboard(){")
            text=replace_once(text,"(!desk||ageMin(desk.at)>=.9)","(!desk||deskTickDue(currentRoute(),ageMin(desk.at)))")
            text=replace_once(text,"window.addEventListener('pageshow',tick);","window.addEventListener('pageshow',tick);window.addEventListener('hashchange',tick);")
            text=replace_once(text,"if(privateView&&desk&&expired(desk.at,3))","if(privateView&&desk&&expired(desk.at,deskRefreshMinutes()+2))")
            text=replace_once(text,"offline||errors||privateView&&desk&&expired(desk.at,3)","offline||errors||privateView&&desk&&expired(desk.at,deskRefreshMinutes()+2)")
            text=replace_once(text,"Lettura ogni minuto a pagina visibile. I controlli del broker sono aggiornati ogni 5 minuti.","Lettura ogni minuto nelle schede operative; ogni 5 minuti nelle schede storiche. I controlli del broker sono aggiornati ogni 5 minuti.")
            text=replace_once(text,"seriesPanel('eia','EIA'),institutional()","seriesPanel('eia','EIA settimanale'),monthlyEiaChart(),ticTreasuryChart(),historicalMacroPanel(),institutional()")
            text=replace_once(text,"function marketCoverage(){","// Private historical data: memory only; never fetch when another page is open.\nlet macroHistory=null,macroHistoryError='',macroHistoryTask=null,macroHistoryAt=0,macroHistoryAttempt=0;\nfunction validateMacroHistory(d){\n if(!d||d.schema!=='remura.macro-history.v1'||!stamp(d.at)||ageMin(d.at)<-2)throw Error('Storico non valido');\n const e=d.eiaMonthly,t=d.ticHistory;\n if(e!==null&&(!e||!Array.isArray(e.rows)||e.rows.length<1||e.rows.length>16||e.rows.some(r=>typeof r.id!=='string'||typeof r.unit!=='string'||typeof r.description!=='string'||!monthlyEiaPoints(r,120))))throw Error('Serie EIA non valide');\n if(t!==null&&(!t||!Array.isArray(t.rows)||t.rows.length!==4||!Object.hasOwn(t,'treasury')))throw Error('Archivio TIC non valido');\n const g=t?.treasury;\n if(g!=null&&(g.unit!=='USD millions'||!Array.isArray(g.geography?.groups)||g.geography.groups.length!==12||!g.worldwide||g.geography.groups.some(r=>typeof r.id!=='string'||typeof r.label!=='string'||!ticTreasuryPoints(r.points,0,137))||!ticTreasuryPoints(g.worldwide.points,0,137)))throw Error('Serie Treasury non valide');\n return d;\n}\nfunction macroDue(now=Date.now()){return (!macroHistory||now-macroHistoryAt>=3600000)&&(!macroHistoryAttempt||now-macroHistoryAttempt>=300000)}\nfunction refreshMacro(force=false){\n if(!privateView||currentRoute()!=='macro'||document.hidden||typeof navigator!=='undefined'&&navigator.onLine===false)return;\n if(macroHistoryTask)return macroHistoryTask;\n if(!force&&!macroDue())return;\n macroHistoryAttempt=Date.now();\n macroHistoryTask=readJSON('./api/v1/macro-history',250000).then(d=>{\n  macroHistory=validateMacroHistory(d);macroHistoryAt=Date.now();macroHistoryError='';\n }).catch(()=>{macroHistoryError=macroHistory?'Aggiornamento storico non riuscito: ultima lettura conservata.':'Dettaglio storico non raggiungibile.'}).finally(()=>{\n  macroHistoryTask=null;\n  if(currentRoute()==='macro'&&!document.hidden)render();\n });\n return macroHistoryTask;\n}\nfunction macroDetailStatus(){\n const p=block('Dettaglio grafici storici','macro','wide');\n p.append(note(macroHistoryError||(!macroHistory?'Caricamento degli storici EIA e TIC…':'Storici letti il '+rome(macroHistory.at)+' · aggiornamento al massimo ogni ora, solo nella scheda Macro.'),!!macroHistoryError),\n   action('Aggiorna storici',()=>refreshMacro(true)));\n return p;\n}\nfunction marketCoverage(){")
            text=replace_once(text,"desk?.eiaMonthly?.rows","macroHistory?.eiaMonthly?.rows")
            text=replace_once(text,"desk?.ticHistory?.treasury","macroHistory?.ticHistory?.treasury")
            text=replace_once(text,"readJSON('./api/v1/desk',600000)","readJSON('./api/v1/desk-lite',600000)")
            text=replace_once(text,"const tasks=[loadDesk()];","const tasks=[loadDesk()];refreshMacro(all);")
            text=replace_once(text,"window.addEventListener('hashchange',tick);","window.addEventListener('hashchange',()=>{tick();refreshMacro()});")
            text=replace_once(text,"const tick=()=>{","const tick=()=>{refreshMacro();")
            text=replace_once(text,"seriesPanel('eia','EIA settimanale'),monthlyEiaChart()","seriesPanel('eia','EIA settimanale'),macroDetailStatus(),monthlyEiaChart()")
            text=replace_once(text,"note('Archivio mensile non disponibile.',true)","note(macroHistory?'Archivio mensile non disponibile.':macroHistoryError||'Caricamento storico…',!!macroHistoryError||!!macroHistory)")
            text=replace_once(text,"note('Serie Treasury storiche non disponibili o non riconciliate.',true)","note(macroHistory?'Serie Treasury storiche non disponibili o non riconciliate.':macroHistoryError||'Caricamento storico…',!!macroHistoryError||!!macroHistory)")
    elif file=="shell.js" and role=="collaborator":
        text=replace_once(text,"if(link){const a=el('a','Apri scheda →');","if(link&&pages.some(p=>p[0]===link)){const a=el('a','Apri scheda →');")
        text=replace_once(text,"Non disponibili nel LAB","Non disponibili per questo ruolo")
        text=replace_once(text,"card('Mercati previsti','48','Piano di raccolta')","card('Fonti pubbliche',String(Number(Boolean(data))+Number(Boolean(fxData)))+' / 2','CFTC e BCE')")
    elif file=="sw.js":
        text=replace_once(text,BASE_RELEASE+" · "+BASE_AT,release)
        text=replace_once(text,"Verifica la connessione e, per l’area privata, Tailscale.","Verifica la connessione e accedi con Google.")
        text=replace_once(text,BASE_RELEASE+": network only",RELEASE+": network only")
    return text.encode("utf-8")

# Read only the two versioned B rehearsal receipts; no raw ticks, DB scans,
# hashes, paths or credentials in the dashboard response.
ARCHIVE_ROLES = ("main","extra","depth")

def number(value):
    if type(value) is not int or not 0 <= value < 2**53:
        raise ValueError("invalid count")
    return value

def receipt_base(obj,version):
    if obj["version"] != version or obj["live_rotation"] is not False or number(obj["live_space_saved_bytes"]) != 0:
        raise ValueError("unexpected rehearsal receipt")
    at=datetime.fromisoformat(obj["finished_at"])
    if at.utcoffset() is None or at>datetime.now(timezone.utc):
        raise ValueError("invalid receipt timestamp")
    return {"version":version,"at":at.isoformat(),"live_rotation":False,"live_saved_bytes":0,"tests":number(obj["targeted_tests_passed"])}

def rotation_projection(d):
    out=receipt_base(d,"R2-NEW.099")
    rows=d["roles"]
    if len(rows)!=3 or {r["role"] for r in rows}!=set(ARCHIVE_ROLES) or d["sandbox_removed_on_exit"] is not True:
        raise ValueError("invalid rotation roles")
    result=[]
    for r in rows:
        item={k:number(r[k]) for k in ("rows","deleted_copy","tail","before_bytes","rotated_bytes","sessions")}
        if item["rows"]!=item["deleted_copy"]+item["tail"] or not all(r[k] is True for k in ("nonrotated_tables_exact","physical_restore_exact","rollback_exact")) or (r["role"]=="depth" and r["depth_book_exact"] is not True):
            raise ValueError("rotation check failed")
        result.append(dict(item,role=r["role"]))
    keys=("before_bytes","rotated_bytes","pack_bytes","combined_candidate_bytes","candidate_saved_bytes")
    out.update({k:number(d[k]) for k in keys})
    if not out["before_bytes"] or any(sum(r[k] for r in result)!=out[k] for k in ("before_bytes","rotated_bytes")) or out["combined_candidate_bytes"]!=out["rotated_bytes"]+out["pack_bytes"] or out["candidate_saved_bytes"]!=out["before_bytes"]-out["combined_candidate_bytes"]:
        raise ValueError("rotation bytes inconsistent")
    out["roles"]=result
    return out

def multipack_projection(d):
    out=receipt_base(d,"R2-NEW.100")
    if d["temporary_packs"] is not True or set(d["packs"])!={"spot","depth"} or any(len(v)!=2 for v in d["packs"].values()):
        raise ValueError("unexpected pack design")
    packs=[p for v in d["packs"].values() for p in v]
    if sum(number(p["bytes"]) for p in packs)!=number(d["total_pack_bytes"]):
        raise ValueError("pack bytes inconsistent")
    all_rows=d["reports"]
    if len(all_rows)!=6:
        raise ValueError("unexpected report count")
    results=[]
    for role in ARCHIVE_ROLES:
        rows=[r for r in all_rows if r["role"]==role]
        if len(rows)!=2 or {r["mode"] for r in rows}!={"full_native","tail_simulation"}:
            raise ValueError("unexpected report modes")
        a=next(r for r in rows if r["mode"]=="full_native")
        b=next(r for r in rows if r["mode"]=="tail_simulation")
        if not re.fullmatch(r"[a-f0-9]{64}",a["sha256"]) or a["sha256"]!=b["sha256"] or any(a[k]!=b[k] for k in ("rows","sessions","hot_tail","hot_pre_cutoff_unpacked","cutoff")) or number(b["cutoff"])!=number(d["end"]):
            raise ValueError("multipack merge inconsistent")
        item={k:number(b[k]) for k in ("rows","sessions","cold_only","hot_tail","hot_pre_cutoff_unpacked")}
        if item["rows"]!=item["cold_only"]+item["hot_tail"]+item["hot_pre_cutoff_unpacked"] or number(a["replicas"])!=item["cold_only"] or number(b["replicas"])!=0 or number(a["cold_only"])!=0:
            raise ValueError("multipack counts inconsistent")
        results.append(dict(item,role=role))
    out.update(pack_count=len(packs),total_pack_bytes=number(d["total_pack_bytes"]),previous_pack_bytes=number(d["previous_pack_bytes"]),roles=results)
    return out

def receipt(path):
    # B writes atomically. Bounded read; do not follow a substituted symlink.
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        import stat
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError("receipt is not regular")
        raw=f.read(32769)
    if len(raw)>32768:
        raise ValueError("receipt too large")
    return json.loads(raw)

def archive_rehearsals():
    out={}
    for key,name,project in (("rotation","ctrader-rotation-rehearsal-v1.json",rotation_projection),("multipack","ctrader-multipack-rehearsal-v1.json",multipack_projection)):
        try: out[key]=project(receipt(web.src.PRIVATE/name))
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):out[key]=None
    return out

def catalog_base(d,version):
    if d["version"]!=version or d["live_rotation"] is not False:
        raise ValueError("not a copy-only rehearsal")
    return {"version":version,"live_rotation":False}

def catalog_consolidation(d):
    out=catalog_base(d,"R2-NEW.104")
    if set(d["results"])!={"spot","depth"} or number(d["live_space_saved_bytes"])!=0:
        raise ValueError("consolidation scope")
    before=after=records=0
    for kind,r in d["results"].items():
        before+=number(r["input_bytes"]);after+=number(r["bytes"])
        roles={"main","extra"} if kind=="spot" else {"depth"}
        if set(r["report"])!=roles or number(r["source_history"])!=2:
            raise ValueError("consolidation inputs")
        records+=sum(number(x["events" if k=="depth" else "ticks"]) for k,x in r["report"].items())
    p=d["pointer"]
    if before!=number(d["pack_input_bytes"]) or after!=number(d["pack_output_bytes"]) or before+after!=number(d["pack_coexistence_bytes"]) or p["old_reader_exact"] is not True or p["old_packs_retained"] is not True:
        raise ValueError("consolidation totals")
    return dict(out,records=records,input_bytes=before,output_bytes=after,live_saved_bytes=0,tests=number(d["targeted_tests_passed"]))

def catalog_periods(d):
    out=catalog_base(d,"R2-NEW.105")
    if set(d["results"])!={"spot","depth"}:
        raise ValueError("catalog scope")
    records=periods=pack_bytes=0
    for kind,v in d["results"].items():
        roles={"main","extra"} if kind=="spot" else {"depth"}
        a={r["role"]:r for r in v["full"]};b={r["role"]:r for r in v["tail_simulation"]}
        if set(a)!=roles or set(b)!=roles or len(v["full"])!=len(roles) or len(v["tail_simulation"])!=len(roles) or v["old_manifest_retained"] is not True or v["successor_unchanged"] is not True:
            raise ValueError("catalog identity")
        for role in roles:
            x,y=a[role],b[role]
            if x["sha256"]!=y["sha256"] or not re.fullmatch(r"[a-f0-9]{64}",x["sha256"]) or number(x["rows"])!=number(y["rows"]) or number(x["replicas"])!=number(y["cold_only"]) or number(y["rows"])!=number(y["cold_only"])+number(y["hot_tail"])+number(y["hot_pre_cutoff_unpacked"]):
                raise ValueError("catalog reconciliation")
            records+=y["rows"]
        periods+=number(v["periods"]);pack_bytes+=number(v["pack_bytes"])
    return dict(out,records=records,periods=periods,pack_bytes=pack_bytes)

def catalog_concurrent(d):
    out=catalog_base(d,"R2-NEW.106")
    p=d["phases"];w=d["writer"];r=d["result"]
    if set(p)!={"old_reader","new_reader","rollback_reader"} or d["predecessor_unchanged"] is not True or d["successor_unchanged"] is not True or d["stale_CAS_refused"] is not True or len(set(d["faults"]))!=4:
        raise ValueError("concurrency checks")
    base=set();writer_rows=[]
    for key in ("old_reader","new_reader","rollback_reader"):
        v=p[key];rows=number(v["rows"]);written=number(v["writer_rows"])
        if rows!=number(v["replicas"])+number(v["cold_only"])+number(v["hot_tail"])+number(v["hot_pre_cutoff_unpacked"]) or rows<written:
            raise ValueError("concurrency count")
        base.add(rows-written);writer_rows.append(written)
    if len(base)!=1 or writer_rows!=sorted(writer_rows) or writer_rows[-1]!=number(w["written"]) or number(w["commits"])<1:
        raise ValueError("concurrency reconciliation")
    return dict(out,base_records=base.pop(),simulated_writes=writer_rows[-1],commits=number(w["commits"]),busy_retries=number(w["busy_retries"]),pack_input_bytes=number(r["input_bytes"]),pack_output_bytes=number(r["bytes"]))

def catalog_global(d):
    out=catalog_base(d,"R2-NEW.107")
    full,ran=d["full"],d["range"]
    if len(full)!=3 or len(ran)!=3 or d["legacy_packs_reused"] is not True:
        raise ValueError("global reader scope")
    rows=range_rows=peak=0
    for f,r in zip(full,ran):
        if f["scope"]!="global" or f["global_complete"] is not True or f["audit_complete"] is not True or r["scope"]!="range" or r["global_complete"] is not False or r["audit_complete"] is not True or f["manifest_sha"]!=r["manifest_sha"]:
            raise ValueError("global/range scope")
        n=number(f["rows"]);q=number(r["range_rows"])
        if n!=sum(number(f[k]) for k in ("replicas","cold_only","hot_tail","hot_pre_cutoff_unpacked")) or q>n:
            raise ValueError("global totals")
        rows+=n;range_rows+=q;peak=max(peak,number(f["scratch_peak_bytes"]))
    return dict(out,records=rows,range_records=range_rows,scratch_peak_bytes=peak,real_packs_per_read=max(number(x["selected_packs"]) for x in full))

def archive_catalog_rehearsals():
    out={}
    for key,name,fn in (("consolidation","ctrader-consolidation-rehearsal-v1.json",catalog_consolidation),
                        ("periods","ctrader-period-catalog-rehearsal-v1.json",catalog_periods),
                        ("concurrent","ctrader-period-consolidation-rehearsal-v1.json",catalog_concurrent),
                        ("global","ctrader-global-reader-rehearsal-v1.json",catalog_global)):
        try:out[key]=fn(receipt(web.src.PRIVATE/name))
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,IndexError):out[key]=None
    return out

SEMANTIC_TYPES = ("full_catalog_description","official_menu_exact_leaf","ambiguous_menu_paths","unavailable")

def nyfed_semantic_projection(d):
    if d["version"]!="R2-NEW.094" or not 1<=len(d["regimes"])<=12:
        raise ValueError("unexpected NY Fed catalog")
    at=datetime.fromisoformat(d["generated_at"])
    if at.utcoffset() is None or at>datetime.now(timezone.utc):
        raise ValueError("invalid catalog timestamp")
    regimes=[];seen=set()
    for r in d["regimes"]:
        name=r["regime"]
        if not re.fullmatch(r"[A-Z0-9]{1,16}",name) or name in seen:
            raise ValueError("invalid regime")
        seen.add(name);counts={k:0 for k in SEMANTIC_TYPES};obs={k:0 for k in SEMANTIC_TYPES};keys=set()
        if len(r["series"])!=number(r["keys"]) or len(r["series"])>5000:
            raise ValueError("invalid series count")
        for item in r["series"]:
            key=item["keyid"];kind=item["semantic_coverage"]
            if not isinstance(key,str) or not key or key in keys or kind not in counts:
                raise ValueError("invalid key or class")
            keys.add(key)
            if kind=="full_catalog_description" and (item["description_status"]!="official_exact_regime" or not item["description"]):
                raise ValueError("full definition missing")
            if kind!="full_catalog_description" and item["description_status"]=="official_exact_regime":
                raise ValueError("definition misclassified")
            if kind=="official_menu_exact_leaf" and (item["menu_status"]!=kind or len(item["menu_paths"])!=1 or item["menu_paths"][0]["has_children"] is not False):
                raise ValueError("menu not unique leaf")
            if kind=="ambiguous_menu_paths" and (item["menu_status"]!=kind or len(item["menu_paths"])<2):
                raise ValueError("ambiguity missing")
            counts[kind]+=1;obs[kind]+=number(item["observations"])
        declared=r["semantic_coverage_counts"]
        if not isinstance(declared,dict) or any(k not in counts or number(v)!=counts[k] for k,v in declared.items()) or any(v and k not in declared for k,v in counts.items()) or sum(obs.values())!=number(r["observations"]) or counts["full_catalog_description"]!=number(r["described"]) or r["keys"]-r["described"]!=number(r["missing_descriptions"]):
            raise ValueError("catalog totals inconsistent")
        regimes.append({"regime":name,"keys":r["keys"],"observations":r["observations"],"classes":counts,"observations_by_class":obs})
    return {"version":d["version"],"at":at.isoformat(),"regimes":regimes,"keys":sum(r["keys"] for r in regimes),"observations":sum(r["observations"] for r in regimes)}

@lru_cache(maxsize=1)
def semantic_cached(path, fingerprint):
    import stat
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or (st.st_ino,st.st_size,st.st_mtime_ns)!=fingerprint or not 0<st.st_size<=4_000_000:
            raise ValueError("catalog changed or invalid")
        raw=f.read(4_000_001)
    if len(raw)>4_000_000:raise ValueError("catalog too large")
    return nyfed_semantic_projection(json.loads(raw))

def nyfed_semantic():
    try:
        p=web.src.PRIVATE/"nyfed-pd-key-catalog-v2.json";st=p.lstat()
        return semantic_cached(p,(st.st_ino,st.st_size,st.st_mtime_ns))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,IndexError):
        return None

# Separate historical B archives, never merge vintages or query a provider.
EIA_MONTHLY_UNITS = {
    "NG.N5020US2.M":"MMCF","NG.N9070US2.M":"MMCF","NG.N9100US2.M":"MMCF",
    "NG.N9130US2.M":"MMCF","NG.N9133US2.M":"MMCF","NG.N9140US2.M":"MMCF",
    "NG.RNGWHHD.M":"$/MMBTU","PET.MCESTUS1.M":"MBBL","PET.MCREXUS1.M":"MBBL",
    "PET.MCRFPUS2.M":"MBBL/D","PET.MCRIMUS1.M":"MBBL","PET.MCRRIUS1.M":"MBBL",
    "PET.MCRST_YCUOK_1.M":"MBBL","PET.MCSSTUS1.M":"MBBL","PET.RBRTE.M":"$/BBL","PET.RWTC.M":"$/BBL"}
TIC_HISTORY_NAMES = ("slt1d_globl.csv","slt3d_globl.csv","slt2d_history.csv","slt2f_history.csv")

def month_number(s):
    if not isinstance(s,str) or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])",s):
        raise ValueError("invalid month")
    return int(s[:4])*12+int(s[5:])

def archive_receipt(s):
    t=datetime.fromisoformat(s)
    if t.utcoffset() is None or t>datetime.now(timezone.utc):
        raise ValueError("invalid archive receipt")
    return t.isoformat()

def eia_monthly_projection(db,detail=True):
    from decimal import Decimal
    rows=[]
    # Latest complete capture per series, not a stitched historical vintage.
    captures=db.execute("""SELECT id,series_id,received_at,period_start,period_end,rows
      FROM (SELECT id,series_id,received_at,period_start,period_end,rows,
      row_number() OVER(PARTITION BY series_id ORDER BY received_at DESC,id DESC) AS rank
      FROM eia_captures) WHERE rank=1 ORDER BY series_id""").fetchall()
    if not 0<len(captures)<=len(EIA_MONTHLY_UNITS):
        raise ValueError("unexpected EIA series")
    for ident,sid,received,first,last,n in captures:
        unit=EIA_MONTHLY_UNITS[sid]
        if not 0<number(n)<=2000 or month_number(last)-month_number(first)+1!=n:
            raise ValueError("invalid EIA period")
        values=db.execute("SELECT period,value_text,units,description FROM eia_values WHERE capture_id=? ORDER BY period",(ident,)).fetchall()
        if len(values)!=n or values[0][0]!=first or values[-1][0]!=last:
            raise ValueError("EIA count mismatch")
        if any(month_number(p)!=month_number(first)+i or u!=unit or desc!=values[0][3] for i,(p,v,u,desc) in enumerate(values)):
            raise ValueError("EIA unit or period mismatch")
        for p,v,u,desc in values:
            if v is not None and (not isinstance(v,str) or len(v)>64 or not Decimal(v).is_finite()):
                raise ValueError("invalid EIA value")
        rows.append(dict(id=sid,unit=unit,first=first,last=last,count=n,
            missing=sum(v is None for p,v,u,desc in values),value=values[-1][1],description=values[0][3][:200],
            received=archive_receipt(received)))
        if detail: rows[-1]["points"]=[[p,v] for p,v,u,desc in values[-120:]]
    return dict(version="R2-NEW.095",rows=rows,captures=len(captures),count=sum(r["count"] for r in rows),
                missing=sum(r["missing"] for r in rows),last=max(r["last"] for r in rows),
                received=max(r["received"] for r in rows))

# Scope: frozen native SLT3D geography and SLT2D worldwide Treasury holder split.
# The column mappings are checked against B's original official multi-line headers.
TIC_TREASURY_HOLDERS = (
    ("99996","Grand Total","Totale mondiale"),("42609","Japan","Giappone"),
    ("41408","China, Mainland","Cina continentale"),("13005","United Kingdom","Regno Unito"),
    ("10251","Belgium","Belgio"),("11703","Luxembourg","Lussemburgo"),
    ("36137","Cayman Islands","Isole Cayman"),("29998","Canada","Canada"),
    ("10804","France","Francia"),("11002","Germany","Germania"),
    ("11509","Italy","Italia"),("12688","Switzerland","Svizzera"))
TIC_TREASURY_PERIODS = tuple(f"{y}-{m:02}" for y in range(2011,2024) for m in range(1,13)
                             if "2011-09"<=f"{y}-{m:02}"<="2023-01")
TIC_TREASURY_GAPS = {"2011-10","2011-11"}

def tic_treasury_header(db,name,expected_hash,columns):
    import hashlib
    row=db.execute("SELECT source_url,received_at,headers_json FROM snapshots WHERE name=?",(name,)).fetchone()
    if row is None:
        raise ValueError("TIC Treasury snapshot absent")
    url,received,raw=row
    hdr=json.loads(raw)
    digest=hashlib.sha256(("\n".join(hdr["native_header_lines"])+"\n").encode()).hexdigest()
    if (digest!=expected_hash or hdr["columns"]!=columns or hdr["unit"]!="USD millions"
            or hdr["kind"]!="holdings" or hdr["availability_basis"]!="first_observed_public_archive"
            or url!="https://ticdata.treasury.gov/resource-center/data-chart-center/tic/Documents/"+name):
        raise ValueError("TIC Treasury source contract mismatch")
    return archive_receipt(received)

def tic_treasury_values(raw,width,indices):
    values=json.loads(raw)
    if not isinstance(values,list) or len(values)!=width:
        raise ValueError("TIC Treasury width")
    vs=[values[i] for i in indices]
    if any(v is not None and (not isinstance(v,str) or not re.fullmatch(r"[0-9]{1,15}",v)) for v in vs):
        raise ValueError("TIC Treasury value")
    return vs

def tic_treasury_projection(db):
    n3="slt3d_globl.csv";n2="slt2d_history.csv"
    r3=tic_treasury_header(db,n3,"ed80dae766e8523c6387fc8f2488a3c449c89899f94a5ad43dca85a83d013678",
                          ["for_treas_pos","for_lt_treas_pos","for_st_treas_pos"])
    r2=tic_treasury_header(db,n2,"18beb6a7f7b15050b7de552fed4b48d2375d905e7a6149bb26335ad0e27fb17c",
                          ["native_col_"+str(i) for i in range(1,36)])
    expected=set(TIC_TREASURY_PERIODS)-TIC_TREASURY_GAPS
    groups=[]
    for code,native,label in TIC_TREASURY_HOLDERS:
        selected=db.execute("SELECT period,country,values_json FROM holdings WHERE name=? AND code=? ORDER BY period",(n3,code)).fetchall()
        data={}
        for period,country,raw in selected:
            if country!=native or period in data or period not in expected:
                raise ValueError("TIC Treasury geography identity")
            v=tic_treasury_values(raw,3,(0,1,2))
            if any(x is None for x in v) or abs(int(v[0])-int(v[1])-int(v[2]))>1:
                raise ValueError("TIC Treasury geography totals")
            data[period]=v
        if set(data)!=expected:
            raise ValueError("TIC Treasury geography coverage")
        groups.append(dict(id=code,label=label,native=native,points=[[p,*data.get(p,[None,None,None])] for p in TIC_TREASURY_PERIODS]))
    # 2D column positions 4, 5, 6 (1-based following month) are US Treasury
    # bonds total, held by foreign official and held by foreign private.
    split={}
    for period,country,raw in db.execute("SELECT period,country,values_json FROM holdings WHERE name=? AND code=? ORDER BY period",(n2,"99996")):
        if country!="Grand Total" or period in split or period not in TIC_TREASURY_PERIODS:
            raise ValueError("TIC Treasury holder identity")
        v=tic_treasury_values(raw,35,(3,4,5))
        if period in TIC_TREASURY_GAPS:
            if any(x is not None for x in v):raise ValueError("TIC Treasury gap")
        elif any(x is None for x in v) or abs(int(v[0])-int(v[1])-int(v[2]))>1:
            raise ValueError("TIC Treasury holder totals")
        split[period]=v
    if set(split)!=set(TIC_TREASURY_PERIODS) or any(row[2]!=split[row[0]][0] for row in groups[0]["points"]):
        raise ValueError("TIC Treasury cross-table reconciliation")
    return dict(unit="USD millions",periods=len(TIC_TREASURY_PERIODS),missing_periods=sorted(TIC_TREASURY_GAPS),
                geography=dict(source="SLT3D",received=r3,groups=groups),
                worldwide=dict(source="SLT2D",received=r2,points=[[p,*split[p]] for p in TIC_TREASURY_PERIODS]))

def tic_history_projection(db,detail=True):
    rows=[]
    captures=db.execute("SELECT name,received_at,row_count FROM snapshots ORDER BY name").fetchall()
    if tuple(x[0] for x in captures)!=tuple(sorted(TIC_HISTORY_NAMES)):
        raise ValueError("unexpected TIC archives")
    for name,received,declared in captures:
        n,first,last,codes,pre=db.execute("""SELECT count(*),min(period),max(period),
          count(DISTINCT code),sum(CASE WHEN period<'2020-01' THEN 1 ELSE 0 END)
          FROM holdings WHERE name=?""",(name,)).fetchone()
        if not 0<number(n)<=100000 or n!=declared or not 0<number(codes)<=n or number(pre)>n or month_number(first)>month_number(last):
            raise ValueError("TIC coverage mismatch")
        rows.append(dict(table=name.removesuffix(".csv"),count=n,first=first,last=last,codes=codes,
                         pre2020=pre,received=archive_receipt(received)))
    result=dict(version="R2-NEW.093",rows=rows,count=sum(r["count"] for r in rows),
                pre2020=sum(r["pre2020"] for r in rows),last=max(r["last"] for r in rows),
                received=max(r["received"] for r in rows))
    if detail:
        try: result["treasury"]=tic_treasury_projection(db)
        except (ValueError,TypeError,KeyError,AttributeError,IndexError,OverflowError): result["treasury"]=None
    return result

def historical_macro(detail=True):
    import sqlite3
    from decimal import InvalidOperation
    out={}
    for key,name,fn in (("eiaMonthly","eia-monthly",eia_monthly_projection),
                        ("ticHistory","treasury-tic-history",tic_history_projection)):
        try:
            with web.src.archive(name) as db: out[key]=fn(db,detail=detail)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,IndexError,sqlite3.Error,InvalidOperation):
            out[key]=None
    return out

def owner_desk(raw,detail=True):
    obj=json.loads(raw)
    obj["archiveRehearsals"]=archive_rehearsals()
    obj["archiveCatalogRehearsals"]=archive_catalog_rehearsals()
    obj["nyfedSemantic"]=nyfed_semantic()
    obj.update(historical_macro(detail=detail))
    return json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()

def macro_history():
    obj={"schema":"remura.macro-history.v1","at":datetime.now(timezone.utc).isoformat()}
    obj.update(historical_macro())
    return json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()

class Handler(web.Handler):
    def do_GET(self):
        values=self.headers.get_all("Authorization") or []
        if len(values)!=1 or not values[0].startswith("Bearer ") or len(values[0])>128:
            return self.respond(403)
        token=values[0][7:]
        try: raw=token.encode("ascii")
        except UnicodeError: return self.respond(403)
        role=next((k for k,v in self.server.tokens.items() if hmac.compare_digest(raw,v)),None)
        if not role: return self.respond(403)
        path=route(self.path,role)
        if path is None: return self.respond(404)
        try:
            file=path[1:]
            if file in web.STATIC:
                asset=web.src.WEB/file
                if asset.is_symlink() or asset.stat().st_size>1_000_000: return self.respond(404)
                body=asset_for_role(file,asset.read_bytes(),role)
                return self.respond(200,body,web.STATIC[file])
            if path=="/api/v1/macro-history":
                raw=macro_history()
            elif path=="/api/v1/desk-lite":
                raw=owner_desk(web.payload("/api/v1/desk"),detail=False)
            else:
                raw=web.payload(path)
                if role=="owner" and path=="/api/v1/desk":raw=owner_desk(raw)
            return self.respond(200,raw,"application/json")
        except (BrokenPipeError,ConnectionResetError): return
        except Exception: return self.respond(503)
    def do_HEAD(self): return self.respond(405)
    def do_POST(self): return self.respond(405)

def server(port, tokens):
    if set(tokens)!={"owner","collaborator"} or len(set(tokens.values()))!=2 or not all(re.fullmatch(rb"[A-Za-z0-9_-]{43,100}",v) for v in tokens.values()):
        raise ValueError("credentials invalid")
    http=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    http.tokens=tokens
    return http

if __name__=="__main__":
    p=Path(os.environ["CREDENTIALS_DIRECTORY"])
    tokens={k:(p/k).read_bytes().strip() for k in ("owner","collaborator")}
    with server(8795,tokens) as http:
        http.serve_forever()
