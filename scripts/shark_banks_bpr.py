#!/usr/bin/env python3
"""Public CFTC BPR acquisition, separate from COT. No credentials/dependencies.
Run only in the independently authorized BPR job; never in Collector.
"""
import argparse
import calendar
import datetime as dt
import hashlib
import html
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import tempfile
import urllib.request
from zoneinfo import ZoneInfo

VERSION = "SCI-A56.6"
ROOT = "https://www.cftc.gov/MarketReports/BankParticipation/"
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
CONTRACTS = {
    "EUR": "CME EURO FX", "GBP": "CME BRITISH POUND",
    "JPY": "CME JAPANESE YEN", "CHF": "CME SWISS FRANC",
    "AUD": "CME AUSTRALIAN DOLLAR", "NZD": "CME NZ DOLLAR",
    "CAD": "CME CANADIAN DOLLAR", "VIX": "E VIX FUTURES",
    "US30": "CBT DJIA X $5", "US500": "CME E-MINI S&P 500",
    "NAS100": "CME NASDAQ MINI", "XAUUSD": "CMX GOLD",
    "XAGUSD": "CMX SILVER", "USOIL": "NYME WTI-PHYSICAL",
    "UKOIL": "NYME BRENT LAST DAY",
}
FX = "EUR GBP AUD NZD JPY CAD CHF".split()
MARKETS = ("EURUSD GBPUSD AUDUSD NZDUSD USDJPY USDCAD USDCHF EURGBP EURJPY EURCHF "
           "EURCAD EURAUD EURNZD GBPJPY GBPCHF GBPCAD GBPAUD GBPNZD AUDJPY AUDCAD "
           "AUDCHF AUDNZD NZDJPY NZDCAD NZDCHF CADJPY CADCHF CHFJPY XAUUSD XAGUSD "
           "US500 NAS100 US30 VIX DXY GER30 USOIL UKOIL").split()

def norm(s):
    return " ".join(s.split()).upper()

