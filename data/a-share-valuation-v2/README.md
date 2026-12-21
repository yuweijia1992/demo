# A股估值判断系统 V2.0：数据目录与口径说明

生成时间：2026-12-21

## 本次新增

- `scripts/fetch_a_share_valuation_v2.py`：扩展宽基指数与申万行业月度估值采集器。
- `data/a-share-valuation-v2/extended-index-valuations.csv`：FundDB来源的扩展指数月度PE/PB/股息率（仅当采集器成功返回时生成有效数据）。
- `data/a-share-valuation-v2/sw-industry-level1-monthly.csv`：申万一级行业月度PE/PB。
- `data/a-share-valuation-v2/sw-industry-level2-monthly.csv`：申万二级行业月度PE/PB。
- `scripts/fetch_all_a_share_snapshot.py`：全A股票每日估值横截面采集器，使用东方财富 Data Center `RPT_VALUEANALYSIS_DET` 按交易日批量查询，避开 Push2 行情接口限流。
- `data/a-share-valuation-v2/all-a-share-current-snapshot.csv`：全A当日PE-TTM/PB/PS-TTM等估值快照（仅在有效证券数通过最低阈值后替换上一版）。
- `data/a-share-valuation-v2/all-a-share-snapshot-audit.json`：快照日期、抓取时间、证券数量、重复代码、来源字段、原始文件与输出SHA256。
- 对应JSON审计：`extended-index-audit.json`、`sw-industry-audit.json`。
- 网页：`articles/a-share-valuation-v2.html`。

## 数据来源与限制

### 核心宽基（既有数据）

来源：Legulegu经AKShare采集。PE使用明确字段“滚动市盈率”；PB使用“市净率”。月度值取当月最后一条真实观测，保留来源日、字段、原始CSV及SHA256。当前已验收上证50、沪深300、中证500、中证1000。历史样本覆盖不一致，分位按各自可用窗口计算。

### 扩展宽基（新增尝试）

来源：FundDB经AKShare的 `index_value_hist_funddb`。候选包括创业板指、科创50、中证A500、中证红利、红利低波。PE/PB/股息率分别抓取、分别保存；供应商原字段和原始文件哈希保留。

重要：基金数据库页面/接口可访问不等于数据授权已确认。该数据仅作个人研究候选，公开网页不得将原始数据无许可再分发。指数代码只作映射，不表示供应商内部symbol必然同名。若接口未返回，不写入虚构值。新指数样本不足5/10年时不计算相应分位。

### 全A股票每日横截面（新增）

来源：东方财富 Data Center `RPT_VALUEANALYSIS_DET`，按实际交易日过滤并分页读取。字段优先采用 `PE_TTM`、`PB_MRQ`、`PS_TTM`，并保留原始价格、市值和辅助字段。该层是全A当日截面筛选，不是历史PE/PB序列，也不是财报公告时点数据库。Push2行情接口曾在GitHub Actions被限流，因此快照采集已切换至Data Center；若接口无数据或有效证券数少于1000，不覆盖上一版成功快照。

### 申万行业（新增）

来源：申万宏源研究指数月报表，经AKShare `index_analysis_monthly_sw`。月份列表取 `index_analysis_week_month_sw` 的实际可查询日期；按一级、二级分类分别抓取，保留每月原始CSV、行业代码、当月名称、父行业、原始PE/PB字段、观测日期及SHA256。

口径约束：
- 源字段“市盈率”记为 `PE_REPORTED`，不擅自重命名为PE-TTM。
- PB记为 `PB`。
- 行业代码作为系列主键；名称和父行业按每个月原样保存。
- 申万分类调整可能导致代码或行业名称变化，不跨代码拼接，也不把当前行业分类回填到过去。
- 历史分位由页面基于真实月度观测计算；必须连续覆盖完整60/120个月，否则分位显示缺失。
- 月报历史样本存在缺月时，不用插值、前值填充或模型外推。

### 全A快照首轮实测（2026-12-21）

- 东方财富 Data Center `RPT_VALUEANALYSIS_DET` 首次成功返回2026-12-21交易日数据。
- 有效记录5,583条、证券代码唯一5,583个、重复代码0；接口报告2页，返回数与去重后记录数一致。
- PE字段为 `PE_TTM`，PB字段为 `PB_MRQ`，PS字段为 `PS_TTM`；保留来源原始值，不把负PE解释为便宜。
- 原始JSON SHA256：`5d598ab6f80bf193b49c7d5f0cd172093c42837a5c2aa05fdf9500fd79e428ed`。
- 输出CSV SHA256：`39b0719c693dfd9492de84c94fce1064c9727b155315f90427efde309b570856`。
- 该数据是当前横截面，不代表历史点时估值；历史估值与财报PIT仍然单独建设。

## 当前未宣称完成的部分

1. 申万行业历史分类的PIT映射及成分股历史名单。
2. 全A股票历史估值（PE/PB/PS）逐证券连续数据及历史退市样本。
3. 全A历史财报公告日版本、重述版本和历史股本/稀释股数。
4. 所有行业适配估值模型及DCF自动化的点时输入数据。
5. 估值信号对未来3/5/10年真实收益、回撤的无前视检验。
6. 行业/个股数据公开再分发权利。

## 自动化

工作流：`.github/workflows/build-index-valuations.yml`。本次将新增采集器加入该工作流，按push触发，并在每月计划任务中自动更新。运行日志与本目录JSON审计为采集状态的唯一判断依据。提交脚本不等于采集成功；只有原始文件、记录数、日期覆盖、字段、缺失、重复、哈希均通过审计才可标为PASS。

## 主要参考文档

- AKShare指数与申万行业接口文档：https://github.com/akfamily/akshare/blob/main/docs/data/index/index.md
- AKShare FundDB指数估值接口文档：https://github.com/akfamily/akshare
- 中证指数公司指数产品：https://www.csindex.com.cn/
- 申万宏源研究指数分析：https://www.swsresearch.com/institute_sw/allIndex/analysisIndex
- 理杏仁行业估值API（需要用户专属Token）：https://www.lixinger.com/api/open-api/html-doc/cn/industry/fundamental/sw_2021
- Tushare申万行业分类文档（需满足积分权限）：https://tushare.pro/document/2?doc_id=181
