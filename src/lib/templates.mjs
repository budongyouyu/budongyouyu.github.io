import { escapeHtml } from './markdown.mjs'

export function formatDate(iso, style = 'long') {
  const [year, month, day] = String(iso).split('-').map(Number)
  if (!year || !month || !day) return String(iso)
  if (style === 'short') return `${month}月${day}日`
  if (style === 'machine') return `${year}.${String(month).padStart(2, '0')}.${String(day).padStart(2, '0')}`
  return `${year}年${month}月${day}日`
}

export function postUrl(post) {
  return `/posts/${post.slug}/`
}

export function categoryOf(site, key) {
  return site.categories[key] ?? { name: key, en: key.toUpperCase(), description: '' }
}

export function coverTag(post, options = {}) {
  const cover = post.cover || '/assets/covers/default.svg'
  const className = options.className ? ` class="${options.className}"` : ''
  const eager = options.eager ? ' loading="eager"' : ' loading="lazy"'
  return `<img src="${escapeHtml(cover)}" alt="${escapeHtml(post.title)}"${className}${eager} decoding="async" />`
}

function navLinks(site, active) {
  return site.nav
    .map((item) => {
      const isActive = item.href === active || (item.href !== '/' && active.startsWith(item.href.replace(/\/$/, '')))
      return `<a href="${item.href}"${isActive ? ' class="is-active" aria-current="page"' : ''}>${escapeHtml(item.label)}</a>`
    })
    .join('')
}

