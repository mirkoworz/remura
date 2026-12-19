from http.server import BaseHTTPRequestHandler, HTTPServer
import json
class Handler(BaseHTTPRequestHandler):
 def do_GET(self):
  if self.path!='/health': self.send_error(404); return
  body=json.dumps({'ok':True,'scope':'connectivity-pilot','oracle_data':False}).encode()
  self.send_response(200); self.send_header('Content-Type','application/json'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
 def log_message(self,*args): pass
HTTPServer(('127.0.0.1',8794),Handler).serve_forever()
