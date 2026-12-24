# V1.2 数据审计报告

严格PIT验收：未通过。CAPE缺少历史发布日期/vintage档案。

## 文件审计
- sp500-shiller-monthly.csv: {"status": "PASS", "rows": 1869, "sha256": "8feaf4698aa84745b8cd729f03d15f7bbd453cd70481f86dd6fa58ef272cba94"}
- sp500-long-run-total-return-monthly.csv: {"status": "PASS", "rows": 1869, "sha256": "cbc94a6ddedc1d679c7d514a9692d18fe2d2ac6e40fc40950359a3c812cc4241"}
- alfred-dfii10-vintages.csv.gz: {"status": "MISSING", "file": "alfred-dfii10-vintages.csv.gz"}
- alfred-nfci-vintages.csv.gz: {"status": "MISSING", "file": "alfred-nfci-vintages.csv.gz"}
- alfred-fedfunds-vintages.csv.gz: {"status": "PASS", "file": "alfred-fedfunds-vintages.csv.gz", "rows": 868, "vintages": 287, "first": "20030131", "last": "20261130", "sha256": "9f6f0a3deb9058c77de03742e99752d531a74c578c2b2a738b444ed9505c8450"}

## PIT状态
{
  "CAPE": false,
  "DFII10": false,
  "NFCI": false,
  "FEDFUNDS": true,
  "policy_direction": "derived from FEDFUNDS vintage"
}

## 限制
- CAPE historical values are available but no release/vintage archive was established; one-month lag is only a proxy, not strict PIT.
- No score or strategy can pass the strict publication gate while CAPE availability is not historically verified.
- No missing values are interpolated or forward-filled.
- S&P total returns are USD nominal Shiller monthly-average-price returns; not RMB returns or month-end close returns.
