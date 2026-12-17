/**
 * A deliberately small Markdown renderer for the site.
 *
 * Supports the subset this site actually writes: front matter, headings,
 * paragraphs, emphasis, inline code, links, images, blockquotes, ordered and
 * unordered lists, pipe tables, fenced code and horizontal rules.
 *
 * No third-party dependencies. Output is escaped by default; only Markdown
 * syntax can introduce HTML, never the source text itself.
 */

const ESCAPES = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
}

export function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ESCAPES[char])
}

/** Only allow URLs that cannot execute script from a content file. */
export function safeUrl(raw) {
  const url = String(raw).trim()
  if (!url) return '#'
  if (/^(https?:|mailto:|tel:|\/|#|\.{0,2}\/)/i.test(url)) return url
  return '#'
}

function stripInline(text) {
  return String(text)
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/[`*_~]/g, '')
    .trim()
}

function smartJoin(lines) {
  let out = ''
  for (const raw of lines) {
    const line = raw.trim()
    if (!line) continue
    if (!out) {
      out = line
    } else if (/[A-Za-z0-9]$/.test(out) && /^[A-Za-z0-9]/.test(line)) {
      out += ' ' + line
    } else {
      out += line
    }
  }
  return out
}

function inline(text) {
  const codes = []
  let value = escapeHtml(text)

  value = value.replace(/`([^`\n]+)`/g, (_, code) => {
    codes.push(code)
    return `\u0000${codes.length - 1}\u0000`
  })

  value = value.replace(
    /!\[([^\]]*)\]\(([^)\s]+)(?:\s+&quot;([^&]*)&quot;)?\)/g,
    (_, alt, url, title) =>
      `<img src="${safeUrl(url)}" alt="${alt}"${title ? ` title="${title}"` : ''} loading="lazy" decoding="async" />`,
  )

  value = value.replace(
    /\[([^\]]+)\]\(([^)\s]+)(?:\s+&quot;([^&]*)&quot;)?\)/g,
    (_, label, url, title) =>
      `<a href="${safeUrl(url)}"${title ? ` title="${title}"` : ''}>${label}</a>`,
  )

  value = value.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
  value = value.replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
  value = value.replace(/~~([^~\n]+)~~/g, '<del>$1</del>')

  value = value.replace(/\u0000(\d+)\u0000/g, (_, index) => `<code>${codes[Number(index)]}</code>`)
  return value
}

function parseAlignment(separator) {
  return separator
    .replace(/^\s*\|/, '')
    .replace(/\|\s*$/, '')
    .split('|')
    .map((cell) => {
      const trimmed = cell.trim()
      if (/^:-+:$/.test(trimmed)) return 'center'
      if (/^-+:$/.test(trimmed)) return 'right'
      return 'left'
    })
}

function splitRow(line) {
  let value = line.trim()
  if (value.startsWith('|')) value = value.slice(1)
  if (value.endsWith('|')) value = value.slice(0, -1)
  const cells = []
  let current = ''
  let inCode = false
  for (let i = 0; i < value.length; i++) {
    const char = value[i]
    if (char === '`') inCode = !inCode
    if (char === '|' && !inCode) {
      cells.push(current.trim())
      current = ''
    } else {
      current += char
    }
  }
  cells.push(current.trim())
  return cells
}

function renderTable(headerLine, separatorLine, bodyLines) {
  const headers = splitRow(headerLine)
  const alignments = parseAlignment(separatorLine)
  const alignClass = (index) => (alignments[index] && alignments[index] !== 'left' ? ` class="align-${alignments[index]}"` : '')
  const head = headers
    .map((cell, index) => `<th${alignClass(index)}>${inline(cell)}</th>`)
    .join('')
  const rows = bodyLines
    .map((line) => {
      const cells = splitRow(line)
      return `<tr>${headers
        .map((_, index) => `<td${alignClass(index)}>${inline(cells[index] ?? '')}</td>`)
        .join('')}</tr>`
    })
    .join('\n')
  return `<div class="table-wrap"><table><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`
}

function isTableSeparator(line) {
  return /^\s*\|?[\s:|-]+\|?\s*$/.test(line) && line.includes('-') && line.includes('|')
}

/**
 * Render Markdown into HTML plus a heading outline.
 * @param {string} source
 * @returns {{ html: string, toc: Array<{level:number,text:string,id:string}>, plain: string }}
 */
