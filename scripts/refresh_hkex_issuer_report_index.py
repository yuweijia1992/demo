#!/usr/bin/env python3
"""Refresh HKEX annual-report locators and announcement dates for the five HK-only issuers.

The script stores official release dates and document links only. It does not
download or republish report PDFs and does not mark financial line items as
verified; those still require report-level reconciliation.
"""
from __future__ import annotations
import json, re, time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]
INDEX=ROOT/"data/valuation-model/issuer-report-index-49.json"
AUDIT=ROOT/"data/valuation-model/hkex-annual-report-locator-audit.json"
BASE="https://www1.hkexnews.hk"
TODAY=datetime.now(timezone.utc).date().strftime("%Y%m%d")
FROM="20210101"
# Stock IDs are HKEX title-search identifiers, not exchange ticker symbols.
HK_STOCK_IDS={
    "00700.HK":"7609",
    "02313.HK":"10132",
    "09988.HK":"1000015694",
    "09618.HK":"1000042149",
    "09626.HK":"1000087784",
}
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/132.0 Safari/537.36"

class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows=[]
        self.current=None
        self.anchor=None
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag.lower()=="tr":
            self.current={"text":"","links":[]}
        elif tag.lower()=="a" and self.current is not None:
            self.anchor={"text":"","href":a.get("href") or a.get("data-href") or a.get("data-url"),
                         "attrs":a}
    def handle_data(self, data):
        if self.current is not None:
            self.current["text"] += " " + data
        if self.anchor is not None:
            self.anchor["text"] += data
    def handle_endtag(self, tag):
        if tag.lower()=="a" and self.anchor is not None:
            self.current["links"].append(self.anchor)
            self.anchor=None
        elif tag.lower()=="tr" and self.current is not None:
            self.rows.append(self.current)
            self.current=None

def release_date(text):
    m=re.search(r"Release\s*Time\s*:?\s*(\d{2}/\d{2}/\d{4})\s+\d{2}:\d{2}",text,re.I)
    if not m: return None
    try: return datetime.strptime(m.group(1),"%d/%m/%Y").date().isoformat()
    except ValueError: return None

def fiscal_year(title):
    if not re.search(r"annual\s+report",title,re.I): return None
    # Typical HKEX titles: "ANNUAL REPORT 2025", "2025 ANNUAL REPORT".
    near=re.search(r"(?:annual\s+report\D{0,30}(20\d{2})|(20\d{2})\D{0,30}annual\s+report)",title,re.I)
    if near:
        return int(near.group(1) or near.group(2))
    # Some issuers include "for the year ended ... 31 December 2025".
    years=re.findall(r"20\d{2}",title)
    return int(years[-1]) if len(years)==1 else None

def search_url(stock_id):
    params={
        "category":"0","from":FROM,"lang":"EN","market":"SEHK","stockId":stock_id,
        "t1code":"40000","t2Gcode":"-1","t2code":"40100","to":TODAY,
    }
    return BASE+"/search/titlesearch.xhtml?"+urlencode(params)

def fetch_rows(url):
    req=Request(url,headers={"User-Agent":UA,"Accept":"text/html,application/xhtml+xml"})
    with urlopen(req,timeout=45) as response:
        raw=response.read()
        charset=response.headers.get_content_charset() or "utf-8"
    html=raw.decode(charset,errors="replace")
    parser=TableParser()
    parser.feed(html)
    return parser.rows, len(raw), html

def find_annual_reports(rows,code,search):
    found={}
    for row in rows:
        text=re.sub(r"\s+"," ",row.get("text","")).strip()
        day=release_date(text)
        for anchor in row.get("links",[]):
            title=re.sub(r"\s+"," ",anchor.get("text","")).strip()
            fy=fiscal_year(title)
            if not fy or fy not in range(2021,2026) or not day:
                continue
            href=anchor.get("href")
            doc_url=urljoin(BASE,href) if href else None
            item={
                "title":title,"announcementDate":day,"announcementId":None,
                "pdfUrl":doc_url if doc_url and re.search(r"\.pdf(?:\?|$)",doc_url,re.I) else None,
                "documentUrl":doc_url,"detailUrl":search,
                "source":"HKEXnews Listed Company Information Title Search",
                "sourceStockId":HK_STOCK_IDS[code],
                "verificationStatus":"official_release_date_and_document_locator_only_not_financial_content_verified",
            }
            previous=found.get(str(fy))
            # Keep the latest candidate only when multiple report links match a year.
            if previous is None or item["announcementDate"] > previous["announcementDate"]:
                found[str(fy)]=item
    return found

