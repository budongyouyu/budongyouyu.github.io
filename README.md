# 季夏 · 个人研究站

一个深色、极简、带一点仪器感的个人网站：**市场量化 / arXiv 导读 / 个人日志 / 学习成果**。

首页是一屏星野与一句主张，向下滚动才进入四个入口。两套独立的工作流每天自动更新内容；站点本身是零依赖静态站。

## 快速开始

```powershell
cd G:\Project\personal-site

# 构建
node src/build.mjs

# 本地预览（默认 http://127.0.0.1:4173）
node src/server.mjs --port 4173
```

或：

```powershell
npm run build
npm run dev
```

## 目录

```text
personal-site/
├─ site.config.json          # 站名、导航、分类、作者、URL
├─ content/
│  ├─ about.md               # 关于页
│  ├─ market/*.md            # 市场量化（发布接口写入）
│  ├─ arxiv/*.md             # arXiv 导读（发布接口写入）
│  ├─ log/*.md               # 个人日志
│  └─ learning/*.md          # 学习成果
├─ src/
│  ├─ build.mjs              # 静态站生成器
│  ├─ server.mjs             # 本地静态服务器
│  ├─ check.mjs              # 构建后链接检查
│  ├─ lib/markdown.mjs       # 零依赖 Markdown 渲染
│  ├─ lib/templates.mjs      # 页面模板
│  └─ assets/                # CSS / JS
├─ static/
│  └─ assets/                # 封面、图表、hero.svg、favicon
│     └─ published/          # 外部工作流发布后的图表/封面
├─ inbox/                    # 外部工作流投放发布包的接口
├─ scripts/
│  ├─ publish.mjs            # 唯一发布边界：校验 → 复制 → 构建
│  └─ make-covers.mjs
├─ publications.json         # 发布审计
└─ public/                   # 构建产物（可直接部署）
```

工作流代码不在网站里，在平级的 `G:\DeepSeekWorkSpace\plugins\workflows\`：

```text
plugins/
├─ contract/                 # 发布契约（manifest schema）
├─ arxiv/                    # arXiv 一体化插件（研究热度 + 10 篇精读）
└─ market-quant/             # 市场量化插件
```

## 写一篇文章

在 `content/<分类>/` 下新建 Markdown 文件：

```markdown
---
title: "文章标题"
date: 2026-12-12
category: log
tags: [生活, 阅读]
summary: "一句话摘要，会出现在列表和 RSS 里。"
cover: /assets/covers/log-2026-12-12.svg
---

正文从这里开始。
```

分类：`market` / `arxiv` / `log` / `learning`。文件名会加上分类前缀作为 slug，例如 `content/log/2026-12-11-building-this-site.md` → `/posts/log-2026-12-11-building-this-site/`。

## 工作流与网站是分开的

工作流插件只写自己的 `outbox/`；网站只读 `content/` + `static/`。中间由 `scripts/publish.mjs` 做唯一发布边界，网站不 import 任何工作流代码。

```text
G:\DeepSeekWorkSpace\plugins\workflows\<workflow>\outbox\<runId>\
  ├─ manifest.json
  ├─ post.md
  └─ assets/
        │
        ▼  放进 personal-site/inbox/ 或直接 --bundle
node scripts/publish.mjs --inbox --build
        │
        ▼
content/<category>/<date>.md + static/assets/published/...
        │
        ▼
public/
```

- 契约：`G:\DeepSeekWorkSpace\plugins\workflows\contract\README.md` 与 `publication.schema.json`
- 投放：把 bundle 放进 `personal-site/inbox/`，执行 `node scripts/publish.mjs --inbox --build`
- 直接发布：`node scripts/publish.mjs --bundle G:\DeepSeekWorkSpace\plugins\workflows\market-quant\outbox\<runId> --build`
- 上传：`--push` 提交 `content/`、`static/`、`publications.json` 到 Git，触发云端构建；或者只上传 `public/`。
- 上传方式与工作流无关：Git、rsync、对象存储都只消费 `public/`。

## 两套工作流（外部插件）

### 市场量化插件

```powershell
node G:\DeepSeekWorkSpace\plugins\workflows\market-quant\run.mjs
```

采集 A 股 / 美股 / 宏观 → SQLite → 指标 → SVG → 日报 bundle → 调用 publisher → 构建。计划每个工作日 **16:10**；定时任务待启用。

### arXiv 研究热度与每日精读插件（一体化）

```powershell
# 一条命令：研究热度 → 抓取初筛 → 校验 10 篇中文精读 → 发布包 → 发布并构建
node G:\DeepSeekWorkSpace\plugins\workflows\arxiv\run.mjs --date 2026-12-12

# 需要分步时（可选）
python G:\DeepSeekWorkSpace\plugins\workflows\arxiv\heat.py --date 2026-12-12
python G:\DeepSeekWorkSpace\plugins\workflows\arxiv\fetch.py --date 2026-12-12
# 填好 data\summaries-2026-12-12.json 后：
node G:\DeepSeekWorkSpace\plugins\workflows\arxiv\run.mjs --no-fetch --no-heat
```

以最近有提交的日期为节点，输出一份研究热度报表；再从数学、理论物理各选 5 篇（共 10 篇）做中文精读。其余抓取论文只进入统计报表。计划每天 **08:30** 运行；定时任务待启用。

两套工作流是 `G:\DeepSeekWorkSpace\plugins\workflows` 下的独立插件（arXiv 已合并为单个 `arxiv/` 目录），有各自的目录、数据、状态文件与手动入口；网站只在发布时通过 `publish.mjs` 接收数据并重建。

## 自动化

**当前没有启用任何每日定时任务**，等待确认后再创建。手动入口：

| 工作流 | 计划 | 手动命令 |
|---|---|---|
| 市场量化调研 | 周一至周五 16:10 | `node G:\DeepSeekWorkSpace\plugins\workflows\market-quant\run.mjs` |
| arXiv 研究热度与导读 | 每天 08:30 | `node G:\DeepSeekWorkSpace\plugins\workflows\arxiv\run.mjs` |

如果希望脱离 DSH，用 Windows 任务计划程序：

```powershell
schtasks /Create /TN "Market Quant Daily" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 16:10 `
  /TR "powershell -NoProfile -ExecutionPolicy Bypass -File G:\Project\personal-site\scripts\run-daily.ps1"
```

arXiv 工作流需要先写中文 summaries，建议由 DSH 的 agent 任务驱动；也可以把 `fetch.py` 接到任意 LLM 摘要步骤。

## 部署

`public/` 是完整静态站点，可直接部署到 GitHub Pages、Cloudflare Pages、Netlify、Vercel 或任意静态服务器。

1. 修改 `site.config.json` 的 `url` 为正式域名；
2. `node src/build.mjs`；
3. 上传 `public/`。

## 自定义

- 站名 / 导航 / 分类：`site.config.json`
- 深色主题色、字号、间距：`src/assets/style.css` 顶部变量
- 首页文案与入口卡：`src/lib/templates.mjs` 的 `homePage`
- Hero 星野：`static/assets/hero.svg`
- 封面：`scripts/make-covers.mjs` 或替换 `static/assets/covers/`

## 已知限制

- 市场数据来自公开免费源，适合研究，不适合交易；
- arXiv 导读基于摘要整理，不替代原文；预印本未经同行评审；
- 没有评论、登录或服务端搜索；
- 搜索是构建时生成的静态索引。
