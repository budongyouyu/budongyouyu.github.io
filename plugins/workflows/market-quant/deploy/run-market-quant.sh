#!/usr/bin/env bash
# =============================================================================
#  market-quant-job.sh -- 市场量化日报的作业包装器（systemd / 手动都用它）
#
#  1. 读取 /etc/jixia/market-quant.env（即使 systemd 已通过 EnvironmentFile 加载，
#     手动执行本脚本时也能拿到同样的配置）；
#  2. 运行 run.mjs（抓数 → 分析 → 出 post.md/manifest → 调站点 publish.mjs 发布并构建）；
#  3. 成功/失败都调用 notify.py 发推送（推送失败不影响工作流退出码）。
# =============================================================================
set -uo pipefail

ENV_FILE="${JIXIA_ENV_FILE:-/etc/jixia/market-quant.env}"
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

: "${JIXIA_SITE:=/opt/jixia/site}"
: "${JIXIA_PLUGINS:=/opt/jixia/plugins/workflows}"
export JIXIA_SITE JIXIA_PLUGINS

WF="$JIXIA_PLUGINS/market-quant"
if [ ! -f "$WF/run.mjs" ]; then
  echo "[job] 找不到工作流: $WF/run.mjs" >&2
  exit 1
fi
cd "$WF" || exit 1

started=$(date +%s)
echo "[job] $(date -Is) start  (JIXIA_SITE=$JIXIA_SITE)"

# shellcheck disable=SC2086
node run.mjs ${MARKET_QUANT_ARGS:-}
rc=$?
echo "[job] $(date -Is) run.mjs exit=$rc ($(( $(date +%s) - started ))s)"

if [ "$rc" -eq 0 ]; then
  python3 "$WF/notify.py" --plugin-dir "$WF" --site-dir "$JIXIA_SITE" \
    || echo "[job] 推送失败（不影响工作流结果）" >&2
else
  python3 "$WF/notify.py" --plugin-dir "$WF" --site-dir "$JIXIA_SITE" --failed "run.mjs 退出码 $rc" \
    || echo "[job] 失败告警也没发出去" >&2
fi

exit "$rc"
