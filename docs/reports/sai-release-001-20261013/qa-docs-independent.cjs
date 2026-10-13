const fs=require('node:fs'),path=require('node:path');
const {chromium}=require('C:/Users/Wade_TPE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const {fixtureState,install,markMock}=require('./browser-fixture-docs-independent.cjs');
const bundle=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../../ui/src/generated/docs.bundle.json'),'utf8'));
const folder=process.argv[2]||'007-inspect',out=path.join(__dirname,'evidence',folder);fs.mkdirSync(out,{recursive:true});
const result={task:'SAI-UX-008-VERIFY-001',kind:'Actual Edge scripted browser tasks; not user research; API MOCK; documents from original local bundle; mobile emulation',pass:false,scenarios:[]};
const check=(s,label,pass,evidence)=>{s.checks.push({label,pass:!!pass,...(evidence?{evidence}: {})});if(!pass)throw Error(label);};
const go=async(page,url)=>{await page.goto('http://127.0.0.1:5175'+url);await page.locator('[data-testid="docs-surface"]').waitFor();};
const record=process.argv.includes('--record');
const snap=async(page,name)=>{await markMock(page);await page.screenshot({path:path.join(out,name+'.png')});if(record)await page.waitForTimeout(700);};
async function routeCheck(page,url,selector){await go(page,url);await page.locator(selector).waitFor();}
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});try{
for(const locale of ['zh-TW','en'])for(const mode of ['desktop','mobile']){
 const s={name:mode+'-'+locale,checks:[],exceptions:[],requests:[]};result.scenarios.push(s);
 const viewport=mode==='desktop'?{width:1440,height:1000}:{width:390,height:844};
 const context=await browser.newContext({viewport,locale,hasTouch:mode==='mobile',isMobile:mode==='mobile',reducedMotion:'reduce',...(record?{recordVideo:{dir:path.join(out,'videos'),size:viewport}}:{})});
 await context.addInitScript(l=>localStorage.setItem('sai.ui.locale',l),locale);const st=fixtureState();await install(context,st);const page=await context.newPage();page.on('pageerror',e=>s.exceptions.push(e.message));
 try{
  const start=Date.now();await go(page,'/docs');await page.getByTestId('docs-landing').waitFor();
  check(s,'Task1 scripted primary Handbook entry found in under30s',Date.now()-start<30000,{milliseconds:Date.now()-start});
  check(s,'Four primary reading areas, no nine equal tabs',await page.locator('.docs-reading__areas > a,.docs-reading__areas > details').count()===4);
  check(s,'Source appendix collapsed on first visit',!(await page.locator('.docs-reading__appendix').evaluate(e=>e.open)));
  const effective=await page.getByTestId('docs-surface').evaluate(e=>{const c=getComputedStyle(e);return {ground:c.getPropertyValue('--sai-bg').trim(),text:c.getPropertyValue('--sai-text').trim(),font:c.fontFamily,muted:c.getPropertyValue('--sai-muted').trim()};});
  check(s,'Exact incumbent Home/006 effective tokens',effective.ground==='#0b0d12'&&effective.text==='#eeede9'&&effective.muted==='#9496a6'&&effective.font.includes('Inter'),effective);
  const frame=await page.getByTestId('docs-surface').evaluate(e=>({background:getComputedStyle(e).backgroundColor,direction:getComputedStyle(e).flexDirection,topbar:document.querySelector('.sai-home__topbar').getBoundingClientRect().top}));check(s,'Actual frame uses Home ground and row/rail geometry',frame.background==='rgb(11, 13, 18)'&&frame.direction==='row'&&frame.topbar<2,frame);
  check(s,'No horizontal page overflow',await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await snap(page,s.name+'-landing');
  await go(page,'/docs?layout=reference');await page.getByTestId('docs-landing').waitFor();check(s,'Second same-brand working layout',await page.getByTestId('docs-landing').getAttribute('data-layout')==='reference');await snap(page,s.name+'-reference');
  await go(page,'/docs');await page.locator('.docs-reading__start').click();await page.getByTestId('handbook-article').waitFor();
  check(s,'Task1 real entry reaches original What-is-Sai route',new URL(page.url()).pathname==='/docs/handbook/what-is-sai');
  check(s,'Original document language explicitly distinguished',await page.locator('.reader-provenance').innerText().then(t=>t.includes('zh-TW')));
  await page.locator('.reader-provenance summary').click();const original=await page.locator('.reader-provenance pre').textContent();check(s,'Handbook exact original Markdown retained',original===bundle.handbook.pages['what-is-sai'].body,{characters:original.length});await page.locator('.reader-provenance summary').click();
  await page.locator('.handbook-mermaid__svg svg').first().waitFor();check(s,'Task4 actual Mermaid SVG rendered from original source',await page.locator('.handbook-mermaid__svg svg').count()>0);
  await snap(page,s.name+'-handbook');
  const table=page.locator('.reader-table').first();await table.scrollIntoViewIfNeeded();await table.focus();const before=await table.evaluate(e=>e.scrollLeft);await table.press('ArrowRight');
  if(mode==='mobile'){await page.waitForFunction(()=>document.querySelector('.reader-table').scrollLeft>0);check(s,'Task4 mobile table reachable by horizontal keyboard scroll',await table.evaluate(e=>e.scrollLeft)>before);}
  check(s,'Task4 table overflow confined to wrapper',await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await snap(page,s.name+'-table');
  await go(page,'/docs/handbook/what-is-sai');
  const chapter=page.locator('.reader-controls > details').first().locator('summary');await chapter.focus();await chapter.press('Enter');await page.locator('.reader-index a[href="/docs/handbook/core-charter"]').click();await page.locator('[data-source-path="01-vision/core-charter.md"]').waitFor();
  check(s,'Task2 chapter reached with menu plus one link',new URL(page.url()).pathname.endsWith('/core-charter'));
  await page.locator('.reader-provenance summary').click();check(s,'Task2 full charter body retained',await page.locator('.reader-provenance pre').textContent()===bundle.handbook.pages['core-charter'].body);await page.locator('.reader-provenance summary').click();
  const sc=page.locator('[data-sai-scroll]');await sc.evaluate(e=>e.scrollTop=950);await page.waitForFunction(()=>document.querySelector('[data-sai-scroll]').scrollTop>=900);const stored=await sc.evaluate(e=>e.scrollTop);
  await page.locator('.sai-home__rail a[href="/docs"]').click();await page.getByTestId('docs-landing').waitFor();await page.goBack();await page.locator('[data-source-path="01-vision/core-charter.md"]').waitFor();
  await page.waitForFunction(top=>Math.abs(document.querySelector('[data-sai-scroll]').scrollTop-top)<6,stored);
  check(s,'Task5 Back restores long reading position',Math.abs(await sc.evaluate(e=>e.scrollTop)-stored)<6,{stored,restored:await sc.evaluate(e=>e.scrollTop)});
  await page.reload();await page.locator('[data-source-path="01-vision/core-charter.md"]').waitFor();await page.waitForFunction(top=>Math.abs(document.querySelector('[data-sai-scroll]').scrollTop-top)<6,stored);check(s,'Task5 refresh restores long reading position',Math.abs(await sc.evaluate(e=>e.scrollTop)-stored)<6);
  await page.goForward();await page.getByTestId('docs-landing').waitFor();check(s,'Task5 Forward returns correct route',new URL(page.url()).pathname==='/docs');
  for(const [route,key,file] of [['spec','spec','SPEC.yaml'],['decisions','decisions','DECISIONS.json'],['state','state','CURRENT_STATE.json'],['development','log','LOG.jsonl']]){
   await go(page,'/docs');await page.locator('.docs-reading__sources summary').click();await page.locator(`.docs-reading__source-menu a[href="/docs/${route}?source=1"]`).click();await page.locator('.docs-reading__raw pre').waitFor();
   const raw=JSON.parse(await page.locator('.docs-reading__raw pre').textContent());check(s,`Task3 complete ${file} within menu+link`,JSON.stringify(raw)===JSON.stringify(bundle[key]));
   check(s,`${file} states snapshot rather than live`,await page.locator('.docs-reading__raw').innerText().then(t=>locale==='en'?t.includes('not live telemetry'):t.includes('非即時遙測')));
   check(s,`${file} raw block keyboard reachable`,await page.locator('.docs-reading__raw pre').getAttribute('tabindex')==='0');
   if(route==='spec')await snap(page,s.name+'-source');
  }
  await go(page,'/docs/handbook/what-is-sai');const inChapter=page.locator('.reader-controls > details').nth(1);await inChapter.locator('summary').click();const link=inChapter.locator('a').first();const hash=await link.getAttribute('href');await link.click();await page.waitForFunction(()=>!!location.hash);check(s,'Task2 stable section URL anchor',page.url().includes('#')&&!!hash);await page.reload();await page.getByTestId('handbook-article').waitFor();check(s,'Task2 section anchor retained after refresh',new URL(page.url()).hash.length>1);
  await go(page,'/docs/spec');const principle=page.locator('.docs-list button').nth(1);await principle.click();const label=await principle.innerText();await page.locator('.docs-reading__areas > a[href="/docs"]').click();await page.getByTestId('docs-landing').waitFor();await page.goBack();await page.locator('.docs-list button.is-active').waitFor();check(s,'Task5 original detail selection retained',await page.locator('.docs-list button.is-active').innerText()===label);
  for(const [route,selector] of [['handbook','.handbook'],['architecture','.docs-view'],['spec','.docs-view'],['development','.docs-view'],['learning','.docs-view'],['decisions','.docs-view'],['state','.docs-view'],['packages','.docs-view']]){
   await routeCheck(page,'/docs/'+route,selector);check(s,`Existing /docs/${route} route retained`,await page.locator(selector).count()>0);
  }
  await go(page,'/docs?view=system');check(s,'Original full system overview retained',await page.locator('.docs-view').innerText().then(t=>t.includes('identity')));
  await go(page,'/docs');await page.keyboard.press('Tab');await page.locator('.docs-reading__start').focus();check(s,'Keyboard focus visible on primary entry',await page.locator('.docs-reading__start').evaluate(e=>getComputedStyle(e).outlineStyle!=='none'));
  check(s,'Reduced motion no forced animation',await page.locator('.docs-reading__start').evaluate(e=>getComputedStyle(e).transitionDuration.split(',').every(x=>parseFloat(x)===0)));
  check(s,'No page exceptions',s.exceptions.length===0,s.exceptions);
 }catch(e){s.failure=e.message;fs.writeFileSync(path.join(out,s.name+'-failure.txt'),String(e.stack));await snap(page,s.name+'-failure').catch(()=>{});}
 finally{s.requests=st.requests;await context.close();if(record){const raw=await page.video().path();s.video='videos/'+s.name+'.webm';fs.renameSync(raw,path.join(out,s.video));}}
}
result.checkCount=result.scenarios.reduce((n,s)=>n+s.checks.length,0);result.failedChecks=result.scenarios.flatMap(s=>s.checks).filter(c=>!c.pass).length;result.pass=result.scenarios.length===4&&result.scenarios.every(s=>!s.failure&&s.checks.every(c=>c.pass));
}finally{await browser.close();fs.writeFileSync(path.join(out,'qa-results.json'),JSON.stringify(result,null,2));console.log(JSON.stringify({pass:result.pass,checks:result.checkCount,failures:result.scenarios.filter(s=>s.failure).map(s=>({name:s.name,failure:s.failure}))}));if(!result.pass)process.exitCode=1;}})().catch(e=>{console.error(e);process.exitCode=1});

