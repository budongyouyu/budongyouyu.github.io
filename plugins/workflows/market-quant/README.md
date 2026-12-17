# 市场量化调研工作流

一条可复现、可审计、不依赖大模型生成数字的每日市场日报流水线。

## 一条命令

```powershell
cd G:\DeepSeekWorkSpace\plugins\workflows\market-quant
node run.mjs
```

默认行为：

1. 采集 A 股（Sina）、美股（Yahoo Finance）日线；
2. 写入 `data/market.db`（SQLite）；
3. 计算指标、生成 SVG、渲染 Markdown；
4. 产出 `outbox/<runId>/` 发布包；
5. 调用网站的 `scripts/publish.mjs`，把数据放进网站并构建 `public/`。

选项：

| 参数 | 说明 |
|---|---|
| `--no-fetch` | 不联网，直接用现有数据库重新生成日报 |
| `--with-macro` | 额外抓取 FRED 宏观序列（较慢，可选） |
| `--date YYYY-MM-DD` | 指定发布日（默认今天） |

Python 只用标准库；Node 构建器零依赖。

## 目录

```text
plugins/market-quant/
├─ workflow.json      # 工作流清单：步骤、计划、产物
├─ run.mjs            # 一键入口：Python 流水线 + 发布 + 站点构建
├─ run.py             # 采集 → 分析 的编排
├─ engine.py          # 数据采集与 SQLite 入库（Sina / Yahoo / FRED）
├─ analyze.py         # 指标计算、SVG 图表、Markdown 日报、质量校验
├─ status.json        # 最近运行状态与历史
├─ data/
│  ├─ market.db       # 结构化行情与宏观数据
│  ├─ raw/<run_id>/   # 原始响应（不可变）
│  └─ normalized/     # CSV 导出
├─ reports/           # 原始数据报告（非站点正文）
└─ outbox/<runId>/    # 发布包：manifest.json / post.md / assets/
```

## 指标口径

| 指标 | 定义 |
|---|---|
| 1 日涨跌幅 | 最新收盘 / 前一交易日收盘 − 1 |
| 5 / 20 日涨跌幅 | 最新收盘 / N 个交易日前收盘 − 1 |
| 20 日年化波动率 | 日收益率标准差 × √252 |
| 60 日最大回撤 | 60 日净值曲线峰谷最大跌幅 |
| 市场广度 | 自选池上涨家数 / (上涨 + 下跌) |
| 相关性 | 40 个共同交易日收益率的 Pearson 系数 |
| 市场温度 | `50 + 22·tanh(mom20/8) + 18·tanh((breadth−0.5)·3.2) − 14·tanh((vol20−18)/12)`，截断到 0–100 |

温度只做描述，不做预测。

## 发布与自动化

- 产物：`outbox/market-quant/<runId>/`，包含 `manifest.json`、`post.md`、`assets/`；
- 发布：`node scripts/publish.mjs --latest market-quant --build` 把 bundle 复制到 `content/` + `static/assets/published/`，再构建站点；
- 上传：`publish --push` 提交 `content/`、`static/`、`publications.json` 到 Git，触发云端构建；也可以用 rsync 上传 `public/`；
- 计划：每个工作日 16:10（Asia/Shanghai）运行；**定时任务待启用**，当前通过手动命令触发；
- 失败：写入 `outbox/_drafts/`，`status.json` 记录原因，退出码非零。

## 部署到服务器（每日自动推送）

`deploy/` 里是 Ubuntu/Debian 的一键托管包：安装脚本会把站点 + 本工作流装进
`/opt/jixia`，注册 systemd 定时器（工作日 08:10 UTC = 北京 16:10）和 Nginx，
并配好 `notify.py` 的推送（企业微信 / 飞书 / 钉钉 / Server酱 / Telegram / SMTP 邮件）。

```bash
# 在服务器上（root）：
bash deploy/install.sh --site-src /path/to/personal-site
# 立刻跑一次并看日志：
systemctl start market-quant.service && journalctl -u market-quant.service -n 60 --no-pager
```

推送配置在 `/etc/jixia/market-quant.env`；`notify.py --selftest` 可离线验证推送负载；
`--dry-run` 可以只打印将要推送的消息。完整说明见 [`deploy/README.md`](deploy/README.md)。

## 已知限制

- 无复权因子、公司行为、交易成本与回测；
- Yahoo 为第三方免费源，仅适合研究；
- FRED 在中国 / 日本部分序列上更新滞后；
- 日报是市场描述，不是投资建议。
