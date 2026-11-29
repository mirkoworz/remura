"""REMURA V39.3 / V40.7 | offline schema inventory, not an API or verifier."""
import hashlib
import json
import re

PIN = '507924945d40b46d44630c6aa0028074f16329f9ecdac1d9ace6649967d71ea1'
SCHEMA = 'remura.v392.owner.view.v1'
MAX = 1024*1024

def inventory(source, raw):
    if not isinstance(source,bytes) or len(source)>MAX or hashlib.sha256(source).hexdigest()!=PIN:
        return {'status':'STOP_SOURCE_PIN'}
    return shape(raw)

def shape(raw):
    def pairs(items):
        result={}
        for k,v in items:
            if k in result: raise ValueError('duplicate')
            result[k]=v
        return result
    def invalid(_): raise ValueError('nonfinite')
    try:
        if not isinstance(raw,bytes) or len(raw)>MAX: raise ValueError('size')
        obj=json.loads(raw,object_pairs_hook=pairs,parse_constant=invalid)
        if not isinstance(obj,dict) or obj.get('schema')!=SCHEMA or len(obj)>64: raise ValueError('schema')
        fields={}; omitted=0
        for key,value in obj.items():
            if not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,47}',key) or re.search('token|secret|password|credential|email|identity|account|authorization|key',key,re.I):
                omitted+=1; continue
            fields[key]=type(value).__name__
        return {'status':'INVENTORY_ONLY','schema':SCHEMA,'top_level_types':fields,'omitted_fields':omitted,'projection_certified':False,'live_authorized':False}
    except Exception:
        return {'status':'STOP_INVALID_BRIDGE'}
