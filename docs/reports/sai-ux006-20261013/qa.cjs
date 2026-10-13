const fs=require('node:fs'),path=require('node:path');
const {chromium}=require('C:/Users/Wade_TPE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out=path.join(__dirname,'evidence',process.argv[2]||'inspect');fs.mkdirSync(out,{recursive:true});
const result={stage:'SAI-UX-006',mode:'Explicit MOCK visual network and existing curated scene; all Runtime/external traffic blocked',browser:'Edge Chromium; desktop and mobile touch emulation; not physical hardware',scenarios:[],requests:[],findings:[]};
function check(s,label,pass,evidence){s.checks.push({label,pass:!!pass,evidence});if(!pass)result.findings.push({scenario:s.name,label,evidence})}
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});try{
 for(const locale of process.argv.includes('--fallback-only')?[]:['en','zh-TW'])for(const mode of ['desktop','mobile']){
  const viewport=mode==='desktop'?{width:1440,height:1000}:{width:390,height:844};
  const context=await browser.newContext({viewport,locale,isMobile:mode==='mobile',hasTouch:mode==='mobile',reducedMotion:'no-preference',recordVideo:{dir:path.join(out,'videos'),size:viewport}});
  await context.addInitScript(l=>{localStorage.setItem('sai.ui.locale',l);localStorage.setItem('sai.knowledge.worldPanel','closed')},locale);
  await context.route('**/*',r=>{const u=new URL(r.request().url());if(u.hostname==='127.0.0.1'&&u.port==='5173')return r.continue();if(u.port==='8787'||/groq|qwen|anthropic|openai|dashscope/.test(u.hostname))result.requests.push({url:u.href,blocked:true});return r.abort()});
  const page=await context.newPage(),s={name:`${mode}-${locale}`,checks:[],errors:[]};result.scenarios.push(s);
  page.on('pageerror',e=>s.errors.push(String(e)));
  const settle=()=>page.waitForFunction(()=>{const c=document.querySelector('.ks-stage canvas'),v=c?.dataset.camera;if(!v)return false;const now=performance.now();if(window.__qaCamera!==v){window.__qaCamera=v;window.__qaStable=now;return false}return now-window.__qaStable>220});
  const save=async name=>{if(await page.getByTestId('sphere-network').count()&&await page.locator('.ks-stage canvas').count())await settle();return page.screenshot({path:path.join(out,`${s.name}-${name}.png`)})},tap=loc=>mode==='mobile'?loc.tap():loc.click();
  await page.goto('http://127.0.0.1:5173/');await page.locator('.sai-presence__canvas canvas').waitFor();await save('home');
  const home=await page.locator('.sai-home').evaluate(el=>{const c=getComputedStyle(el);return{bg:c.getPropertyValue('--sai-bg'),text:c.getPropertyValue('--sai-text'),font:c.fontFamily,muted:c.getPropertyValue('--sai-muted')}});
  check(s,'Home retains one Core canvas',await page.locator('.sai-presence__canvas canvas').count()===1);
  await page.goto('http://127.0.0.1:5173/knowledge?network=mock');const root=page.getByTestId('sphere-network');await root.waitFor();
  const canvas=page.getByTestId('sphere-stage').locator('canvas');await canvas.waitFor();await page.waitForFunction(()=>document.querySelector('.ks-stage canvas')?.dataset.spheres==='18');
  check(s,'Explicit MOCK dataset and concentrated initial choice',await root.getAttribute('data-mode')==='MOCK'&&await root.getAttribute('data-composition')==='compact'&&(await root.innerText()).includes('MOCK'));
  check(s,'Real Three sphere canvas, no React Flow main view',await canvas.count()===1&&await page.locator('.react-flow').count()===0);
  check(s,'No permanent inspector/Enter sidebar',await page.locator('.ku-rail').count()===0&&await page.getByTestId('knowledge-inspector').count()===0);
  check(s,'Mobile 3D is visible by default',await canvas.isVisible());
  const brand=await root.evaluate(el=>{const c=getComputedStyle(el);return{bg:c.getPropertyValue('--sai-bg'),text:c.getPropertyValue('--sai-text'),font:c.fontFamily,muted:c.getPropertyValue('--sai-muted')}});
  check(s,'Exact effective Home ground/type/text/secondary tokens',JSON.stringify(home)===JSON.stringify(brand),{home,brand});
  check(s,'No horizontal overflow',await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await save('compact');
  const reserve=await page.evaluate(()=>{const c=document.querySelector('.ks-stage canvas').getBoundingClientRect(),intro=document.querySelector('.ks-intro').getBoundingClientRect(),browse=document.querySelector('.ks-browse').getBoundingClientRect(),controls=document.querySelector('.ks-controls').getBoundingClientRect();return {clear:c.top>=Math.max(intro.bottom,browse.bottom)&&c.bottom<=controls.top,canvas:[c.top,c.bottom],introBottom:intro.bottom,browseBottom:browse.bottom,controlsTop:controls.top}});
  check(s,'Reviewer fix: reserved field avoids heading/browse/controls',reserve.clear,reserve);
  check(s,'Reviewer fix: root MOCK has no eyebrow',await page.locator('.ks-location').count()===0);
  const b=await canvas.boundingBox(),coords=JSON.parse(await canvas.getAttribute('data-nodes')),point=coords.find(n=>n.id==='mock.ui006.0');
  if(mode==='mobile')await page.touchscreen.tap(b.x+point.x,b.y+point.y);else await page.mouse.click(b.x+point.x,b.y+point.y);
  await page.getByTestId('sphere-selection').waitFor();check(s,'Actual sphere pointer/touch selects without leaving scene',await page.getByTestId('sphere-selection').getAttribute('data-node-id')==='mock.ui006.0'&&page.url().includes('network=mock'));
  await save('selected');
  const before=await canvas.getAttribute('data-camera');
  if(mode==='desktop'){
   await page.mouse.move(b.x+b.width*.5,b.y+b.height*.72);await page.mouse.down();await page.mouse.move(b.x+b.width*.7,b.y+b.height*.64,{steps:18});await page.mouse.up();
   await page.waitForFunction(v=>document.querySelector('.ks-stage canvas').dataset.camera!==v,before);
   check(s,'Actual pointer drag orbits 3D camera',await canvas.getAttribute('data-camera')!==before);
   const orbit=await canvas.getAttribute('data-camera');await page.mouse.move(b.x+b.width*.5,b.y+b.height*.6);await page.mouse.wheel(0,-220);
   await page.waitForFunction(v=>document.querySelector('.ks-stage canvas').dataset.camera!==v,orbit);check(s,'Actual mouse wheel zoom changes camera',await canvas.getAttribute('data-camera')!==orbit);
  }else{
   await tap(page.getByTestId('sphere-camera-left'));await page.waitForFunction(v=>document.querySelector('.ks-stage canvas').dataset.camera!==v,before);check(s,'Touch orbit control moves real 3D camera',await canvas.getAttribute('data-camera')!==before);
  }
  await save('orbit');await tap(page.getByTestId('sphere-focus'));await save('focus');
  check(s,'Local focus retains selected ID and scene route',await page.getByTestId('sphere-selection').getAttribute('data-node-id')==='mock.ui006.0'&&page.url().includes('network=mock'));
  await tap(page.getByTestId('sphere-clear'));check(s,'Close selection returns visible canvas focus',await page.getByTestId('sphere-selection').count()===0&&await page.getByTestId('sphere-stage').evaluate(el=>document.activeElement===el));
  await page.getByTestId('sphere-stage').press('ArrowRight');await page.getByTestId('sphere-stage').press('+');check(s,'Keyboard camera controls keep focus',await page.getByTestId('sphere-stage').evaluate(el=>document.activeElement===el));
  await tap(page.getByTestId('sphere-list-toggle'));const node=page.locator('[data-testid="sphere-select"][data-node-id="mock.ui006.1"]');await node.focus();await node.press('Enter');
  check(s,'DOM keyboard node selection matches actual identity',await page.getByTestId('sphere-selection').getAttribute('data-node-id')==='mock.ui006.1');
  check(s,'Keyboard selection dismisses picker and focuses exact card',await page.locator('.ks-node-picker').count()===0&&await page.getByTestId('sphere-clear').evaluate(el=>document.activeElement===el));
  await page.getByTestId('sphere-clear').press('Escape');check(s,'Keyboard selection Escape returns spatial focus',await page.getByTestId('sphere-selection').count()===0&&await page.getByTestId('sphere-stage').evaluate(el=>document.activeElement===el));
  await tap(page.getByTestId('sphere-options'));await tap(page.getByTestId('sphere-constellation'));await tap(page.getByTestId('sphere-options'));await save('constellation');
  check(s,'Second real 3D composition available',await root.getAttribute('data-composition')==='constellation'&&await canvas.count()===1);
  await tap(page.getByTestId('sphere-options'));await tap(page.getByTestId('sphere-compact'));await page.getByTestId('sphere-dense').check();await tap(page.getByTestId('sphere-options'));
  await page.waitForFunction(()=>document.querySelector('.ks-stage canvas')?.dataset.spheres==='90');check(s,'Dense MOCK has90 spheres and restrained labels',await page.locator('.ks-node-label').count()<=3);await save('dense');
  await page.emulateMedia({reducedMotion:'reduce'});await tap(page.getByTestId('sphere-camera-reset'));await tap(page.getByTestId('sphere-list-toggle'));await page.locator('[data-testid="sphere-select"]').first().click();await tap(page.getByTestId('sphere-focus'));await save('reduced');
  check(s,'Reduced motion disables CSS effects',await root.evaluate(el=>getComputedStyle(el).getPropertyValue('--sai-dur-fast').trim()==='1ms'));
  check(s,'Camera touch controls meet44px',await page.getByTestId('sphere-camera-left').evaluate(el=>el.getBoundingClientRect().height>=44&&el.getBoundingClientRect().width>=44));
  await page.goto('http://127.0.0.1:5173/knowledge');await page.getByTestId('sphere-network').waitFor();await tap(page.getByTestId('sphere-list-toggle'));await page.locator('[data-testid="sphere-select"][data-node-id="domain.marketing"]').click();await tap(page.getByTestId('sphere-detail'));
  check(s,'Original Universe to Galaxy semantics preserved',await page.getByTestId('sphere-network').count()===1&&await page.getByTestId('sphere-back').count()===1);await save('galaxy');
  await tap(page.getByTestId('sphere-list-toggle'));await page.locator('[data-testid="sphere-select"][data-node-id="concept.scarcity"]').click();await tap(page.getByTestId('sphere-detail'));
  await page.locator('.ku-workspace').waitFor();check(s,'Concept still original2D reader with no canvas',await page.locator('canvas').count()===0);await save('concept-retained');
  await page.goto('http://127.0.0.1:5173/knowledge?concept=concept.scarcity&explorer=demo');await page.getByTestId('relationship-explorer').waitFor();check(s,'005 source fixture remains recoverable',await page.getByTestId('relationship-explorer').getAttribute('data-mode')==='demo');
  check(s,'No browser page exceptions',s.errors.length===0,s.errors);
  await context.close();
 }
 // Actual WebGL-unavailable condition, not a cosmetic query flag.
 for(const locale of ['en','zh-TW']){
  const context=await browser.newContext({viewport:{width:390,height:844}});await context.addInitScript(l=>{localStorage.setItem('sai.ui.locale',l);const get=HTMLCanvasElement.prototype.getContext;HTMLCanvasElement.prototype.getContext=function(kind,...rest){return /webgl/.test(kind)?null:get.call(this,kind,...rest)}},locale);
  await context.route('**/*',r=>{const u=new URL(r.request().url());return u.hostname==='127.0.0.1'&&u.port==='5173'?r.continue():r.abort()});const page=await context.newPage();const s={name:`fallback-${locale}`,checks:[],errors:[]};result.scenarios.push(s);
  await page.goto('http://127.0.0.1:5173/knowledge?network=mock');await page.getByTestId('sphere-fallback').waitFor();await page.getByTestId('sphere-fallback').locator('button').click();await page.getByTestId('sphere-select').first().click();check(s,'Real WebGL-unavailable fallback retains selectable details',await page.getByTestId('sphere-selection').count()===1&&await page.locator('canvas').count()===0);
  check(s,'Reviewer fix: unavailable camera Focus is disabled',await page.getByTestId('sphere-focus').isDisabled());
  const recovery=await page.getByTestId('sphere-fallback').evaluate(el=>({font:getComputedStyle(el).fontFamily,left:el.getBoundingClientRect().left,right:el.getBoundingClientRect().right}));check(s,'Reviewer fix: cold fallback has Home font and20px inset',recovery.font.includes('Inter')&&recovery.left>=19&&recovery.right<=390-19,recovery);
  await page.getByTestId('sphere-detail').click();check(s,'Fallback Details remains operational',await page.getByTestId('sphere-detail-body').isVisible());await page.screenshot({path:path.join(out,`${s.name}.png`)});await context.close();
 }
}finally{await browser.close();result.checkCount=result.scenarios.reduce((n,s)=>n+s.checks.length,0);result.failedChecks=result.findings.length;fs.writeFileSync(path.join(out,'qa-results.json'),JSON.stringify(result,null,2));console.log(JSON.stringify({checks:result.checkCount,failed:result.failedChecks,findings:result.findings}));}
if(result.findings.length)process.exitCode=1;
})().catch(e=>{fs.writeFileSync(path.join(out,'failure.txt'),String(e.stack||e));console.error(e);process.exitCode=1});
