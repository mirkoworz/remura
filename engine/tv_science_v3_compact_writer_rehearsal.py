"""R2-NEW.121: isolated compact writer contract with local simulated spool only."""
from contextlib import closing
import hashlib,os,shutil,stat,zlib
from pathlib import Path
from collectors import tradingview_science_v3 as v
from collectors import tradingview_science_v3_production_pull as pull
from engine import tv_science_v3_compact_reader as b
from engine import tv_science_v3_compact_rotation as r
from engine import tv_science_v3_compact_pack as k
from engine import tv_science_v3_compact_generation_cache as g
from engine import tv_science_v3_archive_index as i

VERSION="R2-NEW.121"

def private_file(path):
    s=path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600:
        raise ValueError("private sandbox file")
    return s.st_size

class _Adapter:
    # Production sync_once requires this marker; the actual SQLite marker remains synthetic.
    synthetic=False
    def __init__(self,ledger,*,cap=pull.PRODUCTION_CAP,floor=v.FLOOR,before_commit=None):
        if type(ledger) is not r.CompactLedger:raise ValueError("rehearsal ledger required")
        self.path=b.ledger_path(ledger.path)
        self.root=self.path.parent
        st=self.root.lstat()
        if (not self.root.name.startswith("tv-compact-rehearsal-") or not stat.S_ISDIR(st.st_mode)
            or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o700):
            raise ValueError("private rehearsal directory")
        private_file(self.path)
        if type(cap) is not int or cap<2*v.RESERVE or type(floor) is not int or floor<0:raise ValueError("archive settings")
        self.ledger=ledger;self.cap=cap;self.floor=floor;self.before_commit=before_commit
    def physical_packs(self):
        # Account for retained/staged published packs even when not referenced.
        root=self.root/"packs"
        if root.is_symlink() or not root.is_dir():raise ValueError("pack root")
        total=0
        for n,folder in enumerate(root.iterdir(),1):
            if n>i.MAX_PARTITIONS:raise ValueError("pack inventory cap")
            folder,_=b.folder_for(self.path,folder.name)
            for name in ("manifest.json","index.sqlite","blocks.bin"):
                total+=private_file(folder/name)
                for suffix in ("-wal","-shm","-journal"):
                    if os.path.lexists(str(folder/name)+suffix):raise ValueError("pack sidecar")
        return total
    def accept_many(self,packets):
        if not 1<=len(packets)<=pull.BATCH:raise ValueError("archive batch")
        prepared=[]
        for raw,receipt in packets:
            m=v.validate(raw)
            if type(receipt) is not int or receipt<=0:raise ValueError("receipt time")
            prepared.append((m,receipt,raw,hashlib.sha256(raw).hexdigest(),zlib.compress(raw,6)))
        results=[];verified={};checked_bytes=checked_rows=reserved=0
        with closing(self.ledger.connect()) as c,c:
            c.execute("BEGIN IMMEDIATE");b.check(c)
            page=c.execute("PRAGMA page_size").fetchone()[0]
            packs=self.physical_packs()
            space=shutil.disk_usage(self.root).free
            for m,receipt,raw,digest,packed in prepared:
                prior=c.execute(r.FULL_SELECT+" WHERE sha256=?",(digest,)).fetchone()
                if prior:
                    name=prior[14]
                    if name is None:
                        stored=v.restore(prior[13],prior[12],digest);meta=k.meta(stored,prior[5],prior[11])
                    else:
                        folder,rows=b.folder_for(self.path,name)
                        if prior[13] is not None:raise ValueError("double reference")
                        if name not in verified:
                            fp,size=g.fingerprint(folder);checked_bytes+=size;checked_rows+=rows
                            if checked_bytes>g.PACK_CAP or checked_rows>i.MAX_INPUT_ROWS:raise ValueError("duplicate verification budget")
                            info=k.verify(folder)
                            if info["rows"]!=rows or info["metadata_sha256"]!=name[11:] or g.fingerprint(folder)[0]!=fp:
                                raise ValueError("pack generation mismatch")
                            verified[name]=fp
                        meta,stored=k.get(folder,digest)
                    if stored!=raw or not r.same_immutable(prior,meta) or (meta[11] and not prior[11]):
                        raise ValueError("duplicate payload or metadata mismatch")
                    results.append("duplicate");continue
                size=c.execute("PRAGMA page_count").fetchone()[0]*page
                reserved+=2*len(packed)+8*page
                if size+packs+v.RESERVE+2*len(packed)>self.cap or space<self.floor+v.RESERVE+reserved:
                    raise v.Reject(507,"storage_review")
                conflict=c.execute("SELECT 1 FROM packets WHERE event_id=? LIMIT 1",(m.event,)).fetchone() is not None
                if conflict:c.execute("UPDATE packets SET identity_conflict=1 WHERE event_id=? AND identity_conflict=0",(m.event,))
                c.execute("INSERT INTO packets VALUES("+",".join("?"*15)+")",
                          (digest,m.event,m.symbol,m.close_ms,m.sent_ms,receipt,m.schema,m.config_sha,m.footprint_status,
                           m.missing_rows,m.science_claim,int(conflict),len(raw),packed,None))
                if c.execute("PRAGMA page_count").fetchone()[0]*page+packs>self.cap:raise v.Reject(507,"storage_review")
                results.append("archived_conflict" if conflict else "archived")
            for name,fp in verified.items():
                folder,_=b.folder_for(self.path,name)
                if g.fingerprint(folder)[0]!=fp:raise ValueError("pack changed before commit")
            if self.before_commit:self.before_commit()
        return results

class LocalSpool:
    """No network, no credentials. ACK checks committed bytes with a separate read connection."""
    def __init__(self,envelope,*,ack_deleted=None,lose_ack=False):
        self.envelope=envelope;self.ack_deleted=ack_deleted;self.lose_ack=lose_ack;self.acks=[]
    def pull(self):return self.envelope
    def _ack(self,ledger,digests):
        expected={x["sha"]:x["body"].encode("utf-8") for x in self.envelope["packets"]}
        for digest in digests:
            if b.raw_for(ledger.path,digest)[1]!=expected[digest]:raise ValueError("postcommit receipt")
        if self.lose_ack:raise RuntimeError("simulated ACK loss after local commit")
        self.acks.extend(digests)
        return {"status":"acknowledged","deleted":len(digests) if self.ack_deleted is None else self.ack_deleted}

def rehearse_once(ledger,spool,*,cap=pull.PRODUCTION_CAP,floor=v.FLOOR,before_commit=None):
    """Reuse exact production validation/ACK ordering, without accepting a real transport."""
    if type(spool) is not LocalSpool:raise ValueError("local spool only")
    adapter=_Adapter(ledger,cap=cap,floor=floor,before_commit=before_commit)
    class Transport:
        def pull(self):return spool.pull()
        def ack(self,digests):return spool._ack(ledger,digests)
    return pull.sync_once(adapter,Transport())
