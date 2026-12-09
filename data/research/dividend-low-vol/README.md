# 红利低波 ETF 2006—2026：数据目录、审计与复算说明

本项目将官方全收益指数原始数据、汇率原始数据、标准化数据、月末面板和代理数据分层保存。原始响应不被清洗文件覆盖；正式发布日期之前的指数历史标记为回溯，不解释为当时可实时交易的业绩。

## 1. 当前核心验收状态（2026-12-09）

| 数据 | 官方代码/定义 | 覆盖范围 | 验收状态 |
|---|---|---|---|
| 中证红利全收益 | H00922 | 2006-01-04—2026-12-08，5,085条 | PASS |
| 中证红利低波全收益 | H20269 | 2006-01-04—2026-12-08，5,085条 | PASS |
| 中证红利低波100全收益 | H20955 | 2006-01-04—2026-12-08，5,085条 | PASS |
| 沪深300全收益 | H00300 | 2006-01-04—2026-12-08，5,085条 | PASS |
| USD/CNY中间价 | SAFE历史档案 + SAFE 2026查询页 | 2006-01-04—2026-12-09，5,086条 | PASS_WITH_CURRENT_YEAR_SOURCE |
| 标普500 | Shiller衍生月频总回报代理 | 2006-01—2026-10，250个月 | AVAILABLE_PROXY_ONLY |

四条中证序列已逐项核验响应代码、中文/英文名称、全收益标识和官方基础信息；各自交易日与H00300完全一致，重复日期、周末交易行、非正指数点位、超过20%的日收益异常均为0。指数正式发布日期之前的回溯记录单独记录在 reports/first_csi_fx_acquisition_diagnostics.json。

H20955的官方基础信息确认全称为“中证红利低波动100全收益指数”，英文名为“CSI Dividend Low Volatility 100 Total Return Index”，发布日期为2017-05-26，基日为2005-12-30。

## 2. 原始数据（raw/）

| 文件 | 说明 |
|---|---|
| csi_dividend_total_return_source_response.json | 中证官网H00922原始响应 |
| csi_dividend_lowvol_total_return_source_response.json | 中证官网H20269原始响应 |
| csi_dividend_lowvol100_total_return_source_response.json | 中证官网H20955原始响应 |
| csi300_total_return_source_response.json | 中证官网H00300原始响应 |
| *_basic_info_response.json | 各指数官方名称、基日、发布日期元数据 |
| *_details_response.json | 各指数官方详情响应 |
| csi_dividend_total_return.csv 等4个同名CSV | 仅保留交易日的标准化全收益指数水平，字段 date,level |
| safe_usdcny_historical_1994_2025.xlsx | SAFE官方1994—2025原始历史工作簿 |
| usd_cny_midpoint_from_safe_1994_2025.csv | 从SAFE工作簿解析的美元中间价；美元列按人民币元/100美元换算为CNY per USD |
| safe_usdcny_2026_query.html | SAFE官网2026年查询原始HTML响应，完整保存 |
| usd_cny_midpoint_safe_2026.csv | SAFE官网2026年查询表中美元中间价，226条（2026-01-05—2026-12-09） |
| usd_cny_midpoint_daily_2006_current.csv | SAFE 2006—2025档案与2026年当前年度数据合并的日频序列 |
| shiller_monthly_source.csv | 第三方Shiller衍生月频原始源 |
| sp500_total_return.csv | Shiller衍生月频名义总回报指数水平；不是官方SPTR |

### 汇率口径

SAFE 1994—2025历史工作簿中美元列的单位为人民币元/100美元，标准化时除以100。2006—2025子样本为4,860条，2026当前年度查询表为226条，合并日频5,086条。2006年以来合并序列没有重复日期或周末记录，覆盖至2026-12-09。SAFE页面注明其数据来源为中国外汇交易中心。

## 3. 标准化数据（monthly/）

- *_month_end.csv：每个自然月取当月最后一个有效交易日的指数水平；附带官方发布日期、是否属于发布日期前回溯数据、当前月份是否完整等字段。
- usd_cny_month_end.csv：每个月最后一个有效中间价观察。
- sp500_total_return_cny_monthly_proxy.csv：Shiller月频总回报代理乘以同月月末USD/CNY中间价，换算为人民币。
- five_equity_common_monthly_panel_base1000.csv：五条股票资产共同样本、起点重定基为1000的月频人民币/指数点位面板。
- five_equity_common_monthly_returns.csv：相同面板对应的月度收益率。

共同样本仅使用完整自然月，目前为2006-01—2026-10，共250个月。2026-11、2026-12不进入共同样本，因为Shiller月频源最新仅到2026-10；中证与汇率的当月观察仍保留在单独数据文件并标记不完整/未匹配。

## 4. 绩效与滚动结果（reports/）

- daily_and_monthly_qa.json：四条中证日频审计、USD/CNY覆盖审计、五资产共同样本的权威QA状态。
- first_csi_fx_acquisition_diagnostics.json：原始接口、代码/名称、发布日期、回溯观测行数、原始响应SHA256。
- five_equity_monthly_proxy_summary.csv：CAGR、年化月度波动、月末最大回撤、正收益月比例。
- five_equity_monthly_proxy_rolling_returns.csv：各资产3年/5年/10年滚动累计收益率（空值代表窗口长度尚未达到）。
- five_equity_monthly_proxy_rolling_distribution.csv：滚动收益分布的样本数、最小值、P10、中位数、P90、最大值和正收益窗口比例。
- file_sha256_manifest.json：raw、monthly和report数据文件的SHA256清单。
- shiller_monthly_qa_2026-12-08.json：Shiller单资产月频结构审计。

## 5. 复算方式

本地Python 3.12环境，安装 pandas openpyxl lxml 后，依次运行：

    python scripts/dividend_low_vol/acquire_csi_fx.py
    python scripts/dividend_low_vol/normalize_monthly.py
    python scripts/dividend_low_vol/research_pipeline.py

acquire_csi_fx.py 请求中证官网四条全收益序列及SAFE来源，保留原始响应与来源哈希；normalize_monthly.py 执行日频QA、月末观察、人民币换算、共同样本、滚动结果与SHA256清单；research_pipeline.py 对最终QA结果进行fail-closed验收。GitHub Actions工作流已配置采集、标准化、验收及并发提交重试。

## 6. 重要限制（不可忽略）

1. 标普500不是官方SPTR。当前可复算的美元总回报是Shiller衍生月频代理，不是授权官方SPTR；月均价构造比日收盘序列平滑，因此其波动率和最大回撤不可与中证日频或真实月末收盘序列完全等同。
2. 五资产股票比较不等于完整资产配置回测。债券、黄金、现金、CPI、汇率交易成本、税费、再平衡与支出顺序风险必须独立取得并审计后，才能测算52/28/10/10组合。
3. 回溯偏差。红利指数在正式发布日期之前的数值是指数历史回溯，不是该指数当时已正式发布的实时可投资业绩。
4. 指数总回报点位不等同于ETF可实现净回报；基金管理费、跟踪误差、分红税、交易成本和申购赎回影响需要独立处理。
