#!/usr/bin/env python3
"""Free third-party cross-checks. These records never replace official series."""
import csv, hashlib, io, json, re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"data"/"contrarian"
DATA.mkdir(parents=True,exist_ok=True)
S=requests.Session()
S.headers.update({"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/132.0 Safari/537.36"})
def sha(b): return hashlib.sha256(b).hexdigest()
def load_json(name):
    p=DATA/name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
def save(name,obj):
    raw=(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode()
    (DATA/name).write_bytes(raw)
    return sha(raw)
def eastmoney_margin():
    """Full-history keyless market-wide financing series from Eastmoney public datacenter."""
    base="https://datacenter-web.eastmoney.com/api/data/v1/get"
    params={"reportName":"RPTA_RZRQ_LSHJ","columns":"ALL","source":"WEB",
      "sortColumns":"DIM_DATE","sortTypes":"1","pageNumber":"1","pageSize":"500"}
    headers={"Referer":"https://data.eastmoney.com/rzrq/total.html",
      "Accept":"application/json, text/plain, */*"}
    result={"source":"东方财富数据中心公开融资融券历史汇总接口",
      "source_url":base,"retrieved_at_utc":datetime.now(timezone.utc).isoformat(),
      "data_tier":"third_party_cross_check","rows":[],"page_sha256":[],
      "status":"FAILED","report_name":"RPTA_RZRQ_LSHJ"}
    try:
        first=S.get(base,params=params,headers=headers,timeout=60); first.raise_for_status()
        raw_pages=[first.content]
        payload=first.json()
        block=payload.get("result") or {}
        page_count=int(block.get("pages") or 1)
        data=block.get("data") or []
        if not isinstance(data,list): raise ValueError("Eastmoney result.data is not a list")
        all_data=list(data)
        result["page_sha256"].append(sha(first.content))
        for page in range(2,page_count+1):
            p={**params,"pageNumber":str(page)}
            rr=S.get(base,params=p,headers=headers,timeout=60); rr.raise_for_status()
            raw_pages.append(rr.content); result["page_sha256"].append(sha(rr.content))
            obj=rr.json(); b=obj.get("result") or {}
            rows=b.get("data") or []
            if not isinstance(rows,list): raise ValueError("Eastmoney page data is not a list")
            all_data.extend(rows)
        parsed=[]
        for x in all_data:
            dt=str(x.get("DIM_DATE") or x.get("TRADE_DATE") or "")[:10]
            if not re.match(r"^\d{4}-\d{2}-\d{2}$",dt): continue
            def val(k):
                v=x.get(k)
                return None if v in (None,"","-") else float(v)
            rzye=val("RZYE")
            if rzye is None: continue
            parsed.append({"date":dt,"eastmoney_financing_balance_cny":rzye,
              "eastmoney_financing_buy_cny":val("RZMRE"),
              "eastmoney_financing_repay_cny":val("RZCHE"),
              "eastmoney_total_margin_balance_cny":val("RZRQYE"),
              "index_close":val("NEW"),"data_tier":"third_party_cross_check","source_unit":"CNY"})
        parsed=sorted(parsed,key=lambda x:x["date"])
        result["rows"]=parsed
        result["row_count"]=len(parsed)
        result["first_date"]=parsed[0]["date"] if parsed else None
        result["last_date"]=parsed[-1]["date"] if parsed else None
        result["pages_requested"]=page_count
        result["raw_payload_sha256"]=sha(b"".join(raw_pages))
        result["raw_payload_bytes"]=sum(len(x) for x in raw_pages)
        result["duplicate_dates"]=len(parsed)-len({x["date"] for x in parsed})
        result["status"]="SUCCESS" if parsed else "FAILED"
        official=load_json("official-margin-daily.json").get("rows",[])
        ob={x.get("date"):x for x in official}
        diffs=[]
        for x in parsed:
            o=ob.get(x["date"])
            if o and o.get("market_financing_balance_cny") is not None:
                a=float(o["market_financing_balance_cny"]); b=x["eastmoney_financing_balance_cny"]
                diffs.append({"date":x["date"],"official_cny":a,"eastmoney_cny":b,
                  "difference_cny":b-a,"difference_pct":(b-a)/a if a else None})
        result["official_overlap_count"]=len(diffs)
        result["official_comparisons"]=diffs
        result["scope"]="Public no-token third-party aggregate series, 2010 onward; use for cross-check/proxy only, not as an official exchange record."
    except Exception as e:
        result["error"]=str(e)
    return result

def ths_margin():
    base="https://data.10jqka.com.cn/market/rzrq/"
    result={"source":"同花顺融资融券历史公开页面","source_url":base,
      "retrieved_at_utc":datetime.now(timezone.utc).isoformat(),
      "data_tier":"third_party_cross_check","rows":[],"page_sha256":[],
      "page_urls":[],"status":"FAILED","scope":"公开页面当前只提供有限滚动分页；不视为完整历史数据库。"}
    try:
        r=S.get(base,timeout=45); r.raise_for_status()
        pages=[(base,r.content)]
        soup=BeautifulSoup(r.content,"html.parser")
        for a in soup.find_all("a"):
            label=a.get_text(" ",strip=True); href=a.get("href") or ""
            if label.isdigit() and href and len(label)<=2:
                target=urljoin(base,href)
                if target.startswith(base) and all(target!=u for u,_ in pages):
                    pages.append((target,None))
        parsed=[]
        for url,body in pages[:10]:
            if body is None:
                q=S.get(url,timeout=45); q.raise_for_status(); body=q.content
            result["page_urls"].append(url); result["page_sha256"].append(sha(body))
            doc=BeautifulSoup(body,"html.parser")
            table=doc.select_one("#table1 > table") or doc.select_one("#table1")
            if table is None: continue
            for tr in table.find_all("tr"):
                cells=[x.get_text(" ",strip=True) for x in tr.find_all(["td","th"])]
                if len(cells)<17 or not re.match(r"^\d{4}-\d{2}-\d{2}$",cells[0]): continue
                def num(v):
                    v=v.replace(",","").replace("亿元","").strip()
                    return None if v in ("","-","—","--") else float(v)
                vals=[num(v) for v in cells[1:17]]
                if vals[0] is None or vals[1] is None: continue
                parsed.append({"date":cells[0],"ths_sse_financing_balance_cny":vals[0]*1e8,
                  "ths_szse_financing_balance_cny":vals[1]*1e8,
                  "ths_market_financing_balance_cny":(vals[0]+vals[1])*1e8,
                  "source_unit":"CNY","data_tier":"third_party_cross_check"})
        result["rows"]=sorted({x["date"]:x for x in parsed}.values(),key=lambda x:x["date"])
        result["status"]="SUCCESS" if result["rows"] else "FAILED"
    except Exception as e:
        result["error"]=str(e)
    official=load_json("official-margin-daily.json").get("rows",[])
    ob={x.get("date"):x for x in official}
    diffs=[]
    for x in result["rows"]:
        o=ob.get(x["date"])
        if o and o.get("market_financing_balance_cny") is not None:
            a=float(o["market_financing_balance_cny"]); b=x["ths_market_financing_balance_cny"]
            diffs.append({"date":x["date"],"official_cny":a,"third_party_cny":b,
              "difference_cny":b-a,"difference_pct":(b-a)/a if a else None})
    result["official_overlap_count"]=len(diffs)
    result["comparisons"]=diffs
    result["comparison_summary"]={
      "max_abs_difference_cny":max((abs(x["difference_cny"]) for x in diffs),default=None),
      "mean_abs_difference_cny":sum(abs(x["difference_cny"]) for x in diffs)/len(diffs) if diffs else None}
    result["row_count"]=len(result["rows"])
    return result
def etf_archive():
    url="https://raw.githubusercontent.com/beimingmaster/csi300-etf-shares/main/scripts/data/etf-shares-archive.csv"
    result={"source":"beimingmaster/csi300-etf-shares public CSV archive","source_url":url,
      "retrieved_at_utc":datetime.now(timezone.utc).isoformat(),"data_tier":"third_party_cross_check",
      "selected_codes":{},"status":"FAILED"}
    try:
        r=S.get(url,timeout=90); r.raise_for_status(); raw=r.content
        result["raw_csv_sha256"]=sha(raw); result["raw_csv_bytes"]=len(raw)
        records=list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
        selected=[x for x in records if x.get("code") in ("159915","510300")]
        for code in ("159915","510300"):
            subset=[x for x in selected if x.get("code")==code]
            qualities={}
            for x in subset: qualities[x.get("quality","unknown")]=qualities.get(x.get("quality","unknown"),0)+1
            result["selected_codes"][code]={"rows":len(subset),
              "first":min((x["date"] for x in subset),default=None),
              "last":max((x["date"] for x in subset),default=None),
              "quality_counts":qualities}
        own=load_json("official-etf-shares-daily.json").get("rows",[])
        ownmap={(x.get("date"),x.get("code")):x for x in own}
        comparisons=[]
        for x in selected:
            if x.get("code")!="510300" or x.get("quality")!="official": continue
            y=ownmap.get((x["date"],"510300"))
            if y:
                archive=float(x["shares_100m"])*1e8; official=float(y["shares"])
                comparisons.append({"date":x["date"],"code":"510300",
                  "archive_labeled_official_shares":archive,"our_official_shares":official,
                  "difference_shares":official-archive})
        result["510300_official_overlap_count"]=len(comparisons)
        result["510300_comparisons"]=comparisons
        estimated=[]
        for x in selected:
            if x.get("code")!="159915" or x.get("quality")!="estimated": continue
            estimated.append({"date":x["date"],"code":"159915",
              "shares":float(x["shares_100m"])*1e8,"unit":"shares","exchange":"SZSE",
              "source":x.get("source"),"source_unit":"100m_shares",
              "quality":"estimated","method":x.get("method"),
              "data_tier":"estimated","strategy_eligible":False})
        result["estimated_history_rows"]=estimated
        result["159915_estimated_rows"]=len(estimated)
        result["scope"]="159915 pre-2016-08-03 rows are explicitly estimated from volume/turnover and are excluded from official strategy data. 510300 records are labeled official by the archive but remain third-party mirrored records pending exact reconciliation."
        result["status"]="SUCCESS" if selected else "FAILED"
    except Exception as e:
        result["error"]=str(e)
    return result
def build_margin_proxy(east):
    """Derive an explicitly non-official SZSE proxy from Eastmoney market totals minus SSE official rows."""
    sse_path = DATA / "sse-margin-daily.json"
    result = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "MISSING_INPUT",
        "data_tier": "third_party_derived_estimate",
        "is_official": False,
        "strategy_eligible": False,
        "source_method": (
            "Same-date Eastmoney market-wide aggregate minus SSE official exchange summary; "
            "SZSE is inferred as a residual, not represented as an official SZSE observation."
        ),
        "source_limitations": [
            "Eastmoney is a third-party source, not an exchange publication.",
            "SZSE components are arithmetic residual estimates, not directly observed SZSE rows.",
            "Short-sale and short-position volumes cannot be derived and remain null.",
            "Negative or inconsistent residuals are flagged and are not clipped to zero.",
        ],
        "rows": [],
    }
    if not sse_path.exists():
        result["error"] = "sse-margin-daily.json is missing"
        return result

    sse_raw = sse_path.read_bytes()
    sse_obj = json.loads(sse_raw.decode("utf-8"))
    sse_rows = sse_obj.get("rows", [])
    east_rows = east.get("rows", [])
    result["input_sources"] = {
        "sse_file": "data/contrarian/sse-margin-daily.json",
        "sse_sha256": sha(sse_raw),
        "eastmoney_source": east.get("source"),
        "eastmoney_raw_payload_sha256": east.get("raw_payload_sha256"),
        "eastmoney_report_name": east.get("report_name"),
    }
    if east.get("status") != "SUCCESS" or not east_rows or not sse_rows:
        result["error"] = "Eastmoney or SSE official input has no usable historical rows"
        return result

    sse_by_date = {str(x.get("date")): x for x in sse_rows if x.get("date")}
    invalid_rows = 0
    reconciled_rows = 0
    max_reconciliation_error = 0.0

    for e in east_rows:
        day = str(e.get("date") or "")
        official_sse = sse_by_date.get(day)
        if official_sse is None:
            continue
        flags = []
        try:
            east_financing = float(e["eastmoney_financing_balance_cny"])
            east_total_raw = e.get("eastmoney_total_margin_balance_cny")
            if east_total_raw is None:
                raise ValueError("Eastmoney total margin balance is missing")
            east_total = float(east_total_raw)
            sse_financing = float(official_sse["sse_financing_balance_cny"])
            sse_short = float(official_sse["sse_short_balance_cny"])
            sse_total = float(official_sse["sse_total_margin_balance_cny"])
        except (KeyError, TypeError, ValueError):
            invalid_rows += 1
            continue

        szse_financing = east_financing - sse_financing
        szse_total = east_total - sse_total
        szse_short = (east_total - east_financing) - sse_short

        east_buy = e.get("eastmoney_financing_buy_cny")
        sse_buy = official_sse.get("sse_financing_buy_cny")
        szse_buy = None
        if east_buy is not None and sse_buy is not None:
            candidate_buy = float(east_buy) - float(sse_buy)
            if candidate_buy >= 0:
                szse_buy = candidate_buy
            else:
                flags.append("negative_residual_financing_buy")

        if szse_financing < -1.0:
            flags.append("negative_residual_financing_balance")
        if szse_short < -1.0:
            flags.append("negative_residual_short_balance")
        if szse_total < -1.0:
            flags.append("negative_residual_total_margin_balance")
        if abs(sse_total - sse_financing - sse_short) > max(2.0, sse_total * 1e-9):
            flags.append("sse_source_total_not_reconciled")
        if east_total < east_financing:
            flags.append("eastmoney_total_below_financing_balance")

        component_error = abs(szse_total - szse_financing - szse_short)
        if not flags:
            reconciled_rows += 1
            max_reconciliation_error = max(max_reconciliation_error, component_error)
        else:
            invalid_rows += 1

        result["rows"].append({
            "date": day,
            "data_tier": "third_party_derived_estimate",
            "is_official": False,
            "strategy_eligible": False,
            "source_method": "Eastmoney aggregate minus same-date SSE official series",
            "eastmoney_financing_balance_cny": east_financing,
            "eastmoney_total_margin_balance_cny": east_total,
            "szse_financing_balance_cny_est": szse_financing if szse_financing >= -1.0 else None,
            "szse_financing_buy_cny_est": szse_buy,
            "szse_short_balance_cny_est": szse_short if szse_short >= -1.0 else None,
            "szse_total_margin_balance_cny_est": szse_total if szse_total >= -1.0 else None,
            "szse_short_volume_est": None,
            "szse_short_sell_volume_est": None,
            "component_reconciliation_error_cny": component_error,
            "quality_status": "ESTIMATE_RECONCILED" if not flags else "ESTIMATE_FLAGGED",
            "quality_flags": flags,
        })

    result["rows"].sort(key=lambda x: x["date"])
    dates = [x["date"] for x in result["rows"]]
    result.update({
        "status": "SUCCESS" if result["rows"] else "FAILED",
        "row_count": len(result["rows"]),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "sse_source_rows": len(sse_rows),
        "eastmoney_source_rows": len(east_rows),
        "same_date_overlap_rows": len(result["rows"]),
        "component_reconciled_rows": reconciled_rows,
        "flagged_rows": invalid_rows,
        "component_reconciliation_max_abs_error_cny": max_reconciliation_error,
        "notes": (
            "Use only as a separately labelled historical proxy. Never merge with official-margin-daily.json "
            "or treat it as evidence of official SZSE coverage."
        ),
    })
    return result

