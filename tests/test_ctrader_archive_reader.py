import unittest,sqlite3,json,tempfile
from pathlib import Path
from collectors.ctrader_archive_reader import merge,validated,snapshots,open_reader
from collectors import ctrader_depth_pack as d
def r(i,t=None,session="s"):
 return (session,i,i if t is None else t,'{"up":[],"gone":[]}')
def session(n,last=None):
 return ("s","provider","EURUSD",1,None,"recording",n,last,0)
class TestArchiveReader(unittest.TestCase):
 def test_dedup(self):
  self.assertEqual(list(merge([r(1),r(2)],[r(1),r(2),r(3)])),[r(1),r(2),r(3)])
 def test_tail(self):
  self.assertEqual(list(merge([r(1)],[r(2)])),[r(1),r(2)])
 def test_conflict(self):
  with self.assertRaises(ValueError):list(merge([r(1)],[r(1,2)]))
 def test_unsorted(self):
  with self.assertRaises(ValueError):list(merge([r(2),r(1)],[]))
 def test_same_stream_duplicate(self):
  with self.assertRaises(ValueError):list(merge([r(1),r(1)],[]))
 def test_count(self):
  with self.assertRaises(ValueError):list(validated([r(1)],{"s":session(2,2)},"depth"))
 def test_gap(self):
  with self.assertRaises(ValueError):list(validated([r(1),r(3)],{"s":session(2,3)},"depth"))
 def test_receipt(self):
  with self.assertRaises(ValueError):list(validated([r(1,3),r(2,2)],{"s":session(2,2)},"depth"))
 def test_last_receipt(self):
  with self.assertRaises(ValueError):list(validated([r(1)],{"s":session(1,2)},"depth"))
 def test_zero_session(self):
  self.assertEqual(list(validated([],{"s":session(0)},"depth")),[])
 def test_unknown_session(self):
  with self.assertRaises(ValueError):list(validated([r(1)],{},"depth"))
 def test_cross_cutoff_metadata(self):
  with sqlite3.connect(":memory:") as hot,sqlite3.connect(":memory:") as pack:
   hot.execute("CREATE TABLE sessions (id,source,instrument,started_us,ended_us,state,events,last_received_us,synthetic)")
   hot.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",session(2,2))
   pack.executescript(d.SCHEMA)
   pack.execute("INSERT INTO sessions VALUES (?,?)",("s",json.dumps(session(1,1))))
   self.assertEqual(snapshots(hot,pack,"depth"),{"s":session(2,2)})
   hot.execute("DELETE FROM sessions")
   with self.assertRaises(ValueError):snapshots(hot,pack,"depth")
 def test_file_digest(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/"pack";p.write_bytes(b"bad")
   with self.assertRaises(ValueError):
    with open_reader(Path(t),"depth",p,"0"*64):pass
 def test_physical_tail_only_depth_book(self):
  from collectors.ctrader_archive_reader import sha_file
  from collectors.ctrader_depth_journal import SCHEMA
  import hashlib
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);(root/"data").mkdir();p=root/"pack.sqlite"
   cutoff=d.DAY*2
   a=r(1,cutoff-1)[:3]+('{"up":[["1","bid",100,"500"]],"gone":[]}',)
   b=r(2,cutoff)[:3]+('{"up":[],"gone":["1"]}',)
   with sqlite3.connect(root/"data/ctrader-depth.sqlite") as db:
    db.executescript(SCHEMA)
    db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",session(2,cutoff))
    db.execute("INSERT INTO events VALUES (?,?,?,?)",b)
   with sqlite3.connect(p) as db:
    db.executescript(d.SCHEMA)
    db.execute("INSERT INTO sessions VALUES (?,?)",("s",json.dumps(session(1,cutoff-1))))
    db.execute("INSERT INTO blocks VALUES (?,?,?,?,?,?,?,?,?,?)",d.encode([a]))
    report={"events":1,"canonical_stream_sha256":hashlib.sha256(d.canon(a)).hexdigest(),"days":[[1,1]]}
    db.executemany("INSERT INTO metadata VALUES (?,?)",[(k,json.dumps(v)) for k,v in {"version":d.VERSION,"cutoff_received_us_exclusive":cutoff,"report":report}.items()])
   with open_reader(root,"depth",p,sha_file(p)) as (ss,rows,hot,limit):
    self.assertEqual(ss["s"][6],2)
    self.assertEqual(hot.execute("select count(*) from events").fetchone()[0],1)
    restored=list(rows)
    self.assertEqual(restored,[a,b])
    self.assertEqual(d.replay(restored),d.replay([a,b]))
