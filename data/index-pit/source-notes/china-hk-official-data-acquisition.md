# 中国与香港指数历史成分/权重：官方数据获取路线

本文件记录可验证的官方或官方代理数据入口。公开网页能访问，不等于底层指数数据可自由再分发；在授权范围确认前，不将候选名单复制进公开仓库。

## 1. 中证指数（沪深300、中证500、中证1000、中证全指）

**优先入口：China Investment Information Services（CIIS）/中证指数数据服务**

- CSI 官方历史数据产品说明：https://www.ciis.com.hk/hongkong/en/historicaldata1/index.shtml
- CSI Fundamental Data（成分权重、公司行动、除数）：https://www.ciis.com.hk/hongkong/en/idata/csifundamentaldata/index.shtml
- 联系邮箱：idata@ciis.com.hk

CIIS 页面说明其历史数据产品由上交所、中证指数公司和中金所直接提供；CSI Fundamental Data 可提供：
- 每日收盘成分权重（Close Weight）
- 下一交易日开盘权重（Weight for Next Day）
- 待纳入证券/成分调整文件（Securities To Be Included）
- 公司行动（分红、股本变化、增发等）
- 指数除数变化

CSI Fundamental Data 需要先取得许可，之后可通过 CIIS SFTP、CSI 或授权信息供应商交付。联系：idata@ciis.com.hk。\n\n另有独立的官方历史数据产品：CIIS说明CSI历史数据由CSI直接提供，订阅可从首个发行日开始；其历史数据页面列出中国指数日内快照数据起始日为2017-01-03、价格为每3个月US$500；SSE与中国指数日终历史数据起始日为1990-12-19、页面列价US$1,000/年。历史数据产品申请联系hd@ciis.com.hk。注意：历史指数值产品与成分权重产品是不同授权项目。需要分别确认历史回溯、修订数据、字段、内部研究与公开再分发范围。

## 2. 恒生指数 / 恒生科技

**优先入口：Hang Seng Indexes Data & Analytics**

- 官方数据与分析服务：https://www.hsi.com.hk/en-hk/solutions/data-analytics/
- 官方指数资源入口：https://www.hsi.com.hk/en-hk/indexes/

官方服务区分数据订阅与数据许可：数据订阅包含成分数据包、历史数据；数据许可涉及内部用途及数据传播。联系：info@hsi.com.hk，+852 2877 0704。官方Index360页面另列出历史成分变动查询入口，Index Reports提供月末成分表现报告。应分别询问HSI与HSTECH的历史成分、调整公告、每日权重、自由流通因子、历史回溯长度，以及能否获得2021年之前的完整历史。

## 3. 纳斯达克100

**官方入口：Nasdaq Global Index Watch（GIW）**

- GIW：https://indexes.nasdaq.com/
- Nasdaq Index Methodology Guide：https://indexes.nasdaq.com/docs/Nasdaq_Index_Methodology_Guide.pdf

Nasdaq方法文件说明GIW提供历史与当前指数值、成分及权重、公司行动和预估成分数据；GIW Web Services提供REST API，GIFFD提供SFTP文件交付，均使用GIW客户凭据。应申请正式凭据并确认历史回溯与许可范围。

## 4. 标普500

- 上游开源重建数据：https://github.com/fja05680/sp500 （MIT许可，已在本仓库单独留存许可证和来源说明）
- 学术数据访问路径：CRSP/WRDS提供历史成员数据；其使用需要机构/订阅访问。
- S&P Dow Jones Indices的成分数据应以正式授权为准。第三方MIT重建数据不能替代官方数据产品，也不能解决证券永久ID和退市证券价格覆盖问题。

## 5. 下单/询价时必须确认的字段

要求供应商提供机器可读样本及字段字典，至少包括：
1. index_id、指数全名、币种、价格/全收益版本和指数方法版本；
2. security_id（优先ISIN/SEDOL/CIK/交易所证券ID），ticker_asof及历史代码变更；
3. announcement_date、notice_date、effective_date、asof_date；
4. 加入/删除事件及其生效日期；
5. 每日收盘权重、下一交易日权重、自由流通因子、指数股数、市值；
6. 公司行动、除数调整和历史修订；
7. 原始文件名、生成时间、供应商文档ID、SHA256；
8. 授权范围：内部研究、模型回测、公开网页展示、原始数据再分发分别是否允许。

## 6. 当前公开候选档案的使用边界

yfiua/index-constituents提供CSI300/CSI500/CSI1000/HSI月度快照候选档案，仓库代码许可证为Apache-2.0；其README列出的底层来源包含中证指数、Bloomberg等。仓库代码许可证不自动证明底层指数数据可再分发。当前自动审计只保存覆盖数、哈希和质量标记，不保存成分明细、不产生权重，也不将它并入生产点时回测。


## 7. 2026-12-24候选档案质量审计结果

已固定上游 `yfiua/index-constituents` commit `7728b05d34af2e1a59b85777e284387403845dbd`，逐月核验到2026-11：

| 指数 | 档案覆盖 | 每期成分数 | 代码格式异常 |
|---|---:|---:|---:|
| 沪深300 | 41/41期（2023-07至2026-11） | 300 | 0期 |
| 中证500 | 34/34期（2024-02至2026-11） | 500–576 | 20期 |
| 中证1000 | 20/20期（2025-04至2026-11） | 1,000 | 0期 |
| 恒生指数 | 41/41期（2023-07至2026-11） | 80–88 | 0期 |

**中证500候选档案存在严重格式问题：**34期中20期有无效证券代码，合计3,184个异常代码观察；2026-11快照576行，其中167个代码不符合A股证券代码格式。上游解析函数会把以0或3开头的代码直接追加 `.SZ`，从而把类似 `0020.HK` 的香港代码变成 `0020.HK.SZ`。因此中证500这份候选档案不得直接用于历史成分回测。

本审计只保存每期文件SHA256、行数、异常计数和来源链接，不保存原始成分名单。所有四个指数均无成分权重数据。该档案仍是外部参考，不替代CIIS/中证指数或恒生指数公司的授权历史数据。
