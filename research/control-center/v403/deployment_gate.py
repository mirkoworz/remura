"""REMURA V40.3 | 28/11/2026 Europe/Rome | LAB wiring only.
Native V40.2 transport integration. No CLI, no credentials, no network at import.
This module deliberately does not provide live mutation admission.
"""
import re
from transport import Transport, PIN, Denied, blob, require

EXPECTED_VARS = {
    "CONTRIBUTORS_STAGE_READONLY": "EXPLICIT_STAGING_ONLY",
    "CONTRIBUTORS_V110_WRITE": "EXPLICIT_STAGING_ONLY",
    "PRIVATE_WORKER_V078": "STAGING_AUTHENTICATED_READONLY",
    "STAGING_ENABLED": "D1_CANDIDATE",
    "TELEGRAM_BRIDGE_V3012": "EXPLICIT_STAGING_ONLY",
    "REMURA_V3019_MODE": "STAGING_CANDIDATE_ONLY",
}
EXPECTED_SECRETS = {
    "ACCESS_ACCOUNT", "ACCESS_AUD", "IDENTITY_HMAC_KEY", "INTENT_HMAC_KEY",
    "STAGING_ORIGIN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "TEST_EMAIL", "TEST_UUID",
}
EXPECTED_STOP = {
    "read": 1, "write": 0, "recovery": 0, "telegram": 0, "approval": "AUTOMATIC",
    "owners": 1, "contributors": 3, "slots": 3, "proposals": 0, "outbox": 0, "unresolved": 0,
}
UUID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")

def active_version(data):
    ds = data["deployments"]
    require(isinstance(ds, list) and len(ds) > 0)
    require(all(isinstance(d.get("created_on"), str) for d in ds))
    ds = sorted(ds, key=lambda d: d["created_on"], reverse=True)
    require(len(ds) == 1 or ds[0]["created_on"] != ds[1]["created_on"])
    vs = ds[0]["versions"]
    require(len(vs) == 1 and vs[0]["percentage"] == 100)
    value = vs[0]["version_id"]
    require(isinstance(value, str) and UUID.fullmatch(value))
    return value

def latest_version(data):
    rows = data.get("items") if isinstance(data, dict) else data
    require(isinstance(rows, list) and len(rows) == 1)
    value = rows[0]["id"]
    require(isinstance(value, str) and UUID.fullmatch(value))
    return value

def state(transport, database_id):
    """Seven fixed read requests. SQL POST is read-only; no deployment call."""
    active = active_version(transport.call("active"))
    latest = latest_version(transport.call("latest"))
    settings = transport.call("settings")
    subdomain = transport.call("subdomain")
    database = transport.call("database")
    rows = transport.call("stop")
    content_blob = transport.call("content")
    require(database["name"] == "remura-contributors-staging" and database["uuid"] == database_id)
    bindings = settings["bindings"]
    b = {x["name"]: x for x in bindings}
    require(len(b) == len(bindings) and set(b) == set(EXPECTED_VARS) | EXPECTED_SECRETS | {"CONTRIBUTORS_DB"})
    require(all(b[k]["type"] == "plain_text" and b[k]["text"] == v for k,v in EXPECTED_VARS.items()))
    require(all(b[k]["type"] == "secret_text" for k in EXPECTED_SECRETS))
    db = b["CONTRIBUTORS_DB"]
    require(db["type"] == "d1" and db.get("id", db.get("database_id")) == database_id)
    require(subdomain["previews_enabled"] is False)
    require(isinstance(rows, list) and len(rows) == 1 and rows[0]["success"] is True)
    require(len(rows[0]["results"]) == 1)
    stop = rows[0]["results"][0]
    require(all(stop.get(k) == v and type(stop[k]) is type(v) for k,v in EXPECTED_STOP.items()))
    require(all(type(stop.get(k)) is int and stop[k] >= 0 for k in ("history", "legacyOutbox")))
    require(active == latest)
    # Internal comparison only. Never serialize these values to public CI logs.
    return {"active": active, "stop": stop, "settings": settings, "subdomain": subdomain, "blob": content_blob}

def prepared_deploy(transport, bundle, database_id, expected_active):
    """Candidate connection; hard stop before I/O until live admission is implemented."""
    require(isinstance(transport, Transport))
    require(isinstance(bundle, bytes) and blob(bundle) == PIN)
    require(isinstance(expected_active, str) and UUID.fullmatch(expected_active) and expected_active.startswith("68f880ac-"))
    # Required: current owner-approved budget reservation, exact route/Access
    # evidence, authenticated environment/run journal, one-shot admission.
    # Not implemented here. No token or flag can bypass this stop.
    raise Denied("LIVE_ADMISSION_NOT_IMPLEMENTED")

def compare_after(before, after):
    """Metadata and count comparison, not proof of all historical row contents."""
    require(after["active"] != before["active"] and after["blob"] == PIN)
    require(after["stop"] == before["stop"])
    require(after["settings"] == before["settings"] and after["subdomain"] == before["subdomain"])
    return "POSTCHECK_METADATA_PASS"
