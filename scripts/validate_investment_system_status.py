#!/usr/bin/env python3
"""Fast integrity checks for the live investment-system evidence dashboard."""
from __future__ import annotations
import csv, hashlib, json, re, subprocess, tempfile
from html.parser import HTMLParser
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def need(ok,msg):
    if not ok: raise SystemExit("FAIL: "+msg)

def read_json(path):
    p=ROOT/path
    need(p.exists(),f"missing {path}")
    return json.loads(p.read_text(encoding="utf-8"))

class Scripts(HTMLParser):
    def __init__(self):
        super().__init__(); self.in_script=False; self.external=False; self.buf=[]; self.items=[]
    def handle_starttag(self,tag,attrs):
        if tag=="script":
            self.in_script=True; self.external=any(k=="src" for k,v in attrs); self.buf=[]
    def handle_data(self,data):
        if self.in_script and not self.external: self.buf.append(data)
    def handle_endtag(self,tag):
        if tag=="script" and self.in_script:
            if "".join(self.buf).strip(): self.items.append("".join(self.buf))
            self.in_script=False; self.external=False; self.buf=[]

page=ROOT/"articles/investment-system-status.html"
need(page.exists(),"status dashboard page missing")
html=page.read_text(encoding="utf-8")
for marker in ["investment-monthly-manifest.json","investment-portfolio-stress-fire.json","macro-dashboard.json","hsi-monthly-roundup-audit.json","forward-pe-audit.json","pit-panel-coverage-audit.json","financial-facts-pit-audit.json","sec-fsds-pilot-audit.json","public-valuation-collection-audit.json"]:
    need(marker in html,f"dashboard does not load {marker}")
parser=Scripts(); parser.feed(html)
need(bool(parser.items),"dashboard has no inline application script")
for i,script in enumerate(parser.items):
    with tempfile.NamedTemporaryFile("w",suffix=".js",encoding="utf-8",delete=False) as f:
        f.write(script); name=f.name
    try:
        result=subprocess.run(["node","--check",name],capture_output=True,text=True)
        need(result.returncode==0,f"dashboard JavaScript block {i+1} syntax error: {result.stderr}")
    finally:
        Path(name).unlink(missing_ok=True)

manifest=read_json("data/investment-monthly-manifest.json")
need(manifest.get("row_count",0)>=200,"monthly matrix unexpectedly short")
need(manifest.get("date_start") and manifest.get("date_end"),"monthly matrix date range missing")
coverage=manifest.get("coverage_audit") or manifest.get("coverage") or {}
need("portfolio_return_cny_pct" in coverage,"portfolio-return coverage not explicitly audited")
need("hang_seng_total_return_pct" in coverage,"official Hang Seng TRI coverage not explicitly audited")

fire=read_json("data/investment-portfolio-stress-fire.json")
need(fire.get("status")=="PASS_COMMON_SAMPLE_PROXY","FIRE result status is not accepted common-sample proxy")
sample=fire.get("sample",{})
need(sample.get("rows",0)>0 and sample.get("segments",0)>=1,"FIRE sample metadata missing")
common=fire.get("fire_comparison_42_45_52_common_paths",{})
need(common.get("paths_per_cell")==10000,"high-precision comparison must retain 10,000 paths per cell")
need(all(k in common.get("blocks",{}) for k in ("12","24","36")),"12/24/36-month common blocks missing")
stability=fire.get("fire_stability_1000",{})
need(set(stability)=={"35_equity","40_equity","42_equity","45_equity","52_equity"},"FIRE stability allocation coverage changed")
sequence=fire.get("sequence_risk_and_dynamic_spending",{})
need(set(sequence)=={"35_equity","42_equity","45_equity","52_equity"},"sequence-risk allocation coverage changed")
builder=ROOT/"scripts/build_portfolio_stress_fire.py"
need(builder.exists(),"FIRE builder source missing")
builder_sha=hashlib.sha256(builder.read_bytes()).hexdigest()
need(fire.get("builder_sha256")==builder_sha,"FIRE builder SHA256 provenance mismatch")

macro=read_json("data/macro-dashboard.json")
need(isinstance(macro.get("series"),dict) and len(macro["series"])>=8,"macro series snapshot unexpectedly incomplete")
hsi=read_json("data/index-pit/hk/hsi-monthly-roundup-audit.json")
ndx=read_json("data/index-pit/ndx/forward-pe-audit.json")
pit=read_json("data/financial-standardized/pit-panel-coverage-audit.json")
sec=read_json("data/index-pit/us/financial-facts-pit-audit.json")
fsds=read_json("data/index-pit/us/sec-fsds-pilot-audit.json")
need(hsi.get("status") in {"PARTIAL_GAPS","PASS"},"unexpected HSI evidence status")
need(ndx.get("metric")=="PE_NTM","Nasdaq valuation metric must remain PE_NTM")
need(pit.get("companyCount",0)>0,"PIT company panel audit missing")
need(sec.get("issuers_requested",0)>=0 and "facts_rows" in sec,"SEC facts status must be explicit")
need(fsds.get("archives_expected",0)>=1 and "archives_passed" in fsds,"SEC FSDS pilot status must be explicit")

smoke = subprocess.run(["python", "scripts/test_investment_control_center.py"], cwd=ROOT, capture_output=True, text=True)
need(smoke.returncode==0,"investment control center smoke test failed: "+smoke.stderr+smoke.stdout)

for p in ["articles/investment-lab.html","articles/investment-control-center.html","index.html"]:
    s=(ROOT/p).read_text(encoding="utf-8")
    need("investment-system-status.html" in s,f"{p} does not link to system status page")

print(json.dumps({
 "status":"PASS",
 "dashboard":"articles/investment-system-status.html",
 "dashboard_inline_scripts":len(parser.items),
 "monthly_matrix_rows":manifest["row_count"],
 "fire_sample":sample,
 "fire_comparison_paths_per_cell":common["paths_per_cell"],
 "fire_builder_sha256":builder_sha,
 "macro_series":len(macro["series"]),
 "pit_companies":pit["companyCount"],
 "sec_facts_rows":sec.get("facts_rows"),
 "fsds_rows":fsds.get("rows"),
 "checks":["dashboard assets","inline JavaScript syntax","monthly manifest","FIRE sample and common blocks","stability/sequence allocation coverage","builder SHA256","macro snapshot","HSI/Nasdaq/PIT/SEC evidence states","primary navigation links"]
},ensure_ascii=False,indent=2))
