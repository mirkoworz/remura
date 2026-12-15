"""Shared quota interface for collectors. No live providers configured in baseline."""
import json
from pathlib import Path
from .storage import Store

class QuotaManager:
    def __init__(self, store: Store, config):
        self.store=store
        self.config=Path(config)
    def reserve(self,provider,request_id,units=1,*,now=None):
        cfg=json.loads(self.config.read_text())
        if cfg.get("mode")!="synthetic_only":
            raise ValueError("provider-specific live policy not implemented in baseline")
        entry=cfg["providers"].get(provider)
        if provider!="synthetic" or entry is None:
            raise ValueError("provider not configured for synthetic use")
        if entry.get("window")!="UTC calendar day":
            raise ValueError("unsupported reset window")
        return self.store.reserve(provider,request_id,units,entry["daily_units"],now=now)
