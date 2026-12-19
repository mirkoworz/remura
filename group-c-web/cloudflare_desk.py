"""Role-limited read-only dashboard origin for Cloudflare Worker VPC.
Independent listener; no Tailscale identity impersonation, no direct database writes."""
import hmac
import os
import re
from pathlib import Path
from http.server import ThreadingHTTPServer
import desk_server as web

RELEASE = "C-SEC.006"
RELEASE_AT = "19/12/2026 · 18:19 CET"
PUBLIC = {"/cot-public.json", "/fx-public.json"}
PRIVATE = {"/api/v1/desk", "/api/v1/cot-overview", "/api/v1/eurusd-m1"}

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
B_CHECKPOINT = "R2-NEW.099"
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
            text=replace_once(text,"['B · Infrastruttura','R2-NEW.085','Quattro feed TV verificati; copie UTC manuali, nessuna rotazione attiva.','Verificare sei nuovi FX, archiviazione e copertura M1 aggiornata.']","['B · Infrastruttura','"+B_CHECKPOINT+"','Rotazione cTrader verificata su copie; archivio live intatto.','Multipack e concorrenza WAL da verificare prima dell’uso live.']")
            text=replace_once(text,"['C · Sito','C-R2-NEW.013','PWA installabile, icona proprietaria, gestione online/offline senza cache dati.','Collaudo su iPhone fisico e aggiornamento export B.']","['C · Sito','"+RELEASE+"','Dashboard Google con viste per ruolo e accesso proprietario verificato.','Collaudo collaboratore su dispositivo reale e integrazione delle nuove fonti B.']")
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
    elif file=="shell.js" and role=="collaborator":
        text=replace_once(text,"if(link){const a=el('a','Apri scheda →');","if(link&&pages.some(p=>p[0]===link)){const a=el('a','Apri scheda →');")
        text=replace_once(text,"Non disponibili nel LAB","Non disponibili per questo ruolo")
        text=replace_once(text,"card('Mercati previsti','48','Piano di raccolta')","card('Fonti pubbliche',String(Number(Boolean(data))+Number(Boolean(fxData)))+' / 2','CFTC e BCE')")
    elif file=="sw.js":
        text=replace_once(text,BASE_RELEASE+" · "+BASE_AT,release)
        text=replace_once(text,"Verifica la connessione e, per l’area privata, Tailscale.","Verifica la connessione e accedi con Google.")
        text=replace_once(text,BASE_RELEASE+": network only",RELEASE+": network only")
    return text.encode("utf-8")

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
            return self.respond(200,web.payload(path),"application/json")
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
