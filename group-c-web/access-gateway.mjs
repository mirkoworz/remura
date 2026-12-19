// REMURA C-SEC.002. Dedicated access pilot, no Oracle connection or data bindings.
// Cloudflare's trusted execution context supplies identity. Never trust client headers.
const HEADERS={"Cache-Control":"private, no-store","Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer"};
const response=(body,status=200,type="text/plain; charset=utf-8")=>new Response(body,{status,headers:{...HEADERS,"Content-Type":type}});
export async function roleOf(env,ctx){
 if(!env.ACCESS_AUD||!ctx?.access||ctx.access.aud!==env.ACCESS_AUD)return null;
 let identity;try{identity=await ctx.access.getIdentity()}catch{return null}
 if(typeof identity?.email!=="string")return null;
 const email=identity.email.toLowerCase(),owner=env.OWNER_EMAIL?.toLowerCase();
 let collaborators;try{collaborators=JSON.parse(env.COLLABORATORS_JSON)}catch{return null}
 if(!owner||!Array.isArray(collaborators)||collaborators.length!==3||!collaborators.every(x=>typeof x==="string")||new Set([owner,...collaborators.map(x=>x.toLowerCase())]).size!==4)return null;
 if(email===owner)return "owner";
 return collaborators.some(x=>x.toLowerCase()===email)?"collaborator":null;
}
export default {async fetch(request,env,ctx){
 const role=await roleOf(env,ctx);
 if(!role)return response("Accesso Google autorizzato richiesto.",403);
 if(request.method!=="GET")return response("Metodo non consentito.",405);
 const url=new URL(request.url);if(url.search)return response("Non trovato.",404);
 if(url.pathname==="/api/v1/session")return response(JSON.stringify({role,scope:"access-pilot",oracle_connected:false}),200,"application/json; charset=utf-8");
 if(url.pathname==="/owner"&&role!=="owner")return response("Accesso riservato al proprietario.",403);
 if(!["/","/owner"].includes(url.pathname))return response("Non trovato.",404);
 const label=role==="owner"?"Proprietario":"Collaboratore";
 return response('<!doctype html><html lang="it"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>REMURA · Accesso</title><style>body{background:#071219;color:#f1f5f9;font:16px system-ui,sans-serif;padding:24px;margin:0}main{max-width:560px;margin:32px auto;background:#10252d;border:1px solid #203d46;border-radius:14px;padding:24px}h1{color:#00e5d1}small{color:#94aab8}a{color:#00e5d1;display:inline-block;padding:12px 0;min-height:44px;box-sizing:border-box}a:focus-visible{outline:2px solid #00e5d1;outline-offset:3px}</style><main><small>C-SEC.002 · 19/12/2026 · 10:00 CET</small><h1>REMURA 2.0</h1>'+ (url.pathname==="/owner"?'<h2>Area proprietario</h2><p>Autorizzazione proprietario confermata.</p><p>Accesso Google verificato. Il ruolo proprietario è stato riconosciuto dal server.</p><p>Portale di collaudo: nessun dato Oracle o funzione amministrativa esposta.</p><a href="/">Torna all’accesso</a>':'<p>Accesso Google verificato.</p><h2>'+label+'</h2><p>Infrastruttura di autenticazione in collaudo. Nessun dato Oracle o funzione amministrativa esposta.</p>'+(role==="owner"?'<a href="/owner">Verifica area proprietario</a>':''))+'</main></html>',200,"text/html; charset=utf-8");
}};
