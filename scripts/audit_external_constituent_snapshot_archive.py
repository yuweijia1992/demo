#!/usr/bin/env python3
"""Audit monthly China/HK index constituent snapshots without redistributing them.

The source archive is a third-party GitHub project. This script records immutable
source commit, month coverage, hashes and quality flags only; it deliberately
does not copy ticker/name rows into this public repository.
"""
from __future__ import annotations
import csv, hashlib, io, json, os, re, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/index-pit/normalized/china-hk-membership-candidate-audit.json"
REPO="yfiua/index-constituents"
API="https://api.github.com"
RAW="https://raw.githubusercontent.com/yfiua/index-constituents"
USER_AGENT="InvestmentResearchDataAudit/1.0 (public-source provenance audit)"
INDEXES={
 "csi300":{"name":"沪深300","start":"2023-07","pattern":r"^\d{6}\.(SZ|SS|BJ)$","expected_members":300,
           "upstream_source":"CSIndex public constituent XLS endpoint, archived monthly by yfiua"},
 "csi500":{"name":"中证500","start":"2024-02","pattern":r"^\d{6}\.(SZ|SS|BJ)$","expected_members":500,
           "upstream_source":"CSIndex public constituent XLS endpoint, archived monthly by yfiua"},
 "csi1000":{"name":"中证1000","start":"2025-04","pattern":r"^\d{6}\.(SZ|SS|BJ)$","expected_members":1000,
           "upstream_source":"CSIndex public constituent XLS endpoint, archived monthly by yfiua"},
 "hsi":{"name":"恒生指数","start":"2023-07","pattern":r"^\d{4,5}\.HK$","expected_members":None,
        "upstream_source":"Bloomberg HSI members page, historical archive maintained by yfiua"}
}

def get(url,timeout=25):
    headers={"User-Agent":USER_AGENT,"Accept":"application/vnd.github+json, text/csv, */*"}
    # Actions supplies a short-lived token; use it for GitHub REST metadata calls
    # to avoid the two unauthenticated requests being blocked by shared-IP limits.
    if url.startswith(API+"/"):
        token=os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            headers["Authorization"]=f"Bearer {token}"
    req=Request(url,headers=headers)
    for attempt in range(3):
        try:
            with urlopen(req,timeout=timeout) as r:
                return r.status,r.read()
        except HTTPError as e:
            if e.code==404:return 404,b""
            if e.code==403 and e.headers.get("X-RateLimit-Remaining")=="0":
                if attempt==2:
                    raise RuntimeError("GitHub API rate limit exhausted; provide GITHUB_TOKEN to the audit job.") from e
            elif attempt==2:
                raise
        except (URLError,TimeoutError):
            if attempt==2: raise
        time.sleep(1.5*(attempt+1))
    return 599,b""

def month_range(start,end):
    y,m=map(int,start.split("-")); ey,em=map(int,end.split("-"))
    out=[]
    while (y,m)<=(ey,em):
        out.append(f"{y:04d}-{m:02d}")
        m+=1
        if m==13:y,m=y+1,1
    return out

def prior_complete_month():
    now=datetime.now(timezone.utc)
    y,m=now.year,now.month-1
    if m==0:y,m=y-1,12
    return f"{y:04d}-{m:02d}"

