# arXiv 研究热度与每日精读（一体化插件）

一个插件、一条命令，覆盖 arXiv 相关的全部功能：

| 功能 | 阶段 | 脚本 | 一句话 |
|---|---|---|---|
| 研究热度 | heat | `heat.py` | 7 个领域在节点日 / 近 7 日 / 前 7 日的投稿量、7 日占比、动量、温度标签 |
| 采集初筛 | fetch | `fetch.py` | 数学 6 类 + 理论物理 3 类 + 量化经济 9 类各抓 40 篇，按关键词/时效/交叉列表打分，分别取 5 / 5 / 10 篇（共 20 篇） |
| 中文精读 | digest | `data/summaries-<date>.json` | 20 篇的中文标题、理由、三条贡献、关键词（外部编辑或 `summarize.py` 自动生成） |
| 渲染成稿 | render | `render.py` | 校验后生成「热度报表 + 20 篇精读」正文、封面、manifest 发布包 |
| 发布构建 | publish | `run.mjs` → 站点 `scripts/publish.mjs` | 发布边界在网站，插件不写站点目录 |

> 对外发布标识仍是 `arxiv-daily`（manifest.workflow、图片路径 `/assets/published/arxiv-daily/`），
> 因为网站白名单与已发布文章依赖它；插件实体只有本目录 `arxiv/` 一个。

## 运行

```powershell
cd G:\DeepSeekWorkSpace\plugins\workflows\arxiv

# 一条命令跑全流程：热度 → 采集 → 校验精读 → 生成发布包 → 发布 + 构建站点
node run.mjs --date 2026-12-12

# 分步：只跑热度（约 1–2 分钟，含 3 秒礼貌间隔）
python heat.py --date 2026-12-12
python heat.py --date 2026-12-12 --reuse      # 复用已抓快照，只重画图与报表
python heat.py --date 2026-12-12 --offline    # 不联网，只校验已有快照

# 只抓取并初筛
python fetch.py --date 2026-12-12 --pool 40 --per-group 5

# 没有精读文件时先跑一遍，生成骨架（退出码 3，不发布）
python run.py --no-heat --no-fetch --date 2026-12-12
# → 填完 data/summaries-2026-12-12.json 再重跑
node run.mjs --no-heat --no-fetch --date 2026-12-12
```

常用参数：`--date`（日期，默认今天）、`--no-heat`、`--no-fetch`、`--heat-offline`、`--heat-reuse`。

## 数据流（全部在本目录内闭环）

```text
fields.json ──> heat.py ──> data/heat-<date>.json
                          assets/heat-<date>.svg
                          reports/heat-<date>.md

arXiv API ──> fetch.py ──> data/papers-<date>.json        # 40×3 池子 + 选中的 20 篇

（精读步骤写入）data/summaries-<date>.json

render.py ──> outbox/<runId>/manifest.json
             outbox/<runId>/post.md
             outbox/<runId>/assets/{cover.svg, heat-<date>.svg}
             status.json                                  # lastRun + 20 条历史

run.mjs ──> G:\Project\personal-site\scripts\publish.mjs --bundle <包> --build
          ├─ content/arxiv/YYYY-MM-DD.md
          ├─ static/assets/published/arxiv-daily/YYYY-MM-DD/*.svg
          └─ public/（重建）
```

## 每次执行会产出什么

| 产物 | 内容 |
|---|---|
| `data/heat-<date>.json` | 数据节点、三个窗口的全站总量、7 个领域的计数 / 7 日占比 / 动量 / 温度标签 |
| `assets/heat-<date>.svg` | 热度横条图（深色、760px 宽） |
| `reports/heat-<date>.md` | 单独的热度报表 Markdown（与推文同源） |
| `data/papers-<date>.json` | 采集池、评分、选中的 20 篇（id / 标题 / 作者 / 分类 / 摘要 / 分组） |
| `data/summaries-<date>.json` | 中文精读；缺失时生成骨架，填完才继续 |
| `outbox/<runId>/post.md` | 最终推文：研究热度日报 + 今日 20 篇精读 + 今日观察 + 方法边界 |
| `outbox/<runId>/manifest.json` | 发布契约：workflow / slug / 分类 / 封面 / 资源映射 / 校验数字 |
| `outbox/<runId>/assets/*` | 封面 + 热度图 |
| `outbox/_drafts/arxiv-<date>-draft.md` | 仅在摘要不全等校验失败时出现，写明缺哪几篇 |
| `status.json` | 最近一次 runId / bundle / 篇数 / 热度节点 / 标题 / 耗时 + 20 条历史 |
| 站点侧（发布后） | `content/arxiv/<date>.md`、`static/assets/published/arxiv-daily/<date>/*`、重建的 `public/` |

