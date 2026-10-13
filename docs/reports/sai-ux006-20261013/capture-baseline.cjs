const fs=require('node:fs'),path=require('node:path');
const {chromium}=require('C:/Users/Wade_TPE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out=path.join(__dirname,'evidence','before');fs.mkdirSync(out,{recursive:true});
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});const results=[];try{
for(const locale of ['en','zh-TW'])for(const mode of ['desktop','mobile']){
 const viewport=mode==='desktop'?{width:1440,height:1000}:{width:390,height:844};
 const context=await browser.newContext({viewport,locale,isMobile:mode==='mobile',hasTouch:mode==='mobile',reducedMotion:'reduce'});
 await context.addInitScript(l=>{localStorage.setItem('sai.ui.locale',l);localStorage.setItem('sai.knowledge.worldPanel','closed')},locale);
 await context.route('**/*',r=>{const u=new URL(r.request().url());return u.hostname==='127.0.0.1'&&u.port==='5173'?r.continue():r.abort()});
 const page=await context.newPage();
 for(const [name,url,selector]of [['home','/','.sai-home'],['knowledge','/knowledge','.ku-shell']]){
  await page.goto('http://127.0.0.1:5173'+url);await page.locator(selector).waitFor();
  await page.screenshot({path:path.join(out,`${mode}-${locale}-${name}.png`)});
  results.push({name:`${mode}-${locale}-${name}`,viewport,body:await page.locator(selector).innerText()});
 }
 await context.close();
}
}finally{await browser.close();fs.writeFileSync(path.join(out,'result.json'),JSON.stringify({label:'Actual incumbent Home/Knowledge; curated examples; all Runtime/network blocked',results},null,2))}
})().catch(e=>{console.error(e);process.exitCode=1});
