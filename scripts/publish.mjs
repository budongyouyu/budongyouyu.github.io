#!/usr/bin/env node
/**
 * 发布契约执行器：outbox bundle -> content/ + static/ -> build -> push.
 *
 *   node scripts/publish.mjs --bundle outbox/market-quant/20261212_140000
 *   node scripts/publish.mjs --latest arxiv-daily --build
 *   node scripts/publish.mjs --bundle ... --build --push
 *   node scripts/publish.mjs --bundle ... --dry-run
 *
 * 工作流不直接写网站目录；这个脚本是唯一的发布边界。
 */
import fs from 'node:fs'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
// 工作流代码已迁到工作区（不再与网站平级）：默认指向新路径，可用 JIXIA_PLUGINS 覆盖。
// 目录名与发布标识不同时在这里映射：对外 workflow 仍是 arxiv-daily，实体目录是 arxiv。
const PLUGINS = process.env.JIXIA_PLUGINS || 'G:\\DeepSeekWorkSpace\\plugins\\workflows'
const WORKFLOW_DIRS = { 'market-quant': 'market-quant', 'arxiv-daily': 'arxiv' }
const OUTBOX = path.join(ROOT, 'outbox')
const INBOX = path.join(ROOT, 'inbox')
const CONTENT = path.join(ROOT, 'content')
const STATIC = path.join(ROOT, 'static')
const PUBLICATIONS = path.join(ROOT, 'publications.json')
const SITE = JSON.parse(fs.readFileSync(path.join(ROOT, 'site.config.json'), 'utf8'))
const CATEGORIES = new Set(Object.keys(SITE.categories))
const WORKFLOWS = new Set(['market-quant', 'arxiv-daily'])

function parseArgs(argv) {
  const out = { build: false, push: false, dryRun: false, inbox: false }
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i]
    if (arg === '--bundle') out.bundle = argv[++i]
    else if (arg === '--latest') out.latest = argv[++i]
    else if (arg === '--inbox') out.inbox = true
    else if (arg === '--build') out.build = true
    else if (arg === '--push') out.push = true
    else if (arg === '--dry-run') out.dryRun = true
    else throw new Error(`unknown argument: ${arg}`)
  }
  if (!out.bundle && !out.latest && !out.inbox) throw new Error('one of --bundle, --latest or --inbox is required')
  return out
}

function fail(message) {
  console.error(`publish: ${message}`)
  process.exit(1)
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'))
}

function resolveInside(base, relative, label) {
  if (typeof relative !== 'string' || relative.length === 0) throw new Error(`${label} is empty`)
  const target = path.resolve(base, relative.replace(/\\/g, '/'))
  const prefix = base.endsWith(path.sep) ? base : base + path.sep
  if (target !== base && !target.startsWith(prefix)) throw new Error(`${label} escapes its root: ${relative}`)
  return target
}

function latestBundle(workflow) {
  const roots = [path.join(PLUGINS, WORKFLOW_DIRS[workflow] || workflow, 'outbox'), path.join(OUTBOX, workflow)]
  const candidates = []
  for (const root of roots) {
    if (!fs.existsSync(root)) continue
    for (const entry of fs.readdirSync(root, { withFileTypes: true })) {
      if (!entry.isDirectory() || entry.name.startsWith('_')) continue
      const manifest = path.join(root, entry.name, 'manifest.json')
      if (fs.existsSync(manifest)) {
        candidates.push({ file: manifest, mtime: fs.statSync(manifest).mtimeMs })
      }
    }
  }
  if (candidates.length === 0) throw new Error(`no manifest found for ${workflow}`)
  candidates.sort((left, right) => right.mtime - left.mtime)
  return path.dirname(candidates[0].file)
}

function validate(bundleDir) {
  const manifestPath = path.join(bundleDir, 'manifest.json')
  if (!fs.existsSync(manifestPath)) throw new Error(`missing manifest: ${manifestPath}`)
  const manifest = readJson(manifestPath)
  if (manifest.schemaVersion !== 1) throw new Error(`unsupported schemaVersion: ${manifest.schemaVersion}`)
  if (!WORKFLOWS.has(manifest.workflow)) throw new Error(`unknown workflow: ${manifest.workflow}`)
  if (!/^[A-Za-z0-9_.:-]{1,120}$/.test(String(manifest.runId || ''))) throw new Error('invalid runId')
  if (!manifest.post) throw new Error('missing post')
  const post = manifest.post
  if (!/^[a-z0-9-]+$/.test(post.slug || '')) throw new Error(`invalid slug: ${post.slug}`)
  if (!CATEGORIES.has(post.category)) throw new Error(`unknown category: ${post.category}`)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(post.date || '')) throw new Error(`invalid date: ${post.date}`)
  if (!/^(market|arxiv|log|learning)\/[a-z0-9-]+\.md$/.test(post.file || '')) {
    throw new Error(`invalid post.file: ${post.file}`)
  }
  if (post.file.split('/')[0] !== post.category) throw new Error('post.file category must match post.category')
  if (!post.title) throw new Error('missing title')
  if (!post.cover || !post.cover.startsWith(`/assets/published/${manifest.workflow}/`)) {
    throw new Error('post.cover must start with /assets/published/<workflow>/')
  }
  const contentPath = resolveInside(bundleDir, post.content, 'post.content')
  if (!fs.existsSync(contentPath)) throw new Error(`missing post content: ${contentPath}`)

  if (!Array.isArray(manifest.assets)) throw new Error('assets must be an array')
  const assets = manifest.assets.map((asset, index) => {
    if (!asset || typeof asset !== 'object') throw new Error(`assets[${index}] is invalid`)
    const source = resolveInside(bundleDir, asset.source, `assets[${index}].source`)
    if (!fs.existsSync(source)) throw new Error(`missing asset source: ${source}`)
    if (typeof asset.target !== 'string' || !asset.target.startsWith(`assets/published/${manifest.workflow}/`)) {
      throw new Error(`assets[${index}].target must start with assets/published/${manifest.workflow}/`)
    }
    const target = resolveInside(STATIC, asset.target, `assets[${index}].target`)
    return { source, target, relative: asset.target }
  })

  return { manifest, contentPath, assets }
}

