#!/usr/bin/env python3
"""Normalize existing US index membership sources into the repository PIT schema.

This preserves source semantics: S&P 500 rows are source-provided intervals;
Nasdaq-100 rows are point-in-time snapshots, not inferred intervals. Unknown
source URLs, legal rights, issuer identifiers and constituent weights stay blank.
"""
from __future__ import annotations
import csv, hashlib, json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/"data/index-pit"
US=BASE/"us"
OUT=BASE/"normalized"
SCHEMA=BASE/"schemas/index-membership.csv"
WEIGHT_SCHEMA=BASE/"schemas/index-weights.csv"
SP=US/"sp500-membership-intervals-fja.csv"
NDX=US/"nasdaq100-membership-snapshots-wikipedia.csv"
WEIGHTS=BASE/"normalized/index-weights-us.csv"
MEMBERSHIP=OUT/"index-membership-us.csv"
AUDIT=OUT/"membership-normalization-audit.json"

MEMBER_FIELDS=["index_id","index_name","security_id","ticker_asof","company_name","exchange","country","valid_from","valid_to","notice_date","announcement_date","effective_date","source_provider","source_document_id","source_url","raw_file","raw_sha256","license","methodology_version","revision_id","qa_status","qa_notes"]

def sha(p:Path)->str:
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()

def read_csv(p:Path):
    with p.open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))

def iso_date(value:str, label:str):
    if not value: return None
    try:
        datetime.strptime(value,"%Y-%m-%d")
    except ValueError as e:
        raise ValueError(f"{label}: invalid ISO date {value!r}") from e
    return value