class Report(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.parts = [], []
        self.row = self.cell = None
    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
    def handle_data(self, data):
        self.parts.append(data)
        if self.cell is not None:
            self.cell.append(data)
    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append(norm(" ".join(self.cell)))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None
            self.cell = None

def integer(s, optional=False):
    if optional and not s:
        return None
    if not re.fullmatch(r"\d{1,3}(?:,\d{3})+|\d+", s):
        raise ValueError("Invalid count: " + s)
    return int(s.replace(",", ""))

def group(cells):
    if len(cells) < 5:
        raise ValueError("Short bank row")
    count, long, short = integer(cells[0], True), integer(cells[1]), integer(cells[3])
    return {"bankCount": count, "long": long, "short": short, "net": long-short}

def parse(raw, month):
    doc = Report()
    doc.feed(raw.decode("utf-8-sig"))
    alltext = norm(" ".join(doc.parts))
    if not re.search(r"REPORT\s+FUTURES\s+IN\s+CONTRACT", alltext):
        raise ValueError("Not a futures-only BPR")
    m = re.search(r"REPORT\s+DATE\s*:\s*(\d{1,2})/(\d{1,2})/(\d{4})", alltext)
    if not m:
        raise ValueError("Missing report date")
    mm, dd, yy = map(int, m.groups())
    date = dt.date(yy, mm, dd)
    if date.strftime("%Y-%m") != month or date.weekday() != 1 or not 1 <= dd <= 14:
        raise ValueError("Unexpected report date: " + str(date))
    result = {}
    labels = {norm(v): k for k,v in CONTRACTS.items()}
    for i, row in enumerate(doc.rows):
        if not row or row[0] not in labels:
            continue
        key = labels[row[0]]
        if key in result:
            raise ValueError("Duplicate contract: " + key)
        if len(row) != 8 or row[1] != "U.S.":
            raise ValueError("Unexpected first bank row: " + key)
        oi = integer(row[7])
        if not oi or i+2 >= len(doc.rows):
            raise ValueError("Missing open interest or rows")
        us = group(row[2:7])
        # CFTC may leave the commodity column blank or omit it with rowspan.
        non = doc.rows[i+1][:]
        if len(non) == 8 and not non[0]:
            non.pop(0)
        if not non or non.pop(0) != "NON U.S.":
            raise ValueError("Missing non-US row")
        non = group(non)
        total = doc.rows[i+2][:]
        # Explicit blank commodity cell or rowspan; blank bank type is distinct from count.
        if len(total) == 8 and not total[0]:
            total.pop(0)
        if not total or total.pop(0) != "":
            raise ValueError("Missing aggregate row: " + key)
        total = group(total)
        for k in ("long", "short"):
            if us[k]+non[k] != total[k] or total[k] > oi:
                raise ValueError("Inconsistent totals: " + key)
        if us["bankCount"] is not None and non["bankCount"] is not None and total["bankCount"] != us["bankCount"]+non["bankCount"]:
            raise ValueError("Inconsistent bank counts: " + key)
        for g in (us, non, total):
            g["netShareOfOiPct"] = 100*g["net"]/oi
        result[key] = {"reportDate": date.isoformat(), "openInterest": oi,
                       "us": us, "nonUs": non, "total": total}
    if set(result) != set(CONTRACTS):
        raise ValueError("Incomplete selected universe: "+str(sorted(set(CONTRACTS)-set(result))))
    return result

def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".bpr-")
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def load(month, archive):
    year, m = map(int, month.split("-"))
    url = ROOT+"dea"+MONTHS[m-1]+str(year)[-2:]+"f"
    req = urllib.request.Request(url, headers={"User-Agent":"REMURA-BPR/1.0 (public monthly report)"})
    with urllib.request.urlopen(req,timeout=30) as resp:
        if resp.geturl() != url:
            raise ValueError("Unexpected source redirect")
        raw = resp.read(4_000_001)
    if len(raw)>4_000_000:
        raise ValueError("Unexpected report size")
    # Keep only verified snapshots; preserve revisions by content hash.
    data = parse(raw,month)
    digest = hashlib.sha256(raw).hexdigest()
    filename = archive/(month+"-"+digest+".html")
    if not filename.exists():
        atomic(filename,raw)
    elif hashlib.sha256(filename.read_bytes()).hexdigest()!=digest:
        raise ValueError("Archive hash mismatch")
    return {"month":month,"source":url,"sha256":digest,
            "retrievedAtUtc":dt.datetime.now(dt.timezone.utc).isoformat(),"contracts":data}

def legs(m):
    if len(m)==6 and m[:3] in FX+["USD"] and m[3:] in FX+["USD"]:
        return [(label,k) for label,k in (("Base",m[:3]),("Quota",m[3:])) if k!="USD"]
    return [("Futures di riferimento",m)]

