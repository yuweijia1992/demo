# A股估值判断系统 V2.0：数据目录与口径说明

生成时间：2026-12-21

## 本次新增

- `scripts/fetch_a_share_valuation_v2.py`：扩展宽基指数与申万行业月度估值采集器。
- `data/a-share-valuation-v2/extended-index-public-snapshot.csv`：创业板指、科创50、中证A500、中证红利的第三方公开当前估值快照（2026-12-17/18），不作为历史月频序列。
- `data/a-share-valuation-v2/extended-index-public-snapshot-audit.json`：快照来源、字段、日期、SHA256和口径限制。
- `data/a-share-valuation-v2/sw-industry-current.csv`：Legulegu直采的申万一级行业当前PE-TTM、PB、股息率和成分数量（31个）。
- `data/a-share-valuation-v2/sw-industry-aggregated-current.csv`：SWS官方SW2021分类与最新成分归属，结合全A估值快照计算的一级/二级/三级行业当前市值加权PE/PB估算及覆盖率。
- `data/a-share-valuation-v2/sw-industry-current-audit.json`：行业当前截面采集审计。
- `scripts/fetch_all_a_share_snapshot.py`：全A股票每日估值横截面采集器，使用东方财富 Data Center `RPT_VALUEANALYSIS_DET` 按交易日批量查询，避开 Push2 行情接口限流。
- `data/a-share-valuation-v2/all-a-share-current-snapshot.csv`：全A当日PE-TTM/PB/PS-TTM等估值快照（仅在有效证券数通过最低阈值后替换上一版）。
- `scripts/fetch_all_a_share_financial_snapshot.py`：全A最新报告期财务质量采集器。
- `data/a-share-valuation-v2/all-a-share-financial-quality-current.csv`：全A最新报告期ROE、收入/利润同比、资产负债率、经营现金流和FCF YTD快照。
- `data/a-share-valuation-v2/all-a-share-financial-quality-audit.json`：财务数据源、报告期、公告日、样本数和SHA256审计。
- `data/a-share-valuation-v2/all-a-share-snapshot-audit.json`：快照日期、抓取时间、证券数量、重复代码、来源字段、原始文件与输出SHA256。
- 对应JSON审计：`extended-index-audit.json`、`sw-industry-audit.json`。
- 网页：`articles/a-share-valuation-v2.html`。

## 数据来源与限制

### 核心宽基（既有数据）

来源：Legulegu经AKShare采集。PE使用明确字段“滚动市盈率”；PB使用“市净率”。月度值取当月最后一条真实观测，保留来源日、字段、原始CSV及SHA256。当前已验收上证50、沪深300、中证500、中证1000。历史样本覆盖不一致，分位按各自可用窗口计算。

### 扩展宽基（新增）

由于AKShare自1.15.22起移除了FundDB指数名称/历史估值接口，当前采集器不再依赖该旧接口（见AKShare issue #5508）。本版补充创业板指、科创50、中证A500、中证红利的公开估值截面，来源为股叉叉单指数估值页，数据日期2026-12-17/18。PE-TTM、PB、PS-TTM和股息率按页面展示值录入；A500和中证红利PB由该页面按当日成分股总市值加权自算。页面对同一指标展示了不同窗口分位摘要，存在口径不一致，因此不录入该来源分位，也不参与核心估值评分。该CSV是第三方页面截面，不是机器可复核的原始历史序列。

### 全A股票最新财务质量（新增）

首轮验收（2026-12-21）：报告期2026-09-30，匹配当前A股快照5,583只中的5,580只，唯一证券代码5,580；121家金融机构的FCF列置为不适用。财务摘要上游返回5,865行，按当前A股证券代码过滤，避免把非当前证券并入现行全A横截面。

来源：东方财富 Data Center `RPT_LICO_FN_CPD`（公告日与行业标签）、`RPT_DMSK_FN_BALANCE`、`RPT_DMSK_FN_CASHFLOW`，并尝试接入 `RPT_F10_FINANCE_MAINFINADATA`（ROEJQ、ROIC、利息保障、金融机构专项指标等）。按最新可得报告期抓取，公告日期与报告期分别保存。输出ROE、ROIC（仅直接字段返回时）、毛利率、EPS、BPS、营业总收入、归母净利润及同比、资产负债率、经营现金流、资本开支与FCF。

口径：收入、归母净利润、经营现金流和资本开支是报告期年初至今累计值；`FCF_YTD = NETCASH_OPERATE - CONSTRUCT_LONG_ASSET`，属于简化自由现金流代理，不等于严格FCFF/FCFE。ROIC优先取F10主财务指标直接字段ROIC；2026-12-21按报告期批量请求 `RPT_F10_FINANCE_MAINFINADATA` 未返回全市场数据，因此当前ROIC列保持缺失，不使用ROE推算。逐只证券调用虽可能取得字段，但全市场数千次请求尚未通过稳定性与限流审计。历史回测必须按公告日期做点时对齐，不能用当前报告回填过去。

### 全A股票每日横截面（新增）

来源：东方财富 Data Center `RPT_VALUEANALYSIS_DET`，按实际交易日过滤并分页读取。字段优先采用 `PE_TTM`、`PB_MRQ`、`PS_TTM`，并保留原始价格、市值和辅助字段。该层是全A当日截面筛选，不是历史PE/PB序列，也不是财报公告时点数据库。Push2行情接口曾在GitHub Actions被限流，因此快照采集已切换至Data Center；若接口无数据或有效证券数少于1000，不覆盖上一版成功快照。

### 申万行业（新增）

当前可稳定接入的数据：Legulegu经AKShare `index_first_info_sw` 直采31个一级行业PE-TTM、PB、静态股息率和成分数量；二级/三级Legulegu接口实测返回空表，不宣称已取得供应商官方二/三级估值。

为补齐二/三级当前截面，系统另下载申万宏源研究官网SW2021分类字典与股票行业归属历史XLS（`SwClassCode_2021.xls`、`StockClassifyUse_stock.xls`），对每只证券按最新`计入日期`确定当前行业，再与当日全A估值快照匹配，计算市值加权整体PE/PB估算：
- PE = Σ市值 ÷ Σ(市值/个股PE-TTM)，保留负PE对应的亏损贡献；零值/缺失不参与。
- PB = Σ市值 ÷ Σ(市值/个股PB-MRQ)，仅正PB参与。
- 同时输出正PE中位数、PB中位数、行业成分数、匹配数及覆盖率。
- 二级/三级数值是本系统按当前成分归属计算的估算，不是申万官方指数发布值；覆盖率和方法字段必须随数据展示。
- 分类字典与股票归属文件保留原始文件及SHA256；最新归属是当前分类，不回填历史成分。

历史数据候选：申万宏源研究 `index_analysis_monthly_sw`。2026-12-21 GitHub Actions 实测该源请求超时（60秒），因此本轮没有把它作为已取得的月度历史数据，也没有输出虚假的行业历史分位。后续仅在接口稳定后恢复历史采集。

口径约束：
- 源字段“市盈率”记为 `PE_REPORTED`，不擅自重命名为PE-TTM。
- PB记为 `PB`。
- 当前行业代码作为唯一标识；一级、二级、三级层级分开。
- PE-TTM、PB、股息率保留供应商字段，不重算、不互相替代。
- 当前快照不计算历史分位；申万分类调整和历史成分变化不回填。
- 后续若取得月度历史，必须连续覆盖完整60/120个月才计算滚动分位；不插值、不前值填充。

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
