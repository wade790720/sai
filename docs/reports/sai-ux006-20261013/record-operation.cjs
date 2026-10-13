const fs=require('node:fs'),path=require('node:path');const {chromium}=require('C:/Users/Wade_TPE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out=path.join(__dirname,'evidence',process.argv[2]||'operation');fs.mkdirSync(out,{recursive:true});
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});const result={label:'Actual complete recorded 3D pointer/touch operations; explicit MOCK; Runtime/external blocked',scenarios:[]};try{
for(const mode of ['desktop','mobile']){
 const viewport=mode==='desktop'?{width:1440,height:1000}:{width:390,height:844},locale=mode==='desktop'?'zh-TW':'en';
 const context=await browser.newContext({viewport,locale,isMobile:mode==='mobile',hasTouch:mode==='mobile',recordVideo:{dir:path.join(out,'raw'),size:viewport}});
 await context.addInitScript(l=>localStorage.setItem('sai.ui.locale',l),locale);await context.route('**/*',r=>{const u=new URL(r.request().url());return u.hostname==='127.0.0.1'&&u.port==='5173'?r.continue():r.abort()});const page=await context.newPage(),s={mode,locale,steps:[]};result.scenarios.push(s);
 await page.goto('http://127.0.0.1:5173/knowledge?network=mock');const canvas=page.locator('.ks-stage canvas');await canvas.waitFor();
 const settle=()=>page.waitForFunction(()=>{const c=document.querySelector('.ks-stage canvas'),v=c?.dataset.camera;if(!v)return false;const now=performance.now();if(window.__qaCamera!==v){window.__qaCamera=v;window.__qaStable=now;return false}return now-window.__qaStable>220});
 const step=async(name,before)=>{await settle();const camera=await canvas.getAttribute('data-camera');s.steps.push({name,camera,changed:before===undefined?undefined:camera!==before});if(before!==undefined&&camera===before)throw new Error(name+' did not move camera');await page.waitForTimeout(850)};
 await step('initial');s.webgl=await canvas.evaluate(el=>{const g=el.getContext('webgl2');return{version:g.getParameter(g.VERSION),drawingBuffer:[g.drawingBufferWidth,g.drawingBufferHeight]}});
 const b=await canvas.boundingBox(),point=JSON.parse(await canvas.getAttribute('data-nodes')).find(n=>n.id==='mock.ui006.0');
 if(mode==='desktop')await page.mouse.click(b.x+point.x,b.y+point.y);else await page.touchscreen.tap(b.x+point.x,b.y+point.y);await page.getByTestId('sphere-selection').waitFor();await step('select-real-sphere');
 if(mode==='desktop'){
  let before=await canvas.getAttribute('data-camera');await page.mouse.move(b.x+b.width*.4,b.y+b.height*.72);await page.mouse.down();await page.mouse.move(b.x+b.width*.66,b.y+b.height*.64,{steps:30});await page.mouse.up();await step('drag-orbit',before);
  before=await canvas.getAttribute('data-camera');await page.mouse.move(b.x+b.width*.45,b.y+b.height*.7);await page.mouse.wheel(0,-260);await step('wheel-zoom',before);
  before=await canvas.getAttribute('data-camera');await page.mouse.move(b.x+b.width*.32,b.y+b.height*.65);await page.mouse.down({button:'right'});await page.mouse.move(b.x+b.width*.4,b.y+b.height*.62,{steps:18});await page.mouse.up({button:'right'});await step('right-drag-pan',before);
 }else{
  const cdp=await context.newCDPSession(page);let before=await canvas.getAttribute('data-camera');
  const x=b.x+b.width*.25,y=b.y+b.height*.43;await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x,y}]});for(let i=1;i<=18;i++)await cdp.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:x+i*5,y:y-i*1.2}]});await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});await step('actual-finger-orbit',before);
  before=await canvas.getAttribute('data-camera');const cx=b.x+b.width*.5,cy=b.y+b.height*.56;await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:cx-28,y:cy,id:1},{x:cx+28,y:cy,id:2}]});for(let i=1;i<=12;i++)await cdp.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:cx-28-i*3,y:cy,id:1},{x:cx+28+i*3,y:cy,id:2}]});await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});await step('actual-two-finger-pinch-zoom',before);
 }
 await page.getByTestId('sphere-focus').click();await step('local-focus');await page.getByTestId('sphere-clear').click();await step('return-from-selection');await page.getByTestId('sphere-camera-reset').click();await step('reset-overview');
 await page.screenshot({path:path.join(out,`${mode}-${locale}-returned.png`)});const video=page.video();await context.close();s.raw=await video.path();fs.copyFileSync(s.raw,path.join(out,`${mode}-${locale}-complete.webm`));
}
}finally{await browser.close();fs.writeFileSync(path.join(out,'results.json'),JSON.stringify(result,null,2))}
})().catch(e=>{console.error(e);process.exitCode=1});
