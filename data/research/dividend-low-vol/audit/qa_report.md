# 红利低波研究：数据质量审计

**状态：PASS_WITH_LIMITATIONS**

## 核心验收
- 四条中证全收益指数：PASS
- USD/CNY日频：PASS_WITH_CURRENT_YEAR_SOURCE；2006-01-04—2026-12-09；5086条
- 五类股票资产月频比较：PASS_FIVE_EQUITY_PROXY_PANEL；2006-01—2026-10；250个月

## 指数审计
- H00922: 2006-01-04—2026-12-08，5085条；重复0、交易日缺口0；SHA256 5f10d5c3bf907b018d9576813a4c4f2f0df532c986ce4769f1ddd39aa338ce90
- H20269: 2006-01-04—2026-12-08，5085条；重复0、交易日缺口0；SHA256 e65d3eeb51f0b2fef1b52950b40c1fdd99c3c8b1cc028ca7fcd45a124b0d27e6
- H20955: 2006-01-04—2026-12-08，5085条；重复0、交易日缺口0；SHA256 f85044843d62163cc59097282ea1f2f96009c2ea6af1c7baeec59e6ebcbab209
- H00300: 2006-01-04—2026-12-08，5085条；重复0、交易日缺口0；SHA256 dcadc68d07c756403dd8362bd1a59000fcb0f59c1d53b1e4dc27c20cefbdb90e

## 限制
- S&P 500 is a Shiller-derived monthly total-return proxy, not the official licensed SPTR history.
- The five-equity comparison is not the full 52/28/10/10 portfolio; bonds, gold, cash, CPI, rebalancing and spending tests remain separate work.
- Dividend-index observations before official publication dates are backfilled historical index values, not real-time investable observations.

## 失败项
