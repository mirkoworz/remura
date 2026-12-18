"""R2-NEW.060: bounded Treasury v2 refresh and read-only overlap QA."""
import argparse,json,os,sqlite3,stat
from datetime import datetime,timedelta
from decimal import Decimal
from pathlib import Path
from collectors import treasury_auctions_updated as v2
from engine.storage import Store,stamp
from engine.quota import QuotaManager

VERSION="R2-NEW.060"
PAIRS=(("offering_amt","offering_amt"),("total_accepted","grand_total_par_awarded"),
       ("total_tendered","grand_total_par_recog"),
       ("primary_dealer_accepted","prim_deal_comp_par_awarded"),
       ("direct_bidder_accepted","dir_bid_comp_par_awarded"),
       ("indirect_bidder_accepted","indir_bid_comp_par_awarded"),
       ("bid_to_cover_ratio","bid_to_cover_ratio"),("high_yield","high_yield"),
       ("high_investment_rate","investment_rate"))

def plan(at,days=14):
    if type(days) is not int or not 1<=days<=90:raise ValueError("window")
    end=datetime.fromisoformat(stamp(at)).date()
    return (end-timedelta(days=days-1)).isoformat(),end.isoformat()

def compare(old,new):
    common=old.keys()&new.keys()
    fields={}
    for a,b in PAIRS:
        counts=dict(equal=0,different=0,both_missing=0,one_missing=0)
        for k in common:
            x,y=old[k][a],new[k][b]
            if x is None and y is None:state="both_missing"
            elif x is None or y is None:state="one_missing"
            else:state="equal" if Decimal(x)==Decimal(y) else "different"
            counts[state]+=1
        fields[a+":"+b]=counts
    return {"old":len(old),"new":len(new),"common":len(common),
            "old_only":len(old.keys()-new.keys()),"new_only":len(new.keys()-old.keys()),
            "fields":fields,"merged":False}

def latest(path,a,b):
    with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True) as c:
        rows=c.execute("""SELECT r.auction_date,r.cusip,r.payload FROM auction_rows r
          JOIN auction_captures c ON c.id=r.capture_id WHERE r.auction_date BETWEEN ? AND ?
          ORDER BY c.received_at,c.id""",(a,b)).fetchall()
    return {(d,k):json.loads(p) for d,k,p in rows}

def run(archive,quota,at,days=14,*,capture=v2.collect):
    a,b=plan(at,days)
    result=capture(archive,quota,a,b)
    return {"version":VERSION,"start":a,"end":b,**result}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--days",type=int,default=14)
    p.add_argument("--plan-only",action="store_true")
    p.add_argument("--compare",nargs=2,metavar=("START","END"))
    a=p.parse_args()
    at=v2.now()
    private=a.root/"private"
    db=private/"treasury-auctions-updated.sqlite"
    try:
        if a.compare:
            x,y=a.compare
            v2.query(x,y,at)
            print(json.dumps(compare(latest(private/"treasury-auctions.sqlite",x,y),latest(db,x,y)),sort_keys=True));return 0
        if a.plan_only:
            print(json.dumps({"version":VERSION,"plan":plan(at,a.days)}));return 0
        os.umask(0o077)
        st=db.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise ValueError("archive permissions")
        main_db=a.root/"data/remura.sqlite"
        if not main_db.is_file():raise ValueError("main archive")
        result=run(Store(db),QuotaManager(Store(main_db),a.root/"config/quotas.json"),at,a.days)
        print(json.dumps(result,sort_keys=True));return 0 if result["status"] in ("ok","already_captured") else 1
    except Exception as e:
        print(json.dumps({"version":VERSION,"status":"error","type":type(e).__name__}));return 1
if __name__=="__main__":raise SystemExit(main())