def audit_one(code,month,commit):
    year,mon=month.split("-")
    path=f"docs/{year}/{mon}/constituents-{code}.csv"
    url=f"{RAW}/{commit}/{path}"
    try:
        status,raw=get(url)
    except Exception as e:
        return {"index_code":code,"month":month,"path":path,"url":url,"status":"FETCH_ERROR","error":str(e)}
    if status!=200:
        return {"index_code":code,"month":month,"path":path,"url":url,"status":"MISSING","http_status":status}
    digest=hashlib.sha256(raw).hexdigest()
    try:
        text=raw.decode("utf-8-sig")
        rows=list(csv.DictReader(io.StringIO(text)))
    except Exception as e:
        return {"index_code":code,"month":month,"path":path,"url":url,"status":"PARSE_ERROR","sha256":digest,"error":str(e)}
    symbols=[(r.get("Symbol") or "").strip() for r in rows]
    names=[(r.get("Name") or "").strip() for r in rows]
    counts=Counter(s for s in symbols if s)
    duplicates=sorted(s for s,n in counts.items() if n>1)
    pattern=re.compile(INDEXES[code]["pattern"])
    invalid=sorted({s for s in symbols if not s or not pattern.fullmatch(s)})
    expected=INDEXES[code]["expected_members"]
    count_warning=bool(expected and len(rows)!=expected)
    flags=[]
    if duplicates:flags.append("DUPLICATE_SYMBOLS")
    if invalid:flags.append("INVALID_SYMBOL_FORMAT")
    if any(not n for n in names):flags.append("BLANK_COMPANY_NAME")
    if count_warning:flags.append("MEMBER_COUNT_DEVIATION")
    return {"index_code":code,"month":month,"path":path,"url":url,"status":"AUDITED",
        "sha256":digest,"rows":len(rows),"unique_symbols":len(set(symbols)),
        "duplicate_symbol_count":len(duplicates),
        "invalid_symbol_count":len(invalid),
        "blank_name_rows":sum(not n for n in names),"expected_member_count":expected,
        "member_count_deviation":count_warning,"quality_flags":flags}

