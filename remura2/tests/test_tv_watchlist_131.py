"""R2-NEW.131 — synthetic only; tests against exact production candidate code."""
import hashlib,json,re,tempfile,unittest
from pathlib import Path
from collectors import tradingview_science_v3 as v
from collectors import tradingview_science_v3_production_pull as b
from collectors.tv_watchlist_131 import WATCHLIST,PRODUCTION_COHORT,WATCHLIST_IDENTITIES
from engine import tv_science_v3_lifecycle_130 as l
from test_tradingview_science_v3 import fixture,raw,T
from test_tradingview_science_v3_production_pull import packet,Transport

MODE="PRODUCTION_INTERCLASS"
def sample(s,typ=None):
    typ=typ or PRODUCTION_COHORT[s][0]
    return fixture(s,typ,s.split(":")[1][:-2] if typ=="futures" else None)

class Watchlist(unittest.TestCase):
    def test_exact_parity(self):
        root=Path(__file__).resolve().parents[1]
        self.assertEqual(WATCHLIST,tuple((root/"TV-WATCHLIST-49-CANDIDATE.txt").read_text().strip().split(",")))
        self.assertEqual((len(WATCHLIST),len(set(WATCHLIST)),len(PRODUCTION_COHORT),len(WATCHLIST_IDENTITIES)),(49,49,60,22))
        worker=(root/"tradingview_science_v3_watchlist_131.mjs").read_text()
        c=json.loads(re.search(r"^const COHORTS=(.*);$",worker,re.M).group(1))
        aliases=json.loads(re.search(r"^const WATCHLIST_IDENTITIES=new Map\(Object.entries\((.*)\)\);$",worker,re.M).group(1))
        self.assertEqual(c,{k:{s:list(t) for s,t in m.items()} for k,m in b.COHORTS.items()})
        self.assertEqual(aliases,WATCHLIST_IDENTITIES)
        for s,types in PRODUCTION_COHORT.items():
            for kind in types:
                x=sample(s,kind)
                self.assertEqual(b.cohort_packet(raw(x),MODE).symbol,s)
        for exact,s in WATCHLIST_IDENTITIES.items():
            x=sample(s);x["snapshot"]["symbol"]=exact
            x["snapshot"]["event_id"]=exact+"|"+x["snapshot"]["event_id"].split("|",1)[1]
            x["configuration"]["symbol"]=exact
            self.assertEqual(b.cohort_packet(raw(x),MODE).symbol,s)
    def test_wrong_provider_type_and_contract(self):
        for x in [fixture("OANDA:EURUSD"),fixture("FX:EURUSD","stock"),
                  fixture("CME_MINI:RTY1!","futures","RTY"),
                  fixture("CME_MINI:ES2!","futures","ES"),
                  fixture("FX:USDJPY","forex")]:
            if x["snapshot"]["symbol"]=="FX:USDJPY":x["snapshot"]["feed"]="XYZ"
            with self.assertRaises((ValueError,v.Reject)):b.cohort_packet(raw(x),MODE)
        for s in WATCHLIST:
            if s!="FX:EURUSD":
                with self.assertRaises(ValueError):b.cohort_packet(raw(sample(s)),"PRODUCTION_PILOT")

    def test_burst_49_compact_ack_and_native_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=root/"tv-v3-production-real.sqlite"
            v.Archive(db,synthetic=False,floor=0)
            l.cutover(db,floor=0)
            packets=[packet(sample(s)) for s in WATCHLIST]
            expected={p["sha"]:p["body"].encode() for p in packets}
            class Queue(Transport):
                def pull(self):return {"mode":MODE,"packets":self.packets[:b.BATCH]}
                def ack(self,digests):
                    self.packets=[p for p in self.packets if p["sha"] not in digests]
                    return super().ack(digests)
            q=Queue(packets,mode=MODE)
            received=[]
            for _ in range(3):
                r=l.run_cycle(db,q,b.drain,floor=0)
                self.assertEqual(r["received"],r["acknowledged"]);received.append(r["received"])
            self.assertEqual(received,[24,24,1]);self.assertFalse(q.packets)
            out=root/"export.sqlite"
            result=l.export_native(db,out,floor=0)
            self.assertEqual(result["rows"],49)
            import sqlite3
            with sqlite3.connect(out) as c:
                rows=c.execute("SELECT sha256,compressed,raw_bytes FROM packets").fetchall()
                self.assertEqual({sha:v.restore(blob,size,sha) for sha,blob,size in rows},expected)