def page(bundle):
    esc = lambda x: html.escape(str(x),quote=True)
    f = lambda n: "N/D" if n is None else format(n,",").replace(",",".")
    current, previous = bundle["current"],bundle["previous"]
    sections = []
    for m in MARKETS:
        s = ['<section class="market"><h2>'+esc(m)+'</h2>']
        for label,k in legs(m):
            if k not in CONTRACTS:
                s.append("<p>N/D — riferimento non disponibile</p>")
                continue
            c,p = current["contracts"][k],previous["contracts"][k]
            s.append("<h3>"+esc(label+" · "+CONTRACTS[k])+"</h3>")
            s.append("<p>Open interest: "+f(c["openInterest"])+"</p>")
            s.append("<div class='scroll'><table><thead><tr><th>Gruppo</th><th>Banche</th><th>Long</th><th>Short</th><th>Netto</th><th>Δ netto</th><th>Netto % OI</th></tr></thead><tbody>")
            for g,l in (("us","USA"),("nonUs","Non USA"),("total","Totale")):
                n,o = c[g],p[g]
                cells=[f(n["bankCount"]),f(n["long"]),f(n["short"]),f(n["net"]),f(n["net"]-o["net"]),format(n["netShareOfOiPct"],".2f")+"%"]
                s.append("<tr><th>"+l+"</th>"+"".join("<td>"+esc(x)+"</td>" for x in cells)+"</tr>")
            s.append("</tbody></table></div>")
        s.append("</section>")
        sections.append("".join(s))
    sources = " · ".join('<a href="'+esc(d["source"])+'">'+esc(d["month"])+'</a>' for d in (current,previous))
    date = next(iter(current["contracts"].values()))["reportDate"]
    old = next(iter(previous["contracts"].values()))["reportDate"]
    return ("<!doctype html><html lang='it'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>REMURA Shark Banks</title><style>body{font:16px system-ui;background:#101820;color:#edf4fa;padding:16px;max-width:1000px;margin:auto}section{border:1px solid #354450;border-radius:12px;padding:12px;margin:12px 0}h3{font-size:15px;color:#a6c5dc}input{font:inherit;width:100%;box-sizing:border-box;padding:12px}table{border-collapse:collapse;white-space:nowrap;width:100%}td,th{padding:9px;text-align:right;border-bottom:1px solid #354450}th:first-child{text-align:left}.scroll{overflow:auto}a{color:#8ed2ff}</style>"
            "<small>"+VERSION+" · "+esc(bundle["generatedItaly"])+"</small><h1>Shark Banks</h1><p>36/38 mercati · 15 riferimenti · "
            +esc(date)+" vs "+esc(old)+"</p><p>Posizioni aggregate, anche di copertura; non segnali. Cross: gambe separate. Brent NYMEX è un proxy. "
            "La data del report non è la data di acquisizione. Se il mese atteso non è presente, controllare il calendario CFTC.</p><p>Fonti: "+sources+"</p><p id='freshness' data-month='"+esc(current["month"])+"'>Ultimo mese acquisito: "+esc(current["month"])+"</p>"
            "<label for='q'>Cerca mercato</label><input id='q' placeholder='EURUSD, USOIL…'>"+"".join(sections)
            +"<script>document.getElementById('q').addEventListener('input',e=>{let q=e.target.value.trim().toUpperCase();document.querySelectorAll('.market').forEach(x=>x.hidden=!x.querySelector('h2').textContent.includes(q))});const f=document.getElementById('freshness'),m=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Rome',year:'numeric',month:'2-digit'}).format(new Date());if(m>f.dataset.month){f.textContent+=' · Mese corrente non ancora acquisito: consultare calendario CFTC';f.style.color='#f1c47b'}</script></html>").encode()

def main():
    a = argparse.ArgumentParser()
    a.add_argument("--state-dir",type=Path,required=True)
    a.add_argument("--month",help="YYYY-MM; defaults to current Rome month")
    a.add_argument("--force",action="store_true",help="explicit manual refresh of archived month")
    args = a.parse_args()
    now = dt.datetime.now(ZoneInfo("Europe/Rome"))
    month = args.month or now.strftime("%Y-%m")
    first = dt.date.fromisoformat(month+"-01")
    prev = (first-dt.timedelta(days=1)).strftime("%Y-%m")
    state = args.state_dir
    latest = state/"latest.json"
    if latest.exists():
        old = json.loads(latest.read_text())
        if not args.force and old.get("current",{}).get("month")==month and (state/"shark-banks.html").exists():
            print("Already acquired:",month)
            return
        if old.get("current",{}).get("month","")>month:
            raise ValueError("Refusing to replace current page with older month")
    current = load(month,state/"raw")
    previous = load(prev,state/"raw")
    bundle = {"schema":"remura.bpr.v1","version":VERSION,
              "generatedItaly":now.isoformat(),"current":current,"previous":previous}
    # Commit immutable bundle first, then replace page atomically. No COT writes.
    encoded = json.dumps(bundle,indent=2).encode()
    atomic(state/"snapshots"/(month+"-"+current["sha256"]+"-"+previous["sha256"]+".json"),encoded)
    atomic(state/"shark-banks.html",page(bundle))
    atomic(latest,encoded)
    print("BPR acquired:",month,current["sha256"])

if __name__ == "__main__":
    main()
