#!/usr/bin/env python3
"""Build a long-form, row-level source/provenance standard for the seven-sleeve model."""
from __future__ import annotations
import csv, hashlib, json
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "data/investment-monthly-estimated.csv"
AUDIT = ROOT / "data/investment-estimation-audit.json"
OUT_DIR = ROOT / "data/asset-returns"
OUT = OUT_DIR / "asset-return-panel-standard-v1.csv"
REPORT = OUT_DIR / "asset-return-standard-audit.json"

ASSETS = [
    {"id":"cn_equity_broad","name":"A股宽基","target_weight":0.20,"field":"csi300_total_return_pct","currency":"CNY","instrument":"CSI 300 total-return index reference","return_basis":"monthly total-return index change","return_unit":"percentage_points","source_files":{"OBSERVED_ALTERNATE_OFFICIAL_INDEX":["data/research/dividend-low-vol/monthly/csi300_total_return_month_end.csv"],"default":["data/investment-monthly.csv"]}},
    {"id":"cn_equity_dividend","name":"A股红利","target_weight":0.14,"field":"cn_dividend_total_return_cny_pct","currency":"CNY","instrument":"CSI H00922 dividend total-return index reference","return_basis":"monthly total-return index change","return_unit":"percentage_points","source_files":{"default":["data/research/dividend-low-vol/monthly/csi_dividend_total_return_month_end.csv"]}},
    {"id":"hk_equity","name":"港股","target_weight":0.08,"field":"hang_seng_estimated_proxy_total_return_cny_pct","currency":"CNY","instrument":"2800.HK ETF proxy or modelled Hang Seng exposure","return_basis":"monthly adjusted ETF return or modelled price-plus-dividend-and-FX return","return_unit":"percentage_points","source_files":{"MODELLED_HSI_PRICE_PLUS_DIVIDEND_AND_FX":["data/index-valuation/ndx-hsi-price-proxies-monthly.csv","data/index-pit/hk/hsi-monthly-roundup-values.csv"],"default":["data/investment-monthly.csv"]}},
    {"id":"us_equity","name":"美股","target_weight":0.10,"field":"sp500_total_return_cny_pct","currency":"CNY","instrument":"S&P 500 total-return reference / Shiller-derived proxy","return_basis":"monthly USD total return converted to CNY; Shiller proxy for missing tail","return_unit":"percentage_points","source_files":{"SHILLER_DERIVED_CNY_TOTAL_RETURN_PROXY":["data/research/dividend-low-vol/monthly/five_equity_common_monthly_returns.csv"],"default":["data/investment-monthly.csv"]}},
    {"id":"cn_bonds","name":"中国债券","target_weight":0.28,"field":"china_bond_wealth_return_cny_pct","currency":"CNY","instrument":"ChinaBond wealth-index candidate","return_basis":"monthly wealth-index return","return_unit":"percentage_points","source_files":{"default":["data/investment-monthly.csv"]}},
    {"id":"gold","name":"黄金","target_weight":0.10,"field":"gold_cny_return_pct","currency":"CNY","instrument":"RMB gold spot-price proxy","return_basis":"monthly spot-price change; not a fund total return","return_unit":"percentage_points","source_files":{"default":["data/investment-monthly.csv"]}},
    {"id":"cny_cash","name":"人民币现金","target_weight":0.10,"field":"cny_cash_total_return_estimated_pct","currency":"CNY","instrument":"CSI H11025 money-market index / 511990 cash ETF proxy","return_basis":"monthly money-market index return or adjusted ETF proxy return","return_unit":"percentage_points","source_files":{"default":["data/investment-monthly.csv"]}},
]
QUALITY = {
 "OBSERVED_PRIMARY_SOURCE":("primary_source_observation","not_proven_from_field_label"),
 "OBSERVED_ALTERNATE_OFFICIAL_INDEX":("alternate_official_index_observation","official_index_labelled"),
 "BACKFILLED_PRE_PUBLICATION_OFFICIAL_INDEX":("official_index_backfill_pre_publication","official_index_labelled_but_not_contemporaneously_available"),
 "OFFICIAL_INDEX_OBSERVATION":("official_index_observation","official_index_labelled"),
 "INVESTABLE_ETF_PROXY":("investable_etf_proxy","third_party_adjusted_market_data"),
 "MODELLED_HSI_PRICE_PLUS_DIVIDEND_AND_FX":("modelled_proxy","not_official"),
 "OBSERVED_THIRD_PARTY_INDEX_TR_PROXY":("third_party_index_proxy","not_official"),
 "SHILLER_DERIVED_CNY_TOTAL_RETURN_PROXY":("modelled_proxy","not_official"),
 "OBSERVED_SOURCE":("source_observation_identity_unverified","not_proven"),
 "OBSERVED_H11025_MONEY_MARKET_INDEX":("official_index_observation","official_index_labelled"),
 "INVESTABLE_CASH_ETF_PROXY":("investable_etf_proxy","third_party_adjusted_market_data"),
}
def sha(path: Path) -> str:
 h=hashlib.sha256()
 with path.open("rb") as f:
  for block in iter(lambda:f.read(1024*1024),b""): h.update(block)
 return h.hexdigest()
