#!/usr/bin/env python3
"""Acquire official CSI total-return index levels as an unpublished research candidate.

The CSIndex public endpoint exposes daily index close levels. This collector
accepts a series only when the provider's returned name explicitly identifies a
total-return index. It writes candidate CSVs locally in the workflow runner and
commits only a coverage/hash audit unless a redistribution licence is explicitly
approved by the repository owner.
"""
from __future__ import annotations
import csv, hashlib, io, json, os, time, math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/index-pit/cn"
CANDIDATE_DIR = OUT / "csi-tri-candidate"
AUDIT = OUT / "csi-tri-source-audit.json"
BASE = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
REFERER = "https://www.csindex.com.cn/"
USER_AGENT = "Mozilla/5.0 (compatible; InvestmentLabResearch/1.0; +https://github.com/yuweijia1992/demo)"
# Codes are separate total-return indexes, not price indexes or ETFs.
INDEXES = {
    "H00300": {"name": "CSI 300 Total Return", "start": "2005-01-01"},
    "H00905": {"name": "CSI 500 Total Return", "start": "2007-01-15"},
    "H00852": {"name": "CSI 1000 Total Return", "start": "2014-10-17"},
    "H00985": {"name": "CSI All Share Total Return", "start": "2005-01-01"},
}
FIELDS = ["date","index_code","index_name_cn","index_name_en","close","change_pct","source_url"]
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": USER_AGENT, "Referer": REFERER, "Accept":"application/json,text/plain,*/*"})

def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()

def chunks(start: date, end: date):
    # The official endpoint accepts an explicit start/end date range. Query the
    # complete history in one request per index instead of issuing 20+ annual
    # requests that can stall a scheduled CI build.
    yield start, end

def parse_day(value):
    raw = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y/%m/%d"):
        try: return datetime.strptime(raw[:10], fmt).date().isoformat()
        except ValueError: pass
    return None

def get_payload(index_code, start, end):
    params = {"indexCode":index_code,"startDate":start.strftime("%Y%m%d"),"endDate":end.strftime("%Y%m%d")}
    last = None
    for attempt in range(3):
        try:
            r = SESSION.get(BASE, params=params, timeout=30)
            r.raise_for_status()
            payload = r.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                raise ValueError(f"Unexpected response schema: {type(payload).__name__}")
            return payload, r.url
        except Exception as exc:
            last = exc
            if attempt < 2: time.sleep(2 ** attempt)
    raise RuntimeError(f"{index_code} {start}..{end} request failed: {last}")

def month_serial(period):
    year, month = map(int, period.split("-"))
    return year * 12 + month - 1

def previous_period(period):
    serial = month_serial(period) - 1
    year, month0 = divmod(serial, 12)
    return f"{year:04d}-{month0 + 1:02d}"

def build_month_end_candidate(index_code, ordered, request_url):
    """Select the last observed trading day each calendar month; calculate returns only across adjacent months."""
    monthly_level = {}
    for row in ordered:
        period = row["date"][:7]
        monthly_level[period] = row  # rows are sorted; last observation is the month's last trading day

    periods = sorted(monthly_level)
    expected_periods = []
    if periods:
        for serial in range(month_serial(periods[0]), month_serial(periods[-1]) + 1):
            year, month0 = divmod(serial, 12)
            expected_periods.append(f"{year:04d}-{month0 + 1:02d}")
    missing_periods = [p for p in expected_periods if p not in monthly_level]

    fields = ["month", "index_code", "month_end_trade_date", "month_end_close",
              "previous_month", "previous_month_end_trade_date", "previous_month_end_close",
              "return_pct", "source_url"]
    out = CANDIDATE_DIR / f"{index_code.lower()}-month-end-candidate.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for period in periods:
        current = monthly_level[period]
        prior_period = previous_period(period)
        prior = monthly_level.get(prior_period)
        ret = ""
        if prior is not None:
            ret = f"{(float(current['close']) / float(prior['close']) - 1.0) * 100.0:.12g}"
        rows.append({
            "month": period,
            "index_code": index_code,
            "month_end_trade_date": current["date"],
            "month_end_close": current["close"],
            "previous_month": prior_period if prior is not None else "",
            "previous_month_end_trade_date": prior["date"] if prior is not None else "",
            "previous_month_end_close": prior["close"] if prior is not None else "",
            "return_pct": ret,
            "source_url": request_url,
        })
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    return_rows = [r for r in rows if r["return_pct"] != ""]
    return {
        "monthly_candidate_file": str(out.relative_to(ROOT)),
        "monthly_candidate_sha256": sha256_bytes(out.read_bytes()),
        "month_end_observations": len(rows),
        "month_end_start": periods[0] if periods else None,
        "month_end_end": periods[-1] if periods else None,
        "month_end_sampling_method": "Last observed official trading-day close in each calendar month; no interpolation or forward fill.",
        "monthly_return_observations": len(return_rows),
        "calendar_months_missing": missing_periods,
        "monthly_return_policy": "Return is calculated only when the immediately preceding calendar month has a month-end observation; otherwise return_pct is blank.",
    }


def percentile(values, p):
    ordered = sorted(values)
    if not ordered:
        return None
    pos = (len(ordered) - 1) * p
    lo = int(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] * (hi - pos) + ordered[hi] * (pos - lo)

def audit_h00300_overlap(month_end_candidate):
    """Compare official candidate monthly TRI returns with the existing raw matrix field.

    This is a comparison-only audit. It does not overwrite or promote either series.
    """
    source_path = ROOT / "data/investment-monthly.csv"
    result = {
        "status": "NOT_RUN",
        "source_matrix": "data/investment-monthly.csv",
        "source_field": "csi300_total_return_pct",
        "candidate_month_end_file": month_end_candidate["monthly_candidate_file"],
        "candidate_month_end_sha256": month_end_candidate["monthly_candidate_sha256"],
        "source_matrix_sha256": None,
        "overlap_observations": 0,
        "overlap_start": None,
        "overlap_end": None,
        "return_unit": "percentage_points",
        "candidate_minus_existing_bias_pp": None,
        "mean_absolute_error_pp": None,
        "median_absolute_error_pp": None,
        "rmse_pp": None,
        "p95_absolute_error_pp": None,
        "max_absolute_error_pp": None,
        "correlation": None,
        "sign_agreement_share": None,
        "share_abs_error_gt_0_25pp": None,
        "share_abs_error_gt_0_50pp": None,
        "share_abs_error_gt_1_00pp": None,
        "interpretation": "Comparison only; do not replace raw monthly return values without source and methodology review.",
        "independence_assessment": "NOT_PROVEN. Near-exact agreement establishes strong series consistency, but the official endpoint and existing archived series may share the same underlying provider history; this is not an independent third-party validation."
    }
    if not source_path.exists():
        result["status"] = "SOURCE_MATRIX_MISSING"
        return result

    result["source_matrix_sha256"] = sha256_bytes(source_path.read_bytes())
    candidate_path = ROOT / month_end_candidate["monthly_candidate_file"]
    with candidate_path.open(encoding="utf-8-sig", newline="") as f:
        candidate_rows = list(csv.DictReader(f))
    candidate = {}
    for row in candidate_rows:
        value = row.get("return_pct", "")
        if value is None or str(value).strip() == "":
            continue
        try:
            candidate[row["month"]] = float(value)
        except (TypeError, ValueError):
            continue

    paired = []
    with source_path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            month = str(row.get("date") or "").strip()[:7]
            raw_value = row.get("csi300_total_return_pct")
            if month not in candidate or raw_value is None or str(raw_value).strip() == "":
                continue
            try:
                existing = float(str(raw_value).replace(",", ""))
            except (TypeError, ValueError):
                continue
            if math.isfinite(existing):
                paired.append((month, candidate[month], existing))

    if not paired:
        result["status"] = "NO_OVERLAP"
        return result

    paired.sort(key=lambda item: item[0])
    candidate_returns = [item[1] for item in paired]
    existing_returns = [item[2] for item in paired]
    diffs = [a - b for a, b in zip(candidate_returns, existing_returns)]
    abs_diffs = [abs(x) for x in diffs]
    mean_candidate = sum(candidate_returns) / len(candidate_returns)
    mean_existing = sum(existing_returns) / len(existing_returns)
    cov = sum((a - mean_candidate) * (b - mean_existing) for a, b in zip(candidate_returns, existing_returns))
    var_a = sum((a - mean_candidate) ** 2 for a in candidate_returns)
    var_b = sum((b - mean_existing) ** 2 for b in existing_returns)
    corr = cov / math.sqrt(var_a * var_b) if var_a > 0 and var_b > 0 else None
    result.update({
        "status": "COMPARISON_COMPLETE_REVIEW_REQUIRED" if len(paired) >= 100 else "INSUFFICIENT_OVERLAP",
        "overlap_observations": len(paired),
        "overlap_start": paired[0][0],
        "overlap_end": paired[-1][0],
        "candidate_minus_existing_bias_pp": sum(diffs) / len(diffs),
        "mean_absolute_error_pp": sum(abs_diffs) / len(abs_diffs),
        "median_absolute_error_pp": percentile(abs_diffs, 0.50),
        "rmse_pp": math.sqrt(sum(x * x for x in diffs) / len(diffs)),
        "p95_absolute_error_pp": percentile(abs_diffs, 0.95),
        "max_absolute_error_pp": max(abs_diffs),
        "correlation": corr,
        "sign_agreement_share": sum(1 for a, b in zip(candidate_returns, existing_returns) if (a > 0) == (b > 0)) / len(paired),
        "share_abs_error_gt_0_25pp": sum(x > 0.25 for x in abs_diffs) / len(abs_diffs),
        "share_abs_error_gt_0_50pp": sum(x > 0.50 for x in abs_diffs) / len(abs_diffs),
        "share_abs_error_gt_1_00pp": sum(x > 1.00 for x in abs_diffs) / len(abs_diffs),
    })
    return result

def fetch_index(index_code, spec, end_date):
    start = date.fromisoformat(spec["start"])
    records = {}
    duplicate_dates = 0
    names = {"cn":set(),"en":set()}
    urls = []
    response_hashes = []
    errors = []
    for lo, hi in chunks(start, end_date):
        try:
            payload, request_url = get_payload(index_code, lo, hi)
            urls.append(request_url)
            response_hashes.append(sha256_bytes(json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")))
            for item in payload["data"]:
                if not isinstance(item, dict): continue
                code = str(item.get("indexCode","")).strip().upper()
                day = parse_day(item.get("tradeDate"))
                close = item.get("close")
                if code and code != index_code: raise ValueError(f"Index code mismatch: requested {index_code}, got {code}")
                try: value = float(str(close).replace(",",""))
                except (TypeError,ValueError): continue
                if not day or value <= 0: continue
                cn = str(item.get("indexNameCnAll") or item.get("indexNameCn") or "").strip()
                en = str(item.get("indexNameEnAll") or item.get("indexNameEn") or "").strip()
                names["cn"].add(cn); names["en"].add(en)
                if day in records:
                    duplicate_dates += 1
                records[day] = {
                    "date":day, "index_code":index_code, "index_name_cn":cn, "index_name_en":en,
                    "close":f"{value:.10g}", "change_pct":str(item.get("changePct") or ""),
                    "source_url":request_url,
                }
            time.sleep(.15)
        except Exception as exc:
            errors.append({"start":lo.isoformat(),"end":hi.isoformat(),"error":str(exc)[:500]})
    cn_names = sorted(x for x in names["cn"] if x)
    en_names = sorted(x for x in names["en"] if x)
    name_text = " ".join(cn_names + en_names).lower()
    tri_name_verified = ("全收益" in name_text) or ("total return" in name_text)
    ordered = [records[k] for k in sorted(records)]
    local_path = CANDIDATE_DIR / f"{index_code.lower()}-daily-candidate.csv"
    local_path.parent.mkdir(parents=True,exist_ok=True)
    with local_path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=FIELDS); w.writeheader(); w.writerows(ordered)
    body = local_path.read_bytes()
    month_end = build_month_end_candidate(index_code, ordered, urls[-1] if urls else BASE)
    overlap_reconciliation = audit_h00300_overlap(month_end) if index_code == "H00300" else None
    monthly_ready = (
        month_end["month_end_observations"] >= 100
        and month_end["monthly_return_observations"] == month_end["month_end_observations"] - 1
        and month_end["calendar_months_missing"] == []
    )
    return {
        "index_code":index_code,"expected_name":spec["name"],"provider_names_cn":cn_names,"provider_names_en":en_names,
        "series_identity_check":"PASS_TOTAL_RETURN_NAME" if tri_name_verified else "FAIL_NAME_NOT_CONFIRMED_AS_TOTAL_RETURN",
        "rows":len(ordered),"start":ordered[0]["date"] if ordered else None,"end":ordered[-1]["date"] if ordered else None,
        "duplicate_dates_removed":duplicate_dates,"chronological":list(records)==sorted(records),
        "candidate_file":str(local_path.relative_to(ROOT)),"candidate_sha256":sha256_bytes(body),
        **month_end,
        "overlap_reconciliation": overlap_reconciliation,
        "monthly_sampling_quality":"PASS_CONSECUTIVE_MONTH_ENDS" if monthly_ready else "REVIEW_MONTH_END_SAMPLING",
        "response_chunks":len(response_hashes),"response_hashes":response_hashes[:50],
        "query_urls":urls[:20],"errors":errors,
        "minimum_rows_required": {"H00300":4000,"H00905":4000,"H00852":2500,"H00985":4500}.get(index_code,1000),
        "status":"CANDIDATE_READY" if ordered and len(ordered) >= {"H00300":4000,"H00905":4000,"H00852":2500,"H00985":4500}.get(index_code,1000) and tri_name_verified and not errors and monthly_ready else "PARTIAL_OR_IDENTITY_REVIEW",
    }

def main():
    end_date = datetime.now(timezone.utc).date()
    results = {}
    for code,spec in INDEXES.items():
        print(f"Collecting {code} {spec['name']} from {spec['start']} to {end_date}",flush=True)
        try: results[code]=fetch_index(code,spec,end_date)
        except Exception as exc: results[code]={"index_code":code,"status":"REQUEST_FAILED","error":str(exc)}
        print(json.dumps(results[code],ensure_ascii=False),flush=True)
    ready = all(results.get(c,{}).get("status")=="CANDIDATE_READY" for c in ("H00905","H00852","H00985"))
    licence = os.getenv("CSI_INDEX_REPUBLISH_LICENSE_APPROVED","").strip().upper()=="YES"
    rights_review = {
        "status": "BLOCKED_PENDING_WRITTEN_CONFIRMATION",
        "public_endpoint_access_is_not_a_redistribution_license": True,
        "sse_official_fee_directory_url": "https://www.sse.com.cn/services/tradingservice/charge/ssecharge/",
        "sse_fee_directory_updated": "2026-11",
        "sse_fee_directory_evidence": "The Shanghai Stock Exchange fee directory lists CSI Index Authorization and Data Service Fees and describes services including index authorization and index data.",
        "provider_report_rights_example_url": "https://oss-ch.csindex.com.cn/home_research/20260320165037-2026%E5%B9%B42%E6%9C%88%E4%B8%AD%E8%AF%81ESG%E6%9C%88%E6%8A%A5.pdf",
        "provider_report_rights_evidence": "An official CSIndex report states that its report and contained information are CSIndex intellectual property and prohibits reproduction without written permission; this is evidence of a conservative rights posture, not a substitute for API-specific terms.",
        "written_confirmation_required": True,
        "questions": [
            "Confirm personal/internal research and backtesting use rights for these historical daily TRI levels.",
            "Confirm private raw-data storage and retention rights.",
            "Confirm public GitHub Pages display, public CSV download, and API redistribution rights separately.",
            "Confirm whether derived monthly returns, charts, and portfolio performance summaries may be publicly disclosed.",
            "Confirm the fee, historical revision policy, methodology version, and attribution requirements for each index."
        ]
    }
    audit = {
        "schema_version":"1.1.0","generated_at_utc":datetime.now(timezone.utc).isoformat(),
        "rights_review": rights_review,
        "provider":"China Securities Index Co. (CSIndex) official public index performance endpoint",
        "endpoint":BASE,"method":"Daily close level; monthly value must be sampled from the final available trading day of each month. No missing values are filled.",
        "required_indexes":["H00905","H00852","H00985"],
        "indexes":results,
        "coverage_gate":"PASS_CANDIDATE_SERIES_COLLECTED" if ready else "INCOMPLETE_OR_IDENTITY_REVIEW",
        "publication_gate":"PASS_EXPLICIT_LICENCE_APPROVED" if licence else "BLOCKED_RIGHTS_REVIEW",
        "public_data_policy":"Candidate daily and month-end CSVs remain in the ephemeral runner and are not committed or published. Public endpoint access is not treated as a redistribution licence; only this audit is committed unless written rights are confirmed and CSI_INDEX_REPUBLISH_LICENSE_APPROVED=YES is deliberately configured after review.",
        "rights_review_status": rights_review["status"],
        "limitations":[
            "A successful official endpoint fetch establishes source and coverage, not a licence to redistribute bulk historical index levels.",
            "Only the provider's returned index names can confirm that a code represents a total-return index; otherwise the series is rejected from the TRI universe.",
            "This collector does not insert data into the live portfolio return matrix. A separate review must confirm naming, return-index methodology, history start and data-use rights.",
            "No ETF proxy, price index, or reconstructed dividend yield is substituted for an official total-return index."
        ]
    }
    OUT.mkdir(parents=True,exist_ok=True)
    AUDIT.write_text(json.dumps(audit,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"coverage_gate":audit["coverage_gate"],"publication_gate":audit["publication_gate"],"indexes":{k:{x:v.get(x) for x in ("status","rows","start","end","series_identity_check","candidate_sha256")} for k,v in results.items()}},ensure_ascii=False,indent=2))
    if not ready: raise SystemExit(2)

if __name__=="__main__": main()
