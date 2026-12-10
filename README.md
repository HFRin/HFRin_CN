## @HFRin_CN 的推文存档

本仓库为 [@HFRin_CN](https://twitter.com/HFRin_CN) 的 Twitter/X 推文存档，
通过 [Wayback Machine](https://web.archive.org) 抓取并用 X 官方数据导出补全，使用 GitHub Pages 自动部署。

🔗 在线阅读：**https://twitter.hfrin.com/**

---

### 收录范围

| 项目 | 数量 |
| --- | --- |
| 推文 | 3042 条（2024-04-10 ~ 2026-12-09） |
| 其中回复 | 2351 条 |
| 带媒体 | 616 条 |
| 图片 / 视频 | 662 / 42 |

数据来自两条互补的管道：

- **Wayback 快照** —— 真实网页快照，带原始页面结构；
- **X 官方数据导出** —— 覆盖完整时间线，补齐 Wayback 只抓到零星页面的部分。

两者按推文 ID 去重，快照优先，媒体文件全部本地化保存。

### 更新方式

- `.github/workflows/update.yml` —— 每日 03:00（北京时间）Wayback 增量抓取；
- `.github/workflows/import-official.yml` —— 手动触发，从 Release 读取官方数据导出 zip 并导入。

官方导出的 zip 存放在 Release `archive-official-*` 下作为数据源，`tools/import_official.py`
负责把它转换成阅读器契约（清洗后的 HTML + v2 风格元数据 + 本地媒体），幂等且不覆盖已有快照。

### 爬取脚本

存档框架由 [IncandescenceArchiver](https://github.com/sjshb57/IncandescenceArchiver) 自动抓取，
基于 GitHub Actions 定期增量更新。

### 阅读器

前端基于 [白炽阅读器 · IncandescenceReader](https://github.com/sjshb57/IncandescenceReader)。

---

> 内容版权归原作者所有，本仓库仅用于存档与纪念目的。

**本仓库 Fork 自 [sjshb57/IncandescenceArchiver](https://github.com/sjshb57/IncandescenceArchiver)，
遵循上游项目 [AGPL-3.0](https://www.gnu.org/licenses/agpl-3.0.html) 开源协议。**
