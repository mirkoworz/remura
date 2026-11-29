import json
import unittest
from owner_hub_gate import handle, PATH, SCHEMA


class GateTests(unittest.TestCase):
    def setUp(self):
        self.claims = {'sub': 'synthetic-owner', 'iss': 'synthetic-issuer',
                       'aud': ['synthetic-audience'], 'exp': 200, 'nbf': 0}
        self.reads = 0
        self.verifications = 0

    def verify(self, token):
        self.verifications += 1
        if token != 'synthetic-token':
            raise ValueError('private error')
        return self.claims

    def read(self):
        self.reads += 1
        return {'schema': SCHEMA, 'private': 'must-not-escape', 'value': None}

    def call(self, method='GET', path=PATH, credential='synthetic-token', **kw):
        args = dict(verify=self.verify, owner_subject='synthetic-owner',
                    issuer='synthetic-issuer', audience='synthetic-audience',
                    now=100, read_bridge=self.read)
        args.update(kw)
        return handle(method, path, credential, **args)

    def test_other_route(self): self.assertIsNone(self.call(path='/other'))
    def test_post(self): self.assertEqual(self.call(method='POST')[0], 405)
    def test_query(self): self.assertEqual(self.call(path=PATH+'?x=1')[0], 405)
    def test_no_verifier(self): self.assertEqual(self.call(verify=None)[0], 403)
    def test_no_config(self): self.assertEqual(self.call(owner_subject=None)[0], 403)
    def test_anon(self): self.assertEqual(self.call(credential='')[0], 403)
    def test_bad_token(self): self.assertEqual(self.call(credential='bad')[0], 403)
    def test_contributor(self):
        self.claims['sub'] = 'synthetic-contributor'
        self.assertEqual(self.call()[0], 403)
        self.assertEqual(self.reads, 0)
    def test_wrong_issuer(self):
        self.claims['iss'] = 'wrong'
        self.assertEqual(self.call()[0], 403)
    def test_wrong_audience(self):
        self.claims['aud'] = ['wrong']
        self.assertEqual(self.call()[0], 403)
    def test_expired(self):
        self.claims['exp'] = 100
        self.assertEqual(self.call()[0], 403)
    def test_future(self):
        self.claims['nbf'] = 101
        self.assertEqual(self.call()[0], 403)
    def test_reverify(self):
        self.call(); self.call()
        self.assertEqual(self.verifications, 2)
    def test_no_bridge(self): self.assertEqual(self.call(read_bridge=None)[0], 503)
    def test_bad_schema(self): self.assertEqual(self.call(read_bridge=lambda: {})[0], 503)
    def test_no_leak(self):
        status, headers, body = self.call()
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(body), {'error': 'projection_not_certified'})
        self.assertNotIn(b'must-not-escape', body)
        self.assertIn('no-store', headers['Cache-Control'])
    def test_deny_no_cache(self):
        self.assertIn('no-store', self.call(credential='bad')[1]['Cache-Control'])
    def test_bridge_error(self):
        def fail(): raise ValueError('private error')
        self.assertNotIn(b'private error', self.call(read_bridge=fail)[2])


if __name__ == '__main__': unittest.main()
