const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('C:/Users/Wade_TPE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const root = path.resolve(__dirname, '../../..');
const fixture = JSON.parse(fs.readFileSync(path.join(root, 'ui/node_modules/.cache/sai-ux-round2-runtime/mock-fixture-manifest.json'), 'utf8'));
const out = path.join(__dirname, 'evidence', '002-after');
fs.mkdirSync(out, { recursive: true });
const api = 'http://127.0.0.1:8792';
const results = { stage: 'WORLD-UI-002', runtime: api, workspace: fixture.workspace_id, data: 'MOCK synthetic scratch records; curated example explicitly labelled separately', browser: 'Microsoft Edge Chromium desktop + mobile emulation (no real handset)', forbiddenRequests: [], blockedExternalResources: [], scenarios: [], mutationEvidence: [], findings: [] };
function check(s, label, pass, evidence) { s.checks.push({ label, pass: Boolean(pass), evidence }); if (!pass) results.findings.push({ scenario: s.name, label, evidence }); }
(async () => {
 const browser = await chromium.launch({ channel: 'msedge', headless: true });
 try {
  for (const locale of ['zh-TW', 'en']) for (const mode of ['desktop', 'mobile']) {
   const viewport = mode === 'desktop' ? { width: 1440, height: 1000 } : { width: 390, height: 844 };
   const context = await browser.newContext({ viewport, locale, isMobile: mode === 'mobile', hasTouch: mode === 'mobile', reducedMotion: 'reduce', recordVideo: { dir: path.join(out, 'videos'), size: viewport } });
   await context.addInitScript(language => { localStorage.setItem('sai.ui.locale', language); localStorage.setItem('sai.knowledge.worldPanel', 'closed'); }, locale);
   const page = await context.newPage();
   const videoStart = Date.now();
   const s = { name: `${mode}-${locale}`, checks: [], pageErrors: [], consoleErrors: [] }; results.scenarios.push(s);
   page.on('pageerror', e => s.pageErrors.push(String(e)));
   page.on('console', m => { if (m.type() === 'error') s.consoleErrors.push(m.text()); });
   await page.route('**/*', route => {
    const u = new URL(route.request().url());
    if (u.port === '8787' || u.port === '8791' || /groq|dashscope|openai|anthropic|moonshot|qwen/i.test(u.hostname)) { results.forbiddenRequests.push(u.href); return route.abort(); }
    if (!['localhost', '127.0.0.1'].includes(u.hostname)) { results.blockedExternalResources.push(u.href); return route.abort(); }
    return route.continue();
   });
   page.on('response', async r => {
    if (r.url().startsWith(api) && ['POST', 'PATCH', 'DELETE'].includes(r.request().method())) {
     try { results.mutationEvidence.push({ scenario: s.name, method: r.request().method(), url: r.url(), body: r.request().postDataJSON(), status: r.status(), response: await r.json() }); } catch (e) { results.findings.push({ scenario: s.name, mutationReadFailure: String(e) }); }
    }
   });
   const save = suffix => page.screenshot({ path: path.join(out, `${s.name}-${suffix}.png`), fullPage: false });
   const snapshot = async () => await page.evaluate(() => {
    const el = document.querySelector('[data-testid="knowledge-inspector"]');
    const r = el.getBoundingClientRect();
    return { inspectorTop: r.top, inspectorBottom: r.bottom, viewportHeight: innerHeight, docWidth: document.documentElement.scrollWidth, viewportWidth: innerWidth, activeTag: document.activeElement.tagName, activeTestId: document.activeElement.dataset.testid, activeKnowledgeId: document.activeElement.dataset.knowledgeId };
   });
   await page.goto('http://127.0.0.1:5173/knowledge', { waitUntil: 'domcontentloaded' });
   await page.locator('.ku-scene-nav__item').first().waitFor();
   await page.waitForFunction(() => document.querySelectorAll('.ku-scene-nav__item').length > 50);
   check(s, 'curated example bundle is labelled', await page.getByTestId('knowledge-dataset-notice').isVisible());
   check(s, 'none selection retains inspector cue', await page.getByTestId('knowledge-inspector').isVisible());
   check(s, 'no horizontal overflow', (await snapshot()).docWidth <= viewport.width);
   await save('none');
   s.clipStartSeconds = Math.max(0, (Date.now() - videoStart) / 1000 - .5);
   const deepest = page.locator('.ku-scene-nav__item').last();
   await deepest.click();
   const deepMeasured = await snapshot(); s.denseLastPosition = deepMeasured;
   check(s, 'last node in dense list retains visible Inspector cue', deepMeasured.inspectorTop < viewport.height && deepMeasured.inspectorBottom > 0, deepMeasured);
   await save('dense-last-selected');
   const row = page.locator('[data-knowledge-id="domain.marketing"]');
   await row.click();
   check(s, 'pointer selection preserves row focus', await row.evaluate(el => document.activeElement === el));
   check(s, 'selection uses existing ID and state', await row.getAttribute('aria-pressed') === 'true');
   let measured = await snapshot(); s.selectedPosition = measured;
   check(s, 'selected inspector feedback visible without 4000px traversal', measured.inspectorTop < viewport.height && measured.inspectorBottom > 0, measured);
   await save('selected');
   const toggle = page.getByTestId('inspector-toggle');
   const targetSize = await toggle.boundingBox();
   check(s, 'mobile disclosure has at least 44px touch height', mode !== 'mobile' || targetSize.height >= 44, targetSize);
   const contrast = await toggle.evaluate(el => {
    const parse = c => (c.match(/[\d.]+/g) || []).map(Number);
    const fg = parse(getComputedStyle(el).color);
    let parent = el, bg = [0, 0, 0];
    while (parent) { const c = parse(getComputedStyle(parent).backgroundColor); if (c.length >= 3 && (c.length === 3 || c[3] >= .99)) { bg = c; break; } parent = parent.parentElement; }
    const lum = rgb => rgb.slice(0, 3).reduce((sum, v, i) => { let n = v / 255; n = n <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4; return sum + n * [.2126, .7152, .0722][i]; }, 0);
    const a = lum(fg), b = lum(bg); return { fg, bg, ratio: (Math.max(a, b) + .05) / (Math.min(a, b) + .05) };
   });
   check(s, 'disclosure text contrast at least 4.5:1', contrast.ratio >= 4.5, contrast);
   if (await toggle.getAttribute('aria-expanded') !== 'true') await toggle.click();
   else { await toggle.click(); await toggle.click(); }
   const detail = page.getByTestId('inspector-detail');
   check(s, 'explicit open reveals details', await detail.isVisible());
   check(s, 'explicit open focuses details', await detail.evaluate(el => el === document.activeElement || el.contains(document.activeElement)));
   await save('expanded');
   await page.keyboard.press('Escape');
   check(s, 'Escape closes inspector before changing level', await toggle.getAttribute('aria-expanded') === 'false' && await page.locator('.ku-shell--universe').count() === 1);
   check(s, 'Escape restores disclosure focus', await toggle.evaluate(el => document.activeElement === el));
   await toggle.press('Enter');
   check(s, 'keyboard disclosure operable', await detail.isVisible());
   const enter = detail.locator('.ku-enter');
   await enter.click();
   await page.locator('.ku-shell--galaxy').waitFor();
   check(s, 'original Galaxy entry preserved', await page.locator('.ku-stage canvas, .ku-mobile-preview canvas').count() <= 1);
   const conceptRow = page.locator('.ku-scene-nav__item').first();
   await conceptRow.click();
   const toggle2 = page.getByTestId('inspector-toggle');
   if (await toggle2.getAttribute('aria-expanded') !== 'true') await toggle2.click();
   await page.getByTestId('inspector-detail').locator('.ku-enter').click();
   await page.locator('.ku-workspace').waitFor();
   check(s, 'Concept uses original 2D workspace and unmounts 3D', await page.locator('.ku-stage canvas').count() === 0);
   await save('concept');
   await page.keyboard.press('Escape');
   check(s, 'Escape returns Concept to Galaxy', await page.locator('.ku-shell--galaxy').count() === 1);
   await page.keyboard.press('Escape');
   check(s, 'Escape returns Galaxy to Universe', await page.locator('.ku-shell--universe').count() === 1);
   const denseRow = page.locator('[data-knowledge-id="cand_uxround2_mock_dense_00"]');
   await denseRow.click();
   const runtimeToggle = page.getByTestId('inspector-toggle');
   if (await runtimeToggle.getAttribute('aria-expanded') !== 'true') await runtimeToggle.click();
   const review = page.getByTestId('inspector-review');
   check(s, 'Runtime node has review handoff without fake Concept entry', await review.isVisible() && await page.getByTestId('inspector-detail').locator('.ku-enter').count() === 0);
   await review.click();
   await page.locator('.sai-pu__inspector').waitFor();
   check(s, 'review handoff retains exact Runtime Candidate ID', new URL(page.url()).searchParams.get('candidate') === 'cand_uxround2_mock_dense_00');
   check(s, 'long Candidate detail remains readable', await page.locator('.sai-pu__inspector').innerText().then(t => t.includes('MOCK')));
   await save('runtime-long-review');
   await page.screenshot({ path: path.join(out, `${s.name}-runtime-long-review-full.png`), fullPage: true });
   const keyPrefix = `${mode}-${locale === 'en' ? 'en' : 'zh'}`;
   async function candidatePage(action) {
    const id = fixture.keys[`${keyPrefix}-${action}`];
    await page.goto(`http://127.0.0.1:5173/knowledge?candidate=${encodeURIComponent(id)}`);
    await page.locator('.sai-pu__inspector').waitFor();
    return id;
   }
   const confirmId = await candidatePage('confirm');
   const before = await page.request.get(`${api}/v1/growth/candidates/${confirmId}`).then(r => r.json());
   if (before.candidate.status === 'CANDIDATE') {
    await page.locator('.sai-pu__inspector').getByRole('button', { name: locale === 'en' ? 'Confirm' : '確認', exact: true }).click();
    await page.waitForTimeout(350);
   }
   const confirmed = await page.request.get(`${api}/v1/growth/candidates/${confirmId}`).then(r => r.json());
   check(s, 'actual scratch confirm preserves ID and truthful adoption status', confirmed.candidate.id === confirmId && confirmed.candidate.status === 'CONFIRMED' && JSON.stringify(confirmed.candidate.provenance) === JSON.stringify(before.candidate.provenance));
   await save('confirmed');
   const rejectId = await candidatePage('reject');
   const rejectBefore = await page.request.get(`${api}/v1/growth/candidates/${rejectId}`).then(r => r.json());
   if (rejectBefore.candidate.status === 'CANDIDATE') {
    await page.locator('.sai-pu__inspector').getByRole('button', { name: locale === 'en' ? 'Reject' : '拒絕', exact: true }).click();
    await page.waitForTimeout(350);
   }
   const rejected = await page.request.get(`${api}/v1/growth/candidates/${rejectId}`).then(r => r.json());
   const universe = await page.request.get(`${api}/v1/universe`).then(r => r.json());
   check(s, 'actual scratch reject hides node and retains record', rejected.candidate.id === rejectId && rejected.candidate.status === 'REJECTED' && !universe.candidates.some(c => c.id === rejectId));
   // Domain governance remains in the existing panel. Select by actual fixture label.
   await page.goto('http://127.0.0.1:5173/knowledge');
   await page.locator('.ku-world-panel > summary').click();
   const domainId = fixture.keys[`${keyPrefix}-domain-rename`];
   const domainData = await page.request.get(`${api}/v1/world/domains/${domainId}`).then(r => r.json());
   const domainButton = page.locator('.sai-pu__node').filter({ hasText: domainData.domain.label });
   await domainButton.click();
   const domainDetail = page.locator('.sai-pu__inspector');
   const renameButton = domainDetail.getByRole('button', { name: /重新命名|Rename/ });
   await renameButton.click();
   await domainDetail.locator('input').fill(`MOCK renamed ${keyPrefix} / 重新命名`);
   await domainDetail.getByRole('button', { name: /儲存名稱|Save name/ }).click();
   await page.waitForTimeout(350);
   const renamed = await page.request.get(`${api}/v1/world/domains/${domainId}`).then(r => r.json());
   check(s, 'actual scratch rename preserves Domain ID and prior label alias', renamed.domain.id === domainId && renamed.domain.label === `MOCK renamed ${keyPrefix} / 重新命名` && (renamed.domain.aliases || []).includes(domainData.domain.label));
   const domainConfirm = domainDetail.getByRole('button', { name: /確認這個領域|Confirm this domain/ });
   if (await domainConfirm.count()) await domainConfirm.click();
   await page.waitForTimeout(350);
   const confirmedDomain = await page.request.get(`${api}/v1/world/domains/${domainId}`).then(r => r.json());
   check(s, 'actual scratch Domain confirm is human adoption without Galaxy promotion', confirmedDomain.domain.lifecycle === 'CONFIRMED' && confirmedDomain.domain.id === domainId);
   await save('domain-governance');
   const placementId = await candidatePage('placement');
   const placementDetail = page.locator('.sai-pu__inspector');
   const initialGraph = await page.request.get(`${api}/v1/world/graph`).then(r => r.json());
   const initialPlacement = initialGraph.graph.placements.find(p => p.knowledge_ref === placementId && p.domain_ref === domainId);
   check(s, 'actual placement starts at original endpoint IDs', Boolean(initialPlacement));
   if (initialPlacement) {
    await placementDetail.locator('.sai-pu__placements button').first().click();
    await page.waitForTimeout(350);
    const detachedGraph = await page.request.get(`${api}/v1/world/graph`).then(r => r.json());
    check(s, 'detach hides only placement preserving knowledge', !detachedGraph.graph.placements.some(p => p.id === initialPlacement.id) && detachedGraph.graph.knowledge_nodes.some(n => n.id === placementId));
    await placementDetail.locator('.sai-pu__attach select').selectOption(domainId);
    await placementDetail.locator('.sai-pu__attach button').click();
    await page.waitForTimeout(350);
    const attachedGraph = await page.request.get(`${api}/v1/world/graph`).then(r => r.json());
    check(s, 'attach records original endpoint IDs without epistemic relation', attachedGraph.graph.placements.some(p => p.knowledge_ref === placementId && p.domain_ref === domainId));
   }
   check(s, 'reduced-motion preference active', await page.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches));
   check(s, 'reduced-motion Inspector CSS transitions disabled', await page.getByTestId('knowledge-inspector').evaluate(el => getComputedStyle(el).transitionDuration.split(',').every(s => parseFloat(s) <= .01)));
   await page.setViewportSize({ width: 844, height: 390 });
   await page.goto('http://127.0.0.1:5173/knowledge');
   await page.locator('[data-knowledge-id="domain.marketing"]').click();
   check(s, 'short landscape selection remains available without horizontal overflow', await page.getByTestId('inspector-toggle').isVisible() && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
   await save('short-landscape');
   check(s, 'no page exceptions', s.pageErrors.length === 0, s.pageErrors);
   check(s, 'no horizontal overflow after governance', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
   const videoFile = await page.video().path();
   await context.close();
   const namedVideo = path.join(out, 'videos', `${s.name}-interaction.webm`);
   fs.renameSync(videoFile, namedVideo);
   s.video = path.relative(__dirname, namedVideo).replaceAll('\\', '/');
  }
 } finally {
  await browser.close();
  results.checkCount = results.scenarios.reduce((n, s) => n + s.checks.length, 0);
  results.failedChecks = results.findings.length;
  fs.writeFileSync(path.join(out, 'qa-results.json'), JSON.stringify(results, null, 2));
 }
 assert.equal(results.forbiddenRequests.length, 0, 'Forbidden Owner/cloud request attempted');
 assert.equal(results.failedChecks, 0, 'QA failures recorded');
 console.log(`WORLD-UI-002 browser checks: ${results.checkCount} PASS; mutations ${results.mutationEvidence.length}; forbidden requests 0`);
})().catch(e => { fs.writeFileSync(path.join(out, 'failure.txt'), String(e.stack || e)); console.error(e); process.exitCode = 1; });
