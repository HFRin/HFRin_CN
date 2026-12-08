# HFRin_CN · 推文存档

基于 [Wayback Machine](https://web.archive.org) 的 X/Twitter 账号 **[@HFRin_CN](https://x.com/HFRin_CN)** 存档站。

存档源：`accounts/HFRin_CN/cdx_data.json` — 494 条 Wayback 快照 / 488 条独立推文，跨度 2026-03-17 → 2026-12-05。

HTML 快照、图片、视频、头像一并保存，可离线阅读。

- 存档工具：[sjshb57/IncandescenceArchiver](https://github.com/sjshb57/IncandescenceArchiver)（AGPL-3.0）
- 站点地址：`https://hfrin.github.io/HFRin_CN/`

## 首次建档

Actions → 「**首次建档**」→ Run workflow（`since` 留空跑全量）。

## 自动更新

`update.yml` 已配置 `cron: '0 19 * * *'`，即每天北京时间 03:00 自动增量。

也可手动：Actions → 「**增量更新**」→ Run workflow；`only_index=true` 只重建索引，不抓取。

## 结构

```
accounts/HFRin_CN/wayback_snapshots/
  html/ json/ image/ video/ avatar/
  profile.json    ← 昵称、简介、置顶，可手改
  index.json      ← build-index 生成
```

存档内容版权归原作者所有，本仓库仅做数字保存。
