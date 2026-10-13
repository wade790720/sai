const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const routeState=(provider,model,health='UNKNOWN')=>({provider,model,health,last_success_at:null,last_failure_at:null,last_checked_at:null,last_latency_ms:null,last_error_code:null,last_error_category:null,last_provider_error_code:null,last_safe_error_message:null,cooldown_until:null});
function provider(id,label,configured,enabled,health){const model=id==='qwen'?'qwen-plus':id==='groq'?'openai/gpt-oss-120b':'claude-sonnet-4';return {id,label,kind:'cloud',configured,enabled,credential:{env:'MOCK_'+id.toUpperCase()+'_API_KEY',hint:configured?'···MOCK':null,docs_url:'https://example.invalid/MOCK'},model,model_source:'config',env_var:null,env_model:null,config_model:model,env_overridden:false,endpoint:'https://example.invalid/MOCK',known_models:[model,model+'-MOCK-alternative'],health,route:routeState(id,model,health),other_routes:[],usage_observed:[],usage_provider_reported:null,usage_tracked:null,usage_capability:'MOCK'};}
function fixtureState(){return {youtube:false,search:false,failSave:false,unavailable:false,delay:0,process:true,connection:true,requests:[],view:{active:null,next_route:{provider:'qwen',model:'qwen-plus'},fallback_order:['qwen','groq'],unavailable_routes:1,providers:[provider('qwen','Qwen · MOCK',true,true,'AVAILABLE'),provider('groq','Groq · MOCK',false,true,'NOT_CONFIGURED'),provider('anthropic','Claude · MOCK',true,false,'UNKNOWN')]}};}
function searchStatus(st){return {available:false,enabled:true,workspace_allowed:st.search,key_configured:false,reading_enabled:true,provider:'tavily',egress_host:'api.tavily.com',max_searches_per_run:3,budget_unit:'credits',cost_per_search:1,monthly_budget:25,spent_this_month:0,key_env:'MOCK_TAVILY_API_KEY'};}
async function install(context,st,allowedOrigins=['http://127.0.0.1:5175']){
 await context.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url()),p=u.pathname;
  if(p.startsWith('/v1/')||p.startsWith('/__sai/')){
   let body={};try{body=req.postDataJSON()||{}}catch{}
   st.requests.push({path:p,method:req.method(),fields:Object.keys(body)}); // Never log values or credentials.
   if(st.delay&&(req.method()==='POST'||st.unavailable))await sleep(st.delay);
   const reply=data=>route.fulfill({status:200,headers:{'access-control-allow-origin':'*'},contentType:'application/json',body:JSON.stringify(data)});
   if(req.method()==='OPTIONS')return route.fulfill({status:204,headers:{'access-control-allow-origin':'*','access-control-allow-headers':'Content-Type','access-control-allow-methods':'GET,POST,OPTIONS'}});
   if(st.unavailable&&!p.startsWith('/__sai/'))return route.fulfill({status:503,contentType:'application/json',body:'{"error":"MOCK Runtime unavailable"}'});
   if(req.method()==='POST'&&st.failSave)return route.fulfill({status:503,contentType:'application/json',body:'{"error":"MOCK save refused; retry available"}'});
   if(p==='/v1/settings/read-now'){if(req.method()==='POST')st.youtube=body.youtube_model_transcript;return reply({youtube_model_transcript:st.youtube,source:'settings',active:st.youtube});}
   if(p==='/v1/settings/research-search'){if(req.method()==='POST')st.search=body.workspace_allowed;return reply(searchStatus(st));}
   if(p==='/v1/providers')return reply(st.view);
   if(p==='/v1/providers/keys')return reply({ok:true,providers:st.view.providers});
   if(p.endsWith('/models')){const card=st.view.providers.find(c=>p.includes('/'+c.id+'/'));return reply({provider:card.id,models:card.known_models,current_model:card.model,current_listed:true,source:'config',error:null});}
   if(p.endsWith('/settings')){const card=st.view.providers.find(c=>p.includes('/'+c.id+'/'));Object.assign(card,body);return reply({...st.view,check:null});}
   if(p.endsWith('/check'))return reply({...st.view,check:{ok:false,provider:'MOCK',model:'MOCK',latency_ms:null,error_code:'NETWORK_ERROR',message:'MOCK check failure'}});
   if(p==='/v1/status'){if(!st.connection)return route.abort();return reply({ok:true,state:'IDLE',runtime:'MOCK_BROWSER_FIXTURE'});}
   if(p==='/__sai/status')return reply({runtimeUp:st.process,port:8798,autostart:'MOCK_BROWSER_FIXTURE'});
   if(p==='/__sai/ensure'||p==='/__sai/restart'){st.process=true;return reply({ok:true,runtime:{detail:'MOCK process started; connection separately probed'}});}
   return route.abort(); // Unknown contracts are unavailable, never invented.
  }
  if(allowedOrigins.includes(u.origin))return route.continue();
  return route.abort();
 });
}
async function markMock(page){await page.evaluate(()=>{if(document.getElementById('premium-qa-label'))return;const label=document.createElement('div');label.id='premium-qa-label';label.textContent='MOCK · browser response fixtures · no Owner Runtime';label.style.cssText='position:fixed;bottom:2px;left:80px;z-index:1000;pointer-events:none;font:10px system-ui;color:#9496a6;background:#0b0d12;padding:2px 6px';document.body.append(label);});}
module.exports={fixtureState,install,markMock};

