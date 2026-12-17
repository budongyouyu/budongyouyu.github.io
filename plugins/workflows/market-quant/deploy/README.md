# 市场量化日报 · 远程自动托管（方案 A）

在任意 Ubuntu / Debian 云主机上用一条命令装好：

```bash
# 1) 把「站点」和「工作流」传到服务器（任选其一）
#    A. 直接传目录（在 Windows 上用 tar 打包后 scp，或 rsync）
#    B. 把站点/工作流放进 git 仓库，用 --site-git 拉取
#
# 2) 在服务器上（root）：
bash /path/to/market-quant/deploy/install.sh \
     --site-src /path/to/personal-site \
     --domain your-domain.com          # 可选；没有域名就先不传，用 IP:80 访问
#   只想先看看会做什么、不真正改系统：
bash deploy/install.sh --site-src /path/to/personal-site --dry-run
```

安装完成后：

| 项 | 位置 |
|---|---|
| 站点 | `/opt/jixia/site`（Nginx root = `/opt/jixia/site/public`，默认 80 端口） |
| 工作流 | `/opt/jixia/plugins/workflows/market-quant` |
| 配置 | `/etc/jixia/market-quant.env`（chmod 600，归 jixia 用户） |
| 作业脚本 | `/opt/jixia/bin/market-quant-job.sh` |
| systemd 服务 | `market-quant.service`（一次性任务） |
| systemd 定时 | `market-quant.timer`：`OnCalendar=Mon..Fri *-*-* 08:10:00 UTC`（= 北京 16:10） |
| Nginx 站点 | `/etc/nginx/sites-enabled/jixia-market-quant.conf` |

## 推送配置

编辑 `/etc/jixia/market-quant.env`，按渠道填：

```ini
# 企业微信群机器人（群设置 → 群机器人 → 复制 Webhook）
NOTIFY_KIND=wecom
NOTIFY_WEBHOOK=https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxxx

# 飞书群机器人
# NOTIFY_KIND=feishu
# NOTIFY_WEBHOOK=https://open.feishu.cn/open-apis/bot/v2/hook/xxxx

# 钉钉群机器人
# NOTIFY_KIND=dingtalk
# NOTIFY_WEBHOOK=https://oapi.dingtalk.com/robot/send?access_token=xxxx

# Server酱（推微信）
# NOTIFY_KIND=serverchan
# NOTIFY_WEBHOOK=<SendKey>

# Telegram
# NOTIFY_KIND=telegram
# NOTIFY_WEBHOOK=<bot token>
# NOTIFY_TARGET=<chat id>

# 邮件
# NOTIFY_KIND=smtp
# SMTP_HOST=smtp.qq.com
# SMTP_PORT=465
# SMTP_USER=you@qq.com
# SMTP_PASS=授权码
# SMTP_FROM=you@qq.com
# SMTP_TO=you@qq.com

# 站点公网地址（推送里的"全文"链接；留空则读 site.config.json 的 url）
JIXIA_PUBLIC_URL=https://your-domain.com
```

> 站点 `site.config.json` 里的 `url` 目前还是 `http://127.0.0.1:4173`。上线前改成正式域名并重新 `node src/build.mjs`，否则站内链接/RSS 仍是本机地址。
> 域名要 HTTPS 的话，装完可再执行：`apt install certbot python3-certbot-nginx && certbot --nginx -d your-domain.com`。

## 测试与运维

```bash
# 立刻跑一次（抓数 → 分析 → 发布 → 构建 → 推送）
systemctl start market-quant.service

# 看这次运行日志（含 run.mjs 输出与推送结果）
journalctl -u market-quant.service -n 80 --no-pager

# 不加 systemd 手动跑（用 jixia 用户，和定时任务同权限）
sudo -u jixia /opt/jixia/bin/market-quant-job.sh

# 看下次触发时间 / 是否已启用
systemctl list-timers market-quant.timer
systemctl is-enabled market-quant.timer

# 只测推送（不跑工作流）
sudo -u jixia bash -c 'set -a; . /etc/jixia/market-quant.env; set +a; \
  python3 /opt/jixia/plugins/workflows/market-quant/notify.py --dry-run'

# 推送模块自测（本地起 mock HTTP 服务，不联网）
python3 /opt/jixia/plugins/workflows/market-quant/notify.py --selftest
```

- **失败时**：`market-quant.service` 会以非零状态退出（在 `systemctl status` 里能看到），同时 `notify.py --failed` 会发一条失败告警（如果配置了推送）；日志在 journal 里。
- **漏跑补跑**：timer 开了 `Persistent=true`，服务器关机会在开机后补跑一次。
- **换时间**：改 `/etc/systemd/system/market-quant.timer` 的 `OnCalendar`（注意写 UTC；顺便 `systemctl daemon-reload && systemctl restart market-quant.timer`）。
- **要看宏观（FRED）**：在 env 文件里写 `MARKET_QUANT_ARGS=--with-macro`。

## 更新代码

```bash
# 方式 1：重新上传目录后再跑一次 install.sh（会 rsync 覆盖 /opt/jixia 下对应目录，但不动 env 文件）
bash deploy/install.sh --site-src /new/path/to/personal-site
# 方式 2：如果站点是用 --site-git 装的，git pull 后再 install.sh
```

## 卸载

```bash
systemctl disable --now market-quant.timer
rm -f /etc/systemd/system/market-quant.{service,timer}
systemctl daemon-reload
rm -f /etc/nginx/sites-enabled/jixia-market-quant.conf /etc/nginx/sites-available/jixia-market-quant.conf
systemctl reload nginx
rm -rf /opt/jixia /etc/jixia
userdel jixia 2>/dev/null || true
```

## 注意

- install.sh 只支持 Ubuntu / Debian（用 apt + systemd）。其他发行版可以只照抄 `market-quant.service`、`market-quant.timer`、`market-quant-job.sh` 与 nginx 配置手动装。
- 脚本不包含任何推送密钥；webhook 只写在服务器 `/etc/jixia/market-quant.env`（chmod 600）。
- 工作流本身只写 `/opt/jixia/site` 与 `/opt/jixia/plugins/workflows/market-quant` 两个目录，不会动系统其它位置。
