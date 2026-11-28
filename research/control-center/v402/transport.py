"""REMURA V40.2 LAB — HTTP adapter, no entry point or credentials. 28/11/2026 CET.
The caller must enforce admission, budget reservation and the one-shot journal.
"""
import hashlib
import json
import re
import urllib.request
from email import policy
from email.parser import BytesParser
from uuid import uuid4

PIN = 'dcdad60606fcfd881dec9746666f7013eec1a12c'
MODULE = 'staging_identity_worker.mjs'
WORKER = 'remura-contributors-staging'
MAX = 8 * 1024 * 1024
SQL = """SELECT read_enabled AS read,write_enabled AS write,recovery_enabled AS recovery,
(SELECT enabled FROM lab_telegram_policy_v3012 WHERE id=1) AS telegram,
(SELECT mode FROM lab_approval_policy_v3019 WHERE id=1) AS approval,
(SELECT COUNT(*) FROM lab_owner WHERE revoked=0) AS owners,
(SELECT COUNT(*) FROM lab_identities WHERE revoked=0) AS contributors,
(SELECT COUNT(*) FROM lab_identities WHERE revoked=0 AND slot IN ('friend-a','friend-b','friend-c')) AS slots,
(SELECT COUNT(*) FROM lab_proposals_v3019) AS proposals,
(SELECT COUNT(*) FROM lab_proposal_outbox_v3019) AS outbox,
(SELECT COUNT(*) FROM lab_telegram_outbox_v3012 WHERE state IN ('PENDING','SENDING','UNKNOWN')) AS unresolved,
(SELECT COUNT(*) FROM lab_level_attempts_v110) AS history,
(SELECT COUNT(*) FROM lab_telegram_outbox_v3012) AS legacyOutbox FROM lab_state WHERE id=1"""

class Denied(Exception):
    pass

def require(condition):
    if not condition:
        raise Denied('STOP')

def blob(data):
    return hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def multipart(data):
    require(blob(data) == PIN)
    boundary = ('remura-' + uuid4().hex).encode()
    require(boundary not in data)
    body = (b'--' + boundary + b'\r\nContent-Disposition: form-data; name="metadata"\r\n'
            b'Content-Type: application/json\r\n\r\n' + json.dumps({'main_module': MODULE}).encode()
            + b'\r\n--' + boundary + b'\r\nContent-Disposition: form-data; name="' + MODULE.encode()
            + b'"; filename="' + MODULE.encode() + b'"\r\nContent-Type: application/javascript+module\r\n\r\n'
            + data + b'\r\n--' + boundary + b'--\r\n')
    return 'multipart/form-data; boundary=' + boundary.decode(), body

def read_module(ct, body):
    require(ct.startswith('multipart/') and '\r' not in ct and '\n' not in ct)
    message = BytesParser(policy=policy.default).parsebytes(('Content-Type: '+ct+'\r\nMIME-Version: 1.0\r\n\r\n').encode()+body)
    require(message.is_multipart() and not message.defects)
    modules = [p for p in message.iter_parts() if p.get_content_type() in ('application/javascript+module','application/javascript','text/javascript+module','text/javascript')]
    require(len(modules) == 1 and not modules[0].defects)
    part = modules[0]
    require(part.get_param('name',header='content-disposition') == MODULE or part.get_filename() == MODULE)
    data = part.get_payload(decode=True)
    require(isinstance(data, bytes) and len(data) > 0)
    return blob(data)

class Transport:
    def __init__(self, account, database, monitor, operator, *, opener=None, cap=18):
        require(re.fullmatch('[a-f0-9]{32}',account) and re.fullmatch('c11f04c8-8835-4729-[a-f0-9]{4}-[a-f0-9]{12}',database))
        require(isinstance(monitor,str) and isinstance(operator,str) and monitor and operator and monitor != operator and all(c not in monitor+operator for c in '\r\n'))
        require(type(cap) is int and 0 < cap <= 18)
        root = 'https://api.cloudflare.com/client/v4/accounts/'+account
        w = root+'/workers/scripts/'+WORKER
        d = root+'/d1/database/'+database
        self.routes = {'active':('GET',w+'/deployments',False),'latest':('GET',w+'/versions?per_page=1',False),
                       'settings':('GET',w+'/settings',True),'subdomain':('GET',w+'/subdomain',False),
                       'database':('GET',d,False),'stop':('POST',d+'/query',False),
                       'content':('GET',w+'/content/v2',True),'deploy':('PUT',w+'/content',True)}
        self._tokens=(monitor,operator)
        self._open = opener if opener is not None else urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open
        self.cap=cap
        self.calls=0
        self.mutation_attempted=False

    def call(self, name, *, bundle=None):
        try:
            require(name in self.routes and self.calls < self.cap)
            method,url,privileged=self.routes[name]
            headers={'Authorization':'Bearer '+self._tokens[int(privileged)]}
            data=None
            if name == 'deploy':
                require(not self.mutation_attempted and isinstance(bundle,bytes))
                headers['Content-Type'],data=multipart(bundle)
                self.mutation_attempted=True
            else:
                require(bundle is None)
                if name == 'stop':
                    headers['Content-Type']='application/json'
                    data=json.dumps({'sql':SQL}).encode()
            self.calls+=1
            request=urllib.request.Request(url,data=data,headers=headers,method=method)
            with self._open(request,timeout=15) as response:
                require(response.status == 200 and response.geturl() == url)
                raw=response.read(MAX+1)
                require(len(raw)<=MAX)
                if name == 'content':
                    return read_module(response.headers.get('Content-Type',''),raw)
                envelope=json.loads(raw)
                require(envelope.get('success') is True and envelope.get('errors') == [] and 'result' in envelope)
                return envelope['result']
        except Exception:
            # Never surface response bodies, URLs, credentials or tracebacks.
            raise Denied('STOP_NO_RETRY') from None
