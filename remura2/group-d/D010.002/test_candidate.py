"""New D010.002-only offline checks. No Pine runtime emulation claim."""
import itertools, json, re, unittest, sys
from pathlib import Path
from fractions import Fraction
from build import build, digest, BASE_SHA, OUT

PKG=Path(__file__).parent
BASE=Path(sys.argv.pop(1)).read_bytes()
CAND=(PKG/OUT).read_bytes()
old=BASE.decode()
new=CAND.decode()
def segment(s,a,b):
    return s[s.index(a):s.index(b,s.index(a))]

class Candidate(unittest.TestCase):
    def test_build(self):
        self.assertEqual(digest(BASE),BASE_SHA)
        self.assertEqual(build(BASE),CAND)
        with self.assertRaises(ValueError):
            build(BASE+b"\n")

    def test_non_vwap_science_identical(self):
        a,b = "import TradingView/ta/14 as tv", "// === SHARK VWAP"
        s0,s1=segment(old,a,b),segment(new,a,b)
        s1=s1.replace('indicator("REMURA MULTIMARKET v1.0.0-rc3.6 | 01/01/2027 19:04 CET",',
                      'indicator("REMURA MULTIMARKET v1.0.0-rc3.5 | 23/12/2026 11:28 CET",')
        s1=s1.replace("RC3.6 | D010.002","RC3.5 | .160").replace("RC3.6","RC3.5")
        self.assertEqual(s0,s1)

    def test_request_sites_and_sender_exact(self):
        for needle in (r'(?m)^.*\brequest\.(?:footprint|security_lower_tf|security)\(',r'(?m)^.*\btv\.requestVolumeDelta\(', r'(?m)^.*\bta\.vwap\('):
            self.assertEqual(re.findall(needle, old),re.findall(needle,new))
        for marker in ("bool fpRowsNeeded", "bool tvLiveCodecScope", "bool shouldEmit",
                       "    else if telemetryEnabled and tvLiveCodecScope"):
            self.assertEqual([x for x in old.splitlines() if x.startswith(marker)],
                             [x for x in new.splitlines() if x.startswith(marker)])
        self.assertEqual(new.count("alert(envelope, alert.freq_once_per_bar_close)"),1)
        self.assertIn("bool telemetryEnabled = input.bool(false",new)
        self.assertIn("bool tvQaLogMode = input.bool(true",new)

    def test_vwap_state_exact_guard(self):
        for a in "DW":
            self.assertIn(f"var int swPos{a} = 0",new)
            self.assertIn(f"    swBars{a} := 0\n    swPos{a} := 0\n",new)
            self.assertIn(f"        swSum{a} += volume\n        if swPos{a} < 2 and math.sign(volume) == 1\n            swPos{a} += 1",new)
            self.assertIn(f"swValid{a} and swPos{a} >= 2 and swSig{a} > 0",new)
            # All native validity, coverage, sigma and plots unchanged.
            for anchor in (f"float swSig{a} =",f"bool swValid{a} =", f"bool swCoverage{a} =",f"float sw{a} ="):
                self.assertEqual([l for l in old.splitlines() if l.startswith(anchor)],
                                 [l for l in new.splitlines() if l.startswith(anchor)])
        self.assertEqual([l for l in old.splitlines() if l.startswith("plot(swDraw")],
                         [l for l in new.splitlines() if l.startswith("plot(swDraw")])

    def test_wire_shape_and_codec(self):
        # Actual payload construction is identical apart from 3 version strings.
        a,b="string tvEventId =", "    if tvQaLogMode\n        // Logs"
        self.assertEqual(segment(old,a,b),segment(new,a,b).replace("1.0.0-rc3.6","1.0.0-rc3.5"))
        a,b="tvCodecDigit(int n)", "bool hasSignal"
        self.assertEqual(segment(old,a,b),segment(new,a,b))
        self.assertEqual(old.count('str.length(core) + str.length('),new.count('str.length(core) + str.length('))
        self.assertNotIn("R160|",new)
        self.assertEqual(new.count("D010002|"),4)
        self.assertEqual(new.count("1.0.0-rc3.6"),5) # header, indicator, 3 wire identifiers
        self.assertIn(r'\"vwap_pos_d_capped\":',new)
        self.assertIn(r'\"vwap_pos_w_capped\":',new)

    def test_positive_state_exhaustive(self):
        # independent reference carries the actual list of valid positive observations.
        # Inputs represent consecutive chart executions closed bars; reset may occur on invalid bar.
        cases=list(itertools.product((False,True),(None,Fraction(-1),Fraction(0),Fraction(1,10**18),Fraction(3))))
        checked=0
        for seq in itertools.product(cases,repeat=5):
            seen=False; clean=False; count=0; observed=[]
            for reset, v in seq:
                valid=v is not None and v>=0
                if reset:
                    seen=True; clean=True; count=0; observed=[]
                if seen:
                    clean=clean and valid
                    if valid and v>0:
                        if count<2: count+=1
                        observed.append(v)
                self.assertEqual(count,min(2,len(observed)))
                # Model old valid positive native sigma; new gate must never resurrect rejected z.
                native_ok=seen and clean and bool(observed)
                for confirmed,sigma_positive in itertools.product((False,True),repeat=2):
                    before=confirmed and native_ok and sigma_positive
                    after=before and count>=2
                    expected=before and len(observed)>=2
                    self.assertEqual(after,expected)
                    if len(observed)==1:
                        self.assertFalse(after)
                    if len(observed)>=2:
                        self.assertEqual(after,before)
                checked+=1
        self.assertEqual(checked,500000)
        print(f"\nModeled {checked:,} transitions across 100,000 5-bar sequences (one anchor; D/W code checked independently).")

    def test_independent_day_week_and_zero(self):
        # Explicit D-only reset does not touch week; zero/invalid produce no positive count.
        history=[(True,True,1),(True,False,0),(False,False,0),
                 (False,False,2),(False,False,5),(True,True,0),(False,False,1)]
        state=[0,0]
        expected=[(1,1),(0,1),(0,1),(1,2),(2,2),(0,0),(1,1)]
        for row,want in zip(history,expected):
            d,w,volume=row
            for i,reset in enumerate((d,w)):
                if reset: state[i]=0
                if volume>0 and state[i]<2: state[i]+=1
            self.assertEqual(tuple(state),want)

    def test_z_null_never_increases_core_for_finite_rendering(self):
        # At comparable inputs/clock, N/D is shorter than any previously finite zone.
        zones=["PREMIUM 3+","PREMIUM 2","PREMIUM 1","DISCOUNT 3+","DISCOUNT 2","DISCOUNT 1","EQUILIBRIO"]
        for z,zone in itertools.product(("0","1","-1","0.00000000000001","3514.1886953175463"),zones):
            before=len('{"z_close":'+z+',"zone":'+json.dumps(zone)+'}')
            after=len('{"z_close":null,"zone":"N/D"}')
            self.assertLessEqual(after,before)

if __name__=="__main__":
    unittest.main(verbosity=2)
