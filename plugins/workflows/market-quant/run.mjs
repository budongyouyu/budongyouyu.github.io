#!/usr/bin/env node
/**
 * 市场量化调研工作流 · one command entry.
 *
 *   node workflows/market-quant/run.mjs [--no-fetch] [--with-macro] [--date YYYY-MM-DD]
 *
 * Runs the Python pipeline, publishes the resulting bundle, then rebuilds the
 * static site. Exits non-zero if either step fails, so a scheduler can alert.
 */
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SITE = path.resolve(process.env.JIXIA_SITE || 'G:\\Project\\personal-site')
const python = process.env.MARKET_QUANT_PYTHON || 'python'

const passthrough = process.argv.slice(2)

console.log('市场量化调研工作流')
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

console.log('\n完成：日报已发布到站点。')
console.log('如需推送到 Git 触发云端部署：node scripts/publish.mjs --latest market-quant --build --push')
