// REMURA C-SEC.013. Dedicated access pilot; role-limited origin and health bindings.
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
const DASH_STATIC=new Map(Object.entries({"":"text/html","index.html":"text/html","style.css":"text/css","tokens.css":"text/css","logo.svg":"image/svg+xml","fx.js":"text/javascript","shell.js":"text/javascript","app.js":"text/javascript","dashboard.js":"text/javascript","manifest.webmanifest":"application/manifest+json","sw.js":"text/javascript","icon-180.png":"image/png","icon-192.png":"image/png","icon-512.png":"image/png","app-icon.svg":"image/svg+xml","cot-public.json":"application/json","fx-public.json":"application/json"}));
const COT=new Set(["067651","084691","088691","090741","092741","096742","097741","098662","099741","112741","124603","13874A","209742","232741"]);
const MARKETS=new Set(["EURUSD","GBPUSD","USDJPY","USDCHF","XAUUSD","AUDUSD","NZDUSD","USDCAD"]);
const DASH_CSP="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; frame-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
export function dashboardType(path,role){
 if(DASH_STATIC.has(path))return DASH_STATIC.get(path);
 if(role!=="owner")return null;
 if(["api/v1/desk","api/v1/desk-lite","api/v1/macro-history","api/v1/cot-overview","api/v1/eurusd-m1"].includes(path))return "application/json";
 const cot=path.match(/^api\/v1\/cot\/([0-9A-Z]{6})$/),market=path.match(/^api\/v1\/market-bars\/([A-Z]{6})$/);
 return cot&&COT.has(cot[1])||market&&MARKETS.has(market[1])?"application/json":null;
}
async function dashboard(path,role,env){
 const type=dashboardType(path,role);if(!type)return response("Non trovato.",404);
 const token=role==="owner"?env.DESK_OWNER_TOKEN:env.DESK_COLLAB_TOKEN;
 if(typeof token!=="string"||!env.ORACLE_DESK)return response("Dashboard non disponibile.",503);
 try{
  const upstream=await env.ORACLE_DESK.fetch("http://remura-desk/"+path,{method:"GET",redirect:"manual",headers:{Authorization:"Bearer "+token},signal:AbortSignal.timeout(15000)});
  if(upstream.status!==200)return response("Dashboard non disponibile.",upstream.status===404?404:503);
  const mime=(upstream.headers.get("Content-Type")||"").split(";")[0].trim();
  if(mime!==type)return response("Dashboard non disponibile.",503);
  return new Response(upstream.body,{status:200,headers:{...HEADERS,"Content-Type":type+(type==="image/png"?"":"; charset=utf-8"),"Content-Security-Policy":DASH_CSP,"Cross-Origin-Resource-Policy":"same-origin"}});
 }catch{return response("Dashboard non disponibile.",503)}
}

export default {async fetch(request,env,ctx){
 const role=await roleOf(env,ctx);
 if(!role)return response("Accesso Google autorizzato richiesto.",403);
 if(request.method!=="GET")return response("Metodo non consentito.",405);
 const url=new URL(request.url);if(url.search)return response("Non trovato.",404);
 if(url.pathname==="/dashboard")return new Response(null,{status:302,headers:{...HEADERS,Location:"/dashboard/"}});
 if(url.pathname.startsWith("/dashboard/"))return dashboard(url.pathname.slice(11),role,env);
 if(url.pathname==="/api/v1/session")return response(JSON.stringify({role,scope:"access-pilot",oracle_connected:false}),200,"application/json; charset=utf-8");
 if(["/owner","/owner/connectivity"].includes(url.pathname)&&role!=="owner")return response("Accesso riservato al proprietario.",403);
 if(!["/","/owner","/owner/connectivity"].includes(url.pathname))return response("Non trovato.",404);
 let connectivity=null,diagnostic='';
 if(url.pathname==="/owner/connectivity"){
  connectivity=false;
  diagnostic='BINDING_ASSENTE';
  try{
   if(env.ORACLE_HEALTH){
    diagnostic='RICHIESTA_NON_RIUSCITA';
    const upstream=await env.ORACLE_HEALTH.fetch("http://remura-health/health",{method:"GET",redirect:"manual",signal:AbortSignal.timeout(5000)});
    if(upstream.ok){diagnostic='RISPOSTA_NON_VALIDA';const data=await upstream.json();connectivity=data?.ok===true&&data?.scope==="connectivity-pilot"&&data?.oracle_data===false;}
    else{diagnostic=Number.isInteger(upstream.status)&&upstream.status>=100&&upstream.status<=599?'HTTP_'+upstream.status:'RISPOSTA_NON_VALIDA';}
   }
  }catch(e){
   if(diagnostic==='RICHIESTA_NON_RIUSCITA'){
    const known=['connection_refused','connection_terminated','connection_timeout','connection_limit_reached','destination_unavailable','destination_not_found','destination_ip_prohibited','destination_ip_unroutable','proxy_loop_detected','dns_error','dns_timeout','tls_protocol_error','tls_certificate_error','http_request_error','http_request_denied','http_protocol_error','http_response_incomplete','connection_read_timeout','proxy_internal_error'];
    const m=String(e?.message??'').match(/ProxyError:\s*([a-z_]+)/);
    if(m&&known.includes(m[1]))diagnostic=m[1];
    else if(e?.name==='TimeoutError'||e?.name==='AbortError')diagnostic='TIMEOUT';
    else if(e?.name==='TypeError')diagnostic='TIPO_RICHIESTA';
   }
  }
 }
 const label=role==="owner"?"Proprietario":"Collaboratore";
 return response('<!doctype html><html lang="it"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>REMURA · Accesso</title><style>body{background:#071219;color:#f1f5f9;font:16px system-ui,sans-serif;padding:24px;margin:0}main{max-width:560px;margin:32px auto;background:#10252d;border:1px solid #203d46;border-radius:14px;padding:24px}h1{color:#00e5d1}small{color:#94aab8}a{color:#00e5d1;display:inline-block;padding:12px 0;min-height:44px;box-sizing:border-box}a:focus-visible{outline:2px solid #00e5d1;outline-offset:3px}</style><main><small>C-SEC.013 · 20/12/2026 · 13:23 CET</small><h1>REMURA 2.0</h1>'+ (url.pathname==="/owner/connectivity"?'<h2>Collegamento privato Oracle</h2><p>'+(connectivity?'Connessione privata verificata.':'Connessione privata non verificata.')+'</p>'+(connectivity?'':'<p>Diagnostica: '+diagnostic+'</p>')+'<p>Test isolato: nessun dato finanziario o credenziale esposta.</p><a href="/owner">Torna all’area proprietario</a>':url.pathname==="/owner"?'<h2>Area proprietario</h2><p>Autorizzazione proprietario confermata.</p><p>Accesso Google verificato. Il ruolo proprietario è stato riconosciuto dal server.</p><p>Dashboard in sola lettura protetta da Google.</p><a href="/dashboard/">Apri dashboard REMURA</a><p><a href="/owner/connectivity">Verifica collegamento Oracle</a></p><p><a href="/">Torna all’accesso</a></p>':'<p>Accesso Google verificato.</p><h2>'+label+'</h2><p>Accesso riservato. La dashboard mostra i dati consentiti al tuo ruolo.</p><a href="/dashboard/">Apri dashboard REMURA</a>'+(role==="owner"?'<a href="/owner">Verifica area proprietario</a>':''))+'</main></html>',connectivity===false?503:200,"text/html; charset=utf-8");
}};
