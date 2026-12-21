"""R2-NEW.130 isolated cutover/ACK/rollback rehearsal on real backup, plus scale probe."""
import json,sqlite3,tempfile,time,hashlib
from pathlib import Path
from contextlib import closing
from collectors import tradingview_science_v3 as v
from collectors import tradingview_science_v3_production_pull as bridge
from engine import tv_science_v3_lifecycle_130 as l
from engine import tv_science_v3_partitions as p
from engine import tv_science_v3_live_compact as a
from engine import tv_science_v3_maintenance_129 as m
from test_tradingview_science_v3 import fixture,raw,T

class Queue:
    def __init__(self,body):self.body=body;self.acks=0;self.pulls=0
    def pull(self):
        self.pulls+=1
        return {"mode":"PRODUCTION_INTERCLASS","packets":[] if self.acks else [{"sha":hashlib.sha256(self.body).hexdigest(),"received_ms":T+250,"body":self.body.decode(),"raw_bytes":len(self.body)}]}
    def ack(self,digests):
        self.acks+=len(digests);return {"status":"acknowledged","deleted":len(digests)}

def run():
    with tempfile.TemporaryDirectory(prefix="tv-130-test-",dir=a.LIVE.parent) as tmp:
        root=Path(tmp);db=root/a.LIVE.name
        l.backup_db(a.LIVE,db);pre=l.native_digest(db)
        q=Queue(raw(fixture(profile="profile-130")))
        # No pull/ACK while lifecycle lock is held.
        with l.locked(db):
            assert l.run_cycle(db,q,bridge.drain)["state"]=="lifecycle_busy"
        assert not q.pulls and not q.acks
        cut=l.cutover(db)
        assert cut["native_before"]==pre and l.marker(db)=="compact"
        result=l.run_cycle(db,q,bridge.drain)
        assert result["received"]==result["acknowledged"]==q.acks==1
        assert result["archive_mode"]=="compact"
        export=root/"legacy-export.sqlite";out=l.export_native(db,export)
        assert out["rows"]==pre["rows"]+1
        assert l.native_digest(export)==out
        roll=l.rollback(db)
        assert roll["restored"]==out and roll["new_rows"]==1 and l.marker(db)=="native"
        assert l.native_digest(db)==out
        # Scalability probe only: 2048 empty private pack directories, 3 files each,
        # registered size 0 solely for inventory cost, not valid data packs.
        mock=root/"scale";mock.mkdir(mode=0o700)
        empty=mock/"source.sqlite";v.Archive(empty,synthetic=False,floor=0)
        ar=m.stage_bounded(empty,mock/"candidate",floor=0)
        times={}
        with closing(ar.connect()) as c,c:
            for i in range(2048):
                name="2026-01-01-"+f"{i:064x}";folder=ar.parts/name;folder.mkdir(mode=0o700)
                for f in ("manifest.json","index.sqlite","blocks.bin"):a.create_file(folder/f)
                c.execute("INSERT INTO pack_catalog VALUES(?,?,?,?)",(name,0,1,"0"*64))
                if i+1==512:
                    c.commit();start=time.monotonic();s=m.measure(ar);times["512_ms"]=round((time.monotonic()-start)*1000,3);assert s["pack_count"]==512
            c.commit()
        start=time.monotonic();s=m.measure(ar);times["2048_ms"]=round((time.monotonic()-start)*1000,3);assert s["pack_count"]==2048
        print(json.dumps({"pre":pre,"cutover":cut,"post_ack":result,"rollback":roll,"lock_no_pull":True,"export_equal":True,"scan":times}))
if __name__=="__main__":run()