def main():
    east=eastmoney_margin(); ths=ths_margin(); etf=etf_archive()
    estimated_rows=etf.pop("estimated_history_rows",[])
    est={"source":etf.get("source"),"source_url":etf.get("source_url"),
      "retrieved_at_utc":etf.get("retrieved_at_utc"),"raw_csv_sha256":etf.get("raw_csv_sha256"),
      "data_tier":"estimated","strategy_eligible":False,"rows":estimated_rows}
    he=save("etf-estimated-history.json",est)
    h0=save("eastmoney-margin-crosscheck.json",east)
    h1=save("margin-third-party-crosscheck.json",ths)
    h2=save("etf-third-party-archive-audit.json",etf)
    proxy=build_margin_proxy(east)
    hp=save("market-margin-estimated-proxy.json",proxy)
    proxy_audit={k:v for k,v in proxy.items() if k!="rows"}
    proxy_audit["sha256"]=hp
    hproxy=save("market-margin-estimated-proxy-audit.json",proxy_audit)
    print(json.dumps({"eastmoney_margin":{"status":east["status"],"rows":east.get("row_count"),
      "first":east.get("first_date"),"last":east.get("last_date"),
      "raw_payload_sha256":east.get("raw_payload_sha256"),"report_sha256":h0},
      "ths_margin":{"status":ths["status"],"rows":ths["row_count"],
      "official_overlap_count":ths["official_overlap_count"],"report_sha256":h1},
      "etf":{"status":etf["status"],"selected_codes":etf.get("selected_codes"),
      "510300_overlap":etf.get("510300_official_overlap_count"),
      "raw_csv_sha256":etf.get("raw_csv_sha256"),"report_sha256":h2,
      "estimated_159915_rows":len(estimated_rows),"estimated_file_sha256":he},
      "margin_estimated_proxy":{"status":proxy.get("status"),"rows":proxy.get("row_count"),
      "first":proxy.get("first_date"),"last":proxy.get("last_date"),
      "reconciled_rows":proxy.get("component_reconciled_rows"),
      "flagged_rows":proxy.get("flagged_rows"),"file_sha256":hp,"audit_sha256":hproxy}},
      ensure_ascii=False,indent=2))
    if east["status"]!="SUCCESS" or ths["status"]!="SUCCESS" or etf["status"]!="SUCCESS": raise SystemExit(1)
if __name__=="__main__": main()
