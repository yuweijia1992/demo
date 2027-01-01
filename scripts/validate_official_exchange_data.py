#!/usr/bin/env python3
"""Independent quality gates for official exchange margin and ETF-share datasets."""
import json, hashlib
from collections import Counter
from pathlib import Path
from datetime import date, datetime, timezone

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"data"/"contrarian"
OUT=DATA/"official-exchange-qa.json"
ETF_LISTING_DATES={
 "510050":"2005-02-23","510300":"2012-05-28","510500":"2013-03-15",
 "159915":"2011-09-20","512100":"2016-11-04","588000":"2020-11-16"}
ETF_OFFICIAL_STARTS={
 "510050":"2012-01-01","510300":"2012-05-28","510500":"2013-03-15",
 "159915":"2016-12-08","512100":"2016-11-04","588000":"2020-11-16"}
ETF_EXPECTED_FIRST={"510050":"2012-01-04","510300":"2012-05-28","510500":"2013-03-15","159915":"2016-12-08","512100":"2016-11-04","588000":"2020-11-16"}
ETF_LISTING_DATE_SOURCES={"512100":"https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-31/512100_20260331_H7TX.pdf"}
ETF_EXCHANGES={"510300":"SSE","510500":"SSE","510050":"SSE",
 "159915":"SZSE","512100":"SSE","588000":"SSE"}
def load(name):
 p=DATA/name
 if not p.exists(): raise FileNotFoundError(f"Required data file missing: {name}")
 raw=p.read_bytes()
 return json.loads(raw),hashlib.sha256(raw).hexdigest()
def safe_load(name):
 try: return load(name)
 except Exception: return ({},None)
