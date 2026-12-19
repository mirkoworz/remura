'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('sw.js','utf8');
test('manifest, icon dimensions, start scope, CSP and no external assets',()=>{
 const m=JSON.parse(fs.readFileSync('manifest.webmanifest','utf8'));
 assert.equal(m.display,'standalone');assert.equal(m.scope,'./');assert.equal(m.start_url,'./#home');
 for(const n of [180,192,512]){
  const b=fs.readFileSync('icon-'+n+'.png');assert.equal(b.readUInt32BE(16),n);assert.equal(b.readUInt32BE(20),n);
 }
 assert.deepEqual(m.icons.map(i=>i.src),['icon-192.png','icon-512.png']);
 const html=fs.readFileSync('index.html','utf8');for(const s of ['manifest.webmanifest','icon-180.png',"manifest-src 'self'","worker-src 'self'"])assert.ok(html.includes(s));
 assert.ok(!source.includes('caches.')&&!source.includes('indexedDB')&&!source.includes('localStorage'));
});
function setup(network){
 const listeners={},calls=[],self={registration:{scope:'https://remura.invalid/'},skipWaiting:()=>Promise.resolve(),clients:{claim:()=>Promise.resolve()},addEventListener:(name,f)=>listeners[name]=f};
 vm.runInNewContext(source,{self,URL,Response,fetch:(req,opts)=>{calls.push(opts);return network(req)},get caches(){throw Error('cache access forbidden')}});
 return {calls,listeners,request:(url,method='GET',mode='navigate')=>{
  let p;listeners.fetch({request:{url,method,mode},respondWith:q=>p=q});return p;
 }};
}
test('real auth errors and server failures passed through unchanged',async()=>{
 for(const code of [200,403,404,503]){
  const original=new Response('network',{status:code});const s=setup(async()=>original);
  assert.equal(await s.request('https://remura.invalid/'),original);assert.equal(s.calls[0].cache,'no-store');
 }
});
test('offline root only gives no-store generic 503 without private data',async()=>{
 const s=setup(async()=>{throw Error('offline')});
 for(const path of ['/','/index.html']){
  const r=await s.request('https://remura.invalid'+path);
  assert.equal(r.status,503);assert.equal(r.headers.get('Cache-Control'),'no-store');
  assert.match(await r.text(),/Nessun dato finanziario/);
 }
 for(const path of ['/api/v1/desk','/cot-public.json','/fx-public.json','/other','/?x=1'])assert.equal(s.request('https://remura.invalid'+path),undefined);
 assert.equal(s.request('https://outside.invalid/'),undefined);
 assert.equal(s.request('https://remura.invalid/','POST'),undefined);
 assert.equal(s.request('https://remura.invalid/','GET','cors'),undefined);
 assert.equal(s.calls.length,2);
});
test('worker lifecycle completes without storage use',async()=>{
 const s=setup(async()=>new Response('OK'));
 for(const name of ['install','activate']){let p;s.listeners[name]({waitUntil:q=>p=q});await p;}
});
