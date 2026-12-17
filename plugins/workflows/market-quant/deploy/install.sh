#!/usr/bin/env bash
# =============================================================================
#  install.sh -- 在 Ubuntu / Debian 上一键把「个人站点 + 市场量化工作流」装成
#                每个工作日 16:10（Asia/Shanghai）自动运行的托管服务。
#
#  做的事:
#    1. apt 装 python3 / rsync / nodejs(>=18) / nginx / curl / ca-certificates
#    2. 建系统用户 jixia，把站点与工作流拷进 /opt/jixia
#    3. 写 /etc/jixia/market-quant.env（推送渠道等，只在不存在时创建）
#    4. 安装 systemd 服务 + timer（Mon..Fri 08:10 UTC = 16:10 CST）
#    5. 配 Nginx 指向 /opt/jixia/site/public
#
#  用法（在服务器上，root）:
#    bash deploy/install.sh --site-src /root/deploy/personal-site \
#         [--domain example.com] [--install-dir /opt/jixia] [--no-nginx]
#    bash deploy/install.sh --site-git https://github.com/you/site.git
#    bash deploy/install.sh --dry-run        # 只打印将要执行的动作
#
#  环境变量: JIXIA_INSTALL_DIR / JIXIA_SITE_SRC / JIXIA_SITE_GIT / JIXIA_WORKFLOW_SRC
# =============================================================================
set -euo pipefail

INSTALL_DIR="${JIXIA_INSTALL_DIR:-/opt/jixia}"
SITE_SRC="${JIXIA_SITE_SRC:-}"
SITE_GIT="${JIXIA_SITE_GIT:-}"
WORKFLOW_SRC="${JIXIA_WORKFLOW_SRC:-}"
DOMAIN=""
SCHEDULE="Mon..Fri *-*-* 08:10:00 UTC"
WITH_NGINX=1
DRY_RUN=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_WORKFLOW_SRC="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="/etc/jixia/market-quant.env"

usage() {
  sed -n '2,22p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

die() { echo "install: $*" >&2; exit 1; }
run() {
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] $*"
  else
    "$@"
  fi
}
write_file() {  # write_file <path> <mode>  (从 stdin 读内容)
  local path="$1" mode="$2"
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] write $path (mode $mode)"
    cat > /dev/null
    return
  fi
  mkdir -p "$(dirname "$path")"
  cat > "$path"
  chmod "$mode" "$path"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --site-src)      SITE_SRC="$2"; shift 2 ;;
    --site-git)      SITE_GIT="$2"; shift 2 ;;
    --workflow-src)  WORKFLOW_SRC="$2"; shift 2 ;;
    --install-dir)   INSTALL_DIR="$2"; shift 2 ;;
    --domain)        DOMAIN="$2"; shift 2 ;;
    --schedule)      SCHEDULE="$2"; shift 2 ;;
    --no-nginx)      WITH_NGINX=0; shift ;;
    --dry-run)       DRY_RUN=1; shift ;;
    -h|--help)       usage; exit 0 ;;
    *)               die "未知参数: $1（--help 看用法）" ;;
  esac
done

[ -n "$WORKFLOW_SRC" ] || WORKFLOW_SRC="$DEFAULT_WORKFLOW_SRC"
[ -d "$WORKFLOW_SRC" ] || die "找不到工作流目录: $WORKFLOW_SRC"
WORKFLOW_SRC="$(cd "$WORKFLOW_SRC" && pwd)"
[ -f "$WORKFLOW_SRC/run.mjs" ] || die "$WORKFLOW_SRC 里没有 run.mjs，--workflow-src 应指向 market-quant 插件目录"

if [ -z "$SITE_SRC" ] && [ -z "$SITE_GIT" ]; then
  for cand in "$WORKFLOW_SRC/../../../personal-site" "$WORKFLOW_SRC/../site" "$WORKFLOW_SRC/../../site"; do
    if [ -f "$cand/site.config.json" ]; then SITE_SRC="$(cd "$cand" && pwd)"; break; fi
  done
fi
[ -n "$SITE_SRC" ] || [ -n "$SITE_GIT" ] || die "需要 --site-src <本地站点目录> 或 --site-git <仓库 URL>"
if [ -n "$SITE_SRC" ]; then
  [ -f "$SITE_SRC/site.config.json" ] || die "站点目录里没有 site.config.json: $SITE_SRC"
  SITE_SRC="$(cd "$SITE_SRC" && pwd)"
fi

if [ "$DRY_RUN" -eq 0 ]; then
  [ "$(id -u)" -eq 0 ] || die "请用 root 运行（sudo bash deploy/install.sh ...）"
fi

echo "== 安装参数"
echo "  INSTALL_DIR   = $INSTALL_DIR"
echo "  WORKFLOW_SRC  = $WORKFLOW_SRC"
echo "  SITE          = ${SITE_SRC:-$SITE_GIT}"
echo "  SCHEDULE      = $SCHEDULE"
echo "  nginx         = $WITH_NGINX  domain=${DOMAIN:-_}"
echo "  ENV_FILE      = $ENV_FILE"

# ---------------------------------------------------------------------------
# 1) 系统依赖
# ---------------------------------------------------------------------------
if [ "$DRY_RUN" -eq 0 ] && command -v apt-get >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -y
  packages="python3 rsync curl ca-certificates git librsvg2-bin fonts-noto-cjk"
  [ "$WITH_NGINX" -eq 1 ] && packages="$packages nginx"
  apt-get install -y $packages
  if ! command -v node >/dev/null 2>&1 || [ "$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)" -lt 18 ]; then
    echo "== 安装 Node.js 20（NodeSource）"
    curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
    apt-get install -y nodejs
  fi
  node --version
  python3 --version
fi

