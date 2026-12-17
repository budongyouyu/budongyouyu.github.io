#!/usr/bin/env node
/**
 * Zero-dependency static site builder.
 *
 * content/<category>/<slug>.md  ->  public/posts/<slug>/index.html
 * content/about.md              ->  public/about/index.html
 * static/**                     ->  public/**
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { parseFrontmatter, readingTime, renderMarkdown, escapeHtml } from './lib/markdown.mjs'
import {
  aboutPage,
  archivePage,
  automationPage,
  categoryPage,
  homePage,
  layout,
  notFoundPage,
  postPage,
  postUrl,
  tagsPage,
} from './lib/templates.mjs'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const CONTENT = path.join(ROOT, 'content')
const PUBLIC = path.join(ROOT, 'public')
const STATIC = path.join(ROOT, 'static')
const PLUGINS = path.join(path.dirname(ROOT), 'plugins')

const site = JSON.parse(fs.readFileSync(path.join(ROOT, 'site.config.json'), 'utf8'))

function ensureDir(dir) {
  fs.mkdirSync(dir, { recursive: true })
}

function write(relative, contents) {
  const target = path.join(PUBLIC, relative)
  ensureDir(path.dirname(target))
  fs.writeFileSync(target, contents, 'utf8')
}

function walk(dir) {
  if (!fs.existsSync(dir)) return []
  const out = []
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) out.push(...walk(full))
    else if (entry.isFile() && entry.name.endsWith('.md')) out.push(full)
  }
  return out
}

function collectPosts() {
  const posts = []
  for (const file of walk(path.join(CONTENT))) {
    const relative = path.relative(CONTENT, file).replace(/\\/g, '/')
    if (relative === 'about.md' || relative.startsWith('drafts/')) continue
    const raw = fs.readFileSync(file, 'utf8')
    const { data, body } = parseFrontmatter(raw)
    if (data.draft === true) continue
    const category = String(data.category || relative.split('/')[0])
    const slug = String(data.slug || `${category}-${path.basename(file, '.md')}`)
    const { html, toc, plain } = renderMarkdown(body)
    const summary = String(data.summary || plain.slice(0, 96)).trim()
    posts.push({
      ...data,
      slug,
      category,
      date: String(data.date || '1970-01-01'),
      tags: Array.isArray(data.tags) ? data.tags.map(String) : [],
      title: String(data.title || slug),
      summary,
      cover: String(data.cover || `/assets/covers/default.svg`),
      html,
      toc,
      plain,
      readingTime: data.readingTime ? Number(data.readingTime) : readingTime(body),
      file,
    })
  }
  posts.sort((left, right) => (left.date < right.date ? 1 : left.date > right.date ? -1 : left.title.localeCompare(right.title)))
  return posts
}

function buildArchive(posts) {
  const byYear = new Map()
  for (const post of posts) {
    const year = post.date.slice(0, 4)
    if (!byYear.has(year)) byYear.set(year, [])
    byYear.get(year).push(post)
  }
  return [...byYear.entries()]
    .sort((left, right) => Number(right[0]) - Number(left[0]))
    .map(([year, items]) => ({ year, posts: items }))
}

function buildTags(posts) {
  const counts = new Map()
  for (const post of posts) {
    for (const tag of post.tags) counts.set(tag, (counts.get(tag) ?? 0) + 1)
  }
  return [...counts.entries()]
    .map(([name, count]) => ({ name, count }))
    .sort((left, right) => right.count - left.count || left.name.localeCompare(right.name))
}

function readJson(file, fallback) {
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8'))
  } catch {
    return fallback
  }
}

function rss(site, posts) {
  const items = posts
    .slice(0, 20)
    .map(
      (post) => `    <item>
      <title>${escapeHtml(post.title)}</title>
      <link>${site.url}${postUrl(post)}</link>
      <guid isPermaLink="true">${site.url}${postUrl(post)}</guid>
      <pubDate>${new Date(`${post.date}T08:00:00+08:00`).toUTCString()}</pubDate>
      <description>${escapeHtml(post.summary)}</description>
    </item>`,
    )
    .join('\n')
  return `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>${escapeHtml(site.title)}</title>
    <link>${site.url}</link>
    <description>${escapeHtml(site.description)}</description>
    <language>zh-CN</language>
    <lastBuildDate>${new Date().toUTCString()}</lastBuildDate>
${items}
  </channel>
</rss>
`
}

function sitemap(site, posts) {
  const paths = ['/', '/about/', '/archive/', '/tags/', '/automation/', '/category/market/', '/category/log/', '/category/learning/']
  for (const post of posts) paths.push(postUrl(post))
  return `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
${paths
  .map((item) => `  <url><loc>${site.url}${item}</loc></url>`)
  .join('\n')}
</urlset>
`
}

function main() {
  const started = Date.now()
  fs.rmSync(PUBLIC, { recursive: true, force: true })
  ensureDir(PUBLIC)

  fs.cpSync(STATIC, PUBLIC, { recursive: true })
  ensureDir(path.join(PUBLIC, 'assets'))
  fs.copyFileSync(path.join(ROOT, 'src', 'assets', 'style.css'), path.join(PUBLIC, 'assets', 'style.css'))
  fs.copyFileSync(path.join(ROOT, 'src', 'assets', 'app.js'), path.join(PUBLIC, 'assets', 'app.js'))

  const posts = collectPosts()
  const archive = buildArchive(posts)
  const tags = buildTags(posts)
  const marketStatus = readJson(path.join(PLUGINS, 'market-quant', 'status.json'), null)
  const arxivStatus = readJson(path.join(PLUGINS, 'arxiv-daily', 'status.json'), null)
  const marketWorkflow = readJson(path.join(PLUGINS, 'market-quant', 'workflow.json'), null)
  const arxivWorkflow = readJson(path.join(PLUGINS, 'arxiv-daily', 'workflow.json'), null)
  const data = { posts, archive, tags, marketStatus, arxivStatus, marketWorkflow, arxivWorkflow }

  write('index.html', homePage(site, data))
  for (const key of Object.keys(site.categories)) {
    write(`category/${key}/index.html`, categoryPage(site, key, data))
  }
  for (const post of posts) {
    write(`posts/${post.slug}/index.html`, postPage(site, post, data))
  }
  write('archive/index.html', archivePage(site, data))
  write('tags/index.html', tagsPage(site, data))
  for (const tag of tags) {
    write(`tags/${encodeURIComponent(tag.name)}/index.html`, tagsPage(site, data, tag.name))
  }
  write('automation/index.html', automationPage(site, data))
  write('404.html', notFoundPage(site))

  const aboutFile = path.join(CONTENT, 'about.md')
  if (fs.existsSync(aboutFile)) {
    const raw = fs.readFileSync(aboutFile, 'utf8')
    const { data: aboutData, body } = parseFrontmatter(raw)
    const rendered = renderMarkdown(body)
    write('about/index.html', aboutPage(site, { ...aboutData, ...rendered }, data))
  }

  write('feed.xml', rss(site, posts))
  write('sitemap.xml', sitemap(site, posts))
  write(
    'search-index.json',
    JSON.stringify(
      posts.map((post) => ({
        title: post.title,
        url: postUrl(post),
        category: site.categories[post.category]?.name ?? post.category,
        date: post.date,
        tags: post.tags,
        summary: post.summary,
        text: post.plain.slice(0, 1600),
      })),
    ),
  )
  write('robots.txt', `User-agent: *\nAllow: /\nSitemap: ${site.url}/sitemap.xml\n`)

  const ms = Date.now() - started
  console.log(`built ${posts.length} posts, ${tags.length} tags, ${archive.length} years in ${ms} ms`)
  console.log(`output: ${PUBLIC}`)
}

main()
