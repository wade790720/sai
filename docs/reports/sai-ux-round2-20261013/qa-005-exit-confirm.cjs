const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('C:/Users/Wade_TPE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out = path.join(__dirname, 'evidence', '005-exit-final'); fs.mkdirSync(out, { recursive: true });
const results = { stage: 'SAI-UX-005 deep-source exit confirmation', scenarios: [], forbiddenRequests: [], runtimeWrites: [], blockedExternalResources: [], findings: [] };
function check(s, label, pass, evidence) { s.checks.push({ label, pass: Boolean(pass), evidence }); if (!pass) results.findings.push({ name: s.name, label, evidence }); }
(async () => {
 const browser = await chromium.launch({ channel: 'msedge', headless: true });
 try {
  for (const locale of ['zh-TW', 'en']) for (const mode of ['desktop', 'mobile']) {
   const viewport = mode === 'desktop' ? { width: 1440, height: 1000 } : { width: 390, height: 844 };
   const context = await browser.newContext({ viewport, locale, hasTouch: mode === 'mobile', isMobile: mode === 'mobile', reducedMotion: 'reduce' });
   await context.addInitScript(language => localStorage.setItem('sai.ui.locale', language), locale);
   const page = await context.newPage(); const s = { name: `${mode}-${locale}`, checks: [], pageErrors: [] }; results.scenarios.push(s);
   page.on('pageerror', e => s.pageErrors.push(String(e)));
   await page.route('**/*', route => {
    const u = new URL(route.request().url());
    if (u.port === '8787' || u.port === '8791' || /groq|openai|dashscope|qwen|anthropic|moonshot/.test(u.hostname)) { results.forbiddenRequests.push(u.href); return route.abort(); }
    if (u.port === '8792' && ['POST', 'PUT', 'PATCH', 'DELETE'].includes(route.request().method())) { results.runtimeWrites.push(u.href); return route.abort(); }
    if (!['127.0.0.1', 'localhost'].includes(u.hostname)) { results.blockedExternalResources.push(u.href); return route.abort(); }
    return route.continue();
   });
   await page.goto('http://127.0.0.1:5173/knowledge?concept=concept.scarcity&explorer=demo');
   await page.getByTestId('relationship-explorer').waitFor();
   await page.getByTestId('explorer-source').selectOption('source.mock.article');
   const doc = page.getByTestId('explorer-source-document'); await doc.scrollIntoViewIfNeeded();
   await doc.locator('summary').focus();
   await page.screenshot({ path: path.join(out, `${s.name}-source-deep.png`), fullPage: false });
   await page.keyboard.press('Escape');
   const entry = page.getByTestId('explorer-open'); await entry.waitFor();
   await page.waitForTimeout(100);
   const rect = await entry.boundingBox();
   check(s, 'deep source Escape returns to original reader', await page.getByTestId('relationship-explorer').count() === 0 && await page.locator('.ku-workspace').count() === 1);
   check(s, 'reading entry receives focus', await entry.evaluate(el => el === document.activeElement));
   check(s, 'reading entry focus is visible after scroll restoration', rect.y >= 0 && rect.y + rect.height <= viewport.height, rect);
   await page.screenshot({ path: path.join(out, `${s.name}-reader-return.png`), fullPage: false });
   await entry.press('Enter');
   await page.getByTestId('relationship-explorer').waitFor();
   check(s, 'keyboard can reopen read-only existing-bundle explorer', await page.getByTestId('relationship-explorer').getAttribute('data-mode') === 'bundle');
   check(s, 'no exceptions or horizontal overflow', s.pageErrors.length === 0 && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), s.pageErrors);
   await context.close();
  }
 } finally { await browser.close(); results.checkCount = results.scenarios.reduce((n, s) => n + s.checks.length, 0); results.failedChecks = results.findings.length; fs.writeFileSync(path.join(out, 'qa-results.json'), JSON.stringify(results, null, 2)); }
 assert.equal(results.forbiddenRequests.length, 0); assert.equal(results.runtimeWrites.length, 0); assert.equal(results.failedChecks, 0);
 console.log(`SAI-UX-005 deep-source exit: ${results.checkCount} PASS; Runtime writes/Owner/model requests 0`);
})().catch(e => { fs.writeFileSync(path.join(out, 'failure.txt'), String(e.stack || e)); console.error(e); process.exitCode = 1; });