## 精读文件格式

```json
{
  "date": "2026-12-12",
  "headline": "一句标题",
  "overview": "今日总览，2–3 句",
  "observations": ["观察 1", "观察 2", "观察 3"],
  "papers": {
    "2612.17291": {
      "titleZh": "中文标题",
      "why": "为什么值得读，2–3 句通俗解释",
      "points": ["核心贡献 1", "核心贡献 2", "核心贡献 3"],
      "keywords": ["关键词"]
    }
  }
}
```

## 校验与失败行为

- 必须 20 篇、数学 5 / 理论物理 5 / 量化经济 10、每篇中文摘要齐全、热度报表非空；
- 任一条不满足：写 `outbox/_drafts/`、退出码 2，不生成发布包、不碰站点；
- 精读文件缺失：生成骨架、退出码 3；
- 热度或采集失败但有旧数据：警告后继续；旧数据也没有则中止。

## 领域定义

编辑 `fields.json`（一个领域 = 一条 `cat:` 查询）：

| 领域 | 查询 |
|---|---|
| AI / 机器学习 | `cat:cs.AI OR cat:cs.LG` |
| 数学 | `cat:math.AP OR cat:math.AG OR cat:math.PR OR cat:math.ST OR cat:math.NT OR cat:math.CO` |
| 理论物理 | `cat:hep-th` |
| 量子信息 | `cat:quant-ph` |
| 凝聚态 | `cat:cond-mat.str-el OR cat:cond-mat.mes-hall` |
| 引力与宇宙 | `cat:gr-qc OR cat:astro-ph.CO` |
| 量化经济（q-fin） | `cat:q-fin.GN OR cat:q-fin.PM OR cat:q-fin.TR OR cat:q-fin.RM OR cat:q-fin.MF OR cat:q-fin.CP OR cat:q-fin.ST OR cat:q-fin.EC OR cat:q-fin.PR` |

换主题（基金、人才、期刊）只需替换 `fields.json` 的查询，或把 `heat.py` 里的 `arxiv_count` 换成别的数据源。

## 边界

- 热度是投稿量/注意力指标，不是质量或引用影响力排名；
- `cat:` 查询包含交叉列表，同一篇会重复计入多个领域，占比可重叠；
- 占比分母是同期全站投稿，可抵消 arXiv 整体增长；
- 动量阈值：≥ +5% 升温，≤ −5% 降温，其余平稳；
- 预印本未经同行评审；中文导读基于摘要整理，不替代原文。

## 定时任务

`workflow.json` 里计划为每天 08:30（Asia/Shanghai），**当前 `schedule.enabled = false`**，
没有创建任何 DSH 定时任务；需要时再明确下达执行命令。

## 自动托管（GitHub Actions）

仓库里的 `.github/workflows/arxiv-daily.yml` 每天 **09:17（北京时间，UTC 01:17）** 运行：
热度快照 → 抓取初筛 → 中文精读（`summarize.py --auto-summarize`）→ 渲染 → 站点发布 →
企业微信推送（文本 + 热度图 PNG）。可以手动 `workflow_dispatch`。

中文精读需要模型凭据（OpenAI 兼容接口）：

- 仓库 **Settings → Secrets and variables → Actions** 新建 secret `ARXIV_LLM_API_KEY`；
- 可选变量 `ARXIV_LLM_BASE_URL`（默认 `https://api.deepseek.com`）与
  `ARXIV_LLM_MODEL`（默认 `deepseek-chat`）；
- 没配 key（或调用失败）时 `summarize.py` 会写兜底摘要（原标题 + 摘要原句，`auto=true`），
  发布与推送照常进行，不会中断；之后配置好 key 再手动触发一次即可换成中文精读；
- 注：GitHub Models（`models.github.ai`）已于 2026-07-30 退役，现在只返回 `OK`，不要再用。

arXiv API 在 GitHub 共享出口 IP 上会触发 HTTP 429：`heat.py` 与 `fetch.py` 都带指数退避重试，
`run.py` 放宽了热度/采集的超时；偶发失败时企业微信会收到失败告警（含运行日志链接），
冷却几分钟后在 Actions 页面手动 Run workflow 即可补跑。
