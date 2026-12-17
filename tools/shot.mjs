// Screenshot a page with Playwright: node shot.mjs <url> <out.png> [--phone] [--dark] [--wait <css>] [--click <css>]...
// Prints console errors and failed requests. A fresh browser each run, always closed.
import { chromium, devices } from 'playwright';

const args = process.argv.slice(2);
const flag = (name) => args.includes(name);
const values = (name) => args.flatMap((a, i) => (a === name ? [args[i + 1]] : []));
const [url, out] = args;
if (!url || !out || url.startsWith('--') || out.startsWith('--')) {
  console.error('usage: shot.mjs <url> <out.png> [--phone] [--dark] [--wait <css>] [--click <css>]');
  process.exit(2);
}
const browser = await chromium.launch();
try {
  const page = await browser.newPage({
    ...(flag('--phone') ? devices['iPhone 14'] : { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 }),
    defaultBrowserType: undefined,
    colorScheme: flag('--dark') ? 'dark' : 'light',
  });
  page.on('console', (m) => m.type() === 'error' && console.log('console error:', m.text()));
  page.on('pageerror', (e) => console.log('page error:', e.message));
  page.on('response', (r) => r.status() >= 400 && console.log('failed request:', r.status(), r.url()));
  await page.goto(url, { waitUntil: 'load', timeout: 30000 });
  for (const css of values('--wait')) await page.waitForSelector(css, { timeout: 15000 });
  for (const css of values('--click')) await page.click(css, { timeout: 15000 });
  await page.waitForTimeout(400);
  await page.screenshot({ path: out, fullPage: true });
  console.log(out);
} finally {
  await browser.close();
}
