#!/usr/bin/env node
/**
 * arXiv 研究热度与每日精读 · 一体化命令入口（插件唯一对外入口）。
 *
 *   node G:\DeepSeekWorkSpace\plugins\workflows\arxiv\run.mjs \
 *     [--date YYYY-MM-DD] [--no-heat] [--no-fetch] [--heat-offline] [--heat-reuse]
 *
 * heat 快照 -> fetch 采集初筛 -> 校验 10 篇中文精读 -> render 发布包 -> 交给网站
 * publish.mjs 发布并构建。精读文件 data/summaries-<date>.json 缺失时，本入口会生成
 * 骨架并以退出码 3 结束（不发布、不覆盖站点内容）。
 */
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SITE = path.resolve(process.env.JIXIA_SITE || 'G:\\Project\\personal-site')
const python = process.env.ARXIV_PYTHON || 'python'
const passthrough = process.argv.slice(2)

console.log('arXiv 研究热度与每日导读工作流')
console.log('='.repeat(48))

const workflow = spawnSync(python, [path.join(HERE, 'run.py'), ...passthrough], {
  cwd: HERE,
  stdio: 'inherit',
  env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
})

if (workflow.error) {
  console.error(`failed to start python: ${workflow.error.message}`)
  process.exit(1)
}
if (workflow.status !== 0) {
  console.error(`workflow exited with ${workflow.status}`)
  process.exit(workflow.status ?? 1)
}

const statusPath = path.join(HERE, 'status.json')
let bundle
try {
  bundle = JSON.parse(fs.readFileSync(statusPath, 'utf8')).lastRun?.bundle
} catch (error) {
  console.error(`cannot read workflow status: ${error.message}`)
  process.exit(1)
}
if (!bundle) {
  console.error('workflow did not produce a publish bundle')
  process.exit(1)
}

const publish = spawnSync(
  process.execPath,
  [path.join(SITE, 'scripts', 'publish.mjs'), '--bundle', path.join(HERE, bundle), '--build'],
  { cwd: SITE, stdio: 'inherit' },
)

if (publish.status !== 0) {
  console.error(`publish exited with ${publish.status}`)
  process.exit(publish.status ?? 1)
}

console.log('\n完成：arXiv 导读已发布到站点。')
console.log('如需推送到 Git 触发云端部署：node scripts/publish.mjs --latest arxiv-daily --build --push')
