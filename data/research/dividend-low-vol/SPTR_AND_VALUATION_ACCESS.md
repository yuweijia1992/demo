# 官方SPTR与历史估值数据接入说明

## 1. 官方SPTR（日频总回报）

官方索引：S&P 500 Total Return Index（代码 SPTR）。

S&P DJI官网的Performance组件允许选择 Total Return、Daily 和5 Year后导出日频Excel。S&P DJI FAQ明确说明超过5年的历史不在官网免费提供，需订阅或联系 index_services@spglobal.com。当前研究不会把SPX价格回报拼接为SPTR，也不会抓取无授权的第三方全量数据。

### 5年官方导出接收规范

从官方S&P 500指数页选择：
- Return type：TOTAL RETURN（不是PRICE RETURN，也不是NET TOTAL RETURN）
- Frequency：Daily
- Window：5 Year
- Export：官方Excel文件

将文件另存为 `raw/sptr_official_export.csv`，至少包含：
- `date`：YYYY-MM-DD
- `level`：SPTR总回报指数收盘点位

同时提供 `raw/sptr_official_export_metadata.json`，结构：

    {
      "publisher": "S&P Dow Jones Indices",
      "index_name": "S&P 500",
      "index_code": "SPTR",
      "return_type": "TOTAL RETURN",
      "frequency": "Daily",
      "export_date": "YYYY-MM-DD",
      "coverage_start": "YYYY-MM-DD",
      "coverage_end": "YYYY-MM-DD",
      "page_url": "https://www.spglobal.com/spdji/en/indices/equity/sp-500/"
    }

脚本 `scripts/dividend_low_vol/acquire_sptr_and_valuation.py` 会检查元数据、列名、日期、重复值、非正点位和覆盖区间，再生成 `raw/sptr_official_daily.csv`。若元数据声明不完整或文件不符合口径，状态为FAIL。

若要取得2006年以来完整官方SPTR日频数据，需要向S&P DJI购买/订阅许可；后续取得授权文件后分批接入，不以5年公开窗口外推或回填。

## 2. 历史PE、PB、股息率

当前可查到的理杏仁开放平台大陆指数基本面API支持PE-TTM、PB、股息率及分位点统计；API请求需要用户Token，单次日期区间最长10年。该来源为第三方数据服务，不等同于中证指数官方估值档案。

接入方式：
- 在仓库 Actions secrets 添加 `LIXINGER_TOKEN`；
- 不要把Token写进代码、CSV、README或提交记录；
- 脚本按每个指数、每段不超过10年的区间调用；
- 原始JSON和SHA256保存到 `raw/`；
- 只有取得数据、解析返回schema、逐项核对指数代码/时间覆盖/PE/PB/DY口径后，才将状态升级为PASS。

当前未配置Token时，审计将显示 `BLOCKED_WAITING_FOR_LIXINGER_TOKEN`，不会生成空估值数据或假分位数。待官方历史估值序列/第三方接口数据可用后，再分别报告PE-TTM、PB、股息率的5/10/20年分位点及其观测覆盖期。

## 3. 估值口径纪律

- PE统一采用PE-TTM，并保留亏损样本处理方式、加权/等权口径；
- PB统一采用指数层面市值加权口径；金融业权重较高的红利指数需单独解释；
- 股息率应标注过去12个月、未来12个月或静态股息率，不可混算；
- 历史分位数用当时可见数据计算，禁止以当前成份股回填历史；
- 指数正式发布日期之前的估值历史需标记回溯或不适用；
- 中证官方可公开资料与理杏仁第三方数据分别存档，不互相覆盖。
