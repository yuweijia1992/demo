# 全球指数估值监测系统 V2.1 — GitHub Pages 部署说明

- 页面：[/articles/global-index-valuation.html](../../articles/global-index-valuation.html)
- GitHub Pages：<https://yuweijia1992.github.io/demo/articles/global-index-valuation.html>
- 数据审计：source-audit.csv
- 来源登记：sources.csv
- SHA256：sha256-manifest.txt
- 月度估值导入模板：monthly-history-import-template.csv
- 点时财务模板：pit-fundamentals-template.csv
- 未来回报模板：forward-return-template.csv

页面的历史估值拉取功能直接读取上游公开CSV。沪深300原始数据未在本仓库镜像，遵循上游项目没有公开授权文件的现状；标普500Shiller数据继续引用原始公开仓库。浏览器跨域读取失败时，可在网页中下载原始文件后通过CSV导入。

数据缺口、口径、覆盖审计和不应混用的指标见 `README.md`。
