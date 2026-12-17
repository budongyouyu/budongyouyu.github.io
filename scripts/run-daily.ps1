# 市场量化调研工作流 · Windows 每日任务入口
# 用法：powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run-daily.ps1
$ErrorActionPreference = 'Stop'
$site = 'G:\Project\personal-site'
$plugin = 'G:\Project\plugins\market-quant'
Set-Location $site

$logDir = Join-Path $plugin 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$log = Join-Path $logDir "daily-$stamp.log"

& node (Join-Path $plugin 'run.mjs') *>&1 | Tee-Object -FilePath $log
$code = $LASTEXITCODE
if ($code -ne 0) {
  Write-Error "market quant workflow failed with exit code $code; see $log"
  exit $code
}
Write-Output "published; log: $log"
