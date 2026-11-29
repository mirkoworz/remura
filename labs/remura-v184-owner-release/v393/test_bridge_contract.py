import json
import unittest
from bridge_contract import inventory, shape, SCHEMA, MAX

class Tests(unittest.TestCase):
    def sample(self, **kw): return json.dumps({'schema':SCHEMA,**kw}).encode()
    def test_pin(self): self.assertEqual(inventory(b'wrong',self.sample())['status'],'STOP_SOURCE_PIN')
    def test_shape(self): self.assertEqual(shape(self.sample(value=None))['top_level_types']['value'],'NoneType')
    def test_no_values(self):
        result=shape(self.sample(data={'private':'hidden'},email='hidden',api_token='hidden'))
        self.assertNotIn('hidden',json.dumps(result)); self.assertEqual(result['omitted_fields'],2)
        self.assertFalse(result['projection_certified']); self.assertFalse(result['live_authorized'])
    def test_wrong_schema(self): self.assertEqual(shape(b'{"schema":"other"}')['status'],'STOP_INVALID_BRIDGE')
    def test_duplicate(self): self.assertEqual(shape(b'{"schema":"x","schema":"y"}')['status'],'STOP_INVALID_BRIDGE')
    def test_nan(self): self.assertEqual(shape(b'{"x":NaN}')['status'],'STOP_INVALID_BRIDGE')
    def test_oversize(self): self.assertEqual(shape(b'x'*(MAX+1))['status'],'STOP_INVALID_BRIDGE')
    def test_nested_keys_not_exported(self): self.assertNotIn('nested_private',json.dumps(shape(self.sample(data={'nested_private':123}))))
if __name__=='__main__': unittest.main()
