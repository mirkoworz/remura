"""Role-limited read-only dashboard origin for Cloudflare Worker VPC.
Independent listener; no Tailscale identity impersonation, no direct database writes."""
import hmac
import json
from datetime import datetime, timezone
import os
import re
from pathlib import Path
from http.server import ThreadingHTTPServer
import desk_server as web

RELEASE = "C-SEC.007"
RELEASE_AT = "19/12/2026 · 20:00 CET"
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
B_CHECKPOINT = "R2-NEW.100"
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
            text=replace_once(text,"['B · Infrastruttura','R2-NEW.085','Quattro feed TV verificati; copie UTC manuali, nessuna rotazione attiva.','Verificare sei nuovi FX, archiviazione e copertura M1 aggiornata.']","['B · Infrastruttura','"+B_CHECKPOINT+"','Rotazione su copie e lettore multipack verificati; archivio live intatto.','Concorrenza WAL e ripristino da verificare prima dell’uso live.']")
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
            text=replace_once(text,"function controlDesk(root){","function archiveRehearsalPanel(){\n const panel=block('Archiviazione cTrader · prove B','risorse','wide'),a=desk?.archiveRehearsals,r=a?.rotation,m=a?.multipack;\n panel.append(note('Collaudi storici su copie isolate. Non è in corso una rotazione automatica; i dati live restano autorevoli.'));\n if(r&&r.live_rotation===false&&r.live_saved_bytes===0&&count(r.before_bytes)&&r.before_bytes>0&&count(r.combined_candidate_bytes)&&count(r.candidate_saved_bytes)&&Array.isArray(r.roles)){\n   panel.append(el('h3','Rotazione fisica · '+r.version),note(rome(r.at)+' · '+f(r.tests)+' test mirati'),\n    line('Copie native',mib(r.before_bytes)),line('Copie ruotate + pack',mib(r.combined_candidate_bytes)),line('Risparmio potenziale su copie',mib(r.candidate_saved_bytes)+' · '+f(100*r.candidate_saved_bytes/r.before_bytes)+'%'),\n    meterResult(r),line('Spazio realmente liberato sul live',mib(r.live_saved_bytes),'muted'),\n    table(['Archivio','Record','Cold','Hot','Prima','Dopo VACUUM'],r.roles.map(x=>[x.role,f(x.rows),f(x.deleted_copy),f(x.tail),mib(x.before_bytes),mib(x.rotated_bytes)])));\n }else panel.append(note('Report rotazione B assente o non coerente.',true));\n if(m&&m.live_rotation===false&&m.live_saved_bytes===0&&count(m.pack_count)&&count(m.total_pack_bytes)&&Array.isArray(m.roles)){\n   panel.append(el('h3','Lettore multipack · '+m.version),note(rome(m.at)+' · '+f(m.tests)+' test mirati · pack temporanei rimossi'),line('Pack verificati',f(m.pack_count)),line('Dimensione totale dei pack di prova',mib(m.total_pack_bytes)),line('Differenza rispetto ai pack precedenti',mib(m.total_pack_bytes-m.previous_pack_bytes)),line('Record verificati',f(total(m.roles,'rows'))),\n    table(['Archivio','Record','Cold','Hot','Pre-cutoff non archiviati'],m.roles.map(x=>[x.role,f(x.rows),f(x.cold_only),f(x.hot_tail),f(x.hot_pre_cutoff_unpacked)])),note('Concorrenza live/WAL non ancora certificata in questo report.'));\n }else panel.append(note('Report multipack B assente o non coerente.',true));\n return panel;\n}\nfunction meterResult(r){\n const box=el('div',null,'source-health');\n meter(box,'Dimensione candidata rispetto alle copie native',r.combined_candidate_bytes,r.before_bytes,mib);\n return box;\n}\nfunction controlDesk(root){")
            text=replace_once(text,"grid(host,storage,growthPanel()","grid(host,storage,archiveRehearsalPanel(),growthPanel()")
            text=replace_once(text,"grid(n,marketCoverage(),m1,partitionPanel()","grid(n,archiveRehearsalPanel(),marketCoverage(),m1,partitionPanel()")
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

def owner_desk(raw):
    obj=json.loads(raw)
    obj["archiveRehearsals"]=archive_rehearsals()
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
