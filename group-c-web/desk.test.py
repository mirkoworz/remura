"""Oracle integration and isolation tests. No provider/collector calls or DB writes."""
import gzip
import json
import sqlite3
import threading
import tempfile
from pathlib import Path
import unittest
from http.client import HTTPConnection
from unittest.mock import patch

import desk_server as web
import desk_sources as s
import publish_public_lab as publisher


class Desk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host,cls.login=web.identity()
        cls.http=web.server(0,(cls.host,cls.login))
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()
        cls.thread.join()

    def fetch(self,path,status=200,headers=None,method="GET"):
        req=HTTPConnection(*self.http.server_address,timeout=20)
        h={"Host":self.host,"Tailscale-User-Login":self.login,"Accept-Encoding":"gzip"}
        h.update(headers or {})
        req.request(method,path,headers={k:v for k,v in h.items() if v is not None})
        res=req.getresponse()
        data=res.read()
        req.close()
        self.assertEqual(res.status,status,path)
        if status==200:
            self.assertIn("no-store",res.headers["Cache-Control"])
            self.assertNotIn("Access-Control-Allow-Origin",res.headers)
            self.assertIn("frame-ancestors 'none'",res.headers["Content-Security-Policy"])
        return gzip.decompress(data) if res.headers.get("Content-Encoding")=="gzip" else data

    def test_owner(self):
        self.assertEqual(self.http.server_address[0],"127.0.0.1")
        for headers in ({"Tailscale-User-Login":None},{"Tailscale-User-Login":"not-owner"},
                        {"Origin":"https://unrelated.invalid"},{"Host":"unrelated.invalid"}):
            self.fetch("/api/v1/desk",403,headers)

    def test_isolation(self):
        for path in ("/desk_server.py","/design.test.cjs","/../private/","/%2e%2e/private/",
                     "/api/v1/cot/not-known","/api/v1/cot/000000","/api/v1/desk?file=test","/app.js.previous","/README.md"):
            self.fetch(path,404)
        self.fetch("/api/v1/desk",501,method="POST")
        self.fetch("/api/v1/desk",501,method="DELETE")

    def test_assets(self):
        self.assertEqual(set(web.STATIC)|{"cot-public.json","fx-public.json"},set(publisher.NAMES))
        self.assertIn(b'data-mode="public"',(s.WEB/'index.html').read_bytes())
        self.assertIn(b'data-mode="private"',self.fetch("/"))
        for name in set(web.STATIC)-{"index.html"}:
            self.assertEqual(self.fetch("/"+name),(s.WEB/name).read_bytes())
        self.assertEqual(len(json.loads(self.fetch("/fx-public.json"))["pairs"]),7)
        self.assertEqual(len(json.loads(self.fetch("/cot-public.json"))["status"]["markets"]),14)

    def test_pwa_isolation(self):
        for path in ("/manifest.webmanifest","/sw.js","/icon-180.png","/icon-192.png","/icon-512.png"):
            self.fetch(path,403,{"Tailscale-User-Login":None})
        m=json.loads(self.fetch("/manifest.webmanifest"))
        self.assertEqual(m["display"],"standalone")
        self.assertEqual(m["scope"],"./")
        self.assertEqual(m["start_url"],"./#home")
        self.assertIn(b"network only",self.fetch("/sw.js"))
        self.fetch("/sw.js?x=1",404)
        self.fetch("/pwa.test.cjs",404)

    def test_summary(self):
        result=self.fetch("/api/v1/desk")
        self.assertLess(len(result),600000)
        d=json.loads(result)
        self.assertEqual(d["schema"],"remura.desk.v1")
        self.assertEqual(d["errors"],[])
        self.assertTrue(d["tv"]["rows"])
        self.assertTrue(d["health"]["rows"])
        self.assertTrue(d["services"]["ctrader-live"])
        self.assertTrue(d["capacity"]["quotas"])
        self.assertTrue(d["fred"] and d["eia"])
        self.assertIn("horizons",d["science"])
        self.assertEqual(len(d["backup"]["markets"]),8)
        self.assertEqual(sum(r["count"] for r in d["backup"]["markets"]),18777)
        self.assertIn("snapshots",d["retail"])
        self.assertEqual(result,self.fetch("/api/v1/desk"))
        for name in (b"payload",b"session_id",b"account_id",b"sha256",b"source_url",b"login_name",b"compressed",b"secret",b"token",b"api_key",b"bid_1e5",b"ask_1e5"):
            self.assertNotIn(b'"'+name+b'"',result.lower())

    def test_partition_inventory(self):
        d=s.tv_partitions()
        self.assertEqual(d["kind"],"manifest_inventory")
        self.assertGreaterEqual(d["days"],2)
        self.assertGreaterEqual(d["revisions"],d["days"])
        self.assertEqual(sum(r["revisions"] for r in d["rows"]),d["revisions"] if d["days"]<=30 else sum(r["revisions"] for r in d["rows"]))
        for row in d["rows"]:
            self.assertGreater(row["latest"]["rows"],0)
            self.assertGreater(row["bytes"],0)
        self.assertNotIn("sha256",json.dumps(d))
        self.assertNotIn("packets.sqlite",json.dumps(d))

    def test_partition_revisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"tv-v3-partitions";root.mkdir()
            for i,n in enumerate([2,3]):
                sha=str(i)*64;d=root/("2026-01-01-"+sha);d.mkdir()
                (d/"packets.sqlite").write_bytes(b"fixture")
                (d/"manifest.json").write_text(json.dumps({"kind":"real-copy-only","version":"R2-NEW.085","utc_receipt_day":"2026-01-01","created_utc":f"2026-01-02T00:0{i}:00+00:00","sqlite_sha256":"a"*64,"stats":{"row_sha256":sha,"rows":n}}))
            with patch.object(s,"PRIVATE",Path(tmp)):
                p=s.tv_partitions()
                self.assertEqual((p["days"],p["revisions"],p["rows"][0]["latest"]["rows"]),(1,2,3))
                self.assertEqual(p["bytes"],sum(f.stat().st_size for f in root.glob("*/*")))
                (d/"manifest.json").write_text("{}")
                with self.assertRaises((KeyError,ValueError)):
                    s.tv_partitions()

    def test_tv_observed(self):
        v=s.packets()
        self.assertGreaterEqual(v["total_bytes"],v["size"])
        self.assertLessEqual(len(v["daily"]),14)
        self.assertLessEqual(sum(r["count"] for r in v["daily"]),sum(r["count"] for r in v["rows"]))
        for row in v["rows"]:
            self.assertLessEqual(s.stamp(row["first"]),s.stamp(row["received"]))

    def test_fred(self):
        with s.archive("fred-macro") as db:
            n=db.execute("""SELECT count(*) FROM (SELECT series_id, observation_date
                FROM fred_values JOIN fred_captures ON id=capture_id GROUP BY series_id,observation_date)""").fetchone()[0]
            self.assertEqual(db.execute("PRAGMA query_only").fetchone()[0],1)
        self.assertEqual(n,sum(x["count"] for x in s.macro("fred")))
        self.assertIsNone(s.decimal_or_none("."))
        self.assertEqual(s.decimal_or_none("0"),"0")

    def test_cot(self):
        for code in sorted(web.CODES):
            d=json.loads(self.fetch("/api/v1/cot/"+code))
            self.assertGreaterEqual(len(d["rows"]),260)
            self.assertTrue(all(not r["synthetic"] and r["instrument"]==code for r in d["rows"]))
            dates=[r["report_date"] for r in d["rows"]]
            self.assertEqual(sorted(set(dates)),dates)
            self.assertTrue(all(s.stamp(x["received_at"])<=s.stamp(d["generated_at"]) for x in d["rows"]))

    def test_cot_overview(self):
        d=json.loads(self.fetch("/api/v1/cot-overview"))
        source=s.public_cot()
        self.assertEqual(d["generated_at"],source["status"]["generated_at"])
        self.assertEqual(len(d["reports"]),14)
        for r in d["reports"]:
            rows=sorted((x for x in source["rows"] if x["instrument"]==r["code"] and x["series"]==r["series"]),key=lambda x:x["report_date"])
            self.assertEqual(len(r["points"]),260)
            self.assertEqual(sorted(set(p[0] for p in r["points"])),[p[0] for p in r["points"]])
            keys=s.FIELDS[r["series"].removeprefix("cot_")]
            for p,x in zip(r["points"][-len(rows):],rows):
                self.assertEqual(p[0],x["report_date"])
                for j in range(2):
                    self.assertAlmostEqual(p[j+1],100*(x["positions"][keys[2*j]]-x["positions"][keys[2*j+1]])/x["open_interest"])
        self.fetch("/api/v1/cot-overview",403,{"Tailscale-User-Login":None})
        self.fetch("/api/v1/cot-overview?x=1",404)
        for r in s.macro("fred"):
            self.assertEqual(len(r["points"]),min(r["count"],120))

    def test_candles(self):
        d=json.loads(self.fetch("/api/v1/eurusd-m1"))
        self.assertEqual(d["kind"],"tick_count")
        self.assertTrue(0<len(d["rows"])<=90)
        dates=[s.stamp(r[0]) for r in d["rows"]]
        self.assertTrue(all((b-a).total_seconds()==60 for a,b in zip(dates,dates[1:])))

    def test_market_history(self):
        for symbol in s.MARKET_SYMBOLS:
            d=json.loads(self.fetch("/api/v1/market-bars/"+symbol))
            self.assertEqual(d["symbol"],symbol)
            for key,minutes in (("M1",1),("M5",5),("M15",15)):
                rows=d["frames"][key]
                self.assertLessEqual(len(rows),120)
                self.assertTrue(all(int(s.stamp(r[0]).timestamp())%(minutes*60)==0 for r in rows))
                self.assertTrue(all((s.stamp(b[0])-s.stamp(a[0])).total_seconds()==minutes*60 for a,b in zip(rows,rows[1:])))
                self.assertEqual(bool(rows),symbol in s.MARKET_SYMBOLS[:5])
            if d["contiguous_m1"]: self.assertLessEqual(s.stamp(d["last"]),s.stamp(d["received"]))
        self.fetch("/api/v1/market-bars/ZZZZZZ",404)
        self.fetch("/api/v1/market-bars/EURUSD?foo=1",404)
        self.fetch("/api/v1/market-bars/EURUSD",403,{"Tailscale-User-Login":None})

    def test_aggregate_market(self):
        rows=[[f"2026-12-01T10:{i:02d}:00+00:00",10+i,12+i,9+i,11+i,2] for i in range(1,11)]
        self.assertEqual(s.aggregate_market_bars(rows,5),[
            ["2026-12-01T10:05:00+00:00",11,17,10,16,10],
            ["2026-12-01T10:10:00+00:00",16,22,15,21,10]])
        self.assertEqual(len(s.aggregate_market_bars(rows[:3]+rows[4:],5)),1)
        self.assertEqual(s.aggregate_market_bars(rows,15),[])

    def test_market_inventory(self):
        raw=s.read(s.PRIVATE/"ctrader-market-health-v1.json",100_000)
        with patch.object(s,"read",return_value=raw):
            h=s.health()
            self.assertEqual({r["symbol"]:r["committed_total"] for r in h["rows"]},
                             {k:v["committed_total"] for k,v in raw["markets"].items()})
            raw["markets"]["invalid/path"]=raw["markets"]["EURUSD"]
            with self.assertRaises(ValueError):
                s.health()

    def test_catalog(self):
        d=s.nyfed_history()
        self.assertEqual(len(set(x["regime"] for x in d["regimes"])),len(d["regimes"]))
        self.assertEqual(sum(r["observations"] for r in d["regimes"]),d["count"])
        self.assertTrue(all(x["keys"]==x["described"]+x["missing_descriptions"] for x in d["regimes"]))
        self.assertNotIn('"series"', json.dumps(d))

    def test_partial(self):
        def broken():
            raise sqlite3.OperationalError("isolated")
        with patch.dict(s.SOURCES,{"tv":broken}):
            d=s.dashboard()
        self.assertIn("tv",d["errors"])
        self.assertIsNone(d["tv"])
        self.assertTrue(d["health"])
        self.assertTrue(d["fred"])

    def test_reject_synthetic(self):
        db=sqlite3.connect(":memory:")
        try:
            db.execute("create table metadata(synthetic integer)")
            db.execute("insert into metadata values (1)")
            with patch.object(s,"archive",return_value=db):
                self.assertRaises(ValueError,s.packets)
        finally:
            db.close()


if __name__=="__main__":
    unittest.main()
