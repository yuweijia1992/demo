# 原始数据接收规范（红利低波研究）

目录：data/research/dividend-low-vol/raw/

| 文件 | 必需字段 | 口径 |
|---|---|---|
| csi_dividend.csv | date,level | H00922 全收益 |
| csi_dividend_lowvol.csv | date,level | H20269 全收益 |
| csi_dividend_lowvol100.csv | date,level | H20955 全收益；官方代码映射待复核 |
| csi300.csv | date,level | H00300 全收益 |
| sp500_total_return.csv | date,level | SPTR 美元总回报 |
| usd_cny.csv | date,usdcny | USD/CNY |

日期格式 YYYY-MM-DD，指数水平必须为正数。不得把价格指数填入全收益文件；不得把ETF复权净值冒充指数全收益。若使用ETF代理，必须另建文件并披露费率、跟踪误差、成立日期。

原始下载文件保持不变；清洗版不得覆盖原始文件。缺失值不得插值，重复日期不得静默去重，异常值必须保留原始行并解释。SPTR若只有月频，必须标注月频，不得与日频序列混算日频最大回撤。

将原始CSV放入上述目录后，运行：
python scripts/dividend_low_vol/research_pipeline.py

审计输出：data/research/dividend-low-vol/audit/qa_report.json 与 qa_report.md。