export function layout(site, page) {
  const {
    title,
    description = site.description,
    content,
    active = '/',
    bodyClass = '',
    ogType = 'website',
    canonical = '/',
  } = page
  const fullTitle = title ? `${title} — ${site.title}` : `${site.title} · ${site.tagline}`
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>${escapeHtml(fullTitle)}</title>
<meta name="description" content="${escapeHtml(description)}" />
<meta name="author" content="${escapeHtml(site.author)}" />
<meta property="og:type" content="${ogType}" />
<meta property="og:title" content="${escapeHtml(title || site.title)}" />
<meta property="og:description" content="${escapeHtml(description)}" />
<meta property="og:site_name" content="${escapeHtml(site.title)}" />
<meta property="og:url" content="${escapeHtml(site.url + canonical)}" />
<meta name="twitter:card" content="summary_large_image" />
<link rel="canonical" href="${escapeHtml(site.url + canonical)}" />
<link rel="alternate" type="application/rss+xml" title="${escapeHtml(site.title)}" href="/feed.xml" />
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml" />
<link rel="stylesheet" href="/assets/style.css" />
<meta name="theme-color" content="#04070c" />
</head>
<body class="${bodyClass}">
<a class="skip-link" href="#main">跳到正文</a>
<header class="masthead">
  <div class="masthead-inner">
    <a class="brand" href="/" aria-label="${escapeHtml(site.title)} 首页">
      <span class="brand-cn">${escapeHtml(site.title)}</span>
      <span class="brand-en">${escapeHtml(site.latin)}</span>
    </a>
    <nav class="nav" id="site-nav" aria-label="主导航">${navLinks(site, active)}</nav>
    <div class="masthead-tools">
      <button class="tool-btn" type="button" data-search-open aria-label="搜索文章">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5"></circle><path d="m16 16 4.5 4.5"></path></svg>
        <span class="tool-label">搜索</span>
      </button>
      <button class="tool-btn nav-toggle" type="button" data-nav-toggle aria-label="展开导航" aria-expanded="false">
        <span></span><span></span>
      </button>
    </div>
  </div>
</header>
<main id="main">
${content}
</main>
${footer(site)}
${searchModal()}
<script src="/assets/app.js" defer></script>
</body>
</html>`
}

function footer(site) {
  const year = new Date().getFullYear()
  return `<footer class="footer">
  <div class="footer-inner">
    <div class="footer-brand">
      <span class="footer-cn">${escapeHtml(site.title)}</span>
      <span class="footer-en">${escapeHtml(site.latin)}</span>
      <p>${escapeHtml(site.description)}</p>
    </div>
    <div class="footer-col">
      <h3>Index</h3>
      <a href="/category/market/">市场量化</a>
      <a href="/category/arxiv/">arXiv 导读</a>
      <a href="/category/log/">个人日志</a>
      <a href="/category/learning/">学习成果</a>
    </div>
    <div class="footer-col">
      <h3>System</h3>
      <a href="/automation/">两套工作流</a>
      <a href="/archive/">归档</a>
      <a href="/tags/">标签</a>
      <a href="/feed.xml">RSS</a>
    </div>
    <div class="footer-col">
      <h3>Contact</h3>
      <a href="mailto:${escapeHtml(site.email)}">${escapeHtml(site.email)}</a>
      <span>不构成投资建议</span>
    </div>
  </div>
  <div class="colophon">
    <span>© ${site.startYear}–${year} ${escapeHtml(site.author)}</span>
    <span>MARKET 16:10 · ARXIV 08:30 · ASIA/SHANGHAI</span>
    <span>BUILT AS A STATIC SYSTEM</span>
  </div>
</footer>`
}

function searchModal() {
  return `<div class="search-modal" data-search-modal hidden>
  <div class="search-backdrop" data-search-close></div>
  <div class="search-panel" role="dialog" aria-modal="true" aria-label="搜索">
    <div class="search-bar">
      <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5"></circle><path d="m16 16 4.5 4.5"></path></svg>
      <input type="search" placeholder="搜索标题、标签或正文…" data-search-input autocomplete="off" />
      <button type="button" class="search-close" data-search-close>ESC</button>
    </div>
    <div class="search-results" data-search-results>
      <p class="search-hint">输入关键词开始搜索</p>
    </div>
  </div>
</div>`
}

export function postMeta(post, site) {
  const category = categoryOf(site, post.category)
  return `<div class="post-meta">
    <a class="chip" href="/category/${post.category}/">${escapeHtml(category.name)}</a>
    <time datetime="${post.date}">${formatDate(post.date, 'machine')}</time>
    <span>${post.readingTime} MIN READ</span>
  </div>`
}

export function rowCard(post, site, index = 0) {
  const category = categoryOf(site, post.category)
  return `<article class="row-card">
  <div class="row-index">${String(index + 1).padStart(2, '0')}</div>
  <div class="row-body">
    <div class="post-meta"><a class="chip" href="/category/${post.category}/">${escapeHtml(category.name)}</a><time datetime="${post.date}">${formatDate(post.date, 'machine')}</time></div>
    <h2><a href="${postUrl(post)}">${escapeHtml(post.title)}</a></h2>
    <p>${escapeHtml(post.summary)}</p>
  </div>
  <a class="row-cover" href="${postUrl(post)}" aria-label="${escapeHtml(post.title)}">${coverTag(post)}</a>
</article>`
}

export function compactCard(post, site) {
  const category = categoryOf(site, post.category)
  return `<article class="compact-card">
  <div class="post-meta"><a class="chip" href="/category/${post.category}/">${escapeHtml(category.name)}</a><time datetime="${post.date}">${formatDate(post.date, 'machine')}</time></div>
  <h3><a href="${postUrl(post)}">${escapeHtml(post.title)}</a></h3>
  <p>${escapeHtml(post.summary)}</p>
</article>`
}

function gateCard(key, index, count, site, latest) {
  const category = categoryOf(site, key)
  return `<a class="gate-card gate-${key}" href="/category/${key}/">
  <div class="gate-top"><span class="gate-index">${index}</span><span class="gate-en">${escapeHtml(category.en)}</span></div>
  <div class="gate-body">
    <h3>${escapeHtml(category.name)}</h3>
    <p>${escapeHtml(category.description)}</p>
  </div>
  <div class="gate-bottom">
    <span>${entryCount(count)}${latest ? ` · LATEST ${formatDate(latest.date, 'machine')}` : ''}</span>
    <span class="gate-arrow">↗</span>
  </div>
</a>`
}

function entryCount(count) {
  return `${String(count).padStart(2, '0')} ${count === 1 ? 'ENTRY' : 'ENTRIES'}`
}

export function homePage(site, data) {
  const { posts, marketStatus, arxivStatus } = data
  const byCategory = (key) => posts.filter((post) => post.category === key)
  const market = byCategory('market')
  const arxiv = byCategory('arxiv')
  const log = byCategory('log')
  const learning = byCategory('learning')
  const latest = posts[0]
  const content = `<section class="launch">
  <div class="launch-inner">
    <p class="eyebrow"><span class="live-dot"></span> JIXIA / RESEARCH NOTES · 2026</p>
    <h1>在噪声与<br />定理之间，<br /><em>保持好奇。</em></h1>
    <p class="launch-copy">一个把市场、论文与笔记放在一起的个人研究站。两套工作流，每天自动更新。</p>
    <a class="scroll-cue" href="#gateway"><span>向下滚动</span><i>↓</i></a>
  </div>
  <div class="launch-meta">
    <span>SHANGHAI · CN</span>
    <span>UPDATED DAILY${latest ? ` · ${formatDate(latest.date, 'machine')}` : ''}</span>
    <span>MARKET 16:10 / ARXIV 08:30</span>
  </div>
</section>

<section class="gateway" id="gateway">
  <div class="gateway-head">
    <div>
      <p class="eyebrow">EXPLORE / 04 SECTIONS</p>
      <h2>选择一处，深入。</h2>
    </div>
    <p class="gateway-note">不堆信息，只留入口。每一块都由一套独立的工作流或长期的写作习惯维护。</p>
  </div>
  <div class="gateway-grid">
    ${gateCard('market', '01', market.length, site, market[0])}
    ${gateCard('arxiv', '02', arxiv.length, site, arxiv[0])}
    ${gateCard('log', '03', log.length, site, log[0])}
    ${gateCard('learning', '04', learning.length, site, learning[0])}
  </div>
  <div class="gateway-foot">
    <span>MARKET ${marketStatus && marketStatus.lastRun ? marketStatus.lastRun.status.toUpperCase() : 'IDLE'}</span>
    <span>ARXIV ${arxivStatus && arxivStatus.lastRun ? arxivStatus.lastRun.status.toUpperCase() : 'IDLE'}</span>
    <a href="/automation/">工作流状态 ↗</a>
  </div>
</section>`
  return layout(site, {
    title: '',
    description: site.description,
    content,
    active: '/',
    bodyClass: 'page-home',
  })
}

export function categoryPage(site, categoryKey, data) {
  const { posts } = data
  const category = categoryOf(site, categoryKey)
  const list = posts.filter((post) => post.category === categoryKey)
  const others = posts.filter((post) => post.category !== categoryKey).slice(0, 3)
  const content = `<section class="page-head">
  <p class="eyebrow">${escapeHtml(category.en)}</p>
  <h1>${escapeHtml(category.name)}</h1>
  <p class="page-desc">${escapeHtml(category.description)}</p>
  <div class="page-count">${entryCount(list.length)}</div>
</section>
<section class="list-shell">
  <div class="row-list category-list">
    ${list.length ? list.map((post, index) => rowCard(post, site, index)).join('') : '<p class="empty">这个分类还没有文章。</p>'}
  </div>
  ${others.length && list.length < 4
    ? `<section class="other-posts">
    <div class="section-head"><h2>其他入口</h2><a href="/archive/">全部文章 <span>→</span></a></div>
    <div class="compact-grid">${others.map((post) => compactCard(post, site)).join('')}</div>
  </section>`
    : ''}
</section>`
  return layout(site, {
    title: category.name,
    description: category.description,
    content,
    active: `/category/${categoryKey}/`,
    bodyClass: 'page-category',
    canonical: `/category/${categoryKey}/`,
  })
}

export function postPage(site, post, data) {
  const { posts } = data
  const category = categoryOf(site, post.category)
  const index = posts.findIndex((item) => item.slug === post.slug)
  const prev = posts[index + 1]
  const next = posts[index - 1]
  const toc = post.toc.length
    ? `<aside class="toc"><p class="toc-title">INDEX</p><nav>${post.toc
        .map((item) => `<a class="toc-level-${item.level}" href="#${item.id}">${escapeHtml(item.text)}</a>`)
        .join('')}</nav></aside>`
    : ''
  const content = `<article class="post">
  <header class="post-header">
    ${postMeta(post, site)}
    <h1>${escapeHtml(post.title)}</h1>
    <p class="post-dek">${escapeHtml(post.summary)}</p>
  </header>
  <figure class="post-cover">${coverTag(post, { eager: true })}<figcaption>${escapeHtml(category.en)} / ${formatDate(post.date, 'machine')}</figcaption></figure>
  <div class="post-layout">
    <div class="prose">${post.html}</div>
    ${toc}
  </div>
  <footer class="post-footer">
    <div class="post-tags">${(post.tags ?? []).map((tag) => `<a class="tag" href="/tags/${encodeURIComponent(String(tag))}/">${escapeHtml(tag)}</a>`).join('')}</div>
    <div class="post-end">END / ${post.id ? escapeHtml(String(post.id).slice(0, 8)) : 'JIXIA'}</div>
  </footer>
  <nav class="post-nav">
    ${prev ? `<a class="post-nav-item" href="${postUrl(prev)}"><span>PREV</span><strong>${escapeHtml(prev.title)}</strong></a>` : '<span></span>'}
    ${next ? `<a class="post-nav-item next" href="${postUrl(next)}"><span>NEXT</span><strong>${escapeHtml(next.title)}</strong></a>` : '<span></span>'}
  </nav>
  <a class="back-home" href="/">← 回到首页</a>
</article>`
  return layout(site, {
    title: post.title,
    description: post.summary,
    content,
    active: `/category/${post.category}/`,
    bodyClass: `page-post page-${post.category}`,
    ogType: 'article',
    canonical: postUrl(post),
  })
}

export function archivePage(site, data) {
  const { posts, archive } = data
  const content = `<section class="page-head">
  <p class="eyebrow">ARCHIVE / ALL ENTRIES</p>
  <h1>归档</h1>
  <p class="page-desc">按年份排列的全部文章。共 ${posts.length} 篇。</p>
</section>
<section class="list-shell archive-shell">
  ${archive
    .map(
      (year) => `<section class="archive-year" id="y-${year.year}">
    <div class="section-head"><h2>${year.year}</h2><span class="section-count">${entryCount(year.posts.length)}</span></div>
    <div class="archive-rows">
      ${year.posts
        .map(
          (post) => `<a class="archive-row" href="${postUrl(post)}">
        <time datetime="${post.date}">${formatDate(post.date, 'machine')}</time>
        <span class="archive-cat">${escapeHtml(categoryOf(site, post.category).en)}</span>
        <strong>${escapeHtml(post.title)}</strong>
        <span class="archive-arrow">↗</span>
      </a>`,
        )
        .join('')}
    </div>
  </section>`,
    )
    .join('')}
</section>`
  return layout(site, {
    title: '归档',
    description: '全部文章归档',
    content,
    active: '/archive/',
    bodyClass: 'page-archive',
    canonical: '/archive/',
  })
}

export function tagsPage(site, data, tag) {
  const { posts, tags } = data
  if (tag) {
    const list = posts.filter((post) => (post.tags ?? []).includes(tag))
    const content = `<section class="page-head">
  <p class="eyebrow">TAG / ${escapeHtml(tag)}</p>
  <h1>${escapeHtml(tag)}</h1>
  <p class="page-desc">带有这个标签的 ${list.length} 篇文章。</p>
</section>
<section class="list-shell"><div class="row-list">${list.map((post, index) => rowCard(post, site, index)).join('')}</div></section>`
    return layout(site, {
      title: tag,
      content,
      active: '/tags/',
      bodyClass: 'page-tag',
      canonical: `/tags/${encodeURIComponent(tag)}/`,
    })
  }
  const content = `<section class="page-head">
  <p class="eyebrow">TAGS / INDEX</p>
  <h1>标签</h1>
  <p class="page-desc">从主题进入，而不是从时间。</p>
</section>
<section class="list-shell">
  <div class="tag-grid">
    ${tags
      .map(
        (item) => `<a class="tag-card" href="/tags/${encodeURIComponent(item.name)}/">
      <span>${escapeHtml(item.name)}</span><em>${String(item.count).padStart(2, '0')}</em>
    </a>`,
      )
      .join('')}
  </div>
</section>`
  return layout(site, {
    title: '标签',
    content,
    active: '/tags/',
    bodyClass: 'page-tags',
    canonical: '/tags/',
  })
}

export function aboutPage(site, post, data) {
  const { posts, marketStatus, arxivStatus } = data
  const content = `<section class="about-hero">
  <p class="eyebrow">ABOUT / JIXIA</p>
  <h1>关于这个研究站</h1>
  <p class="about-lead">把市场、论文与笔记放在一起。保持好奇，保持可复现。</p>
</section>
<section class="about-layout">
  <div class="about-main prose">${post.html}</div>
  <aside class="about-side">
    <div class="author-card">
      <div class="author-mark">夏</div>
      <h2>${escapeHtml(site.author)}</h2>
      <p>${escapeHtml(site.authorNote)}</p>
      <a href="mailto:${escapeHtml(site.email)}">${escapeHtml(site.email)}</a>
    </div>
    <div class="about-facts">
      <div><span>文章</span><strong>${String(posts.length).padStart(2, '0')}</strong></div>
      <div><span>市场日报</span><strong>${posts.filter((p) => p.category === 'market').length}</strong></div>
      <div><span>arXiv 导读</span><strong>${posts.filter((p) => p.category === 'arxiv').length}</strong></div>
      <div><span>市场工作流</span><strong>${marketStatus?.lastRun?.status === 'ok' ? 'OK' : '—'}</strong></div>
      <div><span>arXiv 工作流</span><strong>${arxivStatus?.lastRun?.status === 'ok' ? 'OK' : '—'}</strong></div>
    </div>
  </aside>
</section>`
  return layout(site, {
    title: '关于',
    content,
    active: '/about/',
    bodyClass: 'page-about',
    canonical: '/about/',
  })
}

function workflowPanel(site, workflow, status, categoryKey) {
  const lastRun = status && status.lastRun ? status.lastRun : null
  const category = categoryOf(site, categoryKey)
  const latest = lastRun
  const steps = (workflow && workflow.steps ? workflow.steps : [])
    .map(
      (step, index) => `<li>
      <span class="step-no">${String(index + 1).padStart(2, '0')}</span>
      <div><strong>${escapeHtml(step.name)}</strong><p>${escapeHtml(step.detail)}</p></div>
    </li>`,
    )
    .join('')
  const plan = workflow?.schedule?.enabled === false
    ? `待启用 · ${workflow?.schedule?.human || '—'}`
    : (workflow?.schedule?.human || '—')
  return `<article class="workflow-card">
  <div class="workflow-status"><span class="live-dot"></span> ${lastRun ? 'LAST RUN / ' + escapeHtml(String(lastRun.date).slice(11)) : 'IDLE'}</div>
  <p class="eyebrow">${escapeHtml(category.en)}</p>
  <h2>${escapeHtml(workflow ? workflow.name : category.name)}</h2>
  <p class="workflow-desc">${escapeHtml(workflow ? workflow.description : category.description)}</p>
  <div class="workflow-meta">
    <div><span>PLAN</span><strong>${escapeHtml(plan)}</strong></div>
    <div><span>LAST</span><strong>${latest ? escapeHtml(latest.date) : '—'}</strong></div>
    <div><span>STATUS</span><strong>${latest ? escapeHtml(String(latest.status).toUpperCase()) : '—'}</strong></div>
  </div>
  <ol class="workflow-steps">${steps}</ol>
  <a class="workflow-link" href="/category/${categoryKey}/">查看${escapeHtml(category.name)} →</a>
</article>`
}

export function automationPage(site, data) {
  const { marketWorkflow, marketStatus, arxivWorkflow, arxivStatus } = data
  const content = `<section class="page-head">
  <p class="eyebrow">SYSTEMS / TWO PARALLEL PIPELINES</p>
  <h1>两套工作流</h1>
  <p class="page-desc">市场量化与 arXiv 导读各自独立采集、计算、校验、发布。它们共享同一个静态站，但互不依赖。</p>
  <div class="page-count">MARKET 16:10 · ARXIV 08:30 · ASIA/SHANGHAI</div>
</section>
<section class="list-shell">
  <div class="workflow-grid">
    ${workflowPanel(site, marketWorkflow, marketStatus, 'market')}
    ${workflowPanel(site, arxivWorkflow, arxivStatus, 'arxiv')}
  </div>
</section>`
  return layout(site, {
    title: '两套工作流',
    content,
    active: '/automation/',
    bodyClass: 'page-automation',
    canonical: '/automation/',
  })
}

export function notFoundPage(site) {
  const content = `<section class="page-head not-found">
  <p class="eyebrow">ERROR / 404</p>
  <h1>这里没有信号。</h1>
  <p class="page-desc">可能是链接旧了，也可能是我还没写。回首页重新选择入口。</p>
  <a class="read-more" href="/">回到首页 <span>→</span></a>
</section>`
  return layout(site, { title: '404', content, active: '/' })
}
