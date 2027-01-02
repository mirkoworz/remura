"""New synthetic-only tests. No historical data, network, files or live ledger writes."""
import sqlite3, unittest
from dataclasses import replace
from datetime import date,timedelta
from html import escape
from unittest.mock import patch
import eia_weekly_public_176 as m

S=list(m.SOURCES)
SER=S[0]
START="2025-01-01"
END="2025-02-28"
RECEIVED="2025-03-05T12:00:00.000000+00:00"
MONTHS=list(m.MONTHS)
def fixture(series=SER, *, title=None, release="3/4/2025", first="1,234.50",
            second="W", extra="", mutate=lambda x:x):
    # Arbitrary test numbers, not data sampled from EIA.
    title=m.SOURCES[series].title if title is None else title
    rows=[
      ["2025-Jan","01/03",first,"01/10",second,"01/17","12","01/24","13","01/31","14"],
      ["2025-Feb","02/07","15","02/14","16","02/21","17","02/28","18","",""],
    ]
    td=lambda x:"<td>"+escape(x)+"</td>"
    h="<tr><th rowspan='2'>Year-Month</th>"+''.join(f"<th colspan='2'>Week {i}</th>" for i in range(1,6))+"</tr>"
    h+="<tr>"+''.join("<th>"+x+"</th>" for x in m.PAIR_HEADER)+"</tr>"
    table="<table>"+h+''.join("<tr>"+''.join(map(td,r))+"</tr>" for r in rows)+"<tr><td>- = No Data Reported; test footer</td></tr></table>"
    x="<html><head><title>"+escape(title)+"</title></head><body><p>Release Date: "+release+"</p><p>Next Release Date: 3/11/2025</p>"+table+extra+"</body></html>"
    return mutate(x).encode()
def receipt(raw,series=SER,at=RECEIVED,**kw):
    d=dict(url=m.SOURCES[series].url,received_at=at,raw_bytes=len(raw),sha256=m.sha(raw),content_type="text/html",http_status=200,synthetic=True)
    d.update(kw);return m.Receipt(**d)
def parse(raw=None,series=SER,rec=None,start=START,end=END):
    raw=fixture(series) if raw is None else raw
    return m.parse_candidate(series,raw,receipt(raw,series) if rec is None else rec,start,end)