def main():
 report={"schema_version":"2.0","generated_at":datetime.now(timezone.utc).isoformat(),
  "listing_date_sources":ETF_LISTING_DATE_SOURCES,
  "checks":{},"overall":"FAILED"}
 margin,msha=safe_load("official-margin-daily.json")
 etf,esha=safe_load("official-etf-shares-daily.json")
 east,easha=safe_load("eastmoney-margin-crosscheck.json")
 estimated,estsha=safe_load("etf-estimated-history.json")
 ths,thsha=safe_load("margin-third-party-crosscheck.json")
 archive,arsha=safe_load("etf-third-party-archive-audit.json")
 proxy,proxysha=safe_load("market-margin-estimated-proxy.json")
 mr=margin.get("rows",[]); er=etf.get("rows",[])
 proxy_rows=proxy.get("rows",[])
 estimated_rows=estimated.get("rows",[])
 estimated_separate=bool(estimated_rows) and estimated.get("strategy_eligible") is False and all(x.get("data_tier")=="estimated" and x.get("strategy_eligible") is False for x in estimated_rows)
 official_contains_estimated=any(x.get("data_tier")=="estimated" or x.get("quality")=="estimated" for x in er)
 md=[str(x.get("date","")) for x in mr]
 dup_m=sorted(d for d,n in Counter(md).items() if n>1)
 margin_bad=[]
 for x in mr:
  try:
   date.fromisoformat(str(x.get("date","")))
   sse=float(x["sse_financing_balance_cny"]); sz=float(x["szse_financing_balance_cny"])
   if not (0<sse<5e12 and 0<=sz<5e12): raise ValueError("implausible exchange financing balance")
   if x.get("szse_source_unit")!="100m_CNY_and_100m_shares":
    raise ValueError("SZSE source unit missing or not normalized from 亿元/亿股")
   sz_short=float(x["szse_short_balance_cny"])
   sz_total=float(x["szse_total_margin_balance_cny"])
   if min(float(x["szse_financing_buy_cny"]),float(x["szse_short_sell_volume"]),
          float(x["szse_short_volume"]),sz_short)<0:
    raise ValueError("negative SZSE exchange field")
   if abs(sz_total-sz-sz_short)>max(2_000_000,sz_total*1e-6):
    raise ValueError("SZSE total does not reconcile to financing plus short balance")
   expected=sse+sz
   if abs(float(x.get("market_financing_balance_cny",0))-expected)>max(1,expected*1e-8):
    raise ValueError("market sum mismatch")
   expected_total=float(x["sse_total_margin_balance_cny"])+sz_total
   if abs(float(x.get("market_total_margin_balance_cny",0))-expected_total)>max(1,expected_total*1e-8):
    raise ValueError("market total margin balance sum mismatch")
  except Exception as exc: margin_bad.append([x.get("date"),str(exc)])
 margin_gaps=margin.get("failures",[])
 sse_rows=margin.get("sse_rows") or 0
 margin_coverage=len(mr)/sse_rows if sse_rows else 0.0
 margin_start=min(md) if md else None
 margin_history_start_ok=margin_start=="2010-03-31"
 keys=[(str(x.get("date","")),str(x.get("code",""))) for x in er]
 dup_e=sorted(k for k,n in Counter(keys).items() if n>1)
 bad_e=[]; seen=set(); prelisting=[]
 for x in er:
  code=str(x.get("code","")); seen.add(code)
  try:
   d=date.fromisoformat(str(x.get("date","")))
   if float(x.get("shares",0))<=0: raise ValueError("non-positive shares")
   if code not in ETF_LISTING_DATES: raise ValueError("unexpected ETF code")
   if d<date.fromisoformat(ETF_LISTING_DATES[code]): prelisting.append([str(d),code])
  except Exception as exc: bad_e.append([x.get("date"),code,str(exc)])
  if code not in ETF_EXCHANGES or x.get("exchange")!=ETF_EXCHANGES.get(code):
   bad_e.append([x.get("date"),code,"exchange/code mismatch"])
 source_ok=bool(margin.get("source") and etf.get("source")) and all(
  x.get("source_endpoint") and x.get("source_unit")=="10k_shares" for x in er)
 chronology_ok=(md==sorted(md)) and (keys==sorted(keys))
 # Use the market-wide margin calendar plus explicit unmatched dates.
 calendar=sorted(set(md) | {str(x.get('date')) for x in margin_gaps if x.get('date')})
 file_official_floors=etf.get("official_data_available_from",{})
 floor_metadata_mismatches={
  code:{"reported":file_official_floors.get(code),"verified":floor}
  for code,floor in ETF_OFFICIAL_STARTS.items()
  if file_official_floors.get(code)!=floor
 }
 # Use the verified exchange archive registry for coverage calculations. A stale
 # metadata label in an old output file must not distort measured row coverage.
 official_floors=ETF_OFFICIAL_STARTS
 coverage={}; first_checks={}; listing_gaps={}
 for code in sorted(ETF_LISTING_DATES):
  dates=sorted(d for d,k in keys if k==code)
  floor=official_floors.get(code,ETF_OFFICIAL_STARTS[code])
  listing=ETF_LISTING_DATES[code]
  if dates:
   expected_days=[d for d in calendar if floor<=d<=dates[-1]]
   observed=set(dates)
   cov=len(observed.intersection(expected_days))/len(expected_days) if expected_days else None
   expected_first=ETF_EXPECTED_FIRST.get(code)
   if expected_first is None:
    expected_first=next((d for d in calendar if d>=floor),None)
   first_checks[code]={"observed_first":dates[0],"expected_first_market_day":expected_first,
    "pass":expected_first is not None and dates[0]==expected_first}
   listing_gaps[code]={"listing_date":listing,"official_archive_floor":floor,
    "calendar_days_before_official_archive":(date.fromisoformat(floor)-date.fromisoformat(listing)).days}
   coverage[code]={"rows":len(dates),"first":dates[0],"last":dates[-1],
    "official_archive_floor":floor,"trading_day_coverage":cov,
    "expected_trading_days":len(expected_days)}
  else:
   coverage[code]={"rows":0,"official_archive_floor":floor,"trading_day_coverage":0.0}
   first_checks[code]={"observed_first":None,"expected_first_market_day":None,"pass":False}
 etf_coverage_ok=all(v.get("trading_day_coverage") is not None and v["trading_day_coverage"]>=0.98 for v in coverage.values())
 listing_start_ok=all(v.get("pass") for v in first_checks.values())
 no_prelisting=not prelisting
 etf_dates=set(d for d,k in keys)
 margin_dates=set(md)
 orphan=sorted(etf_dates-margin_dates) if margin_dates else []
 east_rows=east.get("rows",[])
 east_dates=[str(x.get("date","")) for x in east_rows]
 east_duplicates=len(east_dates)-len(set(east_dates))
 east_first=min(east_dates) if east_dates else None
 east_ok=east.get("status")=="SUCCESS" and len(east_rows)>=3000 and east_first=="2010-03-31" and east_duplicates==0 and bool(east.get("raw_payload_sha256"))
 proxy_dates=[str(x.get("date","")) for x in proxy_rows]
 proxy_duplicate_dates=len(proxy_dates)-len(set(proxy_dates))
 proxy_tier_ok=bool(proxy_rows) and proxy.get("data_tier")=="third_party_derived_estimate" and proxy.get("is_official") is False and proxy.get("strategy_eligible") is False and all(x.get("data_tier")=="third_party_derived_estimate" and x.get("is_official") is False and x.get("strategy_eligible") is False for x in proxy_rows)
 proxy_volumes_unfilled=all(x.get("szse_short_volume_est") is None and x.get("szse_short_sell_volume_est") is None for x in proxy_rows)
 proxy_numeric_ok=all(
  all(x.get(k) is None or float(x.get(k))>=0 for k in (
   "szse_financing_balance_cny_est","szse_financing_buy_cny_est",
   "szse_short_balance_cny_est","szse_total_margin_balance_cny_est"))
  for x in proxy_rows
 )
 proxy_reconciled=sum(1 for x in proxy_rows if x.get("quality_status")=="ESTIMATE_RECONCILED")
 proxy_flagged=sum(1 for x in proxy_rows if x.get("quality_status")=="ESTIMATE_FLAGGED")

 ths_rows=ths.get("rows",[])
 ths_ok=ths.get("status")=="SUCCESS" and len(ths_rows)>0
 east_by_date={x.get("date"):x for x in east_rows}
 ths_east_diffs=[]
 for x in ths_rows:
  y=east_by_date.get(x.get("date"))
  if y and y.get("eastmoney_financing_balance_cny") is not None:
   a=float(y["eastmoney_financing_balance_cny"]); b=float(x["ths_market_financing_balance_cny"])
   ths_east_diffs.append({"date":x["date"],"eastmoney_cny":a,"ths_cny":b,
    "difference_cny":b-a,"difference_pct":(b-a)/a if a else None})
 ths_east_max_pct=max((abs(x["difference_pct"] or 0) for x in ths_east_diffs),default=None)
 ths_overlap=ths.get("official_overlap_count",0)
 ths_diffs=ths.get("comparisons",[])
 ths_max_pct=max((abs(x.get("difference_pct") or 0) for x in ths_diffs),default=None)
 archive_ok=archive.get("status")=="SUCCESS" and archive.get("raw_csv_sha256")
 archive_stats=archive.get("selected_codes",{})
 archive_159915=archive_stats.get("159915",{})
 estimated_dates=sorted(str(x.get("date","")) for x in estimated_rows if x.get("date"))
 estimated_first=estimated_dates[0] if estimated_dates else None
 estimated_last=estimated_dates[-1] if estimated_dates else None
 official_159915_floor=official_floors.get("159915",ETF_OFFICIAL_STARTS["159915"])
 estimated_to_official_gap_days=(date.fromisoformat(official_159915_floor)-date.fromisoformat(estimated_last)).days-1 if estimated_last else None
 archive_510300_overlap=archive.get("510300_official_overlap_count",0)
 archive_diffs=archive.get("510300_comparisons",[])
 archive_max_abs=max((abs(x.get("difference_shares",0)) for x in archive_diffs),default=None)
 archive_159915_est=archive.get("159915_estimated_rows",0)
 report.update({
  "margin":{"rows":len(mr),"sse_source_rows":sse_rows,"matched_coverage":margin_coverage,
   "duplicate_dates":len(dup_m),"bad_rows":len(margin_bad),"unmatched_exchange_dates":len(margin_gaps),
   "failure_examples":margin_gaps[:10],"start":margin_start,"end":max(md) if md else None,
   "expected_start":"2010-03-31","history_start_pass":margin_history_start_ok,"sha256":msha},
  "etf":{"rows":len(er),"codes_seen":sorted(seen),"duplicate_date_code_keys":len(dup_e),
   "bad_rows":len(bad_e),"prelisting_rows":len(prelisting),"source_metadata_present":source_ok,
   "per_code_coverage":coverage,"per_code_first_day_checks":first_checks,
   "listing_date_vs_official_archive_gap":listing_gaps,
   "reported_official_archive_floors":file_official_floors,
   "verified_official_archive_floors":official_floors,
   "floor_metadata_mismatches":floor_metadata_mismatches,
   "sha256":esha},
  "margin_proxy":{"rows":len(proxy_rows),"status":proxy.get("status"),
   "data_tier":proxy.get("data_tier"),"is_official":proxy.get("is_official"),
   "strategy_eligible":proxy.get("strategy_eligible"),
   "first":min(proxy_dates) if proxy_dates else None,"last":max(proxy_dates) if proxy_dates else None,
   "duplicate_dates":proxy_duplicate_dates,"reconciled_rows":proxy_reconciled,
   "flagged_rows":proxy_flagged,"volumes_left_null":proxy_volumes_unfilled,
   "sha256":proxysha},
  "cross_checks":{
   "eastmoney_margin":{"status":east.get("status"),"rows":len(east_rows),
    "first":east_first,"last":max(east_dates) if east_dates else None,
    "duplicate_dates":east_duplicates,"raw_payload_sha256":east.get("raw_payload_sha256"),
    "report_sha256":easha},
   "ths_vs_eastmoney":{"overlap_count":len(ths_east_diffs),
    "max_abs_difference_pct":ths_east_max_pct,"comparisons":ths_east_diffs},
   "ths_margin":{"status":ths.get("status"),"rows":len(ths_rows),
    "official_overlap_count":ths_overlap,"max_abs_difference_pct":ths_max_pct,
    "report_sha256":thsha,"raw_page_sha256":ths.get("page_sha256",[])},
   "etf_archive":{"status":archive.get("status"),"raw_csv_sha256":archive.get("raw_csv_sha256"),
    "report_sha256":arsha,"159915":archive_159915,
    "159915_estimated_rows":archive_159915_est,"estimated_dataset_rows":len(estimated_rows),
    "estimated_159915_first":estimated_first,"estimated_159915_last":estimated_last,
    "estimated_to_official_archive_gap_days":estimated_to_official_gap_days,
    "estimated_dataset_sha256":estsha,"estimated_dataset_separate":estimated_separate,
    "official_series_contains_estimated":official_contains_estimated,
    "510300_official_overlap_count":archive_510300_overlap,
    "510300_max_abs_difference_shares":archive_max_abs}
  },
  "checks":{
   "margin_unique_date":not dup_m,
   "margin_exchange_pair_and_sum":len(mr)>0 and not margin_bad,
   "margin_date_coverage_at_least_99_9pct":margin_coverage>=0.999 and not margin_gaps and margin_history_start_ok,
   "etf_unique_date_code":not dup_e,
   "etf_positive_shares_and_exchange_mapping":len(er)>0 and not bad_e,
   "etf_trading_day_coverage_at_least_98pct":etf_coverage_ok,
   "etf_first_observation_matches_each_official_archive_floor":listing_start_ok,
   "no_etf_observations_before_fund_listing":no_prelisting,
   "chronological_order":chronology_ok,
   "source_attribution":source_ok,
   "margin_proxy_separate_from_official":proxy_tier_ok and not any(x.get("data_tier")=="third_party_derived_estimate" for x in mr),
   "margin_proxy_does_not_invent_short_volumes":proxy_volumes_unfilled,
   "margin_proxy_estimated_components_nonnegative_or_null":proxy_numeric_ok,
   "eastmoney_free_full_history_crosscheck_available":east_ok,
   "ths_free_recent_margin_crosscheck_available":ths_ok,
   "ths_and_eastmoney_overlap_matches_within_5bps":len(ths_east_diffs)>0 and ths_east_max_pct is not None and ths_east_max_pct<=0.0005,
   "etf_public_archive_crosscheck_available":archive_ok and archive_159915_est>0,
   "159915_estimates_separated_from_official_series":estimated_separate and not official_contains_estimated,
   "510300_archive_overlap_available":archive_510300_overlap>0,
   "510300_archive_values_reconcile_within_10000_shares":archive_max_abs is not None and archive_max_abs<=10000,
   "ths_crosscheck_matches_official_within_5bps_when_overlapping":(ths_overlap==0 or (ths_max_pct is not None and ths_max_pct<=0.0005))
  }
 })
 # Data integrity and source-tier checks are hard gates. Historical coverage is
 # reported separately: an incomplete official archive is a real limitation,
 # but should not be misclassified as malformed data or stop audit publication.
 core_check_names={
  "margin_unique_date","margin_exchange_pair_and_sum",
  "etf_unique_date_code","etf_positive_shares_and_exchange_mapping",
  "etf_first_observation_matches_each_official_archive_floor",
  "no_etf_observations_before_fund_listing","chronological_order","source_attribution",
  "159915_estimates_separated_from_official_series"
 }
 core_pass=all(report["checks"].get(k) is True for k in core_check_names) and len(mr)>0 and len(er)>0 and seen==set(ETF_LISTING_DATES)
 coverage_check_names={"margin_date_coverage_at_least_99_9pct","etf_trading_day_coverage_at_least_98pct"}
 cross_check_warnings=[k for k,v in report["checks"].items() if k not in core_check_names and k not in coverage_check_names and v is not True]
 coverage_warnings=[]
 if not report["checks"].get("margin_date_coverage_at_least_99_9pct"):
  coverage_warnings.append("official_SZSE_margin_history_incomplete")
 if not report["checks"].get("etf_trading_day_coverage_at_least_98pct"):
  coverage_warnings.append("official_ETF_share_archive_coverage_below_98pct")
 report["core_checks_passed"]=sum(report["checks"].get(k) is True for k in core_check_names)
 report["core_checks_total"]=len(core_check_names)
 if floor_metadata_mismatches:
  cross_check_warnings.append("etf_official_archive_floor_metadata_stale_in_source_file")
 report["cross_check_warnings"]=cross_check_warnings
 report["coverage_warnings"]=coverage_warnings
 report["data_integrity_status"]="PASS" if core_pass else "FAILED"
 report["completeness_status"]="COMPLETE" if not coverage_warnings else "PARTIAL_OFFICIAL_HISTORY"
 if core_pass:
  if coverage_warnings and cross_check_warnings:
   report["overall"]="PASS_INTEGRITY_PARTIAL_COVERAGE_AND_CROSSCHECK_WARNINGS"
  elif coverage_warnings:
   report["overall"]="PASS_INTEGRITY_PARTIAL_COVERAGE"
  elif cross_check_warnings:
   report["overall"]="PASS_WITH_CROSSCHECK_WARNINGS"
  else:
   report["overall"]="PASS"
 else:
  report["overall"]="FAILED"
 OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 print(json.dumps(report,ensure_ascii=False,indent=2))
 if not core_pass: raise SystemExit(1)
if __name__=="__main__": main()
