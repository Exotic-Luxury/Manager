import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  timeout: 30_000,
  use: { baseURL: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:8010', trace: 'retain-on-failure', ignoreHTTPSErrors: process.env.E2E_LOCAL_TLS === '1' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
})
