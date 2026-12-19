'use strict';
// C-R2-NEW.013: network only. No caches, no data interception, no background sync.
const scope=new URL(self.registration.scope);
const fallback='<!doctype html><html lang="it"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="theme-color" content="#071219"><title>REMURA · Offline</title><style>body{background:#071219;color:#f1f5f9;font:16px system-ui,sans-serif;margin:0;padding:48px 24px}main{max-width:480px;margin:auto}h1{color:#00e5d1}a{display:inline-block;color:#071219;background:#00e5d1;padding:14px 20px;border-radius:10px;font-weight:650;text-decoration:none}</style><main><h1>REMURA 2.0</h1><p>Connessione non disponibile.</p><p>Nessun dato finanziario è conservato per la consultazione offline. Verifica la connessione e, per l’area privata, Tailscale.</p><p>C-R2-NEW.013 · 19/12/2026 · 07:26 CET</p><a href="./">Riprova</a></main></html>';
self.addEventListener('install',event=>event.waitUntil(self.skipWaiting()));
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
self.addEventListener('fetch',event=>{
 const req=event.request,u=new URL(req.url);
 // Only a navigation to the application's root. APIs, unknown URLs, POSTs and external requests are untouched.
 if(req.method!=='GET'||req.mode!=='navigate'||u.origin!==scope.origin||u.search||
    ![scope.pathname,scope.pathname+'index.html'].includes(u.pathname))return;
 // Preserve real HTTP 403, 404, 503. Offline document only after a network failure.
 event.respondWith(fetch(req,{cache:'no-store'}).catch(()=>new Response(fallback,{status:503,headers:{
  'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store',
  'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
  'Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff'
 }})));
});
