import unittest, json
from unittest.mock import patch
import publish_public_lab as p
class PublisherTest(unittest.TestCase):
    def assets(self):
        a={n:b'x' for n in p.NAMES}
        a['cot-public.json']=json.dumps({'schema':'cot','generated_at':'2026-12-15T00:00:00Z','status':{'generated_at':'2026-12-15T00:00:00Z'}}).encode()
        a['fx-public.json']=json.dumps({'schema':'fx','generated_at':'2026-12-15T00:00:00Z'}).encode()
        return a
    def test_no_change(self):
        a=self.assets();self.assertEqual(p.plan(a,a),[])
    def test_code_drift(self):
        a=self.assets();b=dict(a);b['app.js']=b'y'
        with self.assertRaises(ValueError):p.plan(a,b)
    def test_data_update(self):
        a=self.assets();b=dict(a);b['fx-public.json']=b['fx-public.json'].replace(b'15T',b'14T')
        self.assertEqual(p.plan(a,b),['fx-public.json'])
    def test_regression(self):
        a=self.assets();b=dict(a);b['fx-public.json']=b['fx-public.json'].replace(b'15T',b'16T')
        with self.assertRaises(ValueError):p.plan(a,b)
    def test_status_regression(self):
        a=self.assets();b=dict(a);b['cot-public.json']=b['cot-public.json'].replace(b'"status": {"generated_at": "2026-12-15',b'"status": {"generated_at": "2026-12-16')
        with self.assertRaises(ValueError):p.plan(a,b)
    def test_allowlist(self):
        a=self.assets();a['private.json']=b'x'
        with self.assertRaises(ValueError):p.manifest(a)
    def test_multipart(self):
        body,ct=p.multipart([('metadata',None,'application/json',b'{}')])
        self.assertIn(b'name="metadata"',body);self.assertIn(b'\r\n{}\r\n',body);self.assertIn('boundary=',ct)
    def test_manifest(self):
        a=self.assets();m=p.manifest(a);self.assertEqual(len(m),16);self.assertEqual(m['/index.html']['size'],1)
    def test_publish_mock(self):
        a=self.assets();m=p.manifest(a);hash=m['/fx-public.json']['hash']
        calls=[]
        def api(path,token,method='GET',body=None,ctype='application/json'):
            calls.append((path,method,token))
            if path.endswith('assets-upload-session'):return {'jwt':'upload','buckets':[[hash]]}
            if 'assets/upload?' in path:return {'jwt':'complete'}
            if method=='PUT':return {}
            raise AssertionError(path)
        with patch.object(p,'api',side_effect=api),patch.object(p,'active',side_effect=['old','new']),patch.object(p,'remote_assets',return_value=a):
            self.assertEqual(p.publish(a,'mock','old'),'new')
        self.assertEqual([x[1] for x in calls],['POST','POST','PUT']);self.assertEqual(calls[1][2],'upload')
    def test_unexpected_hash(self):
        with patch.object(p,'api',return_value={'jwt':'x','buckets':[['unknown']]}):
            with self.assertRaises(ValueError):p.publish(self.assets(),'mock','old')
    def test_concurrent_deploy(self):
        with patch.object(p,'api',return_value={'jwt':'x','buckets':[]}) as api,patch.object(p,'active',return_value='different'):
            with self.assertRaises(ValueError):p.publish(self.assets(),'mock','old')
            self.assertEqual(api.call_count,1)
if __name__=='__main__':unittest.main()
