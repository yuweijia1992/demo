#!/usr/bin/env python3
"""Reconcile selected Tencent annual metrics to the official HKEX Annual Report 2025."""
from __future__ import annotations
import json
import math
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"data/financial-standardized/company-financials-2021-2025.json"
AUDIT=ROOT/"data/financial-standardized/standardization-audit.json"
EXPECTED={
 2021:{"revenue":560118,"profitBeforeTax":248062,"netProfit":227810,"netProfitParent":224822,"totalAssets":1612364,"parentEquity":806299,"totalLiabilities":735671},
 2022:{"revenue":554552,"profitBeforeTax":210225,"netProfit":188709,"netProfitParent":188243,"totalAssets":1578131,"parentEquity":721391,"totalLiabilities":795271},
 2023:{"revenue":609015,"profitBeforeTax":161324,"netProfit":118048,"netProfitParent":115216,"totalAssets":1577246,"parentEquity":808591,"totalLiabilities":703565},
 2024:{"revenue":660257,"profitBeforeTax":241485,"netProfit":196467,"netProfitParent":194073,"totalAssets":1780995,"parentEquity":973548,"totalLiabilities":727099},
 2025:{"revenue":751766,"profitBeforeTax":277249,"netProfit":229801,"netProfitParent":224842,"totalAssets":2038986,"parentEquity":1154152,"totalLiabilities":797921},
}
REPORT_URL="https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0409/2026040901231.pdf"
SCALE=1_000_000
data=json.loads(DATA.read_text(encoding="utf-8"))
audit=json.loads(AUDIT.read_text(encoding="utf-8"))
tencent=next(x for x in data["companies"] if x["primaryListingCode"]=="00700.HK")
annual={int(x["year"]):x for x in tencent["annual"]}
rules=audit["officialReconciliation"]
assert rules["status"]=="PASS_HKEX_FIVE_YEAR_FINANCIAL_SUMMARY"
assert rules["verifiedValues"]==35
assert rules["source"]["url"]==REPORT_URL
assert rules["source"]["announcementDate"]=="2026-04-09"
assert rules["source"]["page"]==3
checked=0
for year,metrics in EXPECTED.items():
    row=annual[year]
    for metric,reported_million in metrics.items():
        section="income" if metric in {"revenue","profitBeforeTax","netProfit","netProfitParent"} else "balance"
        rec=row[section]["fields"][metric]
        expected=reported_million*SCALE
        assert rec["sourceVerification"]=="verified",(year,metric,rec.get("sourceVerification"))
        assert math.isclose(float(rec["value"]),expected,rel_tol=0,abs_tol=.5),(year,metric,rec["value"],expected)
        assert rec["officialVerification"]["documentUrl"]==REPORT_URL
        assert rec["officialVerification"]["sourcePage"]==3
        assert rec["officialVerification"]["sourceValue"]==reported_million
        assert rec["officialVerification"]["fiscalYear"]==year
        if metric=="revenue":
            assert rec["sourceField"]=="营运收入",(year,rec.get("sourceField"))
        checked+=1

# Do not let this narrow Tencent trial silently upgrade other metrics or issuers.
for year in EXPECTED:
    operating=annual[year]["income"]["fields"]["operatingProfit"]
    assert operating["sourceVerification"]=="pending"
other=next(x for x in data["companies"] if x["primaryListingCode"]!="00700.HK")
assert other["annual"][0]["income"]["fields"]["revenue"]["sourceVerification"]=="pending"
assert checked==35
assert audit["officiallyVerifiedFinancialMetricValues"]==35
print(json.dumps({
 "status":"PASS",
 "company":"Tencent Holdings Limited",
 "years":sorted(EXPECTED),
 "verified_metric_values":checked,
 "metrics":sorted({k for x in EXPECTED.values() for k in x}),
 "revenue_source_field":"营运收入",
 "unverified_scope_preserved":True,
 "source":REPORT_URL
},ensure_ascii=False,indent=2))
