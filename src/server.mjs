#!/usr/bin/env node
/**
 * Tiny static server for the built site.
 * Usage: node src/server.mjs --port 4173
 */
import http from 'node:http'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const PUBLIC = path.join(ROOT, 'public')

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.xml': 'application/xml; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.gif': 'image/gif',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
  '.txt': 'text/plain; charset=utf-8',
  '.map': 'application/json; charset=utf-8',
}

function parseArgs(argv) {
  const out = { port: 4173, host: '127.0.0.1' }
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--port') out.port = Number(argv[++i])
    else if (argv[i] === '--host') out.host = argv[++i]
  }
  return out
}

const { port, host } = parseArgs(process.argv.slice(2))

function resolveFile(urlPath) {
  let pathname
  try {
    pathname = decodeURIComponent(new URL(urlPath, 'http://localhost').pathname)
  } catch {
    return undefined
  }
  const relative = pathname.replace(/^\/+/, '')
  const target = path.resolve(PUBLIC, relative)
  if (target !== PUBLIC && !target.startsWith(PUBLIC + path.sep)) return undefined
  if (pathname.endsWith('/')) return path.join(target, 'index.html')
  return target
}

const server = http.createServer((req, res) => {
  const started = Date.now()
  let file = resolveFile(req.url || '/')
  if (!file) {
    res.writeHead(403, { 'content-type': 'text/plain; charset=utf-8' })
    res.end('Forbidden')
    return
  }
  if (fs.existsSync(file) && fs.statSync(file).isDirectory()) file = path.join(file, 'index.html')
  if (!fs.existsSync(file)) {
    const notFound = path.join(PUBLIC, '404.html')
    res.writeHead(404, { 'content-type': 'text/html; charset=utf-8' })
    res.end(fs.existsSync(notFound) ? fs.readFileSync(notFound) : 'Not found')
    return
  }
  const ext = path.extname(file).toLowerCase()
  const type = MIME[ext] || 'application/octet-stream'
  const stat = fs.statSync(file)
  const etag = `W/"${stat.size}-${stat.mtimeMs}"`
  if (req.headers['if-none-match'] === etag) {
    res.writeHead(304, { etag })
    res.end()
    return
  }
  res.writeHead(200, {
    'content-type': type,
    'content-length': stat.size,
    'cache-control': 'no-cache',
    etag,
  })
  fs.createReadStream(file).pipe(res)
  res.on('finish', () => {
    if (!req.url?.startsWith('/assets/')) {
      console.log(`${req.method} ${req.url} ${res.statusCode} ${Date.now() - started}ms`)
    }
  })
})

server.listen(port, host, () => {
  console.log(`site server running at http://${host}:${port}/`)
  console.log(`serving ${PUBLIC}`)
})

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => {
    console.log(`\n${signal} received, shutting down`)
    server.close(() => process.exit(0))
  })
}
