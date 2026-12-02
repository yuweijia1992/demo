# 逆向投资系统：三项历史数据采集器

## 自动化内容
- VIX：优先从Cboe官方历史CSV下载，失败时尝试FRED VIXCLS。
- 融资余额：若运行环境提供 `TUSHARE_TOKEN`，按年度获取交易所汇总并合并SSE/SZSE。
- ETF份额：若Token有 `etf_share_size` 权限，获取沪深宽基ETF篮子：510300、510500、510050、159915、512100。

## 自动运行
GitHub Actions工作流：`.github/workflows/contrarian-data-collection.yml`，工作日UTC 02:30（北京时间10:30）运行，也可手动触发。

## 权限与数据发布
- Tushare融资融券汇总接口文档：2000积分门槛。
- Tushare ETF份额规模接口文档：8000积分门槛。
- 没有Token时会明确记录 `BLOCKED_NO_TOKEN`，不会填造数据。
- 原始Tushare数据不会由工作流提交到公开仓库；仅发布不含原始数值的采集状态、覆盖期和SHA256。原始文件只在工作流临时运行环境产生。
- Cboe/FRED原始VIX序列也只在工作流临时运行环境中下载；公开仓库只保留来源、覆盖范围、行数和SHA256。确认数据再分发许可后，才可把原始序列发布到网站。

## ETF流量口径
`etf_share_size`提供份额和规模。份额变化不是成交额，也不是可直接解释为净申购金额的数值。要估算净申购金额，需另取同日单位净值并处理拆分、合并、分红、跨境现金替代等公司行动。本采集器不把规模变化直接称为资金流。

## 输出
- `data/contrarian/collection-status.json`：公开状态审计。
- `data/contrarian/vix_daily.csv`：运行时临时文件，不自动提交。
- `data/contrarian/margin_exchange_daily.csv`：运行时临时文件，不自动提交。
- `data/contrarian/etf_share_size_daily.csv`：运行时临时文件，不自动提交。

如需保留原始文件，应在私有运行环境和已确认授权范围内归档。