def main():
    if not INDEX.exists(): raise SystemExit(f"Missing index: {INDEX}")
    payload=json.loads(INDEX.read_text(encoding="utf-8"))
    records={x.get("code"):x for x in payload.get("records",[])}
    results={}
    for code,stock_id in HK_STOCK_IDS.items():
        search=search_url(stock_id)
        try:
            rows,size,html=fetch_rows(search)
            reports=find_annual_reports(rows,code,search)
            record=records.get(code)
            if record is None:
                # Some dual-listed issuers store a composite canonical code such
                # as "09988.HK / BABA". Match exact tokens, never substring-only.
                record=next((
                    item for item in payload.get("records", [])
                    if code in [part.strip() for part in str(item.get("code", "")).split("/")]
                ),None)
            if record is None: raise RuntimeError(f"{code} not present in issuer report index")
            original=record.get("annualReports") or {}
            for fy,item in reports.items(): original[fy]=item
            record["annualReports"]=original
            record["hkexStockId"]=stock_id
            record["officialSearchUrl"]=search
            record["hkexTitleSearchBytes"]=size
            count=sum(bool(original.get(str(y))) for y in range(2021,2026))
            record["status"]="resolved" if count==5 else "partial" if count else "hkex_search_parse_gap"
            record["verificationStatus"]="official_announcement_dates_and_document_locators_only_financial_contents_not_verified"
            results[code]={
                "status":"PASS_5_REPORTS" if count==5 else "PARTIAL",
                "reports_found":count,"years_found":sorted(int(y) for y in reports),
                "reports":reports,"search_url":search,"html_bytes":size,
                "total_records_text_found":"Total records found" in html,
            }
            print(f"{code}: {count}/5 annual report locators",flush=True)
        except Exception as exc:
            results[code]={"status":"REQUEST_OR_PARSE_ERROR","error":str(exc)[:600],"search_url":search}
            print(f"{code}: ERROR {exc}",flush=True)
        time.sleep(.5)
    payload["generatedAtUtc"]=datetime.now(timezone.utc).isoformat()
    payload["annual2025Resolved"]=sum(bool((r.get("annualReports") or {}).get("2025")) for r in payload.get("records",[]))
    payload["annualReportLinksByYear"]={
        str(y):sum(bool((r.get("annualReports") or {}).get(str(y))) for r in payload.get("records",[]))
        for y in range(2021,2026)
    }
    payload["annualReportLinksTotal2021To2025"]=sum(
        sum(bool(v) for v in (r.get("annualReports") or {}).values())
        for r in payload.get("records",[])
    )
    payload["hkexManualLookup"]=sum(r.get("status")=="hkex_manual_lookup_required" for r in payload.get("records",[]))
    payload["hkexAnnualReportLocatorCoverage"]={
        "companies":len(results),"companiesWithFiveReports":sum(x.get("status")=="PASS_5_REPORTS" for x in results.values()),
        "reportsFound":sum(x.get("reports_found",0) for x in results.values()),
        "note":"HKEX release date and document locator only. No PDFs are downloaded or republished; financial values remain source-verification pending."
    }
    INDEX.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    audit={
        "schema_version":"1.0.0","generated_at_utc":datetime.now(timezone.utc).isoformat(),
        "source":"HKEXnews Listed Company Information Title Search","from":FROM,"to":TODAY,
        "companies":results,
        "overall_status":"PASS" if all(x.get("status")=="PASS_5_REPORTS" for x in results.values()) else "PARTIAL",
        "guardrails":[
            "Only official release dates and links are imported; reporting-period end is never used as announcement date.",
            "A report link does not prove that extracted financial line items match the report.",
            "HKEX PDFs are not downloaded, cached or republished by this script.",
            "Financial sourceVerification remains pending until item-by-item reconciliation."
        ]
    }
    AUDIT.parent.mkdir(parents=True,exist_ok=True)
    AUDIT.write_text(json.dumps(audit,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"overall_status":audit["overall_status"],"reports_found":payload["hkexAnnualReportLocatorCoverage"]["reportsFound"],"companies_with_five_reports":payload["hkexAnnualReportLocatorCoverage"]["companiesWithFiveReports"]},ensure_ascii=False,indent=2))
    # Partial coverage is recorded and visible; the workflow is still allowed to publish the audit.
    return 0 if payload["hkexAnnualReportLocatorCoverage"]["reportsFound"] else 2

if __name__=="__main__": raise SystemExit(main())
