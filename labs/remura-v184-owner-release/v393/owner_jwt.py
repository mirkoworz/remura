"""REMURA V39.3/V41.3 — offline verifier; no network or live wiring."""
import math
import re
import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey


def verifier(keys, *, issuer, audience, now, keys_valid_until):
    """Trusted local RSA public keys only. Trusted UTC clock supplied by server.
    No remote JWKS, no fallback, no token-controlled key source.
    """
    if not (isinstance(keys, dict) and 0 < len(keys) <= 16 and
            isinstance(issuer, str) and issuer.startswith('https://') and
            isinstance(audience, str) and audience and
            type(now) in (int, float) and math.isfinite(now) and
            type(keys_valid_until) in (int, float) and math.isfinite(keys_valid_until) and
            now < keys_valid_until):
        raise ValueError('VERIFIER_UNAVAILABLE')
    pinned = dict(keys)
    if not all(isinstance(k, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', k)
               and isinstance(v, RSAPublicKey) and v.key_size >= 2048
               for k, v in pinned.items()):
        raise ValueError('KEYSET')

    def verify(token):
        if not isinstance(token, str) or len(token) > 16384 or token.count('.') != 2:
            raise ValueError('TOKEN')
        h = jwt.get_unverified_header(token)
        if not (h.get('alg') == 'RS256' and set(h) <= {'alg', 'kid', 'typ'} and
                isinstance(h.get('kid'), str) and h['kid'] in pinned and
                h.get('typ', 'JWT') == 'JWT'):
            raise ValueError('HEADER')
        c = jwt.decode(token, pinned[h['kid']], algorithms=['RS256'], issuer=issuer,
                       audience=audience, options={'require': ['exp', 'nbf', 'sub', 'iss', 'aud'],
                           'verify_exp': False, 'verify_nbf': False, 'verify_iat': False})
        if not (type(c['exp']) in (int, float) and math.isfinite(c['exp']) and c['exp'] > now and
                type(c['nbf']) in (int, float) and math.isfinite(c['nbf']) and c['nbf'] <= now and
                isinstance(c['sub'], str) and c['sub'] and isinstance(c['aud'], list) and
                audience in c['aud']):
            raise ValueError('CLAIMS')
        if 'iat' in c and not (type(c['iat']) in (int, float) and math.isfinite(c['iat']) and c['iat'] <= now):
            raise ValueError('IAT')
        return {k:c[k] for k in ('sub', 'iss', 'aud', 'exp', 'nbf')}
    return verify
