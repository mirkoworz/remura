"""Explicit integration rehearsal against a private read-only live snapshot. Run as script."""
if __name__ == "__main__":
    import sys,os,sqlite3,tempfile,shutil,json,time
    from pathlib import Path
    from contextlib import closing
    sys.path.insert(0,"/srv/remura2")
    from engine import tv_science_v3_live_compact as a
    from engine import tv_science_v3_partitions as p
    from collectors import tradingview_science_v3 as v
    from datetime import datetime,timezone
    start=time.monotonic()
    with tempfile.TemporaryDirectory(prefix="tv-128-",dir=a.LIVE.parent) as tmp:
        root=Path(tmp);snap=root/"source.sqlite";a.create_file(snap)
        with closing(p.opened(a.LIVE)) as s,closing(sqlite3.connect(snap)) as d:
            s.backup(d)
        with closing(p.opened(snap)) as s:
            expected=p.digest_rows(s.execute(p.SELECT+" ORDER BY sha256"),verify=True)
            days=[x[0] for x in s.execute("SELECT DISTINCT date(received_us/1000000,'unixepoch') FROM packets ORDER BY 1")]
        compact=a.stage_from_native(snap,root/"candidate")
        moved=0; today=datetime.now(timezone.utc).date().isoformat()
        for day in days:
            if day<today:
                while n:=compact.rotate_one(day):moved+=n
        with closing(compact.connect()) as c:
            c.execute("VACUUM")
            counts=c.execute("SELECT count(*),sum(cold_partition IS NOT NULL),count(DISTINCT symbol) FROM packets").fetchone()
            coldbytes=c.execute("SELECT coalesce(sum(pack_bytes),0) FROM pack_catalog").fetchone()[0]
            first=c.execute(a.FULL+" WHERE cold_partition IS NOT NULL ORDER BY sha256 LIMIT 1").fetchone()
            assert first
            raw=compact.raw(c,first)
        actual=compact.verify_restore(root/"restored.sqlite")
        assert expected==actual,(expected,actual)
        assert compact.accept_many([(raw,first[5]+1000000)])==["duplicate"]
        # Whitespace change is byte-distinct, same validated event. Test conflict crosses cold/hot.
        changed=raw+b" " if len(raw.decode())<v.MAX_CHARS else raw.replace(b'"schema":',b'"schema" :',1)
        assert changed!=raw and v.validate(changed)==v.validate(raw)
        assert compact.accept_many([(changed,int(time.time()*1000000))])==["archived_conflict"]
        with closing(compact.connect()) as c:
            assert c.execute("SELECT received_us,identity_conflict FROM packets WHERE sha256=?",(first[0],)).fetchone()==(first[5],1)
            assert c.execute("SELECT count(*) FROM packets WHERE event_id=? AND identity_conflict=1",(first[1],)).fetchone()[0]>=2
            # Exact SQL aggregation used by C is unaffected by cold storage.
            projection=c.execute("SELECT symbol,count(*),sum(science_claim=1),sum(identity_conflict),sum(coalesce(missing_rows,0)),min(close_ms),max(close_ms) FROM packets GROUP BY symbol ORDER BY symbol").fetchall()
        after=compact.verify_restore(root/"restored-after.sqlite")
        with closing(p.opened(root/"restored-after.sqlite")) as c:
            assert c.execute("SELECT symbol,count(*),sum(science_claim=1),sum(identity_conflict),sum(coalesce(missing_rows,0)),min(close_ms),max(close_ms) FROM packets GROUP BY symbol ORDER BY symbol").fetchall()==projection
            assert after["rows"]==expected["rows"]+1
            assert c.execute("SELECT received_us,identity_conflict FROM packets WHERE sha256=?",(first[0],)).fetchone()==(first[5],1)
        # Corrupted selected block must reject duplicate; no ACK can result.
        with closing(compact.connect()) as c:
            folder=compact.folder(c,first[14])
            # Ensure the corruption reaches that packet's specific block.
            with closing(p.opened(folder/"index.sqlite")) as idx:
                offset=idx.execute("SELECT b.offset FROM packets t JOIN blocks b ON b.id=t.block WHERE t.digest=?",(bytes.fromhex(first[0]),)).fetchone()[0]
        with (folder/"blocks.bin").open("r+b") as f:
            f.seek(offset);old=f.read(1);f.seek(offset);f.write(bytes([old[0]^1]))
        rejected=False
        try:compact.accept_many([(raw,first[5])])
        except (ValueError,__import__("zlib").error):rejected=True
        assert rejected
        report=dict(rows=counts[0],cold=counts[1],symbols=counts[2],moved=moved,native_bytes=snap.stat().st_size,ledger_bytes=compact.path.stat().st_size,pack_bytes=coldbytes,exact_native_roundtrip=True,duplicate_receipt_retained=True,conflict_cross_tier=True,projection_equal=True,corrupt_block_rejected=True,after_rows=after["rows"],elapsed=round(time.monotonic()-start,2),free_bytes=shutil.disk_usage(root).free)
        print(json.dumps(report))
