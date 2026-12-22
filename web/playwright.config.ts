import { defineConfig } from '@playwright/test'

const py = process.env.IFETY_PYTHON ?? (process.platform === 'win32' ? '..\\.venv\\Scripts\\python.exe' : '../.venv/bin/python')
export default defineConfig({
  testDir: 'e2e',
  outputDir: 'test-results',
  timeout: 45_000,
  expect: { timeout: 10_000 },
  workers: 2,
  reporter: 'list',
  use: { channel: process.env.PW_CHANNEL ?? 'msedge', locale: 'ko-KR' },
  projects: [
    { name: 'server', testMatch: 'server.spec.ts', use: { baseURL: 'http://127.0.0.1:8031' } },
    { name: 'demo', testMatch: 'demo.spec.ts', use: { baseURL: 'http://127.0.0.1:4181' } },
  ],
  webServer: [
    { command: `${py} -m uvicorn app.main:app --app-dir ../server --port 8031 --log-level warning`, url: 'http://127.0.0.1:8031/api/health', env: { IFETY_DB: 'test-results/e2e.sqlite' }, timeout: 60_000 },
    { command: 'npx vite preview --outDir dist-demo --port 4181 --strictPort --host 127.0.0.1', url: 'http://127.0.0.1:4181', timeout: 60_000 },
  ],
})