export function renderMarkdown(source) {
  const lines = String(source).replace(/\r\n?/g, '\n').split('\n')
  const html = []
  const toc = []
  let index = 0
  let headingIndex = 0
  let paragraph = []

  const flushParagraph = () => {
    if (paragraph.length === 0) return
    html.push(`<p>${inline(smartJoin(paragraph))}</p>`)
    paragraph = []
  }

  while (index < lines.length) {
    const line = lines[index]
    const trimmed = line.trim()

    if (!trimmed) {
      flushParagraph()
      index += 1
      continue
    }

    const fence = /^```([A-Za-z0-9_+-]*)\s*$/.exec(trimmed)
    if (fence) {
      flushParagraph()
      const language = fence[1]
      const code = []
      index += 1
      while (index < lines.length && !/^```\s*$/.test(lines[index].trim())) {
        code.push(lines[index])
        index += 1
      }
      index += 1
      html.push(
        `<pre class="code-block"${language ? ` data-language="${escapeHtml(language)}"` : ''}><code>${escapeHtml(
          code.join('\n'),
        )}</code></pre>`,
      )
      continue
    }

    const heading = /^(#{1,6})\s+(.*)$/.exec(trimmed)
    if (heading) {
      flushParagraph()
      const level = heading[1].length
      const text = heading[2].replace(/\s+#+\s*$/, '')
      headingIndex += 1
      const id = `h-${headingIndex}`
      if (level === 2 || level === 3) toc.push({ level, text: stripInline(text), id })
      html.push(`<h${level} id="${id}">${inline(text)}</h${level}>`)
      index += 1
      continue
    }

    if (/^(\*\s*){3,}$/.test(trimmed) || /^(-\s*){3,}$/.test(trimmed) || /^(_\s*){3,}$/.test(trimmed)) {
      flushParagraph()
      html.push('<hr />')
      index += 1
      continue
    }

    if (trimmed.startsWith('>')) {
      flushParagraph()
      const quote = []
      while (index < lines.length && lines[index].trim().startsWith('>')) {
        quote.push(lines[index].trim().replace(/^>\s?/, ''))
        index += 1
      }
      const inner = renderMarkdown(quote.join('\n'))
      html.push(`<blockquote>${inner.html}</blockquote>`)
      continue
    }

    if (trimmed.includes('|') && index + 1 < lines.length && isTableSeparator(lines[index + 1])) {
      flushParagraph()
      const headerLine = trimmed
      const separatorLine = lines[index + 1].trim()
      index += 2
      const body = []
      while (index < lines.length && lines[index].trim().includes('|') && lines[index].trim() !== '') {
        body.push(lines[index])
        index += 1
      }
      html.push(renderTable(headerLine, separatorLine, body))
      continue
    }

    if (/^[-*+]\s+/.test(trimmed)) {
      flushParagraph()
      const items = []
      while (index < lines.length && /^[-*+]\s+/.test(lines[index].trim())) {
        items.push(lines[index].trim().replace(/^[-*+]\s+/, ''))
        index += 1
      }
      html.push(`<ul>${items.map((item) => `<li>${inline(item)}</li>`).join('')}</ul>`)
      continue
    }

    if (/^\d+[.)]\s+/.test(trimmed)) {
      flushParagraph()
      const items = []
      while (index < lines.length && /^\d+[.)]\s+/.test(lines[index].trim())) {
        items.push(lines[index].trim().replace(/^\d+[.)]\s+/, ''))
        index += 1
      }
      html.push(`<ol>${items.map((item) => `<li>${inline(item)}</li>`).join('')}</ol>`)
      continue
    }

    paragraph.push(line)
    index += 1
  }

  flushParagraph()
  const plain = stripInline(
    html
      .join('\n')
      .replace(/<[^>]+>/g, ' ')
      .replace(/\s+/g, ' '),
  )
  return { html: html.join('\n'), toc, plain }
}

function parseScalar(raw) {
  const value = raw.trim()
  if (/^"(.*)"$/.test(value)) return value.slice(1, -1).replace(/\\"/g, '"')
  if (/^'(.*)'$/.test(value)) return value.slice(1, -1)
  if (/^(true|false)$/i.test(value)) return value.toLowerCase() === 'true'
  if (/^-?\d+(\.\d+)?$/.test(value)) return Number(value)
  if (value.startsWith('[') && value.endsWith(']')) {
    return value
      .slice(1, -1)
      .split(',')
      .map((item) => parseScalar(item))
      .filter((item) => item !== '')
  }
  return value
}

/** Parse a leading `---` YAML block without taking a YAML dependency. */
export function parseFrontmatter(source) {
  const text = String(source).replace(/\r\n?/g, '\n')
  if (!text.startsWith('---\n')) return { data: {}, body: text }
  const end = text.indexOf('\n---\n', 4)
  if (end === -1) return { data: {}, body: text }
  const block = text.slice(4, end)
  const body = text.slice(end + 5)
  const data = {}
  const lines = block.split('\n')
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index]
    if (!line.trim() || line.trim().startsWith('#')) continue
    const match = /^([A-Za-z0-9_-]+):\s*(.*)$/.exec(line)
    if (!match) continue
    const key = match[1]
    const rest = match[2]
    if (rest.trim() === '' && lines[index + 1] && /^\s+-\s+/.test(lines[index + 1])) {
      const list = []
      while (index + 1 < lines.length && /^\s+-\s+/.test(lines[index + 1])) {
        list.push(parseScalar(lines[index + 1].replace(/^\s+-\s+/, '')))
        index += 1
      }
      data[key] = list
    } else {
      data[key] = parseScalar(rest)
    }
  }
  return { data, body }
}

/** A rough reading time that works for mixed Chinese and English prose. */
export function readingTime(markdown) {
  const text = String(markdown)
  const chinese = (text.match(/[\u4e00-\u9fff]/g) ?? []).length
  const words = (text.replace(/[\u4e00-\u9fff]/g, ' ').match(/[A-Za-z0-9]+/g) ?? []).length
  return Math.max(1, Math.round(chinese / 380 + words / 210))
}
