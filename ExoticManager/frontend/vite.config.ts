import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'
import { resolve } from 'node:path'

export default defineConfig({
  plugins: [react(), tailwind()],
  base: '/static/vite/',
  server: { origin: 'http://127.0.0.1:5178', cors: { origin: /^http:\/\/(localhost|127\.0\.0\.1):\d+$/ } },
  build: {
    outDir: '../static_build',
    emptyOutDir: true,
    manifest: 'manifest.json',
    rollupOptions: { input: resolve(import.meta.dirname, 'src/main.tsx') },
  },
})
