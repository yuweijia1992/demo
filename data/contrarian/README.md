# 逆向投资系统：自动数据采集

## 可运行内容
- 工作日北京时间10:30运行；支持手动运行，也会在采集脚本/工作流变更时自动运行。
- VIX：从Cboe官方1990年至今历史CSV下载，在运行环境内部计算月度滚动分位和z-score。
- 融资余额：配置Tushare Token且账户具备接口权限时，按年度采集交易所融资融券汇总。
- ETF份额：配置Tushare Token且账户具备接口权限时，采集六只沪深宽基ETF份额规模。

## Dashboard公开输出
- `collection-status.json`：每次采集时间、VIX覆盖期、行数、状态及哈希。
- `vix-monthly-signals.json`：月末1年/5年历史分位、1年z-score和情绪分档。只发布派生特征，不发布每日VIX原始收盘值。
- 页面通过静态JSON读取数据，不需要浏览器API Key。

## 数据授权边界
Cboe官方历史数据页面提供1990年至今VIX日收盘下载，但Cboe数据政策对历史数据外部分发有许可要求。此采集器只在运行器内部读取原始数据，公开输出仅为月度派生风险特征；该派生输出仍应符合Cboe关于Derived Data不可被轻易反推的要求。正式商业或大范围公开分发前应取得许可确认。
Tushare原始融资/ETF数据不写入公开仓库，也不上传公开Actions工件。是否能够在公开网站展示其衍生指标，需按Tushare服务条款和账户授权另行核实。

## Token设置
如需融资余额和ETF数据，在GitHub仓库 Settings -> Secrets and variables -> Actions 中添加 Repository secret：`TUSHARE_TOKEN`。没有Token时工作流仍会完成VIX采集，并将融资/ETF标记为 `BLOCKED_NO_TOKEN`。
