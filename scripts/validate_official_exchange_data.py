#!/usr/bin/env python3
"""Independent quality gates for official exchange margin and ETF-share datasets."""
import json, hashlib
from collections import Counter
from pathlib import Path
from datetime import date, datetime, timezone
ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"data"/"contrarian"
OUT=DATA/"official-exchange-qa.json"
def load(name):
    p=DATA/name
    if not p.exists(): raise FileNotFoundError(f"Required data file missing: {name}")
    raw=p.read_bytes()
    return json.loads(raw),hashlib.sha256(raw).hexdigest()
def main():
    report={"schema_version":"1.0","checks":{},"overall":"FAILED"}
    margin,msha=load("official-margin-daily.json")
    etf,esha=load("official-etf-shares-daily.json")
    mr=margin.get("rows",[]); er=etf.get("rows",[])
    md=[str(x.get("date","")) for x in mr]
    dup_m=sorted(d for d,n in Counter(md).items() if n>1)
    margin_bad=[]
    for x in mr:
        if not x.get("date") or x.get("sse_financing_balance_cny") is None or x.get("szse_financing_balance_cny") is None:
            margin_bad.append(x.get("date"))
            continue
        sse=float(x["sse_financing_balance_cny"]); sz=float(x["szse_financing_balance_cny"])
        if not (0<sse<5e12 and 0<sz<5e12):
            margin_bad.append([x.get("date"),"implausible balance"])
        if x.get("market_financing_balance_cny") is not None:
            expected=sse+sz
            if abs(float(x["market_financing_balance_cny"])-expected)>max(1,expected*1e-8):
                margin_bad.append(x.get("date"))
    keys=[(str(x.get("date","")),str(x.get("code",""))) for x in er]
    dup_e=sorted(k for k,n in Counter(keys).items() if n>1)
    bad_e=[]; expected={"510300":"SSE","510500":"SSE","510050":"SSE","159915":"SZSE","512100":"SSE","588000":"SSE"}
    seen=set()
    for x in er:
        code=str(x.get("code","")); seen.add(code)
        try:
            date.fromisoformat(str(x.get("date","")))
            if float(x.get("shares",0))<=0: raise ValueError("non-positive shares")
        except Exception: bad_e.append([x.get("date"),code])
        if code not in expected or x.get("exchange")!=expected.get(code):
            bad_e.append([x.get("date"),code,"exchange/code mismatch"])
    source_ok=(bool(margin.get("source")) and bool(etf.get("source"))
      and all(x.get("source_endpoint") and x.get("source_unit")=="10k_shares" for x in er))
    chronology_ok=(md==sorted(md)) and (keys==sorted(keys))
    trading_days=set(md)
    coverage={}
    orphan_dates=[]
    for code in sorted(expected):
        code_dates=sorted(d for d,k in keys if k==code)
        if code_dates:
            expected_days={d for d in trading_days if code_dates[0]<=d<=code_dates[-1]}
            observed=set(code_dates)
            coverage[code]={"observed_days":len(observed),"expected_market_days_in_observed_span":len(expected_days),
              "coverage":(len(observed & expected_days)/len(expected_days)) if expected_days else None,
              "first":code_dates[0],"last":code_dates[-1]}
            orphan_dates.extend(sorted(observed-trading_days))
        else:
            coverage[code]={"observed_days":0,"expected_market_days_in_observed_span":0,"coverage":0.0}
    margin_coverage=(len(mr)/margin.get("sse_rows")) if margin.get("sse_rows") else 0.0
    margin_start=min(md) if md else None
    margin_history_start_ok=margin_start=="2010-03-31"
    listing_start_ok={"159915":bool(coverage.get("159915",{}).get("first") and coverage["159915"]["first"]<="2016-12-01"),
      "588000":bool(coverage.get("588000",{}).get("first") and coverage["588000"]["first"]<="2020-11-16")}
    margin_gaps=margin.get("failures",[])
    etf_coverage_ok=all(v["coverage"] is not None and v["coverage"]>=0.98 for v in coverage.values())
    report.update({"generated_at":datetime.now(timezone.utc).isoformat(),
      "margin":{"rows":len(mr),"source_sse_rows":margin.get("sse_rows"),"matched_coverage":(len(mr)/margin.get("sse_rows")) if margin.get("sse_rows") else None,"unique_dates":len(set(md)),"duplicate_dates":len(dup_m),
        "bad_rows":len(set(map(str,margin_bad))),"matched_coverage":margin_coverage,"unmatched_exchange_dates":len(margin_gaps),"start":min(md) if md else None,"end":max(md) if md else None,"history_start_expected_2010_03_31":margin_history_start_ok,"sha256":msha},
      "etf":{"rows":len(er),"codes_seen":sorted(seen),"duplicate_date_code_keys":len(dup_e),
        "bad_rows":len(bad_e),"source_metadata_present":source_ok,"per_code_trading_day_coverage":coverage,"dates_not_in_margin_calendar":len(orphan_dates),"listing_start_checks":listing_start_ok,"sha256":esha},
      "checks":{"margin_unique_date":not dup_m,"margin_exchange_pair_and_sum":not margin_bad,
        "margin_date_coverage_complete":margin_coverage>=0.999 and not margin_gaps and margin_history_start_ok,
        "etf_unique_date_code":not dup_e,"etf_positive_shares_and_exchange_mapping":not bad_e,
        "etf_trading_day_coverage_at_least_98pct":etf_coverage_ok,"etf_dates_align_to_margin_calendar":not orphan_dates,
        "etf_listing_history_start_dates":all(listing_start_ok.values()),
        "chronological_order":chronology_ok,"source_attribution":source_ok}})
    report["overall"]="PASS" if all(report["checks"].values()) and len(mr)>0 and len(er)>0 and seen==set(expected) else "FAILED"
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if report["overall"]!="PASS": raise SystemExit(1)
if __name__=="__main__": main()
