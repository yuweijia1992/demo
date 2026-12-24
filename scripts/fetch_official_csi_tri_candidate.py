#!/usr/bin/env python3
"""Acquire official CSI total-return index levels as an unpublished research candidate.

The CSIndex public endpoint exposes daily index close levels. This collector
accepts a series only when the provider's returned name explicitly identifies a
total-return index. It writes candidate CSVs locally in the workflow runner and
commits only a coverage/hash audit unless a redistribution licence is explicitly
approved by the repository owner.
"""
from __future__ import annotations
import csv, hashlib, io, json, os, time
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
    return {
        "index_code":index_code,"expected_name":spec["name"],"provider_names_cn":cn_names,"provider_names_en":en_names,
        "series_identity_check":"PASS_TOTAL_RETURN_NAME" if tri_name_verified else "FAIL_NAME_NOT_CONFIRMED_AS_TOTAL_RETURN",
        "rows":len(ordered),"start":ordered[0]["date"] if ordered else None,"end":ordered[-1]["date"] if ordered else None,
        "duplicate_dates_removed":duplicate_dates,"chronological":list(records)==sorted(records),
        "candidate_file":str(local_path.relative_to(ROOT)),"candidate_sha256":sha256_bytes(body),
        "response_chunks":len(response_hashes),"response_hashes":response_hashes[:50],
        "query_urls":urls[:20],"errors":errors,
        "minimum_rows_required": {"H00300":4000,"H00905":4000,"H00852":2500,"H00985":4500}.get(index_code,1000),
        "status":"CANDIDATE_READY" if ordered and len(ordered) >= {"H00300":4000,"H00905":4000,"H00852":2500,"H00985":4500}.get(index_code,1000) and tri_name_verified and not errors else "PARTIAL_OR_IDENTITY_REVIEW",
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
    audit = {
        "schema_version":"1.0.0","generated_at_utc":datetime.now(timezone.utc).isoformat(),
        "provider":"China Securities Index Co. (CSIndex) official public index performance endpoint",
        "endpoint":BASE,"method":"Daily close level; monthly value must be sampled from the final available trading day of each month. No missing values are filled.",
        "required_indexes":["H00905","H00852","H00985"],
        "indexes":results,
        "coverage_gate":"PASS_CANDIDATE_SERIES_COLLECTED" if ready else "INCOMPLETE_OR_IDENTITY_REVIEW",
        "publication_gate":"PASS_EXPLICIT_LICENCE_APPROVED" if licence else "BLOCKED_RIGHTS_REVIEW",
        "public_data_policy":"Candidate CSVs remain in the ephemeral runner and are not committed or published. Only this audit is committed unless CSI_INDEX_REPUBLISH_LICENSE_APPROVED=YES is deliberately configured after rights review.",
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
