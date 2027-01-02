"""New integration-shape tests for .177; synthetic fixtures, no network/real archive."""
import sqlite3,unittest
from dataclasses import replace
from html import escape
import eia_weekly_public_177 as m
SER="PET.WCESTUS1.W"
OTHER="PET.WCSSTUS1.W"
AT="2025-02-01T10:00:00.000000+00:00"
def fixture(series=SER, *, wraps=True, duplicate=False, nested=False, no_class=False, malformed=False):
    title=escape(m.SOURCES[series].title)
    table='<table'+('' if no_class else ' class="FloatTitle"')+'><tr><td rowspan="2">Year-Month</td>'+''.join(f'<td colspan="2">Week {i}</td>' for i in range(1,6))+'</tr>'
    table+='<tr>'+''.join('<td>'+x+'</td>' for x in m.PAIR_HEADER)+'</tr>'
    cells=["2025-Jan","01/03","1,111","01/10","5","01/17","NA","01/24","7","01/31","8"]
    table+='<tr>'+''.join('<td>'+x+'</td>' for x in cells)+'</tr><tr><td colspan="13">&nbsp;</td></tr></table>'
    if nested:table=table.replace('<td>1,111</td>','<td><table><tr><td>1,111</td></tr></table></td>')
    if malformed:table=table.replace('<td>1,111</td>','<td>1,111')
    if duplicate:table+=table
    # Deliberately malformed legacy surrounding layout, but not data table.
    if wraps:table='<table><tr><td><table></tr></table>'+table+'</td></tr>'
    return ('<html><title>'+title+'</title><body>Release Date: 1/31/2025 Next Release Date: 2/7/2025 '+table+'</body></html>').encode()
def rec(raw,series=SER,synthetic=True):
    return m.Receipt(m.SOURCES[series].url,AT,len(raw),m.sha(raw),"text/html",200,synthetic)
def parse(raw=None,series=SER,r=None):
    raw=fixture(series) if raw is None else raw
    return m.parse_candidate(series,raw,rec(raw,series) if r is None else r,"2025-01-01","2025-01-31")
class PilotLayout(unittest.TestCase):
    def test_legacy_outer_layout_isolated(self):
        c=parse();self.assertEqual(len(c.rows),5);self.assertEqual(c.rows[0][2],"1111")
    def test_candidate_without_legacy_wrapper(self):
        self.assertEqual(len(parse(fixture(wraps=False)).selected),5)
    def test_no_candidate_class_fails(self):
        with self.assertRaises(m.Reject):parse(fixture(no_class=True))
    def test_duplicate_candidate_fails(self):
        with self.assertRaises(m.Reject):parse(fixture(duplicate=True))
    def test_nested_table_in_candidate_fails(self):
        with self.assertRaises(m.Reject):parse(fixture(nested=True))
    def test_malformed_cell_in_candidate_fails(self):
        with self.assertRaises(m.Reject):parse(fixture(malformed=True))
    def test_fake_header_outside_target_ignored(self):
        raw=fixture().replace(b'<body>',b'<body><table><tr><td>Year-Month</td><td>Week 1</td></tr></table>')
        self.assertEqual(len(parse(raw).rows),5)
    def test_title_and_units_still_required(self):
        raw=fixture().replace(b'Thousand Barrels',b'Million Barrels')
        with self.assertRaises(m.Reject):parse(raw)
    def test_real_receipt_first_series_read_only(self):
        raw=fixture()
        c=parse(raw,r=rec(raw,synthetic=False))
        self.assertFalse(c.receipt.synthetic);self.assertEqual(c.release_date,"2025-01-31")
        db=sqlite3.connect(":memory:")
        try:
            m.setup_memory(db)
            with self.assertRaises(m.Reject):m.stage_memory(db,c)
            self.assertEqual(db.execute("select count(*) from eia_captures").fetchone()[0],0)
        finally:db.close()
    def test_real_receipt_other_series_denied(self):
        raw=fixture(OTHER)
        with self.assertRaises(m.Reject):parse(raw,OTHER,rec(raw,OTHER,False))
    def test_synthetic_memory_still_works(self):
        db=sqlite3.connect(":memory:")
        try:m.setup_memory(db);self.assertEqual(m.stage_memory(db,parse())["status"],"new_raw")
        finally:db.close()
    def test_digest_still_required(self):
        raw=fixture()
        with self.assertRaises(m.Reject):parse(raw,r=replace(rec(raw),sha256="0"*64))
    def test_release_not_publication_timestamp(self):
        c=parse();self.assertEqual(c.release_date,"2025-01-31");self.assertEqual(c.receipt.received_at,AT)
if __name__=="__main__":unittest.main(verbosity=2)
