"""R2-NEW.047: exact broker-symbol inventory, no extra network requests."""
from collections import Counter
from datetime import datetime,timezone
from collectors.ctrader_probe import integer,ProbeError,summarize_accounts
from engine.market_catalog import catalog,FX,METALS
from engine.ctrader_health import write_atomic

VERSION="R2-NEW.047"

def inventory(payload,aid,accounts,now=None):
    if integer(payload["ctidTraderAccountId"])!=aid:raise ProbeError("account_mismatch")
    symbols=payload.get("symbol")
    if not isinstance(symbols,list) or not 1<=len(symbols)<=20000:raise ValueError("symbol list")
    summary=summarize_accounts(accounts)
    if not any(x["broker"]=="FP Trading" and x["environment"]=="live" for x in summary["accounts"]):
        raise ValueError("FP Trading live absent")
    by_name={};seen=set()
    for row in symbols:
        if not isinstance(row,dict):raise ValueError("symbol row")
        sid=integer(row["symbolId"]);name=row.get("symbolName")
        if sid in seen:raise ValueError("duplicate symbol ID")
        seen.add(sid)
        if not isinstance(name,str) or not name.strip() or len(name)>128:raise ValueError("symbol name")
        enabled=row.get("enabled",True)
        if type(enabled) is not bool:raise ValueError("enabled flag")
        by_name.setdefault(name,[]).append((sid,enabled))
    result=[]
    for canonical,m in catalog().items():
        matches=by_name.get(canonical,[])
        active=[sid for sid,enabled in matches if enabled]
        status="not_found" if not matches else "disabled" if not active else "ambiguous" if len(active)!=1 or len(matches)!=1 else "exact_name_candidate"
        # Name matches alone do not prove CFD/spot/futures identity, contract specifications or entitlement.
        if canonical=="EURUSD" and status=="exact_name_candidate":status="existing_pilot_candidate"
        result.append({"canonical":canonical,"group":m.group,"status":status,
                       "provider_symbol":canonical if len(matches)==1 else None,
                       "symbol_id":active[0] if len(active)==1 and len(matches)==1 else None,
                       "quotes_verified":False})
    account_counts=Counter((x["broker"],x["environment"]) for x in summary["accounts"])
    return {"version":VERSION,"generated_at":now or datetime.now(timezone.utc).isoformat(),
            "provider":"FP Trading LIVE","total_provider_symbols":len(symbols),
            "accounts":[{"broker":k[0],"environment":k[1],"count":n} for k,n in sorted(account_counts.items())],
            "markets":result,"counts":dict(Counter(x["status"] for x in result)),
            "note":"Private metadata only. Exact names are candidates; no extra subscriptions, no prices, account IDs or credentials. Verify contract type and quote stream before enabling each additional market."}

def save(directory,payload,aid,accounts):
    report=inventory(payload,aid,accounts)
    write_atomic(directory/"ctrader-symbol-inventory-v1.json",report)
    return report