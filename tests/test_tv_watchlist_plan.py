"""Sandbox-only regression tests for the proposed .126 watchlist."""
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from engine.tv_watchlist_plan import CANDIDATES, OBSERVED, capacity, simulate, watchlist
from collectors import tradingview_science_v3 as v
from collectors import tradingview_science_v3_production_pull as bridge
from test_tradingview_science_v3 import fixture, raw, T

class Watchlist(unittest.TestCase):
    def test_scope(self):
        symbols=watchlist()
        self.assertEqual(len(symbols),49)
        self.assertEqual(symbols.count("FX:EURUSD"),1)
        self.assertTrue(OBSERVED.issubset(symbols))
        self.assertEqual(sum(s.endswith("1!") for s in symbols),10)
        self.assertFalse(any("RTY" in s or "M2K" in s for s in symbols))
    def test_burst_model(self):
        result=simulate()
        self.assertEqual(result["accepted"],49*288)
        self.assertEqual(result["lost"],0)
        self.assertEqual(result["queued"],0)
        self.assertEqual(result["peak"],49)
        self.assertLess(result["worker_requests"],100000)
        self.assertLess(result["d1_row_writes_sample_projection"],100000)
    def test_outage_and_capacity(self):
        self.assertEqual(simulate(outage_minutes=45)["lost"],0)
        self.assertGreater(simulate(outage_minutes=60)["lost"],0)
        self.assertGreater(capacity(828,3600384)["days_to_80pct_2x"],0)
        self.assertFalse(capacity(828,3600384)["production_authorized"])
    def test_existing_mode_unchanged(self):
        self.assertEqual(len(bridge.COHORTS["PRODUCTION_INTERCLASS"]),13)
        self.assertNotIn("OANDA:XAUUSD",bridge.COHORTS["PRODUCTION_INTERCLASS"])
        self.assertNotIn("SANDBOX_126",bridge.COHORTS)
    def test_49_symbol_burst_replay(self):
        candidate_mode="SANDBOX_126"
        allowed={s:(k,) for s,k in CANDIDATES.values()}
        entries=[]
        for i in range(12):
            for symbol,kind in CANDIDATES.values():
                root=symbol.split(":")[1][:-2] if kind=="futures" else None
                x=fixture(symbol,kind,root,profile=f"profile-{i+1}")
                for wrapper,normalized in v.WATCHLIST_IDENTITIES.items():
                    if symbol==normalized:
                        x["snapshot"]["symbol"]=wrapper
                        x["configuration"]["symbol"]=wrapper
                        x["snapshot"]["event_id"]=x["snapshot"]["event_id"].replace(symbol,wrapper,1)
                body=raw(x)
                entries.append({"sha":hashlib.sha256(body).hexdigest(),"received_ms":T+250,
                                "body":body.decode(),"raw_bytes":len(body)})
        class Queue:
            def __init__(self):self.pending=[];self.fail=False
            def pull(self):return {"mode":candidate_mode,"packets":self.pending[:bridge.BATCH]}
            def ack(self,digests):
                if self.fail:
                    self.fail=False
                    raise OSError("simulated lost ACK")
                self.pending=[p for p in self.pending if p["sha"] not in digests]
                return {"status":"acknowledged","deleted":len(digests)}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(bridge.COHORTS,{candidate_mode:allowed}):
            db=Path(tmp)/"sandbox-126.sqlite"
            a=v.Archive(db,synthetic=False,floor=0)
            q=Queue()
            for i in range(12):
                q.pending.extend(entries[i*49:(i+1)*49])
                if i==0:
                    q.fail=True
                    with self.assertRaises(OSError):bridge.drain(a,q)
                    self.assertEqual(len(q.pending),49)
                for _ in range(3):bridge.drain(a,q)
                self.assertEqual(q.pending,[])
            with sqlite3.connect(db) as c:
                self.assertEqual(c.execute("PRAGMA quick_check").fetchone()[0],"ok")
                self.assertEqual(c.execute("SELECT COUNT(DISTINCT symbol),COUNT(*),SUM(identity_conflict) FROM packets").fetchone(),(49,588,0))
                expected={p["sha"]:p["body"].encode() for p in entries}
                for digest,compressed,size in c.execute("SELECT sha256,compressed,raw_bytes FROM packets"):
                    self.assertEqual(v.restore(compressed,size,digest),expected.pop(digest))
                self.assertFalse(expected)