def main():
    status,raw=get(f"{API}/repos/{REPO}")
    if status!=200:raise RuntimeError(f"Cannot read upstream repository metadata: HTTP {status}")
    meta=json.loads(raw.decode("utf-8"))
    commit_status,commit_raw=get(f"{API}/repos/{REPO}/commits/main")
    if commit_status!=200:raise RuntimeError(f"Cannot pin upstream main commit: HTTP {commit_status}")
    commit=json.loads(commit_raw.decode("utf-8"))["sha"]
    end=prior_complete_month()
    tasks=[(code,m) for code,spec in INDEXES.items() for m in month_range(spec["start"],end)]
    results=[]
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures=[pool.submit(audit_one,code,m,commit) for code,m in tasks]
        for f in as_completed(futures):results.append(f.result())
    results.sort(key=lambda x:(x["index_code"],x["month"]))
    summaries={}
    for code,spec in INDEXES.items():
        rows=[x for x in results if x["index_code"]==code]
        found=[x for x in rows if x["status"]=="AUDITED"]
        missing=[x["month"] for x in rows if x["status"]=="MISSING"]
        summaries[code]={"name":spec["name"],"upstream_source":spec["upstream_source"],
            "start_month":spec["start"],"cutoff_month":end,"expected_months":len(rows),
            "found_months":len(found),"missing_months":missing,
            "first_found_month":found[0]["month"] if found else None,
            "last_found_month":found[-1]["month"] if found else None,
            "total_membership_observations":sum(x.get("rows",0) for x in found),
            "min_members_per_snapshot":min((x["rows"] for x in found),default=None),
            "max_members_per_snapshot":max((x["rows"] for x in found),default=None),
            "snapshots_with_invalid_symbols":sum(bool(x.get("invalid_symbol_count")) for x in found),
            "snapshots_with_duplicates":sum(bool(x.get("duplicate_symbol_count")) for x in found),
            "snapshots_with_member_count_deviation":sum(x.get("member_count_deviation",False) for x in found)}
    license_info=meta.get("license") or {}
    audit={"schema_version":"1.0.0","generated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status":"REFERENCE_ONLY_UNDERLYING_DATA_RIGHTS_UNVERIFIED",
        "source_repository":REPO,"source_repository_url":f"https://github.com/{REPO}",
        "source_commit":commit,"source_pushed_at":meta.get("pushed_at"),
        "repository_license":{"spdx_id":license_info.get("spdx_id"),"name":license_info.get("name"),
            "license_url":license_info.get("url"),
            "scope_note":"Apache-2.0 applies to the upstream repository's licensed work; it does not by itself establish redistribution rights for underlying CSI/Bloomberg index constituent data."},
        "underlying_index_data_rights":"UNVERIFIED_PENDING_PROVIDER_CONFIRMATION",
        "redistribution":"BLOCKED_DO_NOT_COPY_RAW_CONSTITUENT_ROWS_TO_PUBLIC_REPOSITORY",
        "backtest_use":"REFERENCE_ONLY_NOT_APPROVED_FOR_PRODUCTION_PIT_BACKTEST",
        "indexes":summaries,
        "snapshot_audits":results,
        "weights":{"available":False,"rows":0,"note":"Source CSVs contain Symbol and Name only; no constituent weights, float factors, shares or market-cap fields."},
        "quality_findings":[
            {"index_code":"csi500","type":"SYMBOL_SUFFIX_CONVERSION_ANOMALY",
             "affected_snapshots":summaries["csi500"]["snapshots_with_invalid_symbols"],
             "invalid_symbol_observations":sum(x.get("invalid_symbol_count",0) for x in results if x["index_code"]=="csi500" and x["status"]=="AUDITED"),
             "details":"The upstream parser appends .SZ to any source symbol beginning with 0 or 3. This corrupts Hong Kong codes such as 0020.HK into 0020.HK.SZ; the CSI500 monthly archive consequently contains over 500 rows in affected months. Do not use these snapshots as a valid CSI500 universe until corrected against the official source."}
        ],
        "official_acquisition_routes":[
            {"provider":"CIIS / China Securities Index","indexes":["沪深300","中证500","中证1000","中证全指"],
             "url":"https://www.ciis.com.hk/hongkong/en/idata/csifundamentaldata/index.shtml",
             "data":["daily close constituent weights","next-day weights","securities to be included","corporate actions","divisor"],
             "access":"licensed subscription; contact idata@ciis.com.hk"},
            {"provider":"CIIS Historical Data","indexes":["CSI family indices"],
             "url":"https://www.ciis.com.hk/hongkong/en/historicaldata1/index.shtml",
             "data":["official CSI index snapshot history","index end-of-day history"],
             "access":"licensed subscription; contact hd@ciis.com.hk; historical values and constituent weights are separate products"},
            {"provider":"Hang Seng Indexes","indexes":["恒生指数","恒生科技"],
             "url":"https://www.hsi.com.hk/en-hk/solutions/data-analytics/",
             "data":["constituent data packages","historical data","index data licensing"],
             "access":"official subscription/licensing"},
            {"provider":"Hang Seng Indexes public resources","indexes":["恒生指数","恒生科技"],
             "url":"https://www.hsi.com.hk/en-hk/indexes/",
             "data":["Index Reports","Index360 historical constituent changes","Total Return Index Series"],
             "access":"public reports and index resources; full historical data packages/licensing separately confirmed"},
            {"provider":"Nasdaq GIW","indexes":["Nasdaq-100"],
             "url":"https://indexes.nasdaq.com/",
             "data":["historical constituents","weights","corporate actions","pro forma data"],
             "access":"authenticated GIW Web Services"},
            {"provider":"S&P Dow Jones Indices / CRSP WRDS","indexes":["S&P 500"],
             "url":"https://github.com/fja05680/sp500",
             "data":["curated third-party membership intervals; official/CRSP historical membership requires separate licensed access"],
             "access":"MIT-licensed third-party reconstruction; not official provider data"}
        ],
        "limitations":["Monthly snapshots do not identify the exact intra-month effective date or all interim changes.",
            "No stable issuer identifiers are supplied; ticker reuse and corporate actions require security-master mapping.",
            "CSI500 archive contains invalid symbols in at least some snapshots due to suffix conversion; all months are audited individually.",
            "Underlying data provider rights must be confirmed separately before redistributing data or using it as a production research universe.",
            "No historical constituent weights are present."]}
    OUT.parent.mkdir(parents=True,exist_ok=True)
    OUT.write_text(json.dumps(audit,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"status":audit["status"],"source_commit":commit,
        "indexes":{k:{"found_months":v["found_months"],"expected_months":v["expected_months"],
            "invalid_snapshots":v["snapshots_with_invalid_symbols"],"duplicate_snapshots":v["snapshots_with_duplicates"]}
            for k,v in summaries.items()},"weights":audit["weights"]},ensure_ascii=False,indent=2))

if __name__=="__main__":main()
