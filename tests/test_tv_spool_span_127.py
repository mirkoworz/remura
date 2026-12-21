"""Stage-only spool tests; no production DB or provider calls."""
import hashlib
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from collectors import tradingview_science_v3 as v
from collectors import tradingview_science_v3_production_pull as bridge
from engine.tv_spool_span_127 import CAP, scenario
from test_tradingview_science_v3 import fixture, raw, T
ROOT=Path(__file__).resolve().parents[1]
SQL=re.search(r'prepare\("(INSERT OR IGNORE INTO packets[^"]+)"\)',(ROOT/"tradingview_science_v3_spool_stage_127.mjs").read_text()).group(1)
class Tests(unittest.TestCase):
    def test_exact_delta(self):
        old=(ROOT/"tradingview_science_v3_production_worker.mjs").read_text()
        expected=old.replace("// R2-NEW.084 — exact watchlist identities, six additional FX candidates. No LAB secrets.","// R2-NEW.127 STAGED ONLY — bounded FIFO rowid span, same .084 exact cohort, no schema migration. No secrets.").replace("const MAX=144000, CAP=512, BATCH=8;","const MAX=144000, CAP=2048, BATCH=8;").replace("WHERE (SELECT count(*) FROM packets) < ?","WHERE COALESCE((SELECT max(id) FROM packets)-(SELECT min(id) FROM packets)+1,0) < CAST(? AS INTEGER) AND COALESCE((SELECT max(id) FROM packets),0)<9223372036854775807")
        self.assertEqual((ROOT/"tradingview_science_v3_spool_stage_127.mjs").read_text(),expected)
    def test_span_conservative_and_native_rollback(self):
        with sqlite3.connect(":memory:") as c:
            c.execute("CREATE TABLE packets(id INTEGER PRIMARY KEY, sha TEXT UNIQUE, received_ms INTEGER,body TEXT,raw_bytes INTEGER)")
            def put(i):return c.execute(SQL,(f"{i:064x}",1,"{}",2,"8")).rowcount
            self.assertEqual([put(i) for i in range(1,10)],[1]*8+[0])
            self.assertEqual(put(1),0)
            c.execute("DELETE FROM packets WHERE id=4")
            self.assertEqual(put(9),0)
            c.execute("DELETE FROM packets WHERE id=1")
            self.assertEqual(put(9),1)
            # Old SQL may resume ingest once fewer than its smaller cap are queued.
            native=(ROOT/"tradingview_science_v3_production_worker.mjs").read_text()
            old=re.search(r'prepare\("(INSERT OR IGNORE INTO packets[^"]+)"\)',native).group(1)
            self.assertEqual(c.execute(old,("f"*64,1,"{}",2,512)).rowcount,1)
            self.assertEqual(c.execute("PRAGMA quick_check").fetchone()[0],"ok")
    def test_exhausted_rowid(self):
        with sqlite3.connect(":memory:") as c:
            c.execute("CREATE TABLE packets(id INTEGER PRIMARY KEY,sha TEXT UNIQUE,received_ms INTEGER,body TEXT,raw_bytes INTEGER)")
            c.execute("INSERT INTO packets VALUES(9223372036854775807,?,1,'{}',2)", ("a"*64,))
            self.assertEqual(c.execute(SQL,("b"*64,1,"{}",2,CAP)).rowcount,0)
    def test_model(self):
        self.assertEqual(scenario(200)["lost"],0)
        self.assertGreater(scenario(205)["lost"],0)
        self.assertLess(scenario()["d1_row_reads_proxy_span"],scenario()["d1_row_reads_proxy_old"])
        self.assertEqual(scenario()["d1_row_writes_sample_projection"],42336)
    def test_fullsize_oracle_pull(self):
        entries=[]
        for i in range(49):
            x=fixture(profile=f"profile-{i+1}")
            x["snapshot"]["pad"]=""
            x["snapshot"]["pad"]="界"*(36000-len(raw(x).decode()))
            b=raw(x)
            self.assertEqual(len(b.decode()),36000)
            self.assertGreater(len(b),100000)
            self.assertEqual(v.validate(b).symbol,"FX:EURUSD")
            entries.append({"sha":hashlib.sha256(b).hexdigest(),"received_ms":T+250,"body":b.decode(),"raw_bytes":len(b)})
        class Queue:
            def __init__(self):self.pending=list(entries);self.fail=True
            def pull(self):
                b={"mode":"PRODUCTION_INTERCLASS","packets":self.pending[:bridge.BATCH]}
                self.max_reply=max(getattr(self,"max_reply",0),len(json.dumps(b,ensure_ascii=True).encode()))
                return b
            def ack(self,digests):
                if self.fail:self.fail=False;raise OSError("lost ACK")
                self.pending=[p for p in self.pending if p["sha"] not in digests]
                return {"status":"acknowledged","deleted":len(digests)}
        with tempfile.TemporaryDirectory() as tmp:
            a=v.Archive(Path(tmp)/"synthetic-only.sqlite",synthetic=False,floor=0)
            q=Queue()
            with self.assertRaises(OSError):bridge.drain(a,q)
            self.assertEqual(len(q.pending),49)
            self.assertEqual(bridge.drain(a,q)["results"][:8],["duplicate"]*8)
            bridge.drain(a,q);bridge.drain(a,q)
            self.assertFalse(q.pending)
            self.assertLess(q.max_reply,bridge.MAX_REPLY)
            with sqlite3.connect(a.path) as c:
                rows=c.execute("SELECT sha256,compressed,raw_bytes FROM packets").fetchall()
                self.assertEqual(len(rows),49)
                self.assertEqual({d:v.restore(p,n,d) for d,p,n in rows},{p["sha"]:p["body"].encode() for p in entries})
