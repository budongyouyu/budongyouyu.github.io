/* Small, dependency-free site behavior. */
(() => {
  const nav = document.getElementById('site-nav')
  const navToggle = document.querySelector('[data-nav-toggle]')
  if (nav && navToggle) {
    navToggle.addEventListener('click', () => {
      const open = nav.classList.toggle('is-open')
      navToggle.setAttribute('aria-expanded', String(open))
    })
  }

  const modal = document.querySelector('[data-search-modal]')
  const input = document.querySelector('[data-search-input]')
  const results = document.querySelector('[data-search-results]')
  let index = null
  let loading = null

  const loadIndex = () => {
    if (index) return Promise.resolve(index)
    if (!loading) {
      loading = fetch('/search-index.json')
        .then((response) => (response.ok ? response.json() : []))
        .then((data) => {
          index = Array.isArray(data) ? data : []
          return index
        })
        .catch(() => {
          index = []
          return index
        })
    }
    return loading
  }

  const escape = (value) =>
    String(value).replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char])

  const render = (query) => {
    if (!results) return
    const q = query.trim().toLowerCase()
    if (!q) {
      results.innerHTML = '<p class="search-hint">输入关键词开始搜索</p>'
      return
    }
    if (!index) {
      results.innerHTML = '<p class="search-hint">正在载入索引…</p>'
      return
    }
    const scored = []
    for (const item of index) {
      const title = String(item.title || '').toLowerCase()
      const summary = String(item.summary || '').toLowerCase()
      const text = String(item.text || '').toLowerCase()
      const tags = (item.tags || []).join(' ').toLowerCase()
      let score = 0
      if (title.includes(q)) score += 12
      if (tags.includes(q)) score += 6
      if (summary.includes(q)) score += 4
      if (text.includes(q)) score += 1
      if (score > 0) scored.push({ item, score })
    }
    scored.sort((left, right) => right.score - left.score)
    const top = scored.slice(0, 8)
    results.innerHTML = top.length
      ? top
          .map(
            ({ item }) => `<a class="search-result" href="${escape(item.url)}">
              <span>${escape(item.category)} · ${escape(item.date)}</span>
              <strong>${escape(item.title)}</strong>
              <p>${escape(item.summary)}</p>
            </a>`,
          )
          .join('')
      : '<p class="search-hint">没有找到匹配的文章。</p>'
  }

  let openTimer = null
  const openSearch = async () => {
    if (!modal) return
    modal.hidden = false
    document.body.style.overflow = 'hidden'
    clearTimeout(openTimer)
    openTimer = setTimeout(() => input && input.focus(), 30)
    await loadIndex()
    if (input && input.value) render(input.value)
  }

  const closeSearch = () => {
    if (!modal) return
    modal.hidden = true
    document.body.style.overflow = ''
  }

  document.querySelectorAll('[data-search-open]').forEach((button) => button.addEventListener('click', openSearch))
  document.querySelectorAll('[data-search-close]').forEach((button) => button.addEventListener('click', closeSearch))
  if (input) {
    input.addEventListener('input', () => render(input.value))
    input.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') closeSearch()
      if (event.key === 'Enter') {
        const first = results && results.querySelector('a.search-result')
        if (first) window.location.href = first.getAttribute('href')
      }
    })
  }
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && modal && !modal.hidden) closeSearch()
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault()
      openSearch()
    }
  })

  if (document.body.classList.contains('page-post')) {
    const bar = document.createElement('div')
    bar.className = 'reading-progress'
    document.body.appendChild(bar)
    const update = () => {
      const height = document.documentElement.scrollHeight - window.innerHeight
      bar.style.transform = `scaleX(${height > 0 ? Math.min(1, window.scrollY / height) : 0})`
    }
    update()
    window.addEventListener('scroll', update, { passive: true })
    window.addEventListener('resize', update)
  }
})()
