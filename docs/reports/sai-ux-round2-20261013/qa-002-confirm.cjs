const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('C:/Users/Wade_TPE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, '../../../ui/node_modules/.cache/sai-ux-round2-runtime/mock-fixture-manifest.json'), 'utf8'));
const out = path.join(__dirname, 'evidence', process.argv[2] || '002-confirm'); fs.mkdirSync(out, { recursive: true });
const api = 'http://127.0.0.1:8792';
const results = { stage: 'WORLD-UI-002 final bounded confirmation', browser: 'Edge Chromium; mobile emulation with actual touchscreen tap events; no physical handset', runtime: api, workspace: fixture.workspace_id, scenarios: [], forbiddenRequests: [], blockedExternalResources: [], mutations: [], findings: [] };
function check(s, label, pass, evidence) { s.checks.push({ label, pass: Boolean(pass), evidence }); if (!pass) results.findings.push({ scenario: s.name, label, evidence }); }
(async () => {
 const browser = await chromium.launch({ channel: 'msedge', headless: true });
 try {
  for (const locale of ['zh-TW', 'en']) for (const mode of ['desktop', 'mobile']) {
   const viewport = mode === 'desktop' ? { width: 1440, height: 1000 } : { width: 390, height: 844 };
   const context = await browser.newContext({ viewport, locale, isMobile: mode === 'mobile', hasTouch: mode === 'mobile', reducedMotion: 'no-preference', recordVideo: { dir: path.join(out, 'videos'), size: viewport } });
   await context.addInitScript(language => { localStorage.setItem('sai.ui.locale', language); localStorage.setItem('sai.knowledge.worldPanel', 'closed'); }, locale);
   const page = await context.newPage(), start = Date.now();
   const s = { name: `${mode}-${locale}`, checks: [], pageErrors: [], pointerTypes: [] }; results.scenarios.push(s);
   page.on('pageerror', e => s.pageErrors.push(String(e)));
   await page.route('**/*', route => {
    const u = new URL(route.request().url());
    if (u.port === '8787' || u.port === '8791' || /groq|dashscope|openai|anthropic|moonshot|qwen/i.test(u.hostname)) { results.forbiddenRequests.push(u.href); return route.abort(); }
    if (!['127.0.0.1', 'localhost'].includes(u.hostname)) { results.blockedExternalResources.push(u.href); return route.abort(); }
    return route.continue();
   });
   await page.exposeFunction('recordPointer', type => s.pointerTypes.push(type));
   await page.addInitScript(() => document.addEventListener('pointerdown', e => window.recordPointer(e.pointerType)));
   page.on('response', async r => { if (r.url().startsWith(api) && r.request().method() === 'PATCH') { try { results.mutations.push({ scenario: s.name, url: r.url(), body: r.request().postDataJSON(), status: r.status(), response: await r.json() }); } catch {} } });
   const click = locator => mode === 'mobile' ? locator.tap() : locator.click();
   const save = suffix => page.screenshot({ path: path.join(out, `${s.name}-${suffix}.png`), fullPage: false });
   await page.goto('http://127.0.0.1:5173/knowledge');
   await page.waitForFunction(() => document.querySelectorAll('.ku-scene-nav__item').length > 45);
   await page.locator(`[data-knowledge-id="${fixture.keys['desktop-zh-domain-rename']}"]`).waitFor();
   s.clipStartSeconds = Math.max(0, (Date.now() - start) / 1000 - .3);
   const lastId = await page.locator('.ku-scene-nav__item').last().getAttribute('data-knowledge-id');
   const last = page.locator(`[data-knowledge-id="${lastId}"]`); await click(last);
   const inspector = page.getByTestId('knowledge-inspector'), toggle = page.getByTestId('inspector-toggle');
   const rect = await inspector.boundingBox();
   check(s, 'dense last-node Inspector remains visible under normal motion', rect.y < viewport.height && rect.y + rect.height > 0, rect);
   check(s, 'selection does not steal focus', await last.evaluate(el => el === document.activeElement));
   check(s, 'normal motion preference active', await page.evaluate(() => !matchMedia('(prefers-reduced-motion: reduce)').matches));
   await save('selected-normal');
   if (await toggle.getAttribute('aria-expanded') !== 'true') await click(toggle); else { await click(toggle); await click(toggle); }
   check(s, 'explicit Open operable with touch/mouse', await page.getByTestId('inspector-detail').isVisible());
   await save('expanded-normal');
   await page.keyboard.press('Escape');
   check(s, 'Escape returns focus while preserving selected object', await toggle.evaluate(el => el === document.activeElement) && await last.getAttribute('aria-pressed') === 'true');
   await page.emulateMedia({ reducedMotion: 'reduce' });
   await toggle.press('Enter');
   check(s, 'keyboard Open and reduced-motion usable together', await page.getByTestId('inspector-detail').isVisible() && await page.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches));
   await save('expanded-reduced');
   await page.locator('[data-knowledge-id="cand_uxround2_mock_dense_00"]').click();
   if (await toggle.getAttribute('aria-expanded') !== 'true') await click(toggle);
   await click(page.getByTestId('inspector-review'));
   const detail = page.locator('.sai-pu__inspector'); await detail.waitFor();
   try { await page.waitForFunction(() => document.querySelector('[data-testid="candidate-review-inspector"]')?.contains(document.activeElement), null, { timeout: 2000 }); } catch {}
   check(s, 'explicit handoff focuses existing review Close control', await detail.evaluate(el => el.contains(document.activeElement)));
   const reviewRect = await detail.boundingBox();
   check(s, 'explicit handoff reveals existing review without hidden traversal', reviewRect.y < viewport.height && reviewRect.y + reviewRect.height > 0, reviewRect);
   const close = detail.locator('header button'); await click(close);
   check(s, 'closing own handoff restores exact Inspector and focus', await page.getByTestId('knowledge-inspector').getAttribute('data-selected-id') === 'cand_uxround2_mock_dense_00' && await page.getByTestId('inspector-review').evaluate(el => el === document.activeElement));
   const prefix = `${mode}-${locale === 'en' ? 'en' : 'zh'}`;
   const confirmId = fixture.keys[`${prefix}-confirm`];
   await page.goto(`http://127.0.0.1:5173/knowledge?candidate=${confirmId}`);
   await detail.waitFor();
   const copy = await detail.innerText();
   check(s, 'confirmed Candidate retains displayed MOCK origin and governance caveat', copy.includes('MOCK') && (locale === 'en' ? /adopt|human|confirmed/i.test(copy) : /確認|採納/.test(copy)));
   if (locale === 'en') check(s, 'English Candidate handoff copy has no untranslated Chinese terminal actions', !/已由人決定|不能再改|位於|加入其他領域|成長歷程/.test(copy));
   await detail.scrollIntoViewIfNeeded(); await save('candidate-review');
   await page.goto('http://127.0.0.1:5173/knowledge');
   await click(page.locator('.ku-world-panel > summary'));
   const rejectId = fixture.keys[`${prefix}-domain-reject`];
   const before = await page.request.get(`${api}/v1/world/domains/${rejectId}`).then(r => r.json());
   const activeDomain = await page.request.get(`${api}/v1/world/domains/${fixture.keys[`${prefix}-domain-rename`]}`).then(r => r.json());
   await click(page.locator('.sai-pu__node').filter({ hasText: activeDomain.domain.label }));
   const activeDomainCopy = (await detail.locator('dt, button').allTextContents()).join(' ');
   if (locale === 'en') check(s, 'English Domain governance controls translated', !/確認這個領域|重新命名|觀察次數|支持類型|相關知識/.test(activeDomainCopy) && /Reject|Rename/.test(activeDomainCopy));
   await detail.scrollIntoViewIfNeeded(); await save('domain-review');
   if (before.domain.lifecycle !== 'REJECTED') {
    await click(page.locator('.sai-pu__node').filter({ hasText: before.domain.label }));
    const domainCopy = (await detail.locator('dt, button').allTextContents()).join(' ');
    if (locale === 'en') check(s, 'English provisional Domain controls translated', !/確認這個領域|重新命名|觀察次數|支持類型|相關知識/.test(domainCopy) && /Reject|Rename/.test(domainCopy));
    await detail.scrollIntoViewIfNeeded(); await save('domain-review');
    await click(detail.getByRole('button', { name: locale === 'en' ? 'Reject' : '拒絕', exact: true }));
    await page.waitForTimeout(350);
   }
   const rejected = await page.request.get(`${api}/v1/world/domains/${rejectId}`).then(r => r.json());
   const graph = await page.request.get(`${api}/v1/world/graph`).then(r => r.json());
   check(s, 'actual scratch Domain rejection hides projection while retaining record', rejected.domain.id === rejectId && rejected.domain.lifecycle === 'REJECTED' && !graph.graph.domains.some(d => d.id === rejectId));
   check(s, 'mobile uses actual touchscreen pointer event', mode !== 'mobile' || s.pointerTypes.includes('touch'), s.pointerTypes);
   check(s, 'no page exceptions', s.pageErrors.length === 0, s.pageErrors);
   const video = await page.video().path(); await context.close();
   const named = path.join(out, 'videos', `${s.name}-interaction.webm`); fs.renameSync(video, named); s.video = path.relative(__dirname, named).replaceAll('\\', '/');
  }
 } finally { await browser.close(); results.checkCount = results.scenarios.reduce((n, s) => n + s.checks.length, 0); results.failedChecks = results.findings.length; fs.writeFileSync(path.join(out, 'qa-results.json'), JSON.stringify(results, null, 2)); }
 assert.equal(results.forbiddenRequests.length, 0); assert.equal(results.failedChecks, 0);
 console.log(`WORLD-UI-002 confirmation: ${results.checkCount} PASS; owner/model requests 0`);
})().catch(e => { fs.writeFileSync(path.join(out, 'failure.txt'), String(e.stack || e)); console.error(e); process.exitCode = 1; });
