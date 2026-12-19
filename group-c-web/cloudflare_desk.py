"""Role-limited read-only dashboard origin for Cloudflare Worker VPC.
Independent listener; no Tailscale identity impersonation, no direct database writes."""
import hmac
import os
import re
from pathlib import Path
from http.server import ThreadingHTTPServer
import desk_server as web

RELEASE = "C-SEC.005"
RELEASE_AT = "19/12/2026 · 16:49 CET"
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
                body=asset.read_bytes()
                if file=="index.html":
                    body=body.replace(b"C-R2-NEW.013 \xc2\xb7 19/12/2026 \xc2\xb7 07:26 CET",(RELEASE+" · "+RELEASE_AT).encode())
                    if role=="owner":
                        body=body.replace(b'data-mode="public"',b'data-mode="private"').replace(b'LAB pubblico',b'Area proprietario').replace(b'REMURA LAB',b'REMURA').replace(b'Snapshot pubblici',b'Oracle privato')
                    else:
                        body=body.replace(b'LAB pubblico',b'Area collaboratore').replace(b'REMURA LAB',b'REMURA')
                    body=body.replace(b'<a class="install-link"',b'<a href="/">Portale accessi</a> <a class="install-link"',1)
                if file=="dashboard.js":
                    body=body.replace(b"Mantieni Tailscale connesso per l\xe2\x80\x99area privata.",b"Accedi con Google per usare REMURA.").replace(b"C-R2-NEW.013",RELEASE.encode())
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
