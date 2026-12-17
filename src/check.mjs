#!/usr/bin/env node
/**
 * Post-build sanity check: every internal link and asset resolves, every page
 * has a title and description, and the generated indexes parse.
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const PUBLIC = path.join(ROOT, 'public')

function walk(dir) {
  const files = []
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) files.push(...walk(full))
    else files.push(full)
  }
  return files
}

function resolveUrl(url) {
  const clean = url.split('#')[0].split('?')[0]
  if (!clean || clean.startsWith('http') || clean.startsWith('mailto:') || clean.startsWith('tel:')) return null
  let target = clean.startsWith('/') ? path.join(PUBLIC, clean) : path.join(PUBLIC, clean)
  if (clean.endsWith('/')) target = path.join(target, 'index.html')
  return target
}

const errors = []
const warnings = []
const files = walk(PUBLIC)
const htmlFiles = files.filter((file) => file.endsWith('.html'))
const known = new Set(files.map((file) => path.resolve(file)))

for (const file of htmlFiles) {
  const html = fs.readFileSync(file, 'utf8')
  const rel = path.relative(PUBLIC, file)
  if (!/<title>[^<]+<\/title>/.test(html)) errors.push(`${rel}: missing <title>`)
  if (!/<meta name="description" content="[^"]+"/.test(html)) errors.push(`${rel}: missing meta description`)
  for (const match of html.matchAll(/(?:href|src)="([^"]+)"/g)) {
    const url = match[1]
    const target = resolveUrl(url)
    if (!target) continue
    if (!known.has(path.resolve(target))) errors.push(`${rel}: broken link ${url}`)
  }
}

try {
  const index = JSON.parse(fs.readFileSync(path.join(PUBLIC, 'search-index.json'), 'utf8'))
  if (!Array.isArray(index) || index.length === 0) warnings.push('search-index.json is empty')
} catch {
  errors.push('search-index.json is not valid JSON')
}

for (const required of ['feed.xml', 'sitemap.xml', 'robots.txt', '404.html']) {
  if (!fs.existsSync(path.join(PUBLIC, required))) errors.push(`missing ${required}`)
}

console.log(`checked ${htmlFiles.length} html pages, ${files.length} files`)
for (const warning of warnings) console.log(`warn  ${warning}`)
for (const error of errors) console.log(`error ${error}`)
if (errors.length) {
  console.error(`\n${errors.length} problem(s) found`)
  process.exit(1)
}
console.log('all internal links resolve')
