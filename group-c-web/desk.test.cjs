'use strict';
// In-memory demonstration inputs live only in this test file. No fixture goes to the LAB.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const load=n=>fs.readFileSync(path.join(__dirname,n),'utf8');
const read=path=>JSON.parse(load(path));
const now=new Date().toISOString();
const bar={kind:'tick_count',symbol:'EURUSD',timeframe:'M1',rows:Array.from({length:90},(_,i)=>[new Date(1699999980000+60000*i).toISOString(),1,1.3,0.9,1.1,12])};
const historical=(symbol)=>({schema:'remura.market-bars.v1',symbol,source:symbol==='EURUSD'?'ctrader_fp_history':'ctrader_fp_extra_history',snapshot:'pre-082',kind:'tick_count',basis:'trendbar_unspecified_quote_side',received:now,first:bar.rows[0][0],last:bar.rows.at(-1)[0],contiguous_m1:90,frames:{M1:bar.rows,M5:[],M15:[]}});
const series=[{id:'DGS10',count:3,received:now,points:[['2026-01-03','2.1'],['2026-01-04',null],['2026-01-05','0']]}];
const sample={schema:'remura.desk.v1',at:now,errors:[],cloud:{at:now,requests:12,errors:0,reads:23,writes:2},
 health:{rows:[{symbol:'EURUSD',committed_total:1001,state:'streaming',age:{bid:1,ask:null},flags:[],sample_count:3,sample_seconds:300}],flags:[],at:now},
 capacity:{at:now,ram:{MemTotal:100,MemAvailable:10},disk:{},cpu:{load_average:[0]},storage:{},growth:{},history:[],flags:[],quotas:{demo:{reserved:8,configured_cap:10}},day:now.slice(0,10)},
 services:{'ctrader-live':{state:'active'},'fred-daily':{state:'inactive',result:'success',timer:'active'}},
 tv:{rows:[{symbol:'FX:EURUSD',count:25,claimed:15,received:now,conflicts:1,missing:0}]},
 tvPartitions:{kind:'manifest_inventory',at:now,days:1,revisions:2,bytes:1024,rows:[{day:'2026-01-01',revisions:2,bytes:1024,latest:{created:now,rows:3}}]},retail:{count:0,snapshots:0,rows:[],attempts:1},science:{at:now,windows:30,common:20,cot_eligible:20,prospective_candidates:0,horizons:{1:{path_invalid:15}},version:'test'},
 planner:{at:now,state:'paused_quota'},depth:{at:now,count:10},backup:{at:now,rows:[]},fred:series,eia:series};
