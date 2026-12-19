"""Private REMURA web adapter behind the owner's native Tailscale Serve proxy."""
import gzip
import json
import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import desk_sources as src

STATIC = {"index.html":"text/html", "style.css":"text/css", "tokens.css":"text/css",
          "logo.svg":"image/svg+xml", "fx.js":"text/javascript", "shell.js":"text/javascript",
          "app.js":"text/javascript", "dashboard.js":"text/javascript",
          "manifest.webmanifest":"application/manifest+json", "sw.js":"text/javascript",
          "icon-180.png":"image/png", "icon-192.png":"image/png", "icon-512.png":"image/png",
          "app-icon.svg":"image/svg+xml"}
CODES = set.union(*src.CATALOG.values())
LOCK=threading.Lock()
CACHE={}


def identity():
    state=json.loads(subprocess.check_output(["/usr/bin/tailscale","status","--json"],timeout=5))
    me=state["Self"]
    owner=state["User"][str(me["UserID"])]["LoginName"]
    host=me["DNSName"].rstrip(".").lower()
    if not owner or not host or me.get("Tags") or state["BackendState"]!="Running":
        raise RuntimeError("local identity unavailable")
    return host,owner


def project(path):
    if path.startswith("/api/v1/market-bars/"):
        return src.market_bars(path.split("/")[-1])
    if path == "/api/v1/cot-overview":
        return src.cot_overview()
    if path == "/api/v1/desk":
        return src.dashboard()
    if path == "/api/v1/eurusd-m1":
        return src.bars()
    if path.startswith("/api/v1/cot/"):
        return src.contract_history(path.split("/")[-1])
    if path=="/cot-public.json":
        return src.public_cot()
    if path=="/fx-public.json":
        return src.public_fx()
    raise KeyError


def payload(path):
    ttl=45 if path=="/api/v1/desk" else 300
    with LOCK:
        entry=CACHE.get(path)
        if entry and time.monotonic()<entry[0]:
            return entry[1]
        data=project(path)
        raw=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
        if len(raw)>5_000_000:
            raise ValueError
        CACHE[path]=(time.monotonic()+ttl,raw)
        return raw


class Handler(BaseHTTPRequestHandler):
    server_version="REMURA"
    sys_version=""
    timeout=12

    def log_message(self,*args):
        pass

    def respond(self,status,body=b"",mime="text/plain"):
        compress=not mime.startswith("image/png") and len(body)>1000 and "gzip" in self.headers.get("Accept-Encoding","")
        if compress:
            body=gzip.compress(body,compresslevel=3)
        self.send_response(status)
        self.send_header("Content-Type",mime if mime=="image/png" else mime+"; charset=utf-8")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Cache-Control","private, no-store")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Cross-Origin-Resource-Policy","same-origin")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Vary","Accept-Encoding")
        self.send_header("Content-Length",str(len(body)))
        if compress:
            self.send_header("Content-Encoding","gzip")
        self.end_headers()
        if self.command=="GET":
            self.wfile.write(body)

    def do_GET(self):
        # The proxy binds to the tailnet. This backend listens on 127.0.0.1 only.
        host,owner=self.server.identity
        if (self.headers.get_all("Tailscale-User-Login") != [owner] or
            self.headers.get("Host","").lower() not in (host,host+":443") or
            self.headers.get("Origin","https://"+host)!="https://"+host):
            return self.respond(403)
        target=urlsplit(self.path)
        if target.scheme or target.netloc or target.query or target.fragment:
            return self.respond(404)
        path=target.path if target.path!="/" else "/index.html"
        file=path[1:]
        try:
            if file in STATIC:
                asset=src.WEB/file
                if asset.is_symlink():
                    return self.respond(404)
                body=asset.read_bytes()
                if file=="index.html":
                    body=body.replace(b'data-mode="public"',b'data-mode="private"')
                    body=body.replace(b'LAB pubblico',b'Area privata').replace(b'REMURA LAB',b'REMURA')
                    body=body.replace(b'Snapshot pubblici',b'Oracle privato')
                return self.respond(200,body,STATIC[file])
            if path.startswith("/api/v1/market-bars/") and path != "/api/v1/market-bars/"+file.split("/")[-1]:
                return self.respond(404)
            if path not in ("/api/v1/desk","/api/v1/cot-overview","/api/v1/eurusd-m1","/cot-public.json","/fx-public.json") and not (
                re.fullmatch(r"/api/v1/cot/[0-9A-Z]{6}",path) and file.split("/")[-1] in CODES) and not (
                re.fullmatch(r"/api/v1/market-bars/[A-Z]{6}",path) and file.split("/")[-1] in src.MARKET_SYMBOLS):
                return self.respond(404)
            return self.respond(200,payload(path),"application/json")
        except (BrokenPipeError,ConnectionResetError):
            return
        except Exception as e:
            print("Projection unavailable",type(e).__name__,flush=True)
            self.respond(503)

    do_HEAD=do_GET


def server(port,owner):
    http=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    http.identity=owner
    return http


if __name__=="__main__":
    with server(8793,identity()) as http:
        payload("/api/v1/desk")
        http.serve_forever()
