import json,tempfile,unittest,stat
from pathlib import Path
from collectors.ctrader_enroll import enroll,save_private,ProbeError,FIELDS

class TestEnroll(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"private"
        self.values={k:"synthetic-"+k for k in FIELDS}
    def tearDown(self):self.tmp.cleanup()
    def probe(self,*args):
        return {"scope":"accounts","accounts":[{"broker":"FP Trading","environment":"live"}]}
    def test_permissions(self):
        enroll(self.values,self.path,probe=self.probe)
        f=self.path/"ctrader.json"
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o700)
        self.assertEqual(stat.S_IMODE(f.stat().st_mode),0o600)
        self.assertEqual(json.loads(f.read_text())["access_token"],self.values["access_token"])
    def test_no_overwrite(self):
        save_private(self.path,self.values)
        with self.assertRaises(FileExistsError):save_private(self.path,self.values)
    def test_replace(self):
        save_private(self.path,self.values)
        save_private(self.path,{**self.values,"access_token":"synthetic-new"},replace=True)
        self.assertEqual(json.loads((self.path/"ctrader.json").read_text())["access_token"],"synthetic-new")
        self.assertEqual(len(list(self.path.iterdir())),1)
    def test_invalid_scope(self):
        with self.assertRaises(ProbeError):enroll(self.values,self.path,probe=lambda *_:{"scope":"trade"})
        self.assertFalse(self.path.exists())
    def test_wrong_broker(self):
        with self.assertRaises(ProbeError):enroll(self.values,self.path,probe=lambda *_:{"scope":"accounts","accounts":[]})
        self.assertFalse(self.path.exists())
    def test_insecure_directory(self):
        self.path.mkdir(mode=0o755)
        self.path.chmod(0o755)
        with self.assertRaises(PermissionError):save_private(self.path,self.values)
    def test_symlink(self):
        self.path.mkdir(mode=0o700)
        target=Path(self.tmp.name)/"target";target.write_text("unchanged")
        (self.path/"ctrader.json").symlink_to(target)
        with self.assertRaises(PermissionError):save_private(self.path,self.values,replace=True)
        self.assertEqual(target.read_text(),"unchanged")
    def test_missing_refresh(self):
        with self.assertRaises(ValueError):save_private(self.path,{**self.values,"refresh_token":""})
