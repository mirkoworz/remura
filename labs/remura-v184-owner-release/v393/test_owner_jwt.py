import unittest
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from owner_jwt import verifier

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        cls.other=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    def make(self, **kw):
        opts=dict(issuer='https://example.invalid',audience='owner-test',now=1000,keys_valid_until=1200)
        opts.update(kw)
        return verifier({'key1':self.key.public_key()},**opts)
    def token(self,claims=None,headers=None,key=None):
        c=dict(iss='https://example.invalid',aud=['owner-test'],sub='owner',nbf=900,exp=1100)
        c.update(claims or {})
        return jwt.encode(c,key or self.key,algorithm='RS256',headers=headers or {'kid':'key1'})
    def test_valid(self): self.assertEqual(self.make()(self.token())['sub'],'owner')
    def test_wrong_signer(self):
        with self.assertRaises(Exception): self.make()(self.token(key=self.other))
    def test_unknown_key(self):
        with self.assertRaises(Exception): self.make()(self.token(headers={'kid':'other'}))
    def test_expiry(self):
        with self.assertRaises(Exception): self.make()(self.token({'exp':1000}))
    def test_future(self):
        with self.assertRaises(Exception): self.make()(self.token({'nbf':1001}))
    def test_issuer(self):
        with self.assertRaises(Exception): self.make()(self.token({'iss':'https://wrong.invalid'}))
    def test_audience(self):
        with self.assertRaises(Exception): self.make()(self.token({'aud':['wrong']}))
    def test_remote_key_header(self):
        with self.assertRaises(Exception): self.make()(self.token(headers={'kid':'key1','jku':'https://example.invalid'}))
    def test_keyset_stale(self):
        with self.assertRaises(Exception): self.make(keys_valid_until=1000)
    def test_hmac(self):
        with self.assertRaises(Exception): self.make()(jwt.encode({'sub':'owner'},'x'*32,algorithm='HS256',headers={'kid':'key1'}))
    def test_contributor_stays_contributor(self): self.assertEqual(self.make()(self.token({'sub':'contributor'}))['sub'],'contributor')
    def test_projection(self): self.assertNotIn('extra',self.make()(self.token({'extra':'not returned'})))

if __name__=='__main__': unittest.main()