# ---------------------------------------------------------------------------
# 2) 用户与目录
# ---------------------------------------------------------------------------
if [ "$DRY_RUN" -eq 0 ]; then
  id jixia >/dev/null 2>&1 || useradd --system --home-dir "$INSTALL_DIR" --shell /usr/sbin/nologin jixia
fi
run mkdir -p "$INSTALL_DIR/bin" "$INSTALL_DIR/plugins/workflows" "$(dirname "$ENV_FILE")"

# ---------------------------------------------------------------------------
# 3) 拷站点与工作流
# ---------------------------------------------------------------------------
if [ -n "$SITE_SRC" ]; then
  run mkdir -p "$INSTALL_DIR/site"
  run rsync -a --delete --exclude 'obj_dir' --exclude 'node_modules' --exclude '.git' --exclude '.screens' \
    "$SITE_SRC/" "$INSTALL_DIR/site/"
else
  if [ ! -d "$INSTALL_DIR/site/.git" ]; then
    run git clone --depth 1 "$SITE_GIT" "$INSTALL_DIR/site"
  else
    run git -C "$INSTALL_DIR/site" pull --ff-only
  fi
fi

run mkdir -p "$INSTALL_DIR/plugins/workflows/market-quant"
run rsync -a --delete --exclude 'obj_dir' --exclude 'node_modules' --exclude '.git' \
  "$WORKFLOW_SRC/" "$INSTALL_DIR/plugins/workflows/market-quant/"

run install -m 755 "$WORKFLOW_SRC/deploy/run-market-quant.sh" "$INSTALL_DIR/bin/market-quant-job.sh"

# ---------------------------------------------------------------------------
# 4) 环境变量文件（只在不存在时写入，避免覆盖已有 webhook）
# ---------------------------------------------------------------------------
if [ ! -f "$ENV_FILE" ]; then
  write_file "$ENV_FILE" 600 <<EOF
# 市场量化日报 · 运行配置（修改后无需重启，下次触发即生效）
JIXIA_SITE=$INSTALL_DIR/site
JIXIA_PLUGINS=$INSTALL_DIR/plugins/workflows

# 推送到哪里：none / wecom / feishu / dingtalk / serverchan / telegram / smtp
NOTIFY_KIND=none
NOTIFY_WEBHOOK=
NOTIFY_TARGET=

# 站点公网地址（用于推送里的"全文"链接）；留空则读 site.config.json 的 url
JIXIA_PUBLIC_URL=

# 传给 run.mjs 的额外参数，例如 --with-macro
MARKET_QUANT_ARGS=

# SMTP 示例（NOTIFY_KIND=smtp 时填）
# SMTP_HOST=smtp.qq.com
# SMTP_PORT=465
# SMTP_USER=you@qq.com
# SMTP_PASS=授权码
# SMTP_FROM=you@qq.com
# SMTP_TO=you@qq.com
EOF
  if [ "$DRY_RUN" -eq 0 ]; then chown jixia:jixia "$ENV_FILE"; fi
else
  echo "== 已存在 $ENV_FILE，保持不动（如需修改请编辑它）"
fi

# ---------------------------------------------------------------------------
# 5) systemd 服务 + 定时器
# ---------------------------------------------------------------------------
if [ "$DRY_RUN" -eq 0 ]; then
  svc="$WORKFLOW_SRC/deploy/market-quant.service"
  tmr="$WORKFLOW_SRC/deploy/market-quant.timer"
  sed "s|/opt/jixia|$INSTALL_DIR|g" "$svc" > /etc/systemd/system/market-quant.service
  sed "s|/opt/jixia|$INSTALL_DIR|g; s|^OnCalendar=.*|OnCalendar=$SCHEDULE|" "$tmr" > /etc/systemd/system/market-quant.timer
  systemctl daemon-reload
  systemctl enable --now market-quant.timer
  systemctl --no-pager --lines=0 list-timers market-quant.timer || true
else
  echo "[dry-run] install systemd market-quant.service + market-quant.timer (OnCalendar=$SCHEDULE)"
fi

# ---------------------------------------------------------------------------
# 6) 权限 + Nginx
# ---------------------------------------------------------------------------
run chown -R jixia:jixia "$INSTALL_DIR"

if [ "$WITH_NGINX" -eq 1 ]; then
  conf="$WORKFLOW_SRC/deploy/nginx-market-quant.conf"
  if [ "$DRY_RUN" -eq 0 ]; then
    mkdir -p /etc/nginx/sites-available /etc/nginx/sites-enabled
    sed -e "s|__SITE_ROOT__|$INSTALL_DIR/site|g" -e "s|__SERVER_NAME__|${DOMAIN:-_}|g" \
      "$conf" > /etc/nginx/sites-available/jixia-market-quant.conf
    ln -sf /etc/nginx/sites-available/jixia-market-quant.conf /etc/nginx/sites-enabled/jixia-market-quant.conf
    nginx -t
    systemctl reload nginx || systemctl restart nginx
  else
    echo "[dry-run] install nginx site config (root=$INSTALL_DIR/site/public, server_name=${DOMAIN:-_})"
  fi
fi

# ---------------------------------------------------------------------------
# 7) 收尾提示
# ---------------------------------------------------------------------------
cat <<EOF

== 完成
  1) 编辑 $ENV_FILE 填推送渠道（NOTIFY_KIND / NOTIFY_WEBHOOK / NOTIFY_TARGET）
  2) 立刻测试一次：  systemctl start market-quant.service
  3) 看日志：        journalctl -u market-quant.service -n 80 --no-pager
  4) 看下次触发：    systemctl list-timers market-quant.timer
  5) 纯手动跑一遍：  sudo -u jixia $INSTALL_DIR/bin/market-quant-job.sh
  站点目录：         $INSTALL_DIR/site/public
EOF