for(const name of ['nyfed','nyfedHistory','auctions','auctionsV1','tic','sec','discovery'])sample[name]={count:2};
sample.nyfedHistory={at:now,count:2,regimes:[{regime:'Test',keys:2,described:1,missing_descriptions:1,observations:2}]};
const node=load('design.test.cjs').split(' class N{')[1].split(' const ids=')[0];
const src=['fx.js','dashboard.js','shell.js','app.js'].map(load).join('\n');
const bootstrap=new Function('fetch','doc','window','location','document',src+'\nreturn {pages,render,refreshDesk,validateBars,validateMarketBars,validateDesk,warnings,readJSON,growthScenario,localOverview,validateOverview,cotWindowMetrics,compareCurrency,get:()=>desk,status:()=>deskError};');
async function run(){
 const N=new Function('return class N{'+node)();
 const doc=new N(),ids={},win=new N(),loc={hash:'#home'};
 doc.documentElement={dataset:{mode:'private'}};doc.createElement=t=>new N(t);doc.createElementNS=(ns,t)=>new N(t);
 doc.getElementById=id=>ids[id]??(ids[id]=new N());doc.querySelector=()=>new N();win.setInterval=()=>{};
 for(const id of ['home','radar','mercati','segnali','control']){const a=new N('a');a.href='#'+id;doc.getElementById('bottom-nav').append(a)}
 let down=false,calls=0;
 const response=async route=>{calls++;assert.ok(route.startsWith('./'));
 if(down)return {ok:false,status:503};
 return {ok:true,text:async()=>route.includes('/api/v1/market-bars/')?JSON.stringify(historical(route.split('/').at(-1))):route.endsWith('/desk')?JSON.stringify(sample):route.endsWith('/eurusd-m1')?JSON.stringify(bar):route.includes('/api/v1/cot/')?JSON.stringify({...read('cot-public.json'),rows:read('cot-public.json').rows.filter(x=>x.instrument===route.split('/').at(-1))}):load(route.slice(2))}};
 const app=bootstrap(response,doc,win,loc,doc);
 doc.dispatch('DOMContentLoaded');
 const settle=()=>new Promise(r=>setImmediate(r));await settle();
 assert.deepEqual(app.get().errors,[]);
 const open=async id=>{loc.hash='#'+id;win.dispatch('hashchange');await settle();return ids.content.textContent};
 for(const [id,title] of app.pages){await open(id);assert.equal(ids.heading.textContent,title);assert.ok(ids.content.children.length)}
 assert.match(await open('home'),/Grafico cTrader · storico/);
 await settle();assert.ok(ids.content.textContent.includes('EURUSD · M1'));
 assert.throws(()=>app.validateMarketBars({...historical('EURUSD'),symbol:'XAUUSD'},'EURUSD'));
 assert.throws(()=>app.validateMarketBars({...historical('EURUSD'),frames:{M1:bar.rows.slice(1).reverse(),M5:[],M15:[]}},'EURUSD'));
 const pts=[['2026-01-01',0,2],['2026-01-08',10,2]];
 assert.deepEqual(app.cotWindowMetrics(pts,2).index,[100,null]);
 assert.deepEqual(app.cotWindowMetrics(pts,26).index,[null,null]);
 assert.equal(app.cotWindowMetrics(pts,2).days,7);
 const local=app.localOverview(),key=read('cot-public.json').status.generated_at;
 assert.equal(app.validateOverview({schema:'remura.cot-overview.v1',generated_at:key,reports:local},local,key).length,14);
 assert.throws(()=>app.validateOverview({schema:'remura.cot-overview.v1',generated_at:'wrong',reports:local},local,key));
 assert.ok(app.compareCurrency('EURUSD',local).length);
 assert.match(await open('cot'),/Confronto istituzionale/);
 assert.match(await open('macro'),/Quadro FRED/);
 assert.match(await open('ctrader'),/Pausa per quota/);
 assert.match(await open('tradingview'),/FX:EURUSD/);
 assert.match(await open('macro'),/DGS10/);
 assert.match(await open('macro'),/1 definizioni su 2/);
 assert.equal(app.validateDesk({...sample,errors:[],nyfedHistory:{...sample.nyfedHistory,count:9}}).nyfedHistory,null);
 assert.match(await open('retail'),/Nessuno storico/);
 assert.match(await open('science'),/Diagnostica|diagnostica/);
 assert.match(await open('control'),/Cloudflare · MAIN/);
 assert.match(await open('control'),/Crescita e capacità degli archivi/);
 assert.match(await open('qualita'),/Ricezione e qualità per mercato/);
 assert.match(await open('tradingview'),/Copie giornaliere/);
 assert.deepEqual(app.growthScenario(100,86400,100,1000),{rate:100,days:7});
 assert.equal(app.growthScenario(100,300,100,1000),null);
 assert.equal(app.growthScenario(-10,86400,100,1000).days,null);
 assert.equal(app.validateDesk({...sample,tvPartitions:{...sample.tvPartitions,revisions:0},errors:[]}).tvPartitions,null);
 assert.match(await open('qualita'),/Righe/);
 assert.ok(app.warnings().some(x=>x.includes('conflitto')));
 assert.ok(app.warnings().some(x=>x.includes('8 / 10')));
 assert.equal(app.validateDesk({...sample,errors:[],health:{}}).health,null);
 assert.throws(()=>app.validateDesk({...sample,at:'2000-01-01T00:00:00Z'}));
 assert.throws(()=>app.validateBars({...bar,rows:bar.rows.filter((_,i)=>i!==10)}));
 assert.throws(()=>app.validateBars({...bar,kind:'traded'}));
 const initial=calls;
 await Promise.all([app.readJSON('./api/v1/desk'),app.readJSON('./api/v1/desk')]);
 assert.equal(calls,initial+1);
 down=true;await app.refreshDesk(true);
 assert.ok(app.status());assert.equal(app.get().tv.rows[0].count,25);
 console.log('Private routes:',app.pages.length,'; fallback, partial inputs, unknown, chronological order, quotas, deduplication OK');
}
run().catch(e=>{console.error(e);process.exitCode=1});