function publishingPaths(manifest) {
  const contentTarget = path.join(CONTENT, manifest.post.file)
  return { contentTarget }
}

function updateAudit(record) {
  let audit = { schemaVersion: 1, publications: [] }
  if (fs.existsSync(PUBLICATIONS)) {
    try {
      const parsed = JSON.parse(fs.readFileSync(PUBLICATIONS, 'utf8'))
      if (parsed && Array.isArray(parsed.publications)) audit = parsed
    } catch {
      audit = { schemaVersion: 1, publications: [] }
    }
  }
  audit.publications = [
    record,
    ...audit.publications.filter(
      (item) => !(item.workflow === record.workflow && item.slug === record.slug),
    ),
  ].slice(0, 200)
  audit.updatedAt = new Date().toISOString()
  fs.writeFileSync(PUBLICATIONS, JSON.stringify(audit, null, 2) + '\n', 'utf8')
}

function run(command, args) {
  const result = spawnSync(command, args, { cwd: ROOT, stdio: 'inherit' })
  if (result.error) throw result.error
  if (result.status !== 0) throw new Error(`${command} exited with ${result.status}`)
}

function publishOne(bundleDir, args) {
  let validated
  try {
    validated = validate(bundleDir)
  } catch (error) {
    fail(error.message)
  }
  const { manifest, contentPath, assets } = validated
  const { contentTarget } = publishingPaths(manifest)

  console.log(`bundle      ${path.relative(ROOT, bundleDir)}`)
  console.log(`workflow    ${manifest.workflow}  run=${manifest.runId}`)
  console.log(`post        ${manifest.post.category}/${manifest.post.slug}  ${manifest.post.date}`)
  console.log(`content ->  ${path.relative(ROOT, contentTarget)}`)
  for (const asset of assets) console.log(`asset   ->  ${path.relative(ROOT, asset.target)}`)

  if (args.dryRun) {
    console.log('dry-run: no files written')
    return manifest
  }

  fs.mkdirSync(path.dirname(contentTarget), { recursive: true })
  fs.copyFileSync(contentPath, contentTarget)
  for (const asset of assets) {
    fs.mkdirSync(path.dirname(asset.target), { recursive: true })
    fs.copyFileSync(asset.source, asset.target)
  }
  updateAudit({
    workflow: manifest.workflow,
    runId: manifest.runId,
    slug: manifest.post.slug,
    category: manifest.post.category,
    date: manifest.post.date,
    file: manifest.post.file,
    title: manifest.post.title,
    cover: manifest.post.cover,
    publishedAt: new Date().toISOString(),
    bundle: path.relative(ROOT, bundleDir).replace(/\\/g, '/'),
    checks: manifest.checks || {},
  })
  console.log(`published ${manifest.workflow}/${manifest.post.slug}`)
  return manifest
}

function archiveInbox(bundleDir) {
  const archive = path.join(INBOX, '_published')
  fs.mkdirSync(archive, { recursive: true })
  let target = path.join(archive, path.basename(bundleDir))
  if (fs.existsSync(target)) target = path.join(archive, `${path.basename(bundleDir)}-${Date.now()}`)
  fs.renameSync(bundleDir, target)
  console.log(`inbox archived -> ${path.relative(ROOT, target)}`)
}

function pushPublished(manifest) {
  const git = spawnSync('git', ['rev-parse', '--is-inside-work-tree'], { cwd: ROOT, encoding: 'utf8' })
  if (git.status !== 0 || git.stdout.trim() !== 'true') {
    fail('--push requires this directory to be a git repository')
  }
  console.log('\npushing published files ...')
  run('git', ['add', 'content', 'static', 'publications.json'])
  const diff = spawnSync('git', ['diff', '--cached', '--quiet'], { cwd: ROOT })
  if (diff.status === 0) {
    console.log('no content changes to commit')
    return
  }
  const suffix = manifest ? `${manifest.workflow} ${manifest.post.date}` : 'inbox'
  run('git', ['commit', '-m', `publish ${suffix}`])
  run('git', ['push'])
}

function main() {
  const args = parseArgs(process.argv.slice(2))
  let lastManifest = null

  if (args.inbox) {
    if (!fs.existsSync(INBOX)) fail(`inbox not found: ${INBOX}`)
    const bundles = fs
      .readdirSync(INBOX, { withFileTypes: true })
      .filter((entry) => entry.isDirectory() && !entry.name.startsWith('_'))
      .map((entry) => path.join(INBOX, entry.name))
      .filter((dir) => fs.existsSync(path.join(dir, 'manifest.json')))
    if (bundles.length === 0) fail('inbox has no bundle with manifest.json')
    for (const bundleDir of bundles) {
      lastManifest = publishOne(bundleDir, args)
      if (!args.dryRun) archiveInbox(bundleDir)
    }
  } else {
    const bundleDir = path.resolve(ROOT, args.bundle || latestBundle(args.latest))
    if (!fs.existsSync(bundleDir)) fail(`bundle not found: ${bundleDir}`)
    lastManifest = publishOne(bundleDir, args)
  }

  if (args.build) {
    console.log('\nbuilding site ...')
    run(process.execPath, [path.join(ROOT, 'src', 'build.mjs')])
  }

  if (args.push) pushPublished(lastManifest)
}

main()