class ParserTests(unittest.TestCase):
    def test_all_14_documented_source_shapes(self):
        for series in S:
            with self.subTest(series=series):
                cap=parse(series=series)
                self.assertEqual((len(cap.rows),len(cap.selected),cap.rows[0][3]),(9,9,m.SOURCES[series].unit))
                self.assertEqual(cap.release_date,"2025-03-04")
                self.assertEqual(cap.gap_count,0)
                self.assertEqual(cap.rows[0][2],"1234.50")
                self.assertIsNone(cap.rows[1][2])
    def test_full_400_day_window(self):
        first=date(2023,1,6);last=first+timedelta(days=399)
        data={}
        for i in range(58):
            d=first+timedelta(days=7*i)
            data.setdefault((d.year,d.month),[]).extend([d.strftime("%m/%d"),str(i+100)])
        rows=[]
        for (y,n),pairs in data.items():
            cells=[f"{y}-{MONTHS[n-1]}"]+pairs+[""]*(10-len(pairs))
            rows.append("<tr>"+''.join("<td>"+x+"</td>" for x in cells)+"</tr>")
        header="<tr><th>Year-Month</th>"+''.join(f"<th>Week {i}</th>" for i in range(1,6))+"</tr><tr>"+''.join("<th>"+x+"</th>" for x in m.PAIR_HEADER)+"</tr>"
        raw=("<html><head><title>"+m.SOURCES[SER].title+"</title></head><body><p>Release Date: "+(last+timedelta(days=1)).strftime("%m/%d/%Y")+"</p><table>"+header+''.join(rows)+"</table></body></html>").encode()
        at=(last+timedelta(days=2)).isoformat()+"T12:00:00.000000+00:00"
        cap=parse(raw,rec=receipt(raw,at=at),start=first.isoformat(),end=last.isoformat())
        self.assertEqual((len(cap.rows),len(cap.selected),cap.gap_count,cap.leading_days,cap.trailing_days),(58,58,0,0,0))
    def test_unit_registry_independent(self):
        stocks={"PET.WCESTUS1.W","PET.WCSSTUS1.W","PET.WGTSTUS1.W","PET.WDISTUS1.W"}
        self.assertEqual({k:v.unit for k,v in m.SOURCES.items()},{
            k:("MBBL" if k in stocks else "BCF" if k=="NG.NW2_EPG0_SWO_R48_BCF.W" else "$/MMBTU" if k=="NG.RNGWHHD.W" else "MBBL/D") for k in m.e.SERIES})
    def test_null_markers(self):
        for v in m.NULLS:
            with self.subTest(v=v):self.assertIsNone(parse(fixture(second=v)).rows[1][2])
    def test_negative_and_zero(self):
        cap=parse(fixture(first="-1.25",second="0"))
        self.assertEqual([x[2] for x in cap.rows[:2]],["-1.25","0"])
    def test_month_transition_and_range_selection(self):
        cap=parse(start="2025-01-10",end="2025-02-14")
        self.assertEqual(len(cap.rows),9)
        self.assertEqual(len(cap.selected),6)
        self.assertEqual((cap.leading_days,cap.trailing_days),(0,0))
    def test_gap_report_no_imputation(self):
        raw=fixture(mutate=lambda x:x.replace("<td>01/10</td><td>W</td>","<td></td><td></td>"))
        cap=parse(raw);self.assertEqual((cap.gap_count,len(cap.rows)),(1,8))
    def test_nested_layout_table(self):
        raw=fixture(mutate=lambda x:x.replace("<table>","<table><tr><td><table>",1).replace("</table>","</table></td></tr></table>",1))
        self.assertEqual(len(parse(raw).rows),9)
    def test_year_month_separator(self):
        raw=fixture(mutate=lambda x:x.replace("<td>2025-Feb</td>","<td></td></tr><tr><td>2025-Feb</td>",1))
        self.assertEqual(len(parse(raw).rows),9)
    def test_second_header_empty_prefix(self):
        raw=fixture(mutate=lambda x:x.replace("<tr><th>End Date</th>","<tr><th></th><th>End Date</th>",1))
        self.assertEqual(len(parse(raw).rows),9)
    def assert_reject(self,raw=None,**kw):
        with self.assertRaises(m.Reject):parse(raw,**kw)
    def test_wrong_title(self):self.assert_reject(fixture(title="Weekly incorrect series"))
    def test_wrong_unit(self):self.assert_reject(fixture(title=m.SOURCES[SER].title.replace("Thousand Barrels","Million Barrels")))
    def test_wrong_periodicity(self):self.assert_reject(fixture(mutate=lambda x:x.replace("Week 1","Month 1")))
    def test_wrong_pair_header(self):self.assert_reject(fixture(mutate=lambda x:x.replace("End Date","Start Date",1)))
    def test_wrong_url(self):
        raw=fixture();self.assert_reject(raw,rec=receipt(raw,url="https://invalid.example/data"))
    def test_redirected_or_api_url(self):
        raw=fixture();self.assert_reject(raw,rec=receipt(raw,url="https://api.eia.gov/v2/seriesid/x"))
    def test_status_not_200(self):
        raw=fixture();self.assert_reject(raw,rec=receipt(raw,http_status=403))
    def test_non_html(self):
        raw=fixture();self.assert_reject(raw,rec=receipt(raw,content_type="application/json"))
    def test_receipt_digest(self):
        raw=fixture();self.assert_reject(raw,rec=receipt(raw,sha256="0"*64))
    def test_receipt_length(self):
        raw=fixture();self.assert_reject(raw,rec=receipt(raw,raw_bytes=1))
    def test_real_receipt_disabled(self):
        raw=fixture();self.assert_reject(raw,rec=receipt(raw,synthetic=False))
    def test_receipt_canonical_utc(self):
        raw=fixture();self.assert_reject(raw,rec=receipt(raw,at="2025-03-05T12:00:00Z"))
    def test_future_release(self):self.assert_reject(fixture(release="3/6/2025"))
    def test_future_period(self):self.assert_reject(fixture(release="2/27/2025"))
    def test_release_missing(self):self.assert_reject(fixture(mutate=lambda x:x.replace("Release Date:", "Date:",1)))
    def test_release_ambiguous(self):self.assert_reject(fixture(extra="<p>Release Date: 3/3/2025</p>"))
    def test_duplicate_period(self):self.assert_reject(fixture(mutate=lambda x:x.replace("01/10","01/03")))
    def test_wrong_month(self):self.assert_reject(fixture(mutate=lambda x:x.replace("01/10","02/10")))
    def test_invalid_calendar(self):self.assert_reject(fixture(mutate=lambda x:x.replace("02/28","02/30")))
    def test_value_without_date(self):self.assert_reject(fixture(mutate=lambda x:x.replace("01/10","")))
    def test_date_without_value(self):self.assert_reject(fixture(second=""))
    def test_invalid_numeric(self):self.assert_reject(fixture(first="12,34"))
    def test_infinite_number(self):self.assert_reject(fixture(first="NaN"))
    def test_no_selected(self):self.assert_reject(start="2024-12-01",end="2024-12-31")
    def test_window_limit(self):self.assert_reject(start="2023-01-01",end=END)
    def test_two_matching_tables(self):
        raw=fixture(mutate=lambda x:x.replace("</body>",x[x.index("<table>"):x.index("</table>")+8]+"</body>"))
        self.assert_reject(raw)
    def test_corrupt_extra_row_not_silently_truncated(self):
        self.assert_reject(fixture(mutate=lambda x:x.replace("<td>2025-Feb</td>","<td>bad-row</td>")))
    def test_data_after_footer(self):
        self.assert_reject(fixture(mutate=lambda x:x.replace("</table>","<tr><td>2025-Mar</td></tr></table>")))
    def test_bounded_payload(self):self.assert_reject(b"x"*(m.e.MAX_BYTES+1))
    def test_bad_encoding(self):self.assert_reject(b"\xff")
