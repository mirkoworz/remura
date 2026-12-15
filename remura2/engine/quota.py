"""Shared quota interface: local UTC-day budgets, not provider guarantees."""
import json
from pathlib import Path
from .storage import Store

class QuotaManager:
    def __init__(self, store: Store, config):
        self.store=store
        self.config=Path(config)
    def reserve(self,provider,request_id,units=1,*,now=None):
        cfg=json.loads(self.config.read_text())
        mode=cfg.get("mode")
        if mode not in ("synthetic_only","configured_live"):
            raise ValueError("unknown quota mode")
        if provider=="synthetic":
            entry=cfg["providers"].get(provider)
        else:
            entry=cfg.get("live_providers",{}).get(provider) if mode=="configured_live" else None
        if entry is None:
            raise ValueError("provider not configured")
        if entry.get("window")!="UTC calendar day":
            raise ValueError("unsupported reset window")
        return self.store.reserve(provider,request_id,units,entry["daily_units"],now=now)
