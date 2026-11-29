"""REMURA V39.3/V40.6, 29/11/2026 CET. Offline integration only."""
import json
import math

PATH = '/private-api/intelligence-hub'
SCHEMA = 'remura.v392.owner.view.v1'
HEADERS = {'Cache-Control': 'no-store, max-age=0', 'Pragma': 'no-cache',
           'Vary': 'Authorization, Cookie, Cf-Access-Jwt-Assertion',
           'Content-Type': 'application/json; charset=utf-8',
           'X-Content-Type-Options': 'nosniff'}


def handle(method, path, credential, *, verify=None, owner_subject=None,
           audience=None, issuer=None, now=None, read_bridge=None):
    """Return (status, headers, bytes) or None for other routes.

    verify must cryptographically verify the request token server-side and
    return verified claims, never untrusted header/decoded JWT claims.
    No verifier, identity config or bridge means denial. No live wiring.
    """
    if path.split('?', 1)[0] != PATH:
        return None

    def reply(status, body):
        return status, dict(HEADERS), json.dumps(body, allow_nan=False).encode()

    if method != 'GET' or path != PATH:
        return reply(405, {'error': 'method_or_query_denied'})
    if (not callable(verify) or not all(isinstance(v, str) and v for v in
            (owner_subject, audience, issuer, credential)) or
            type(now) not in (int, float) or not math.isfinite(now)):
        return reply(403, {'error': 'forbidden'})
    try:
        c = verify(credential)
        exp, nbf = c.get('exp'), c.get('nbf')
        if not (c.get('sub') == owner_subject and c.get('iss') == issuer and
                isinstance(c.get('aud'), list) and audience in c['aud'] and
                type(exp) in (int, float) and math.isfinite(exp) and exp > now and
                type(nbf) in (int, float) and math.isfinite(nbf) and nbf <= now):
            return reply(403, {'error': 'forbidden'})
    except Exception:
        return reply(403, {'error': 'forbidden'})
    if not callable(read_bridge):
        return reply(503, {'error': 'bridge_not_connected'})
    try:
        data = read_bridge()
        if not isinstance(data, dict) or data.get('schema') != SCHEMA:
            return reply(503, {'error': 'bridge_unavailable'})
        # Exact bridge field inventory and freshness contract not yet retrieved.
        # Never serialize raw bridge data, even for an authenticated OWNER.
        return reply(503, {'error': 'projection_not_certified'})
    except Exception:
        return reply(503, {'error': 'bridge_unavailable'})
