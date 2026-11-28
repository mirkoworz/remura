import json
import unittest
from unittest.mock import patch
from transport import Transport, Denied, blob, read_module, multipart, MODULE, MAX, SQL
import transport

class Fake:
    def __init__(self, req, status=200, body=None, redirect=False, ct='application/json'):
        self.req=req; self.status=status; self.body=body if body is not None else b'{"success":true,"errors":[],"result":{}}'; self.redirect=redirect; self.headers={'Content-Type':ct}
    def geturl(self): return self.req.full_url + ('/redirect' if self.redirect else '')
    def read(self,n): return self.body[:n]
    def __enter__(self): return self
    def __exit__(self,*a): pass

class Tests(unittest.TestCase):
    def client(self, **kwargs):
        self.requests=[]
        def op(req,timeout):
            self.requests.append(req); return Fake(req,**kwargs)
        return Transport('0'*32,'c11f04c8-8835-4729-1111-222222222222','MONITOR_FAKE','OPERATOR_FAKE',opener=op)
    def test_monitor_read(self):
        c=self.client(); c.call('active'); self.assertEqual(self.requests[0].get_header('Authorization'),'Bearer MONITOR_FAKE')
    def test_d1_fixed_select(self):
        c=self.client(); c.call('stop'); self.assertEqual(json.loads(self.requests[0].data),{'sql':SQL}); self.assertEqual(self.requests[0].method,'POST')
    def test_unknown_route(self):
        c=self.client(); self.assertRaises(Denied,c.call,'delete'); self.assertEqual(c.calls,0)
    def test_wrong_bundle(self):
        c=self.client(); self.assertRaises(Denied,c.call,'deploy',bundle=b'wrong'); self.assertEqual(c.calls,0)
    def test_upload_and_readback(self):
        sample=b'export default {};\n';
        with patch.object(transport,'PIN',blob(sample)):
            ct,body=multipart(sample); self.assertEqual(read_module(ct,body),blob(sample)); c=self.client(); c.call('deploy',bundle=sample); self.assertEqual(self.requests[0].method,'PUT'); self.assertEqual(self.requests[0].get_header('Authorization'),'Bearer OPERATOR_FAKE'); self.assertRaises(Denied,c.call,'deploy',bundle=sample); self.assertEqual(c.calls,1)
    def test_invalid_response(self):
        for kwargs in ({'status':429},{'status':401},{'redirect':True},{'body':b'not json'},{'body':b'x'*(MAX+1)},{'body':b'{"success":false,"errors":[],"result":{}}'}):
            with self.subTest(kwargs=list(kwargs)):
                c=self.client(**kwargs); self.assertRaisesRegex(Denied,'STOP_NO_RETRY',c.call,'active')
    def test_timeout_after_put(self):
        sample=b'fixture'; c=self.client()
        def fail(*a,**kw): raise TimeoutError('FAKE_SECRET')
        c._open=fail
        with patch.object(transport,'PIN',blob(sample)):
            self.assertRaisesRegex(Denied,'^STOP_NO_RETRY$',c.call,'deploy',bundle=sample); self.assertTrue(c.mutation_attempted); self.assertRaises(Denied,c.call,'deploy',bundle=sample); self.assertEqual(c.calls,1)
    def test_request_cap(self):
        c=self.client()
        for _ in range(18): c.call('active')
        self.assertRaises(Denied,c.call,'active'); self.assertEqual(c.calls,18)
    def test_readback_wrong_module(self):
        sample=b'fixture'
        with patch.object(transport,'PIN',blob(sample)):
            ct,body=multipart(sample); self.assertRaises(Denied,read_module,ct,body.replace(MODULE.encode(),b'other.mjs'))
    def test_settings_operator(self):
        c=self.client(); c.call('settings'); self.assertEqual(self.requests[0].get_header('Authorization'),'Bearer OPERATOR_FAKE')

if __name__=='__main__': unittest.main(verbosity=2)
