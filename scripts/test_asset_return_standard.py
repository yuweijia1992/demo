#!/usr/bin/env python3
"""Independent checks for row-level asset return provenance and source alignment."""
import csv,json,math,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
M=ROOT/"data/investment-monthly-estimated.csv"
P=ROOT/"data/asset-returns/asset-return-panel-standard-v1.csv"
A=ROOT/"data/asset-returns/asset-return-standard-audit.json"
with M.open(encoding="utf-8-sig",newline="") as f: matrix=list(csv.DictReader(f))
with P.open(encoding="utf-8-sig",newline="") as f: panel=list(csv.DictReader(f))
audit=json.loads(A.read_text(encoding="utf-8"))
assert len(matrix)==249, len(matrix)
assert audit["asset_count"]==7
assert audit["row_count"]==len(matrix)*7==len(panel)
assert abs(audit["asset_weights_sum"]-1)<1e-12
keys=[(r["period"],r["asset_id"]) for r in panel]
assert len(keys)==len(set(keys))
by={(r["period"],r["asset_id"]):r for r in panel}
mapping={
 "cn_equity_broad":"csi300_total_return_pct",
 "cn_equity_dividend":"cn_dividend_total_return_cny_pct",
 "hk_equity":"hang_seng_estimated_proxy_total_return_cny_pct",
 "us_equity":"sp500_total_return_cny_pct",
 "cn_bonds":"china_bond_wealth_return_cny_pct",
 "gold":"gold_cny_return_pct",
 "cny_cash":"cny_cash_total_return_estimated_pct",
}
for row in matrix:
 for asset,field in mapping.items():
  item=by[(row["date"],asset)]
  assert item["quality_code"]==row[field+"_quality"]
  assert item["source"]==row[field+"_source"]
  assert item["method"]==row[field+"_method"]
  assert math.isclose(float(item["return_value"]),float(row[field]),rel_tol=0,abs_tol=1e-10)
  for key in ("return_unit","currency","return_basis","source_files","source_file_sha256","investability_status","source_timestamp_status","dataset_recorded_at"):
   assert item[key], (row["date"],asset,key)
  assert item["formal_backtest_eligible"]=="false"
  assert item["source_timestamp_status"].startswith("not_supplied")
assert len(audit["output_sha256"])==64
assert audit["output_sha256"]==hashlib.sha256(P.read_bytes()).hexdigest()
assert audit["source_matrix_sha256"]==hashlib.sha256(M.read_bytes()).hexdigest()
print(json.dumps({"status":"PASS","rows":len(panel),"assets":7,"periods":len(matrix),"source_sha256_matched":True},ensure_ascii=False))
