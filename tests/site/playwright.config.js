import { defineConfig } from '@playwright/test';
import { fileURLToPath } from 'node:url';

const fontConfig = fileURLToPath(new URL('./fonts.conf', import.meta.url));
const docs = fileURLToPath(new URL('../../docs/', import.meta.url));
const host = 'http://127.0.0.1:4173';

export default defineConfig({
  testDir: '.',
  timeout: 60_000,
  testMatch: 'site.spec.js',
  snapshotPathTemplate: '{testDir}/snapshots/{projectName}/{arg}{ext}',
  fullyParallel: true,
  workers: 2,
  forbidOnly: Boolean(process.env.CI),
  updateSnapshots: 'none',
  reporter: process.env.CI ? [['line'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: host,
    browserName: 'chromium',
    colorScheme: 'light',
    deviceScaleFactor: 1,
    locale: 'en-US',
    launchOptions: process.platform === 'linux' ? { env: { ...process.env, FONTCONFIG_FILE: fontConfig } } : {},
    reducedMotion: 'reduce',
    serviceWorkers: 'block',
    timezoneId: 'UTC',
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'desktop', use: { viewport: { width: 1440, height: 900 } } },
    { name: 'mobile', use: { viewport: { width: 430, height: 932 }, isMobile: true, hasTouch: true } },
  ],
  webServer: {
    command: 'python3 -m http.server --bind 127.0.0.1 4173',
    cwd: docs,
    url: host,
    reuseExistingServer: false,
    stdout: 'ignore',
    stderr: 'ignore',
  },
});