class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:");m.setup_memory(self.db)
    def tearDown(self):self.db.close()
    def test_atomic_raw_and_values(self):
        c=parse();r=m.stage_memory(self.db,c)
        self.assertEqual(r["status"],"new_raw")
        self.assertEqual(self.db.execute("select count(*) from eia_values").fetchone()[0],9)
        self.assertEqual(self.db.execute("select count(*) from eia_captures").fetchone()[0],1)
        self.assertIsNone(r["verified_publication_time"])
        self.assertTrue(r["availability_not_attested"])
    def test_duplicate_receipt_no_dup(self):
        c=parse();m.stage_memory(self.db,c);r=m.stage_memory(self.db,c)
        self.assertEqual((r["status"],r["receipt_new"]),("same_raw",False))
        self.assertEqual(self.db.execute("select count(*) from lab176_public_receipts").fetchone()[0],1)
    def test_same_raw_window_and_receipt_change(self):
        c=parse();m.stage_memory(self.db,c)
        cap=parse(c.raw,rec=receipt(c.raw,at="2025-03-06T12:00:00.000000+00:00"),start="2025-01-10")
        self.assertEqual(c.id,cap.id)
        r=m.stage_memory(self.db,cap)
        self.assertEqual((r["status"],r["receipt_new"]),("same_raw",True))
        self.assertEqual(self.db.execute("select received_at from eia_captures").fetchone()[0],RECEIVED)
        self.assertEqual(self.db.execute("select count(*) from lab176_public_receipts").fetchone()[0],2)
    def test_changed_raw_same_release_distinct_snapshot(self):
        a=parse();b=parse(fixture(first="2,222"),rec=None)
        m.stage_memory(self.db,a);m.stage_memory(self.db,b)
        self.assertNotEqual(a.id,b.id)
        self.assertEqual(self.db.execute("select count(*) from eia_captures").fetchone()[0],2)
    def test_prior_receipt_rejected(self):
        a=parse(rec=receipt(fixture(),at="2025-03-06T12:00:00.000000+00:00"));m.stage_memory(self.db,a)
        with self.assertRaises(m.Reject):m.stage_memory(self.db,parse())
        self.assertEqual(self.db.execute("select count(*) from lab176_public_receipts").fetchone()[0],1)
    def test_tampered_capture(self):
        c=replace(parse(),rows=())
        with self.assertRaises(m.Reject):m.stage_memory(self.db,c)
        self.assertEqual(self.db.execute("select count(*) from eia_captures").fetchone()[0],0)
    def test_existing_inconsistent_row_refuses(self):
        c=parse();m.stage_memory(self.db,c)
        self.db.execute("update eia_values set value_text='999' where period='2025-01-03'");self.db.commit()
        with self.assertRaises(m.Reject):m.stage_memory(self.db,c)
        self.assertEqual(self.db.execute("select count(*) from lab176_public_receipts").fetchone()[0],1)
    def test_write_failure_atomic(self):
        self.db.execute("create trigger fail_row before insert on eia_values begin select raise(abort,'synthetic'); end;")
        with self.assertRaises(sqlite3.IntegrityError):m.stage_memory(self.db,parse())
        self.assertEqual(self.db.execute("select count(*) from eia_captures").fetchone()[0],0)
        self.assertEqual(self.db.execute("select count(*) from lab176_public_receipts").fetchone()[0],0)
    def test_external_attachment_rejected(self):
        self.db.execute("attach database ':memory:' as other")
        with self.assertRaises(m.Reject):m.stage_memory(self.db,parse())
    def test_transaction_rejected(self):
        self.db.execute("begin")
        with self.assertRaises(m.Reject):m.stage_memory(self.db,parse())
        self.db.rollback()
    def test_no_network(self):
        with patch("urllib.request.OpenerDirector.open",side_effect=AssertionError("network forbidden")):
            m.stage_memory(self.db,parse())
if __name__=="__main__":unittest.main(verbosity=2)
