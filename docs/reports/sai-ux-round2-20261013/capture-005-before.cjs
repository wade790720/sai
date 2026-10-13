const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('C:/Users/Wade_TPE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out = path.join(__dirname, 'evidence', '005-before');
fs.mkdirSync(out, { recursive: true });
(async () => {
 const results = { stage: 'SAI-UX-005 before', data: 'Tracked curated example, no real article/video content obtained', runtime: 'blocked', scenarios: [], forbiddenRequests: [] };
 const browser = await chromium.launch({ channel: 'msedge', headless: true });
 try {
  for (const locale of ['zh-TW', 'en']) for (const mode of ['desktop', 'mobile']) {
   const viewport = mode === 'desktop' ? { width: 1440, height: 1000 } : { width: 390, height: 844 };
   const context = await browser.newContext({ viewport, locale, isMobile: mode === 'mobile', hasTouch: mode === 'mobile', reducedMotion: 'reduce', recordVideo: { dir: path.join(out, 'videos'), size: viewport } });
   await context.addInitScript(language => localStorage.setItem('sai.ui.locale', language), locale);
   const page = await context.newPage();
   const s = { name: `${mode}-${locale}`, errors: [] }; results.scenarios.push(s);
   page.on('pageerror', e => s.errors.push(String(e)));
   await page.route('**/*', route => {
    const u = new URL(route.request().url());
    if (u.port.startsWith('879') || u.port === '8787' || !['127.0.0.1', 'localhost'].includes(u.hostname)) return route.abort();
    return route.continue();
   });
   await page.goto('http://127.0.0.1:5173/knowledge?concept=concept.scarcity');
   await page.locator('.ku-workspace').waitFor();
   await page.screenshot({ path: path.join(out, `${s.name}-concept.png`), fullPage: true });
   s.hierarchy = await page.locator('.ku-workspace').innerText();
   s.no3DAtConcept = await page.locator('.ku-stage canvas').count() === 0;
   await page.locator('.ku-ev__main').first().click();
   await page.locator('.ku-ev__detail').first().waitFor();
   s.evidence = await page.locator('.ku-ev__detail').first().innerText();
   await page.screenshot({ path: path.join(out, `${s.name}-source-evidence.png`), fullPage: true });
   await context.close();
  }
 } finally { await browser.close(); fs.writeFileSync(path.join(out, 'baseline-results.json'), JSON.stringify(results, null, 2)); }
})().catch(e => { fs.writeFileSync(path.join(out, 'failure.txt'), String(e.stack || e)); console.error(e); process.exitCode = 1; });
