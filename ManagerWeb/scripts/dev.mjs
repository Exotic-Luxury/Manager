import { spawn } from 'node:child_process'
import { createServer } from 'node:http'
import { fileURLToPath } from 'node:url'
import { createProxyMiddleware } from 'http-proxy-middleware'

const port = Number(process.env.MANAGER_WEB_PORT || 3100)
const nuxtPort = Number(process.env.MANAGER_NUXT_PORT || 3101)
const backend = new URL(process.env.MANAGER_BACKEND_URL || 'http://127.0.0.1:5000')
if (!['http:', 'https:'].includes(backend.protocol) || backend.pathname !== '/' || backend.username || backend.password || backend.search || backend.hash) {
  throw new Error('MANAGER_BACKEND_URL debe ser un origen HTTP o HTTPS.')
}
if (!Number.isInteger(port) || !Number.isInteger(nuxtPort) || port <= 0 || nuxtPort <= 0 || port > 65535 || nuxtPort > 65535 || port === nuxtPort) {
  throw new Error('Los puertos de ManagerWeb y Nuxt deben ser válidos y distintos.')
}

function isNuxtPath(path) {
  const pathname = path?.split('?')[0]
  return pathname === '/app' || pathname?.startsWith('/app/') || pathname?.startsWith('/__nuxt_dev__/')
}

const ui = createProxyMiddleware({ target: `http://127.0.0.1:${nuxtPort}`, changeOrigin: false })
const manager = createProxyMiddleware({ target: backend.origin, changeOrigin: false, xfwd: true })

// The development gateway keeps the legacy application, cookies and API at the same origin.
const gateway = createServer((request, response) => {
  if (request.headers.host !== `127.0.0.1:${port}` && request.headers.host !== `localhost:${port}`) {
    response.writeHead(403).end('Invalid host')
    return
  }
  const origin = request.headers.origin
  if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method) && origin && ![`http://127.0.0.1:${port}`, `http://localhost:${port}`].includes(origin)) {
    response.writeHead(403).end('Invalid origin')
    return
  }
  if (request.url === '/app') {
    response.writeHead(302, { Location: '/app/' }).end()
    return
  }
  const proxy = isNuxtPath(request.url) ? ui : manager
  proxy(request, response, error => {
    if (!response.headersSent) response.writeHead(502, { 'Content-Type': 'text/plain; charset=utf-8' })
    if (!response.writableEnded) response.end(error ? 'Servicio no disponible' : 'Ruta no disponible')
  })
})

// Nuxt's development WebSocket must also pass through the gateway.
gateway.on('upgrade', (request, socket, head) => {
  if (!isNuxtPath(request.url) || ![`127.0.0.1:${port}`, `localhost:${port}`].includes(request.headers.host)) {
    socket.destroy()
    return
  }
  ui.upgrade(request, socket, head)
})

const nuxt = spawn(process.execPath, [fileURLToPath(new URL('../node_modules/nuxt/bin/nuxt.mjs', import.meta.url)), 'dev', '--host', '127.0.0.1', '--port', String(nuxtPort)], {
  stdio: 'inherit',
  cwd: fileURLToPath(new URL('../', import.meta.url))
})

let closing = false
function stop(exitCode = 0) {
  if (closing) return
  closing = true
  gateway.close()
  gateway.closeAllConnections()
  nuxt.kill('SIGTERM')
  process.exitCode = exitCode
}

gateway.on('error', error => {
  console.error(error.message)
  stop(1)
})
nuxt.on('exit', code => stop(code ?? 0))
nuxt.on('error', error => {
  console.error(error.message)
  stop(1)
})
process.once('SIGINT', () => stop())
process.once('SIGTERM', () => stop())

gateway.listen(port, '127.0.0.1', () => {
  console.log(`ManagerWeb: http://127.0.0.1:${port}/app/`)
  console.log(`ManagerServer: ${backend.origin}`)
})
