const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('C:/Users/Wade_TPE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const dense = process.argv.includes('--dense');
const out = path.join(__dirname, 'evidence', dense ? '002-before-dense' : '002-before');
fs.mkdirSync(out, { recursive: true });
(async () => {
  const result = { stage: 'WORLD-UI-002 before', data: dense ? 'Curated example plus actual isolated8792 Runtime MOCK synthetic dense fixture' : 'Tracked curated example bundle; Runtime requests blocked for baseline isolation', runtimeRequests: [], forbiddenOwnerRequests: [], scenarios: [] };
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    for (const locale of ['zh-TW', 'en']) for (const mode of ['desktop', 'mobile']) {
      const viewport = mode === 'desktop' ? { width: 1440, height: 1000 } : { width: 390, height: 844 };
      const context = await browser.newContext({ viewport, locale, isMobile: mode === 'mobile', hasTouch: mode === 'mobile', reducedMotion: 'reduce', recordVideo: { dir: path.join(out, 'videos'), size: viewport } });
      await context.addInitScript(language => { localStorage.setItem('sai.ui.locale', language); localStorage.setItem('sai.knowledge.worldPanel', 'closed'); }, locale);
      const page = await context.newPage();
      const scenario = { name: `${mode}-${locale}`, pageErrors: [] };
      result.scenarios.push(scenario);
      page.on('pageerror', err => scenario.pageErrors.push(String(err)));
      await page.route('**/*', async route => {
        const u = new URL(route.request().url());
        if (u.port === '8787') { result.forbiddenOwnerRequests.push(u.href); return route.abort(); }
        if (u.port === '8791' || (u.port === '8792' && !dense)) { result.runtimeRequests.push(u.href); return route.abort(); }
        return route.continue();
      });
      await page.goto('http://127.0.0.1:5173/knowledge', { waitUntil: 'domcontentloaded' });
      await page.locator('.ku-scene-nav__item').first().waitFor();
      if (dense) await page.waitForFunction(() => document.querySelectorAll('.ku-scene-nav__item').length > 50);
      await page.screenshot({ path: path.join(out, `${scenario.name}-none.png`), fullPage: true });
      await page.locator('.ku-scene-nav__item').first().click();
      await page.waitForTimeout(400);
      scenario.selected = await page.locator('.ku-scene-nav__item.is-selected').innerText();
      scenario.universe = await page.evaluate(() => {
        const rail = document.querySelector('.ku-rail'), inspector = document.querySelector('.ku-inspector'), list = document.querySelector('.ku-scene-nav');
        const r = inspector.getBoundingClientRect();
        return { inspectorTop: r.top, inspectorBottom: r.bottom, viewportHeight: innerHeight, inspectorVisibleInitially: r.top >= 0 && r.bottom <= innerHeight, railScrollTop: rail.scrollTop, railScrollHeight: rail.scrollHeight, railHeight: rail.clientHeight, listHeight: list.getBoundingClientRect().height, documentWidth: document.documentElement.scrollWidth, viewportWidth: innerWidth };
      });
      await page.screenshot({ path: path.join(out, `${scenario.name}-selected-initial.png`), fullPage: true });
      await page.locator('.ku-inspector').scrollIntoViewIfNeeded();
      await page.screenshot({ path: path.join(out, `${scenario.name}-selected-revealed.png`), fullPage: true });
      const enter = page.locator('.ku-inspector .ku-enter');
      if (await enter.count()) {
        await enter.click();
        await page.locator('.ku-shell--galaxy').waitFor();
        await page.locator('.ku-scene-nav__item').first().click();
        scenario.galaxy = await page.evaluate(() => { const r = document.querySelector('.ku-inspector').getBoundingClientRect(); return { inspectorTop: r.top, inspectorBottom: r.bottom, viewportHeight: innerHeight, visibleInitially: r.top >= 0 && r.bottom <= innerHeight, listHeight: document.querySelector('.ku-scene-nav').getBoundingClientRect().height }; });
        await page.screenshot({ path: path.join(out, `${scenario.name}-galaxy-selected.png`), fullPage: true });
      }
      await context.close();
    }
  } finally { await browser.close(); fs.writeFileSync(path.join(out, 'baseline-results.json'), JSON.stringify(result, null, 2)); }
})().catch(err => { fs.writeFileSync(path.join(out, 'failure.txt'), String(err.stack || err)); console.error(err); process.exitCode = 1; });