def main():
    schema_header=next(csv.reader(SCHEMA.open(encoding="utf-8-sig",newline="")))
    if schema_header!=MEMBER_FIELDS:
        raise RuntimeError("Normalized membership fields no longer match canonical schema")
    weight_header=next(csv.reader(WEIGHT_SCHEMA.open(encoding="utf-8-sig",newline="")))
    sp_rows=read_csv(SP); ndx_rows=read_csv(NDX)
    sp_sha,ndx_sha=sha(SP),sha(NDX)
    out=[]
    sp_by_ticker=defaultdict(list)
    for i,r in enumerate(sp_rows,2):
        ticker=(r.get("ticker") or "").strip()
        if not ticker: raise RuntimeError(f"S&P row {i}: empty ticker")
        start=iso_date((r.get("start_date") or "").strip(),f"S&P row {i} start_date")
        end=iso_date((r.get("end_date") or "").strip(),f"S&P row {i} end_date")
        if not start: raise RuntimeError(f"S&P row {i}: missing start_date")
        if end and end<start: raise RuntimeError(f"S&P row {i}: end_date precedes start_date")
        sp_by_ticker[ticker].append((start,end or "9999-12-31"))
        out.append({
            "index_id":"SP500","index_name":"S&P 500","security_id":"ticker:"+ticker,
            "ticker_asof":ticker,"company_name":(r.get("company") or "").strip(),"exchange":"","country":"US",
            "valid_from":start,"valid_to":end or "","notice_date":"","announcement_date":"",
            "effective_date":start,"source_provider":"FJA05680_GitHub",
            "source_document_id":"S&P 500 Ticker Intervals.csv","source_url":"https://github.com/fja05680/sp500/blob/master/S%26P%20500%20Ticker%20Intervals.csv","raw_file":str(SP.relative_to(ROOT)),
            "raw_sha256":sp_sha,"license":"MIT (upstream repository; see preserved LICENSE)","methodology_version":"upstream_interval_definition",
            "revision_id":"","qa_status":"THIRD_PARTY_SOURCE_LICENSED",
            "qa_notes":"MIT-licensed upstream FJA05680 dataset; curated third-party reconstruction, not a direct S&P provider feed. No notice/announcement date or permanent issuer ID inferred."
        })
    overlaps=[]
    for ticker,intervals in sp_by_ticker.items():
        intervals.sort()
        for a,b in zip(intervals,intervals[1:]):
            if b[0]<a[1]: overlaps.append({"ticker":ticker,"previous":a,"next":b})
    if overlaps: raise RuntimeError(f"S&P intervals overlap for {len(overlaps)} ticker pairs; review before normalization")

    ndx_snapshot_dates=[]
    ndx_memberships=0
    ndx_unique=set()
    for i,r in enumerate(ndx_rows,2):
        date=iso_date((r.get("date") or "").strip(),f"Nasdaq-100 row {i} date")
        if not date: raise RuntimeError(f"Nasdaq-100 row {i}: missing snapshot date")
        if ndx_snapshot_dates and date<=ndx_snapshot_dates[-1]:
            raise RuntimeError("Nasdaq-100 snapshot dates must be strictly increasing")
        ndx_snapshot_dates.append(date)
        tickers=[x.strip() for x in (r.get("tickers") or "").split(",") if x.strip()]
        if len(tickers)!=len(set(tickers)): raise RuntimeError(f"Nasdaq-100 snapshot {date}: duplicate ticker")
        if not 90<=len(tickers)<=110: raise RuntimeError(f"Nasdaq-100 snapshot {date}: implausible member count {len(tickers)}")
        for ticker in tickers:
            ndx_memberships+=1; ndx_unique.add(ticker)
            out.append({
                "index_id":"NDX100","index_name":"Nasdaq-100","security_id":"ticker:"+ticker,
                "ticker_asof":ticker,"company_name":(r.get("company") or "").strip(),"exchange":"","country":"US",
                "valid_from":"","valid_to":"","notice_date":"","announcement_date":"",
                "effective_date":date,"source_provider":"Wikipedia_snapshot_archive",
                "source_document_id":NDX.name,"source_url":"","raw_file":str(NDX.relative_to(ROOT)),
                "raw_sha256":ndx_sha,"license":"UNVERIFIED","methodology_version":"snapshot_only",
                "revision_id":"","qa_status":"UNVERIFIED_PROVENANCE",
                "qa_notes":"Discrete source snapshot only; effective_date is the snapshot observation date, not a membership-change date. No continuous validity inferred."
            })
    out.sort(key=lambda x:(x["index_id"],x["effective_date"] or x["valid_from"],x["ticker_asof"]))
    OUT.mkdir(parents=True,exist_ok=True)
    with MEMBERSHIP.open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=MEMBER_FIELDS,lineterminator="\n")
        w.writeheader();w.writerows(out)
    # No constituent-weight source is present. Keep a schema-valid empty dataset.
    with WEIGHTS.open("w",encoding="utf-8",newline="") as f:
        csv.writer(f,lineterminator="\n").writerow(weight_header)
    audit={
        "schema_version":"1.0.0","generated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status":"NORMALIZED_US_MEMBERSHIP_ONLY_WEIGHTS_MISSING",
        "normalized_membership_file":str(MEMBERSHIP.relative_to(ROOT)),
        "normalized_membership_rows":len(out),
        "canonical_schema_file":str(SCHEMA.relative_to(ROOT)),
        "source_datasets":{
            "sp500":{"source_file":str(SP.relative_to(ROOT)),"raw_sha256":sp_sha,
                "source_rows":len(sp_rows),"normalized_interval_rows":len(sp_rows),
                "unique_tickers":len(sp_by_ticker),"first_start":min((r["start_date"] for r in sp_rows),default=None),
                "last_start":max((r["start_date"] for r in sp_rows),default=None),
                "last_end":max((r["end_date"] for r in sp_rows if r.get("end_date")),default=None),
                "open_intervals":sum(not r.get("end_date") for r in sp_rows),"overlap_pairs":len(overlaps),
                "source_provider_label":"FJA05680 GitHub upstream repository",
                "source_url":"https://github.com/fja05680/sp500/blob/master/S%26P%20500%20Ticker%20Intervals.csv","license":"MIT (upstream repository; license text preserved locally)",
                "semantics":"start_date is first membership date; end_date is first date no longer a member (exclusive); empty end_date means open interval. Company names preserved."},
            "nasdaq100":{"source_file":str(NDX.relative_to(ROOT)),"raw_sha256":ndx_sha,
                "source_rows":len(ndx_rows),"snapshot_count":len(ndx_snapshot_dates),
                "first_snapshot":min(ndx_snapshot_dates,default=None),"last_snapshot":max(ndx_snapshot_dates,default=None),
                "membership_observations":ndx_memberships,"unique_tickers":len(ndx_unique),
                "min_members_per_snapshot":min((len((r.get("tickers") or "").split(",")) for r in ndx_rows),default=None),
                "max_members_per_snapshot":max((len((r.get("tickers") or "").split(",")) for r in ndx_rows),default=None),
                "source_provider_label":"Wikipedia snapshot archive (row-level source URLs absent)",
                "source_url":None,"license":"UNVERIFIED",
                "semantics":"Each ticker/date is a discrete snapshot observation; valid_from/valid_to deliberately blank."}
        },
        "weights":{"normalized_file":str(WEIGHTS.relative_to(ROOT)),"schema_columns":len(weight_header),
            "data_rows":0,"status":"MISSING_NO_SOURCE_DATA",
            "note":"No historical constituent weights, float factors, index shares or market-cap weights were present in source inputs; no weights are fabricated."},
        "limitations":["Ticker is used only as a namespaced fallback security_id, not a verified permanent issuer identifier.",
            "Nasdaq-100 source URLs, upstream provenance and redistribution rights remain unverified; the S&P upstream repo has an MIT license copy and attribution note.",
            "No China/Hong Kong membership history or weights are included.",
            "Nasdaq-100 snapshot rows must not be treated as continuous membership intervals."]
    }
    AUDIT.write_text(json.dumps(audit,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"status":audit["status"],"normalized_rows":len(out),
        "sp500_intervals":len(sp_rows),"nasdaq100_snapshots":len(ndx_snapshot_dates),
        "nasdaq100_membership_observations":ndx_memberships,"weight_rows":0,
        "membership_file":str(MEMBERSHIP.relative_to(ROOT))},ensure_ascii=False,indent=2))

if __name__=="__main__": main()