def main():
 matrix=json.loads(AUDIT.read_text(encoding="utf-8"))
 with MATRIX.open(encoding="utf-8-sig",newline="") as f: rows=list(csv.DictReader(f))
 if len(rows)!=matrix.get("row_count"): raise SystemExit("estimated matrix row count differs from audit")
 OUT_DIR.mkdir(parents=True,exist_ok=True)
 source_hashes=matrix.get("input_sha256",{})
 source_hashes.setdefault("data/investment-monthly.csv",matrix.get("raw_matrix_sha256"))
 fields=["period","period_end","asset_id","asset_name","target_weight","return_value","return_unit","currency","frequency","return_basis","instrument","quality_code","quality_class","source","method","source_files","source_file_sha256","source_officiality","investability_status","contemporaneously_investable","formal_backtest_eligible","observation_timestamp","source_timestamp_status","dataset_recorded_at","data_version","is_official","is_estimated"]
 counts={}
 with OUT.open("w",encoding="utf-8-sig",newline="") as f:
  w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
  for asset in ASSETS:
   qcounts={}
   for row in rows:
    value=row.get(asset["field"])
    quality=row.get(asset["field"]+"_quality") or "UNCLASSIFIED"
    source=row.get(asset["field"]+"_source") or "missing source field"
    method=row.get(asset["field"]+"_method") or "missing method field"
    qclass,officiality=QUALITY.get(quality,("unclassified","not_proven"))
    files=asset["source_files"].get(quality,asset["source_files"].get("default",[]))
    hashes={p:source_hashes.get(p) for p in files}
    if any(not h for h in hashes.values()):
     raise SystemExit(f"Missing source SHA256 for {asset['id']} {quality}: {hashes}")
    if quality in ("INVESTABLE_ETF_PROXY","INVESTABLE_CASH_ETF_PROXY"):
     investability="exchange_traded_product_proxy"
     contemporaneous=True
    elif quality=="MODELLED_HSI_PRICE_PLUS_DIVIDEND_AND_FX":
     investability="synthetic_model_not_investable"; contemporaneous=False
    elif quality=="BACKFILLED_PRE_PUBLICATION_OFFICIAL_INDEX":
     investability="index_reference_not_directly_investable_pre_publication_backfill"; contemporaneous=False
    elif asset["id"]=="gold":
     investability="spot_reference_not_fund_instrument"; contemporaneous=False
    elif asset["id"] in ("cn_bonds","cn_equity_broad","cn_equity_dividend","us_equity"):
     investability="index_or_candidate_reference_not_directly_investable"; contemporaneous=False
    else:
     investability="not_proven"; contemporaneous=False
    is_official = quality in ("OBSERVED_ALTERNATE_OFFICIAL_INDEX","BACKFILLED_PRE_PUBLICATION_OFFICIAL_INDEX","OFFICIAL_INDEX_OBSERVATION","OBSERVED_H11025_MONEY_MARKET_INDEX")
    is_estimated = quality in ("MODELLED_HSI_PRICE_PLUS_DIVIDEND_AND_FX","SHILLER_DERIVED_CNY_TOTAL_RETURN_PROXY","INVESTABLE_ETF_PROXY","INVESTABLE_CASH_ETF_PROXY","BACKFILLED_PRE_PUBLICATION_OFFICIAL_INDEX","OBSERVED_THIRD_PARTY_INDEX_TR_PROXY")
    period=row["date"]
    year,month=map(int,period.split("-"))
    period_end=f"{year:04d}-{month:02d}-{__import__('calendar').monthrange(year,month)[1]:02d}"
    qcounts[quality]=qcounts.get(quality,0)+1
    w.writerow({"period":period,"period_end":period_end,"asset_id":asset["id"],"asset_name":asset["name"],"target_weight":asset["target_weight"],"return_value":value,"return_unit":asset["return_unit"],"currency":asset["currency"],"frequency":"monthly","return_basis":asset["return_basis"],"instrument":asset["instrument"],"quality_code":quality,"quality_class":qclass,"source":source,"method":method,"source_files":json.dumps(files,ensure_ascii=False),"source_file_sha256":json.dumps(hashes,ensure_ascii=False,sort_keys=True),"source_officiality":officiality,"investability_status":investability,"contemporaneously_investable":str(contemporaneous).lower(),"formal_backtest_eligible":"false","observation_timestamp":"","source_timestamp_status":"not_supplied_at_row_level; do_not_infer_from_period_end","dataset_recorded_at":matrix.get("generated_at"),"data_version":matrix.get("dataset_version"),"is_official":str(is_official).lower(),"is_estimated":str(is_estimated).lower()})
   counts[asset["id"]]={"target_weight":asset["target_weight"],"observations":len(rows),"quality_counts":qcounts,"formal_backtest_eligible_rows":0}
 report={"schema_version":"1.0.0","dataset":"seven_sleeve_asset_return_panel","generated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),"source_dataset_generated_at":matrix.get("generated_at"),"source_dataset_version":matrix.get("dataset_version"),"source_matrix_sha256":sha(MATRIX),"source_estimation_audit_sha256":sha(AUDIT),"output_file":str(OUT.relative_to(ROOT)),"output_sha256":sha(OUT),"row_count":len(rows)*len(ASSETS),"period_start":rows[0]["date"],"period_end":rows[-1]["date"],"asset_count":len(ASSETS),"asset_weights_sum":sum(x["target_weight"] for x in ASSETS),"source_timestamp_policy":"The monthly observation timestamp is not provided by the model layer. period_end identifies the return period only; it is not a publication or first-known timestamp.","strategy_policy":"No row in this mixed-source model panel is promoted to a formal investable strategy sample. It is a research and sensitivity panel pending product-level, source-rights and execution verification.","assets":counts,"known_limitations":["Official index status is retained only where the upstream quality code explicitly labels it; an upstream primary-source label is not automatically an official source.","Backfilled pre-publication index data is not contemporaneously investable.","ETF investability describes the instrument class, not proof that the third-party adjusted-price history is complete or licensed.","Modelled HSI returns and Shiller-derived proxy returns are not official index observations.","ChinaBond source identity and redistribution rights remain unverified.","Gold is spot-price return, not an investable gold fund total-return series.","Source retrieval time is the model-layer recorded time, not the original vendor retrieval timestamp."]}
 REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 print(json.dumps({"status":"PASS_SCHEMA_WITH_SOURCE_LIMITATIONS","rows":report["row_count"],"assets":report["asset_count"],"period":[report["period_start"],report["period_end"]],"output_sha256":report["output_sha256"]},ensure_ascii=False))
if __name__=="__main__": main()
