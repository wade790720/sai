import { computeDomainMetrics, knowledgeStock, loadDepthEvents, recordDepthEvent, edgeStrength, terrainPeakHeight } from './starMetrics.ts'

/* Character diff of a and b as escaped HTML with <del>/<ins>. */
export function diff(a,b){const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));a=[...a];b=[...b];const n=a.length,m=b.length,dp=Array.from({length:n+1},()=>new Int16Array(m+1));
 for(let i=n-1;i>=0;i--)for(let j=m-1;j>=0;j--)dp[i][j]=a[i]===b[j]?dp[i+1][j+1]+1:Math.max(dp[i+1][j],dp[i][j+1]);
 const raw=[];let i=0,j=0;const push=(t,c)=>{const l=raw[raw.length-1];if(l&&l.t===t)l.s+=c;else raw.push({t,s:c})};
 while(i<n&&j<m){if(a[i]===b[j]){push('=',a[i]);i++;j++}else if(dp[i+1][j]>=dp[i][j+1])push('-',a[i++]);else push('+',b[j++])}
 while(i<n)push('-',a[i++]);while(j<m)push('+',b[j++]);
 const r=[];raw.forEach((s,k)=>{if(s.t==='='&&[...s.s].length<=1&&k>0&&k<raw.length-1)r.push({t:'-',s:s.s},{t:'+',s:s.s});else r.push(s)});
 const o=[];let del='',ins='';const fl=()=>{if(del)o.push({t:'-',s:del});if(ins)o.push({t:'+',s:ins});del=ins=''};
 for(const s of r){if(s.t==='='){fl();o.push(s)}else if(s.t==='-')del+=s.s;else ins+=s.s}fl();
 return o.map(s=>s.t==='='?esc(s.s):s.t==='-'?`<del>${esc(s.s)}</del>`:`<ins>${esc(s.s)}</ins>`).join('')}

export function storedTheme(){let t=null;try{t=localStorage.getItem('sai-theme')}catch{}return t||(matchMedia('(prefers-color-scheme: light)').matches?'light':'dark')}
export function startReplica(ROOT, ADAPT, TRAIL) {

const __ac=new AbortController();let __dead=false;
const __on=(t,ty,fn,o)=>t.addEventListener(ty,fn,Object.assign(typeof o==='boolean'?{capture:o}:(o||{}),{signal:__ac.signal}));
const __raf=f=>__dead?0:requestAnimationFrame(f);
const RID={};
const T=(k,v)=>ADAPT.text(k,v);
const __OWN={};
function __topicTuple(c,rid){if(c.kind==='refined')return ['rf_'+c.id,c.label,1,c.id,'',c.stale?T('map.stale'):''];
 const k='rc_'+c.id,key=__OWN[c.id]===rid?k:k+'~'+rid;return [key,c.label,c.n,'',c.id,c.alsoIn&&c.alsoIn.length?T('map.alsoIn',{names:c.alsoIn.join(T('map.nameSep'))}):'']}
function __count(v){return typeof v==='number'&&isFinite(v)?v:null}
const INSUFFICIENT_ORBIT_R=16;
function __metric(r){
 const confirmedConcepts=__count(r.confirmedConcepts),evidencedClaims=__count(r.evidencedClaims),uniqueSources=__count(r.uniqueSources),confirmedClaims=__count(r.confirmedClaims),candidateClaims=__count(r.candidateClaims);
 const known=confirmedConcepts!=null&&evidencedClaims!=null&&uniqueSources!=null;
 const claimsKnown=evidencedClaims!=null&&confirmedClaims!=null&&candidateClaims!=null;
 const disputed=__count(r.disputedClaims),unplaced=__count(r.unplacedClaims);
 return{id:r.id,confirmedConcepts:known?confirmedConcepts:0,evidencedClaims:known?evidencedClaims:0,uniqueSources:known?uniqueSources:0,stock:known?knowledgeStock({id:r.id,confirmedConcepts,evidencedClaims,uniqueSources}):null,mat:claimsKnown?terrainPeakHeight(evidencedClaims,confirmedClaims,candidateClaims):{peak:0,maturity:null,insufficient:true},disputed:disputed==null?0:disputed,unplaced:unplaced==null?0:unplaced,claimsMissing:!claimsKnown};
}
function __applyReal(DIST,mk){
 const rows=ADAPT.domains||[];
 const inputs=rows.map(__metric);
 const metrics=computeDomainMetrics(inputs,loadDepthEvents());
 /* Search, the timeline and old links open the plain rc_<id> key, so it goes to a drawn copy first: the home one, else the first. */for(const pick of [r=>r.concepts.filter(c=>c.home),r=>r.concepts.filter(c=>c.kind!=='refined'),r=>(r.more||[]).filter(c=>c.home),r=>r.more||[]])for(const r of rows)for(const c of pick(r))__OWN[c.id]??=r.id;
 rows.forEach((r,i)=>{RID[r.id]='r_'+i;const topics=r.concepts.map(c=>__topicTuple(c,r.id)),more=(r.more||[]).map(c=>__topicTuple(c,r.id));
  const inp=inputs[i],since=Date.parse(ADAPT.districts?.[r.id]?.since),mo=isNaN(since)?0:(Date.now()-since)/2592e6,rings=mo<1?0:mo<3?1:mo<12?2:mo<36?3:4,m=metrics[i]||{orb:565,radius:16+Math.sqrt(1)*1.9,glow:.25,stock:0,depth:0,activity:0,ring:2};
  DIST.push(mk({id:'r_'+i,l:r.label,ang:rows.length===1?0:-70+i*140/(rows.length-1),orb:m.orb,src:r.count,nsrc:__count(r.sources),toRefine:__count(r.toRefine),lkey:r.libraryKey||'',unp:!!r.unplaced,conf:null,q:rings,real:1,rid:r.id,r:inp.stock==null?INSUFFICIENT_ORBIT_R:m.radius,glow:m.glow,stock:inp.stock,mat:inp.mat,depth:m.depth,ring:m.ring,disputed:inp.disputed,unplaced:inp.unplaced,claimsMissing:inp.claimsMissing,last:'',since:'',topics,more}))})}
function __realTopic(c,d){return `<div class="over">${T('topic.over',{domain:esc(d.l)})}</div><h1 class="ttl">${esc(c.label)}</h1><div class="meta">${c.confirmed?T('topic.confirmed'):T('topic.candidate')} · ${T('topic.sources',{count:c.sources.length})}</div>
<section class="sec" data-n="ess"><h3>${T('topic.description')}</h3><p class="ess">${c.description?esc(c.description):T('topic.noDescription')}</p></section>
<section class="sec" data-n="srcs"><h3>${T('topic.basis')}</h3><ul class="srcs">${c.sources.length?c.sources.map(s=>s.go?`<li data-go="${esc(s.go)}"><b>${esc(s.label)}</b></li>`:`<li><b>${esc(s.label)}</b></li>`).join(''):'<li class="muted">'+T('topic.noSources')+'</li>'}</ul></section>
${__realTopicShelves(c)}
<div id="v84concept"></div>`}
/* Versions and claims belong to a library topic (ADR-112), so a concept links to the topics its sources sit on. */
function __realTopicShelves(c){const S=c.shelves;return `<section class="sec" data-n="vers"><h3>${T('topic.versions')}</h3>${S===null?'<p class="why">'+T('topic.libraryLoading')+'</p>':S.length?`<p class="why">${T('topic.versionsOn')}</p><ul class="srcs">${S.map(s=>`<li data-go="${esc(s.go)}"><b>${esc(s.label)}</b></li>`).join('')}</ul>`:'<p class="why">'+T('topic.noShelf')+'</p>'}</section>`}
function __mapStatus(){return ADAPT.dev?`<p class="v84r-status">${T('map.status')}</p>`:''}
const LIBDOCS=new Set(['lib','shelf','src','intake','reorg','refined']);
const LIB={T:null,S:null,D:null,R:null};
function __libMount(){const el=$('#v85lib');if(el)ADAPT.library.mount(el,{view:DOC,shelf:LIB.T,source:LIB.S,domain:LIB.D,refined:LIB.R})}
async function libOpen(k,id){LIB.D=null;if(k==='shelf'){LIB.T=id;LIB.R=null;await openDoc('shelf')}else if(k==='src'){LIB.S=id;LIB.R=null;await openDoc('src')}else if(k==='refined'){LIB.R=id;await openDoc('refined')}else{LIB.D=id||null;LIB.R=null;await openDoc('lib')}}

const ICON={"doc": "<svg class=\"i\" viewBox=\"0 0 16 16\"><path d=\"M4 2.5h5l3 3v8H4z\"/><path d=\"M9 2.5v3h3M6 8.5h4M6 11h3\"/></svg>", "topic": "<svg class=\"i\" viewBox=\"0 0 16 16\"><path d=\"M6.2 2.5 5 13.5M11 2.5l-1.2 11M3 6h10.5M2.5 10H13\"/></svg>", "district": "<svg class=\"i\" viewBox=\"0 0 16 16\"><path d=\"M8 2 13.2 5v6L8 14 2.8 11V5z\"/></svg>", "city": "<svg class=\"i\" viewBox=\"0 0 16 16\"><circle cx=\"8\" cy=\"8\" r=\"5.5\"/><path d=\"M2.5 8h11M8 2.5c1.8 1.8 1.8 9.2 0 11M8 2.5c-1.8 1.8-1.8 9.2 0 11\"/></svg>", "sun": "<svg class=\"i\" viewBox=\"0 0 16 16\"><circle cx=\"8\" cy=\"8\" r=\"3\"/><path d=\"M8 1.5V3M8 13v1.5M1.5 8H3M13 8h1.5M3.4 3.4l1 1M11.6 11.6l1 1M3.4 12.6l1-1M11.6 4.4l1-1\"/></svg>", "moon": "<svg class=\"i\" viewBox=\"0 0 16 16\"><path d=\"M13 9.6A5.5 5.5 0 0 1 6.4 3 5.5 5.5 0 1 0 13 9.6z\"/></svg>", "today": "<svg class=\"i\" viewBox=\"0 0 16 16\"><rect x=\"2.5\" y=\"3\" width=\"11\" height=\"10\" rx=\"2\"/><path d=\"M2.5 9h3l1 1.5h3l1-1.5h3\"/></svg>", "chats": "<svg class=\"i\" viewBox=\"0 0 16 16\"><path d=\"M2.5 4.5a2 2 0 0 1 2-2h7a2 2 0 0 1 2 2v4.5a2 2 0 0 1-2 2H7l-3 2.5v-2.5h0a2 2 0 0 1-1.5-2z\"/></svg>", "lib": "<svg class=\"i\" viewBox=\"0 0 16 16\"><path d=\"M3 2.5h2.6v11H3zM6.8 2.5h2.6v11H6.8zM10.6 3.3l2.4-.6 1.9 10.3-2.4.5z\"/></svg>", "review": "<svg class=\"i\" viewBox=\"0 0 16 16\"><rect x=\"2.5\" y=\"3.5\" width=\"11\" height=\"10\" rx=\"2\"/><path d=\"M2.5 6.5h11M5.5 2v3M10.5 2v3M6 10l1.4 1.4 2.6-2.6\"/></svg>", "self": "<svg class=\"i\" viewBox=\"0 0 16 16\"><circle cx=\"8\" cy=\"5.5\" r=\"2.5\"/><path d=\"M3 13.5c.8-2.5 2.7-3.5 5-3.5s4.2 1 5 3.5\"/></svg>", "index": "<svg class=\"i\" viewBox=\"0 0 16 16\"><rect x=\"2\" y=\"2\" width=\"5\" height=\"5\" rx=\"1\"/><rect x=\"9\" y=\"2\" width=\"5\" height=\"5\" rx=\"1\"/><rect x=\"2\" y=\"9\" width=\"5\" height=\"5\" rx=\"1\"/><rect x=\"9\" y=\"9\" width=\"5\" height=\"5\" rx=\"1\"/></svg>", "settings": "<svg class=\"i\" viewBox=\"0 0 16 16\"><circle cx=\"8\" cy=\"8\" r=\"2.2\"/><path d=\"M8 1.8v2M8 12.2v2M1.8 8h2M12.2 8h2M3.6 3.6l1.4 1.4M11 11l1.4 1.4M3.6 12.4 5 11M11 5l1.4-1.4\"/></svg>"};
const PAGEICON={'doc:letter':'today','doc:chats':'chats','doc:lib':'lib','doc:review':'review','doc:self':'self','doc:settings':'settings',city:'city'};
const iconOf=r=>ICON[PAGEICON[r]||r.split(':')[0]]||ICON.doc;
const $=(s,r=ROOT)=>r.querySelector(s),$$=(s,r=ROOT)=>[...r.querySelectorAll(s)];
// After destroy() a pending sleep or tween never settles, so no awaited step (renderTopic, ADAPT callbacks) runs on an unmounted page.
const sleep=ms=>new Promise(r=>setTimeout(()=>{if(!__dead)r()},ms));
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function rng(s){s=s%2147483647;if(s<=0)s+=2147483646;return()=>(s=s*16807%2147483647)/2147483647}

const SAI={x:0,y:0},YOU={x:-440,y:0};
const mk=o=>{const d=Object.assign({auto:1,conf:.7,q:3,side:'k',topics:[]},o);if(!d.r)d.r=16+Math.sqrt(d.src)*1.9;return d};
const DIST=[];
__applyReal(DIST,mk);
const YOU_LAYERS=['self','goal','other'],YOU_SPAN=[165,285],YOU_R0=170,YOU_GAP=46,YOU_BAND_GAP=110,YOU_BAND_DAYS=[30,365],YOU_RINGS=[];
function youBand(at){const t=Date.parse(at),age=isNaN(t)?0:(Date.now()-t)/864e5;return age<=YOU_BAND_DAYS[0]?0:age<=YOU_BAND_DAYS[1]?1:2}
function youNodes(claims){const groups=YOU_LAYERS.map(l=>claims.filter(c=>c.layer===l)).filter(g=>g.length);
 const N=claims.length,w=groups.map(g=>Math.max(g.length,N/6)),W=w.reduce((x,y)=>x+y,0),mine=groups.map(()=>[]);let R0=YOU_R0,outer=YOU_R0;
 YOU_RINGS.length=0;
 for(let band=0;band<3;band++){YOU_RINGS.push(R0);let used=0,a0=YOU_SPAN[0];
  groups.forEach((g,gi)=>{const span=(YOU_SPAN[1]-YOU_SPAN[0])*w[gi]/W,list=g.filter(c=>youBand(c.at)===band).sort((x,y)=>(x.status==='confirmed'?0:1)-(y.status==='confirmed'?0:1)||String(y.at).localeCompare(String(x.at)));
   let i=0,ring=0;while(i<list.length){const R=R0+ring*YOU_GAP,slots=Math.max(1,Math.floor(span*Math.PI/180*R/YOU_GAP)),m=Math.min(slots,list.length-i);
    for(let j=0;j<m;j++,i++){const c=list[i],t=[...c.text];mine[gi].push(mk({id:'y_'+c.id,claim:c.id,side:'you',layer:g[0].layer,st:c.status,ang:a0+span*(j+.5)/m,orb:R,r:c.status==='confirmed'?10:9,src:c.status==='confirmed'?1:0,q:0,
     l:t.length>12?t.slice(0,11).join('')+'…':c.text,tip:c.text}))}outer=Math.max(outer,R);ring++}
   for(const d of mine[gi]){d.capA=a0+span/2}used=Math.max(used,ring);a0+=span});
  R0+=Math.max(YOU_BAND_GAP,used*YOU_GAP+18)}
 const capR=Math.max(outer,YOU_RINGS[2])+YOU_GAP+20,out=mine.flat();for(const d of out)d.capR=capR;
 return out}
const YOU_SIDE=youNodes(ADAPT.you||[]),YCAPS=[];
const SINCE=t=>{const d=new Date(t);return isNaN(d)?'':d.getFullYear()+'/'+String(d.getMonth()+1).padStart(2,'0')};
const bridgeLabel=b=>b.w>1?T('map.bridgeMore',{name:b.concepts0,count:b.w}):b.concepts0;
const BRIDGES=(ADAPT.links||[]).filter(l=>RID[l.a]&&RID[l.b]).sort((x,y)=>y.count-x.count).slice(0,200).map((l,i)=>({id:'b'+i,a:RID[l.a],b:RID[l.b],w:l.count,when:SINCE(l.since),names:l.concepts.map(c=>c.label),
  concepts0:l.concepts[0]?l.concepts[0].label:'',l:''})).map(b=>{b.l=bridgeLabel(b);return b});
const ALL=DIST.concat(YOU_SIDE);
const D=id=>ALL.find(d=>d.id===id);
/* A concept past the drawn ones has no node: its page zooms to the region's centre. */const TOP={};for(const d of ALL){for(const t of d.topics.concat(d.more||[]))TOP[t[0]]={id:t[0],l:t[1],n:t[2],d:d.id,rf:t[3]||'',cid:t[4]||'',lx:0,ly:0}}
function topicSat(t){return [t[1],t[3]?T('map.refinedNode'):t[2],t[5]].filter(x=>x!=='').join(' · ')}
function openMapped(id,enter){const top=TOP[id];if(!top)return;FT=id;FD=top.d;if(top.rf)return libOpen('refined',top.rf);return enter?enter():go('topic')}
const LINK_CAP=150,NODE={};for(const d of DIST)for(const t of d.topics)if(t[4]){NODE[d.rid+'|'+t[4]]=t[0];if(!NODE['*|'+t[4]])NODE['*|'+t[4]]=t[0]}
const KALL=(ADAPT.conceptLinks||[]).map(l=>({...l,a:NODE[l.fromRegion+'|'+l.from]||NODE['*|'+l.from],b:NODE[l.toRegion+'|'+l.to]||NODE['*|'+l.to]}));
const KLINKS=KALL.filter(k=>k.a&&k.b&&k.a!==k.b).slice(0,LINK_CAP);
const KEND=new Set(KLINKS.filter(k=>k.cross).flatMap(k=>[k.a,k.b]));
let LSEL=null;
const kLive=()=>KALL.filter(k=>!k.gone);
const linkType=k=>T('link.type.'+k.type,{defaultValue:k.type});
const linkStatus=k=>k.confirmed?T('link.status.CONFIRMED'):T('link.status.'+k.status,{defaultValue:k.status});
const linkRow=k=>`<li data-k="${esc(k.id)}"><span class="bl${k.confirmed?'':' hyp'}"><i></i>${esc(k.fromLabel)} → ${esc(k.toLabel)}</span><span>${esc(linkType(k))} · ${esc(linkStatus(k))}</span></li>`;
const docName=k=>T('docName.'+k,{defaultValue:T('docName.today')});


const ORDER=['doc','topic','district','city'];
let LV='doc',DOC='letter',FT=null,FD=DIST[0]?DIST[0].id:null,busy=false;
const WKSEEN='sai-weekly-seen',WKANIM='sai-weekly-anim';
const wkStore={get(k){try{return localStorage.getItem(k)}catch{return null}},set(k,v){try{localStorage.setItem(k,v)}catch{}}};
const WKFORCE=ADAPT.dev?new URLSearchParams(location.search).get('weekly'):null;
/* undefined until the weekly read answers; null when no week has ended. */
let LEW;
const wkLastMonday=()=>{const d=new Date();d.setDate(d.getDate()-(d.getDay()+6)%7-7);return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`};
const wkEnded=()=>WKFORCE==='new'?LEW||wkLastMonday():LEW;
const wkShown=()=>WKFORCE==='locked'?false:WKFORCE==='new'||!!ADAPT.dev||!!LEW;
const wkHidden=()=>LEW!==undefined&&!wkShown();
const wkNew=()=>{const e=wkEnded(),seen=wkStore.get(WKSEEN);return wkShown()&&!!e&&(!seen||e>seen)};
function wkSide(){const on=wkShown(),n=wkNew(),b=$('#bReview');$$('[data-weekly]').forEach(x=>{x.hidden=!on});
 b.querySelector('.v84r-newchip').hidden=!n;
 if(n&&wkStore.get(WKANIM)!==wkEnded()){wkStore.set(WKANIM,wkEnded());b.classList.add('v84r-reveal')}else if(!n)b.classList.remove('v84r-reveal')}
const WK={week:undefined,cur:null,data:null,state:'idle',writing:false,msg:'',f:'all'};
let NUDGED=false;


const TLCHUNK=100;

const TLS={rows:[],state:'loading',older:'idle',shown:TLCHUNK};

const tlT=(k,v)=>ADAPT.timeline.text(k,v);

const tlDay=d=>`${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;

function tlHead(d,now){const k=tlDay(d);if(k===tlDay(now))return tlT('today');const y=new Date(now);y.setDate(y.getDate()-1);if(k===tlDay(y))return tlT('yesterday');

 return d.toLocaleDateString(ADAPT.timeline.lang(),{year:d.getFullYear()===now.getFullYear()?undefined:'numeric',month:'numeric',day:'numeric',weekday:'short'})}

const tlGo=g=>{if(!g)return '';if(g.startsWith('district:')){const r=RID[g.slice(9)];return r?`district:${r}`:''}return g};

const teHTML=it=>{const go=tlGo(it.go),dec=/_(accepted|rejected)$/.test(it.kind),

 text=esc(wkind(it.kind))+(it.name?T('timeline.named',{name:esc(it.name)}):''),

 time=new Date(it.at).toLocaleTimeString(ADAPT.timeline.lang(),{hour:'2-digit',minute:'2-digit',hour12:false});

 return `<div class="te ${dec?'key c-acc':'minor'} ${go?'go':''}" ${go?`data-go="${esc(go)}"`:''}><p>${text}</p><time>${time}</time></div>`};

function tlBody(){

 if(TLS.state==='loading')return `<p class="empty">${tlT('loading')}</p>`;

 if(TLS.state==='failed')return `<p class="empty">${tlT('failed')}</p><p class="empty"><button class="d-btn d-btn-secondary" data-tl-retry>${tlT('retry')}</button></p>`;

 if(!TLS.rows.length&&TLS.older==='done')return `<p class="empty">${tlT('empty')}</p><p class="empty"><a class="d-link d-link-hover d-link-primary" data-go="doc:lib">${tlT('emptyNext')}</a></p>`;

 const items=ADAPT.timeline.resolve(TLS.rows).slice(0,TLS.shown),now=new Date();let h='',day='';

 for(const it of items){const d=new Date(it.at);if(isNaN(d))continue;const k=tlDay(d);

  if(k!==day){if(day)h+='</div>';day=k;h+=`<h4>${esc(tlHead(d,now))}</h4><div class="tday">`}

  h+=teHTML(it)}

 if(day)h+='</div>';

 if(TLS.shown<TLS.rows.length||TLS.older==='idle')h+=`<p class="tlend"><button class="d-btn d-btn-ghost" data-tl-more>${tlT('more')}</button></p>`;

 else if(TLS.older==='loading')h+=`<p class="tlend">${tlT('loading')}</p>`;

 else if(TLS.older==='failed')h+=`<p class="tlend">${tlT('olderFailed')} <button class="d-btn d-btn-ghost" data-tl-more>${tlT('retry')}</button></p>`;

 else h+=`<p class="tlend">${tlT('end')}</p>`;

 return h}

function renderTL(){

 const staged=ADAPT.library.staged(),pin=staged?`<div class="tlpin"><h5>${tlT('open')}<span>1</span></h5><div class="pin c-attn" data-go="doc:intake"><p>${tlT('staged',{count:staged})}</p></div></div>`:'';

 $('#tl').innerHTML=`<div class="tlh"><b>${T('timeline.heading')}</b></div>${pin}${tlBody()}`;markTL()}

function tlLoad(){TLS.state='loading';renderTL();

 ADAPT.timeline.load('recent').then(r=>{if(__dead)return;TLS.rows=r.reverse();TLS.state='ready';if(!r.length)tlMore()}).catch(()=>{if(!__dead)TLS.state='failed'}).then(()=>{if(!__dead)renderTL()})}

function tlMore(){if(TLS.state!=='ready'||TLS.older==='loading')return;

 if(TLS.shown<TLS.rows.length){TLS.shown+=TLCHUNK;renderTL();return}

 if(TLS.older==='done')return;

 TLS.older='loading';renderTL();

 ADAPT.timeline.load('older').then(r=>{if(__dead)return;const have=new Set(TLS.rows.map(x=>x.id));TLS.rows=TLS.rows.concat(r.reverse().filter(x=>!have.has(x.id)));TLS.older='done';TLS.shown+=TLCHUNK}).catch(()=>{if(!__dead)TLS.older='failed'}).then(()=>{if(!__dead)renderTL()})}

$('#tl').addEventListener('click',e=>{if(e.target.closest('[data-tl-retry]')){tlLoad();return}if(e.target.closest('[data-tl-more]'))tlMore()});

$('#tl').addEventListener('scroll',e=>{const t=e.currentTarget;if(TLS.older!=='failed'&&t.scrollTop+t.clientHeight>=t.scrollHeight-80)tlMore()});

function markTL(){const nv=(id,on)=>{const b=$(id);if(b)b.classList.toggle('on',on)};nv('#bChats',LV==='doc'&&DOC==='chats');nv('#bToday',LV==='doc'&&DOC==='letter');nv('#bLib',LV==='doc'&&LIBDOCS.has(DOC));nv('#bReview',LV==='doc'&&DOC==='review');nv('#bSelf',LV==='doc'&&DOC==='self');nv('#bMap',LV==='city'||LV==='district'||LV==='topic');nv('#bSettings',LV==='doc'&&DOC==='settings');
 $$('.te').forEach(t=>t.classList.toggle('cur',(LV==='doc'&&t.dataset.go==='doc:'+DOC)||(LV==='topic'&&t.dataset.go==='topic:'+FT)))}

const DOCS={
 lib:()=>'<div id="v85lib" class="v85lib"></div>',shelf:()=>'<div id="v85lib" class="v85lib"></div>',src:()=>'<div id="v85lib" class="v85lib"></div>',intake:()=>'<div id="v85lib" class="v85lib"></div>',reorg:()=>'<div id="v85lib" class="v85lib"></div>',refined:()=>'<div id="v85lib" class="v85lib"></div>',
 letter:()=>`<div class="ghead">${orbHTML('m')}<div><div class="dateline">${esc(ADAPT.dateline)}</div>
<h1 class="greet">${esc(ADAPT.greeting)}</h1></div></div>
<p class="hstat" id="hstat" data-s="${ORB}">${esc($('#pstat').textContent)}</p>
${ADAPT.letter().props}${ADAPT.todayHTML}${ADAPT.letter().html}`,
 chats:()=>'',settings:()=>'',
 review:()=>{if(WK.state==='idle'){WK.state='loading';queueMicrotask(wkOpen)}return wkHTML()},
 self:()=>'<div id="v84self"></div>'};
const wkind=k=>T('kind.'+k,{defaultValue:k});
const WKFILTER=[['all',null],['made',['concept_created','domain_created']],['yes',['concept_accepted','domain_accepted']],['no',['concept_rejected','domain_rejected']]];
const wkShift=(iso,n)=>{const d=new Date(iso+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10)};
const wkDay=iso=>`${+iso.slice(5,7)}/${+iso.slice(8)}`;
function wkOpen(){WKBOOT.then(()=>{if(__dead||DOC!=='review')return;if(wkNew()){WK.week=wkEnded();wkStore.set(WKSEEN,wkEnded());wkSide()}wkLoad(WK.week)})}
function wkKnow(d){LEW=(d&&d.latest_ended_week)||null;if(d?.week)WK.cur=d.week.start;wkSide();if(wkHidden())v84NoReview()}
function wkLoad(week){WK.week=week;WK.state='loading';WK.msg='';if(DOC==='review'&&LV==='doc')renderDoc();
 return ADAPT.weekly.load(week).then(d=>{if(__dead||WK.week!==week)return;if(LEW===undefined){wkKnow(d);if(wkHidden())return;if(wkNew())return wkOpen()}WK.data=d;if(!week)WK.cur=d.week.start;WK.state='ready'}).catch(()=>{if(!__dead&&WK.week===week)WK.state='failed'})
  .then(()=>{if(!__dead&&WK.week===week&&DOC==='review'&&LV==='doc')renderDoc()})}
function wkWrite(){const week=WK.data.week.start;WK.writing=true;WK.msg='';renderDoc();
 return ADAPT.weekly.write(week).then(d=>{if(WK.data.week.start===week)WK.data=d}).catch(e=>{WK.msg=/no_model_available/.test(String(e&&e.message))?'wk.noModel':'wk.writeFailed'})
  .then(()=>{WK.writing=false;if(!__dead&&DOC==='review'&&LV==='doc')renderDoc()})}
function wkHTML(){const d=WK.data;
 if(!d||(WK.week&&d.week.start!==WK.week))return `<div class="dateline">${T('docName.review')}</div><h1 class="greet">${T('wk.thisWeek')}</h1><p class="empty">${WK.state==='failed'?T('wk.failed'):T('wk.loading')}</p>`;
 const n=d.numbers,w=d.week;
 const nav=`<div class="rvbar"><button class="d-btn d-btn-secondary" data-wk="-1">${T('wk.prev')}</button><button class="d-btn d-btn-secondary" data-wk="1"${w.start>=(WK.cur||wkEnded())?' disabled':''}>${T('wk.next')}</button></div>`;
 const head=`<div class="dateline">${T('docName.review')} · ${wkDay(w.start)}–${wkDay(w.end)}</div><h1 class="greet">${T('wk.thisWeek')}</h1>${nav}`;
 if(n.empty)return head+`<p class="empty">${T('wk.empty')}</p><p class="empty"><a class="d-link d-link-hover d-link-primary" data-go="doc:lib">${T('wk.importOne')}</a></p>`;
 const rows=[];let bar="";
 if(n.changes){const only=WKFILTER.find(x=>x[0]===WK.f)[1],ent=Object.entries(n.changes_by_kind).filter(([k])=>!only||only.includes(k)),sum=ent.reduce((a,[,c])=>a+c,0);
  bar=`<div class="rvbar" role="group" aria-label="${T('wk.filterAria')}">${WKFILTER.map(([id])=>`<button class="d-btn ${id===WK.f?'d-btn-primary':'d-btn-secondary'}" data-wkf="${id}" aria-pressed="${id===WK.f}">${T('wk.filter.'+id)}</button>`).join('')}</div>`;
  rows.push(sum?`<li><b>${T('wk.changes',{count:sum})}</b><span>${ent.map(([k,c])=>`${esc(wkind(k))} ${c}`).join(' · ')}</span></li>`:`<li><b>${T('wk.noneOfKind')}</b><span>${T('wk.pickAll')}</span></li>`)}
 if(n.plans_confirmed)rows.push(`<li><b>${T('wk.plans',{count:n.plans_confirmed})}</b><span>${T('wk.planItems',{done:n.plan_items_done,total:n.plan_items})}</span></li>`);
 if(n.reviews)rows.push(`<li><b>${T('wk.reviews',{count:n.reviews})}</b></li>`);
 if(n.recall_answers)rows.push(`<li><b>${T('wk.recall',{count:n.recall_answers})}</b></li>`);
 const obs=d.evidence.filter(e=>e.kind==='observation');
 const s=d.summary;
 const sum=s?`<p class="para">${s.sentences.map((x,i)=>`<span class="s ink" data-n="w${i}">${esc(x.text)}</span>`).join('')}</p>${s.stale?'<p class="para small">'+T('wk.staleNote')+'</p>':''}`:'';
 const ask=(!s||s.stale)?`<p class="para small"><button class="d-btn d-btn-primary" id="wkwrite"${WK.writing?' disabled':''}>${WK.writing?T('wk.writing'):s?T('wk.rewrite'):T('wk.write')}</button></p>`:'';
 return head+`<h3 class="sh">${T('wk.numbers')}</h3>${bar}<ul class="srcs">${rows.join('')}</ul>${obs.length?`<h3 class="sh">${T('wk.observations')}</h3><ul class="srcs">${obs.map(o=>`<li><b>${esc(o.text)}</b></li>`).join('')}</ul>`:''}<h3 class="sh">${T('wk.summary')}</h3>${sum}${WK.msg?`<p class="empty">${esc(T(WK.msg))}</p>`:''}${ask}`}
function wkNotes(){const d=WK.data,s=d&&d.summary;if(!s)return[];const ev=Object.fromEntries(d.evidence.map(e=>[e.id,e]));
 return s.sentences.map((x,i)=>({f:'w'+i,h:T('topic.basisNote')+x.cites.map(c=>ev[c]?esc(ev[c].text):'').filter(Boolean).join('<br>')}))}
const NOTES={
 lib:()=>[{f:'libsearch',h:T('note.libsearch')},
  {f:'libneed',h:T('note.libneed')},
  {f:'lshelves',h:T('note.lshelves')}],
 shelf:()=>[{f:'less',h:T('note.less')},
  {f:'lconf',k:'red',h:T('note.lconf')},
  {f:'lsrcs',h:T('note.lsrcs')}],
 src:()=>[{f:'lacts',h:T('note.lacts')},
  {f:'lgrow',h:T('note.lgrow')},
  {f:'lrev',h:T('note.lrev')},
  {f:'lcite',h:T('note.lcite')}],
 intake:()=>[{f:'i_health',h:T('note.i_health')},
  {f:'i_scan',h:T('note.i_scan')},
  {f:'lgrowc',h:T('note.lgrowc')}],
 reorg:()=>[{f:'ljob',h:T('note.ljob')}],
 refined:()=>[],
 chats:()=>[],settings:()=>[],
 letter:()=>[],
 review:()=>wkNotes(),
 self:()=>[]};
function topicNotes(){return TOP[FT]?.cid?[{f:'srcs',h:T('note.topicSources')}]:[]}
function renderNotes(w){const T=w==='topic',a=T?$('#tdoc'):$('#doc'),m=T?$('#tmargin'):$('#margin');
 const list=T?topicNotes():NOTES[DOC]();
 $$('.note',m).forEach(x=>x.remove());
 for(const n of list){const d=document.createElement('div');d.className='note '+(n.k||'');d.dataset.for=n.f;d.innerHTML=n.h;m.appendChild(d)}
 align(a,m)}
function align(a,m){const top=el=>{let y=0,e=el;while(e&&e!==a){y+=e.offsetTop;e=e.offsetParent}return y};
 const os=$$('.note',m).map(n=>({n,t:a.querySelector(`[data-n="${n.dataset.for}"]`)})).filter(o=>{if(!o.t){o.n.style.display='none';return false}return true});
 os.forEach(o=>o.y=a.offsetTop+top(o.t));os.sort((p,q)=>p.y-q.y);let last=-1e9;
 for(const o of os){const y=Math.max(o.y,last+14);o.n.style.top=y+'px';last=y+o.n.offsetHeight}}
function renderDoc(){$('#doc').innerHTML=DOCS[DOC]();if(LIBDOCS.has(DOC))__libMount();if(DOC==='self')ADAPT.self.mount($('#v84self'));renderNotes('doc');markTL()}

function topicHTML(){const t=TOP[FT],d=D(t.d);if(t.cid){const c=ADAPT.concept(t.cid);if(c)return __realTopic(c,d)}
 return `<div class="over">${T('topic.overEmpty')}</div><h1 class="ttl">${esc(d.l)}</h1><p class="empty">${T('topic.areaEmpty')}</p><p class="expl"><a class="d-link d-link-hover d-link-primary" data-go="doc:lib">${T('topic.areaImport')}</a></p>`}
function renderMini(){const t=TOP[FT],d=D(t.d),list=DIST;let x0=1e9,y0=1e9,x1=-1e9,y1=-1e9;
 for(const q of list){x0=Math.min(x0,q.x-q.r);y0=Math.min(y0,q.y-q.r);x1=Math.max(x1,q.x+q.r);y1=Math.max(y1,q.y+q.r)}
 const p=30,sw=(x1-x0)/260;
 $('#mini').innerHTML=`<div class="mcap"><span>${T('topic.youAreHere')}<b>${esc(d.l)} › ${esc(t.l)}</b></span><span>${T('topic.zoomOut')}</span></div><svg viewBox="${x0-p} ${y0-p} ${x1-x0+2*p} ${y1-y0+2*p}">${list.map(q=>`<circle cx="${q.x}" cy="${q.y}" r="${q.r}" class="mc${q.id===d.id?' foc':''}" stroke-width="${sw*1.1}"/>`).join('')}<circle cx="${SAI.x}" cy="${SAI.y}" r="${sw*7}" class="mh" stroke-width="${sw}"/><circle cx="${t.x}" cy="${t.y}" r="${sw*5}" class="mt"/></svg>`}
function renderTopic(){$('#tdoc').innerHTML=topicHTML();const m=$('#v84concept');ADAPT.mountConcept?.(m,m?TOP[FT].cid:null);renderMini();renderNotes('topic');markTL()}

const NS='http://www.w3.org/2000/svg',SV=$('#map'),WORLD=$('#world');
let TLRESET=null,INTAKE=null,GTLTEXT=null;
function el(tag,at,par){const e=document.createElementNS(NS,tag);for(const k in at)e.setAttribute(k,at[k]);if(par)par.appendChild(e);return e}
const ORBITS=[[300,'近 · 關係深'],[430,'中 · 有往來'],[565,'遠 · 關係淺']];
let ORBL=[];
function arcPath(r,a0,a1){const p=a=>[(Math.cos(a*Math.PI/180)*r).toFixed(1),(Math.sin(a*Math.PI/180)*r*.92).toFixed(1)];const[x0,y0]=p(a0),[x1,y1]=p(a1);return `M${x0} ${y0}A${r} ${(r*.92).toFixed(1)} 0 0 1 ${x1} ${y1}`}
function pos(d){const o=d.orb,a=d.ang*Math.PI/180,h=d.side==='you'?YOU:SAI;d.o=o;d.x=h.x+Math.cos(a)*o;d.y=h.y+Math.sin(a)*o*(d.side==='you'?1:.92)}
function att(d){if(d.side==='you')return 1;return Math.max(.26,Math.min(1,1.3-(d.o-300)/480))}
function drawIntake(){
 const n=ADAPT.library.staged();if(INTAKE){INTAKE.remove();INTAKE=null}
 if(!n)return;
 const g=INTAKE=el('g',{class:'intake',transform:'translate(-250 190)'}),s=el('g',{},g);$('#gdist').prepend(g);
 el('rect',{x:-170,y:0,width:170,height:52,class:'ihit'},s);el('circle',{cx:-24,cy:26,r:19,class:'ibody'},s);
 el('text',{x:-24,y:26,class:'inum'},s).textContent=n>99?'99+':n;el('text',{x:-53,y:18,class:'dl','text-anchor':'end'},s).textContent=T('map.intake');el('text',{x:-53,y:38,class:'dsub','text-anchor':'end'},s).textContent=T('map.intakeCount',{count:n});
 s.setAttribute('transform',`scale(${1/cam.k})`)}
function buildMap(){
 const defs=el('defs',{});SV.insertBefore(defs,WORLD);
 defs.innerHTML=`<radialGradient id="og" cx="36%" cy="30%" r="78%"><stop offset="0" stop-color="#e4ddff"/><stop offset=".3" stop-color="#a596ff"/><stop offset=".75" stop-color="#5141c4"/><stop offset="1" stop-color="#2b2273"/></radialGradient>
<radialGradient id="og2"><stop offset=".45" stop-color="#8f7dff" stop-opacity=".28"/><stop offset="1" stop-color="#8f7dff" stop-opacity="0"/></radialGradient>`;
 const gO=el('g',{},WORLD),gS=el('g',{},WORLD),gB=el('g',{},WORLD),gK=el('g',{id:'gk'},WORLD),gD=el('g',{id:'gdist'},WORLD),gH=el('g',{},WORLD);el('g',{id:'fx'},WORLD);
 ORBL=[];ORBITS.forEach(([r],i)=>{el('path',{d:arcPath(r,-86,86),class:'orbit'},gO);const a=-87*Math.PI/180;const t=el('text',{x:(Math.cos(a)*r-8).toFixed(1),y:(Math.sin(a)*r*.92-10).toFixed(1),class:'orbl','text-anchor':'end'},gO);t.textContent=T(['map.orbitNear','map.orbitMid','map.orbitFar'][i]);ORBL.push(t)})
 el('text',{x:330,y:-360,class:'cap','data-i18n':'map.knowledge'},gO);
 el('line',{x1:YOU.x,y1:0,x2:0,y2:0,class:'spoke main'},gS);
 for(const d of ALL)d.sp=el('line',{class:'spoke'+(d.side==='you'?' you':'')},gS);
 for(const b of BRIDGES){const bw=edgeStrength(b.w||0);b.p=el('path',{class:'bridge','data-b':b.id,style:`--bw:${bw.toFixed(1)}px`},gB);b.t=el('text',{class:'blab','data-b':b.id},gB);b.t.textContent=b.l}
 for(const d of ALL){
  const g=el('g',{class:'dist'+(d.side==='you'?' you'+(d.st==='candidate'?' cand':''):''),'data-id':d.id},gD);d.g=g;
  d.tt=el('title',{},g);d.tt.textContent=d.tip?d.tip+(d.st==='candidate'?' · '+T('map.youCandidate'):''):d.l;
  const halo=el('circle',{r:(d.r+16).toFixed(1),class:'halo'},g);if(d.glow!=null)halo.style.setProperty('--act',String(d.glow));
  el('circle',{r:d.r.toFixed(1),class:'body'},g);
  for(let i=0;i<Math.min(4,d.q);i++)el('circle',{r:(d.r*(.3+.17*i)).toFixed(1),class:'grow'},g);
  if(d.side==='k'&&d.conf!=null){const R=d.r+5,C=2*Math.PI*R;el('circle',{r:R.toFixed(1),class:'ptrack'},g);d.pc=el('circle',{r:R.toFixed(1),class:'prog','stroke-dasharray':`${(C*d.conf).toFixed(1)} ${C.toFixed(1)}`,transform:'rotate(-90)'},g)}
  const yo=d.side==='you',L=yo?0:d.side==='you'?-(d.r+10):d.r+12,an=yo?'middle':d.side==='you'?'end':'start';
  d.la=[L,yo?d.r+13:-4];d.lab=el('text',{x:L.toFixed(1),y:d.la[1].toFixed(1),class:'dl','text-anchor':an},g);d.lab.textContent=d.l;
  if(!yo)d.sub=el('text',{x:L.toFixed(1),y:13,class:'dsub','text-anchor':an},g);
  const sg=el('g',{class:'sats'},g),n=d.topics.length,spread=Math.min(150,40*(n-1));
  d.topics.forEach((t,i)=>{const a=(d.ang+(n===1?0:-spread/2+i*spread/(n-1)))*Math.PI/180,dist=d.r+(n>6?48+(i%2)*34:60),lx=Math.cos(a)*dist,ly=Math.sin(a)*dist,tr=4+Math.sqrt(t[2])*1.1;
   TOP[t[0]].lx=lx;TOP[t[0]].ly=ly;
   const tg=TOP[t[0]].el=el('g',{class:'top'+(t[3]?' rf':'')+(t[3]&&t[5]?' stale':'')+(KEND.has(t[0])?' lk':''),'data-t':t[0]},sg);el('title',{},tg).textContent=topicSat(t);el('line',{x1:0,y1:0,x2:lx.toFixed(1),y2:ly.toFixed(1),class:'tline'},tg);
   el('circle',{cx:lx.toFixed(1),cy:ly.toFixed(1),r:(tr+9).toFixed(1),class:'hit'},tg);el('circle',{cx:lx.toFixed(1),cy:ly.toFixed(1),r:tr.toFixed(1),class:'td'},tg);
   const left=Math.cos(a)<-.2;el('text',{x:(lx+(left?-1:1)*(tr+6)).toFixed(1),y:ly.toFixed(1),class:'tlb','text-anchor':left?'end':'start'},tg).textContent=topicSat(t)})}
 for(const k of KLINKS){k.g=el('g',{class:'clink'+(k.cross?' x':'')+(k.confirmed?'':' hyp'),'data-k':k.id},gK);el('path',{class:'khit'},k.g);k.p=el('path',{class:'kl'},k.g);
  el('title',{},k.g).textContent=`${k.fromLabel} → ${k.toLabel} · ${linkType(k)} · ${linkStatus(k)}`}
 const og=el('g',{class:'orb'},gH);el('circle',{r:104,fill:'url(#og2)',class:'oglow'},og);el('circle',{r:80,class:'oring'},og);el('circle',{r:57,fill:'url(#og)',class:'ocore'},og);
 el('circle',{cx:YOU.x,cy:YOU.y,r:24,class:'youhub'},gH);el('text',{x:YOU.x,y:YOU.y,class:'youl','data-i18n':'map.you'},gH);
 layout();drawIntake()}
function buildGrowthTL(){
 const H=ADAPT.history;
 const now=new Date(),today=now.getFullYear()+'-'+String(now.getMonth()+1).padStart(2,'0')+'-'+String(now.getDate()).padStart(2,'0');
 const U=H?[...new Map(H.map(x=>[x.date,x])).values()]:[];
 const S=U.slice();if(S.length&&S[S.length-1].date===today)S[S.length-1]=null;else S.push(null);
 const last=S.length-1,box=document.createElement('div');box.className='v84r-tl';box.id='gtl';box.setAttribute('role','group');
 const md=s=>{const [y,m,d]=String(s).split('-');return (y===today.slice(0,4)?'':y+'/')+(+m)+'/'+(+d)};
 let paint;if(!H)paint=()=>{box.innerHTML=`<p class="empty">${T('growth.unread')}</p>`};
 else if(last<1){if(!DIST.length)return;paint=()=>{box.innerHTML=!U.length?`<p class="empty">${T('growth.none')}</p>`:`<p class="empty">${T('growth.since',{date:md(U[0].date)})}</p>`}}
 else{
  box.innerHTML=`<button class="d-btn d-btn-secondary" id="gtlPlay" aria-pressed="false"></button><input id="gtlRange" type="range" min="0" max="${last}" step="1" value="${last}"><span id="gtlLab" aria-live="polite"></span>`;
  const RREV={};for(const k in RID)RREV[RID[k]]=k;
  const KNOWN=new Set(U.flatMap(x=>x.domains.map(y=>y.id)));
  const range=box.querySelector('#gtlRange'),play=box.querySelector('#gtlPlay'),lab=box.querySelector('#gtlLab');
  for(const d of DIST){d.n0=d.src;d.r0=d.r;d.circ=[['halo',16],['body',0]].map(([c,o])=>[d.g.querySelector('.'+c),o]);d.lx0=[d.lab,d.sub]}
  for(const b of BRIDGES)b.bw0=b.p.style.getPropertyValue('--bw');
  const pair=(a,b)=>a<b?a+'|'+b:b+'|'+a;
  let timer=0;
  const show=i=>{
   const snap=S[i],dom=snap&&new Map(snap.domains.map(x=>[x.id,x])),links=snap&&new Map(snap.links.map(l=>[pair(l.a,l.b),l.count]));
   SV.classList.toggle('tl',!!snap);let nd=0,nb=0,off=0;
   for(const d of DIST){const s=snap&&dom.get(RREV[d.id]),unrec=!!snap&&!KNOWN.has(RREV[d.id]),gone=!!snap&&!s;
    if(unrec)off++;
    d.g.style.display=gone?'none':'';if(d.sp)d.sp.style.display=gone?'none':'';if(gone)continue;nd++;
    d.src=snap?s.concept_count:d.n0;d.r=snap?16+Math.sqrt(Math.max(1,d.src))*1.9:d.r0;
    for(const [c,o] of d.circ)c.setAttribute('r',(d.r+o).toFixed(1));
    for(const t of d.lx0)t.setAttribute('x',(d.r+12).toFixed(1));d.la[0]=d.r+12}
   for(const b of BRIDGES){const c=snap?links.get(pair(RREV[b.a],RREV[b.b])):b.w,on=!!c;b.p.style.display=b.t.style.display=on?'':'none';if(on){nb++;if(snap)b.p.style.setProperty('--bw',Math.min(1.2+c*.5,4).toFixed(1)+'px');else b.p.style.setProperty('--bw',b.bw0)}}
   layout();range.value=i;range.setAttribute('aria-valuetext',snap?md(snap.date):T('docName.today'));
   lab.textContent=`${snap?md(snap.date):T('docName.today')} · ${T('growth.domains',{count:nd})} · ${T('growth.links',{count:nb})}`+(snap?T('growth.sized'):'')+(off?T('growth.off',{count:off}):'')};
  const stop=()=>{if(!timer)return;clearInterval(timer);timer=0;play.textContent=T('growth.play');play.setAttribute('aria-pressed','false');lab.setAttribute('aria-live','polite');lab.replaceChildren(lab.textContent)/* a new text node, so the now polite region reads the label */};
  __on(range,'input',()=>{stop();show(+range.value)});
  __on(play,'click',()=>{if(timer){stop();return}
   let i=0;show(0);play.textContent=T('growth.stop');play.setAttribute('aria-pressed','true');lab.setAttribute('aria-live','off');
   timer=setInterval(()=>{show(++i);if(i>=last)stop()},Math.max(40,Math.min(600,6000/last)))});
  __ac.signal.addEventListener('abort',stop);
  TLRESET=()=>{if(!timer&&!SV.classList.contains('tl'))return;stop();show(last)};
  paint=()=>{play.textContent=T(timer?'growth.stop':'growth.play');range.setAttribute('aria-label',T('growth.rangeAria'));show(+range.value)};
  show(last)}
 GTLTEXT=()=>{box.setAttribute('aria-label',T('growth.aria'));paint()};GTLTEXT();
 $('#mapView').appendChild(box)}
function layout(){
 for(const d of ALL){pos(d);d.g.setAttribute('transform',`translate(${d.x.toFixed(1)} ${d.y.toFixed(1)})`);d.g.style.setProperty('--att',att(d).toFixed(2));
  for(const t of d.topics.concat(d.more||[])){TOP[t[0]].x=d.x+TOP[t[0]].lx;TOP[t[0]].y=d.y+TOP[t[0]].ly}
  if(d.sp){const h=d.side==='you'?YOU:SAI;d.sp.setAttribute('x1',h.x);d.sp.setAttribute('y1',h.y);d.sp.setAttribute('x2',d.x.toFixed(1));d.sp.setAttribute('y2',d.y.toFixed(1))}
  if(d.sub){const sub=d.nsrc!=null&&!SV.classList.contains('tl')?[T('district.sources',{count:d.nsrc}),d.nsrc?T('map.toRefine',{count:d.toRefine||0}):''].filter(Boolean).join(' · '):T('map.concepts',{count:d.src});if(d.sub.textContent!==sub)d.sub.textContent=sub}}
 for(const k of KLINKS){if(!k.g)continue;const a=TOP[k.a],b=TOP[k.b],p=`M${a.x.toFixed(1)} ${a.y.toFixed(1)}L${b.x.toFixed(1)} ${b.y.toFixed(1)}`;k.g.firstChild.setAttribute('d',p);k.p.setAttribute('d',p)}
 for(const b of BRIDGES){const a=D(b.a),c=D(b.b),mx=(a.x+c.x)/2,my=(a.y+c.y)/2,cx=mx*1.28,cy=my*1.28;
  b.p.setAttribute('d',`M${a.x.toFixed(1)} ${a.y.toFixed(1)}Q${cx.toFixed(1)} ${cy.toFixed(1)} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`);
  b.t.setAttribute('x',(.25*a.x+.5*cx+.25*c.x+10).toFixed(1));b.t.setAttribute('y',(.25*a.y+.5*cy+.25*c.y).toFixed(1))}
 declutter(true)}
let cam={x:0,y:0,k:1},raf=0;
function applyCam(){const W=SV.clientWidth||1000,H=SV.clientHeight||700;WORLD.setAttribute('transform',`translate(${W/2} ${H/2}) scale(${cam.k}) translate(${-cam.x} ${-cam.y})`);SV.style.setProperty('--ik',1/cam.k);declutter();if(INTAKE)INTAKE.firstChild.setAttribute('transform',`scale(${1/cam.k})`)}
/* getBBox measures 0x0 or throws on a hidden map, so nothing is measured until the ResizeObserver runs the pass again. */
let DCK=0;
function measureLabel(d){if(!d.lab.textContent){d.lb=[0,0,0,0];return true}
 let b;try{b=d.lab.getBBox()}catch{return false}
 if(!b.width||!b.height)return false;
 const k=1/(+SV.style.getPropertyValue('--ik')||1),[ax,ay]=d.la;d.lb=[(b.x-ax)*k,(b.y-ay)*k,(b.x+b.width-ax)*k,(b.y+b.height-ay)*k];return true}
function declutter(force){if(!force&&cam.k===DCK)return;
 const on=ALL.filter(d=>d.g.style.display!=='none');
 for(const d of on.concat(YCAPS))if(!d.lb&&!(SV.clientWidth&&measureLabel(d))){DCK=0;return}
 const k=cam.k,shown=YCAPS.map(c=>{const ax=c.la[0]*k,ay=c.la[1]*k;return [ax+c.lb[0],ay+c.lb[1],ax+c.lb[2],ay+c.lb[3]]}),hide=new Set(),sel=d=>d.id===FD&&(LV!=='city'||!!CSEL),
  circ=on.concat([{x:YOU.x,y:YOU.y,r:24}]);
 for(const d of on.sort((a,b)=>sel(b)-sel(a)||(b.src||0)-(a.src||0))){
  const ax=(d.x+d.la[0])*k,ay=(d.y+d.la[1])*k,x0=ax+d.lb[0],y0=ay+d.lb[1],x1=ax+d.lb[2],y1=ay+d.lb[3],
   hit=!sel(d)&&(shown.some(s=>x0<s[2]&&s[0]<x1&&y0<s[3]&&s[1]<y1)||circ.some(c=>c!==d&&Math.hypot(c.x*k-Math.max(x0,Math.min(c.x*k,x1)),c.y*k-Math.max(y0,Math.min(c.y*k,y1)))<c.r*k));
  if(hit)hide.add(d);else shown.push([x0,y0,x1,y1])}
 for(const d of ALL)d.g.classList.toggle('lhide',hide.has(d));
 DCK=k}
function tween(to,dur){if(RM)dur=1;cancelAnimationFrame(raf);return new Promise(res=>{const f0={...cam},t0=performance.now(),lk0=Math.log(f0.k),lk1=Math.log(to.k);
 const step=now=>{if(__dead)return;const p=Math.min(1,(now-t0)/dur),e=p<.5?4*p*p*p:1-Math.pow(-2*p+2,3)/2;cam.x=f0.x+(to.x-f0.x)*e;cam.y=f0.y+(to.y-f0.y)*e;cam.k=Math.exp(lk0+(lk1-lk0)*e);applyCam();if(p<1)raf=__raf(step);else res()};raf=__raf(step)})}
function camCity(){const W=SV.clientWidth||1000,H=SV.clientHeight||700,list=ALL;let x0=YOU.x-500,y0=-470,x1=200,y1=300;
 for(const d of list){const lw=d.side==='you'?40:24+[...d.l].length*15;x0=Math.min(x0,d.x-d.r-(d.side==='you'?lw:0));x1=Math.max(x1,d.x+d.r+(d.side==='you'?0:lw));y0=Math.min(y0,d.y-d.r-20);y1=Math.max(y1,d.y+d.r+20)}
 for(const f of FRONTIER){if(f.state==='hidden')continue;const p=fpos(f);x1=Math.max(x1,p.x+190);y0=Math.min(y0,p.y-70);y1=Math.max(y1,p.y+70)}
 const k=Math.min((W-90)/(x1-x0),(H-210)/(y1-y0));return{x:(x0+x1)/2,y:(y0+y1)/2+40/k,k}}
function camDist(d){const W=SV.clientWidth||1000,H=SV.clientHeight||700,R=d.r+82+90,k=Math.min(2.6,Math.min(W-100,H-210)/(R*2.1)),a=d.ang*Math.PI/180;
 return{x:d.x+Math.cos(a)*R*.3,y:d.y+Math.sin(a)*R*.3+30/k,k}}
function camTopic(t){return{x:t.x,y:t.y,k:9}}
function ripple(id){if(RM)return;const d=D(id);if(!d)return;const c=el('circle',{cx:d.x.toFixed(1),cy:d.y.toFixed(1),r:(d.r+6).toFixed(1),class:'ripple'},$('#fx'));setTimeout(()=>c.remove(),2000)}
const bridgeNames=b=>`<li class="expl">${b.names.slice(0,5).map(esc).join(T('map.nameSep'))}${b.w>5?' …':''}</li>`;
function hlBridge(id){starMode();$$('.bridge,.blab').forEach(x=>x.classList.toggle('hl',x.dataset.b===id));const b=BRIDGES.find(x=>x.id===id);if(b){ripple(b.a);setTimeout(()=>ripple(b.b),350)}}

function spark(arr,left,right){const W=272,H=48,m=Math.max(1,...arr),bw=W/arr.length;
 return `<svg class="spark" viewBox="0 0 ${W} ${H}">${arr.map((v,i)=>{const h=Math.max(2,(v/m)*(H-8));return `<rect x="${(i*bw+4).toFixed(1)}" y="${(H-h).toFixed(1)}" width="${(bw-8).toFixed(1)}" height="${h.toFixed(1)}" rx="3" class="${i===arr.length-1?'cur':''}"/>`}).join('')}</svg><div class="sparkx"><span>${left}</span><span>${right||T('district.thisMonth')}</span></div>`}
const AUTO_KEYS=['suggest','tell','do'];
const OPEN_TXT={red:o=>T('district.openRed',{title:o.title,count:o.n}),ask:o=>T('district.openAsk',{title:o.title,count:o.n})};
const OPEN_CLS={red:'red',ask:'attn'};
const dayNo=t=>Math.floor(new Date(t.getFullYear(),t.getMonth(),t.getDate()).getTime()/864e5+.5);
function agoText(iso){const t=new Date(iso);if(isNaN(t))return '';const n=dayNo(new Date())-dayNo(t);return n<1?T('docName.today'):n<31?T('district.daysAgo',{count:n}):T('district.monthsAgo',{count:Math.floor(n/30)})}
function monthsText(iso){const t=new Date(iso);if(isNaN(t))return '';const n=Math.floor((dayNo(new Date())-dayNo(t))/30);return n<1?T('district.startedThisMonth'):T('district.forMonths',{count:n})}
const monthName=m=>T('district.month',{month:+m.slice(5,7),name:new Date(2000,+m.slice(5,7)-1,1).toLocaleDateString(ADAPT.timeline.lang(),{month:'short'})});
function __maturityText(mat){if(!mat)return T('map.maturityShort');const pct=mat.maturity==null?null:Math.round(mat.maturity*100);if(mat.insufficient)return pct==null?T('map.maturityShort'):`${T('map.maturityPct',{pct})} · ${T('map.maturityShort')}`;return T('map.maturityPct',{pct:Math.round((mat.peak||0)*100)})}
function __claimNotes(d){const head=[];if(d.disputed>0)head.push(T('map.disputed',{count:d.disputed}));const tail=[];if(d.unplaced>0)tail.push(T('map.unplacedClaims',{count:d.unplaced}));if(d.claimsMissing)tail.push(T('map.claimsUncounted'));if(tail.length)head.push(tail.join('／'));return head.join(' · ')}
function __stockText(d){const mat=__maturityText(d.mat);const base=typeof d.stock==='number'?T('map.terrainPeak',{stock:d.stock,maturity:mat}):mat;const notes=__claimNotes(d);return notes?base+' · '+notes:base}
function districtMeta(d,P){return [T('map.concepts',{count:d.src}),d.nsrc!=null?T('district.sources',{count:d.nsrc}):'',__stockText(d),monthsText(P.since),P.last_seen?T('district.lastSeen',{ago:agoText(P.last_seen)}):''].filter(Boolean).join(' · ')}
function districtBlocks(d,P,links){
 const m=P.month,ms=P.months,bits=[],now=new Date(),cur=`${now.getFullYear()}-${String(now.getMonth()+1).padStart(2,'0')}`;
 if(m.sources_added>0)bits.push(T('district.addedSources',{count:m.sources_added}));
 if(m.concepts_new>0)bits.push(T('district.proposed',{count:m.concepts_new}));
 const story=bits.length?bits.join(T('district.joiner'))+T('district.period'):m.sources_added==null?T('district.noNewConcepts'):m.sources_added===0?T('district.noChange'):T('district.noAdditions');
 const ai=Math.max(0,AUTO_KEYS.indexOf(P.automation));
 return `<h4>${T('district.howGrew')}</h4>${ms.length>1?spark(ms.map(x=>x.sources),monthName(ms[0].month),ms[ms.length-1].month===cur?T('district.thisMonth'):monthName(ms[ms.length-1].month)):'<p class="empty">'+T('district.growthPending')+'</p>'}<p class="expl">${esc(story)}</p>
${P.goals.length?`<h4>${T('district.helping')}</h4><div class="chips">${P.goals.map(x=>`<span>${esc(x)}</span>`).join('')}</div>`:''}
${links}
${P.opens.length?`<h4>${T('district.unresolved')}</h4><ul class="rec opens">${P.opens.map(o=>`<li ${o.ref&&TOP['rc_'+o.ref]?`data-go="topic:rc_${esc(o.ref)}"`:''}><span class="ok-${OPEN_CLS[o.k]}"><i></i>${esc(OPEN_TXT[o.k](o))}</span></li>`).join('')}${P.opens_more>0?`<li class="expl">${T('district.moreOpen',{count:P.opens_more})}</li>`:''}</ul>`:''}
<h4>${T('district.saiCan')}</h4><div class="seg" id="auto">${AUTO_KEYS.map((a,i)=>`<button data-a="${i}" aria-pressed="${ai===i}">${T('auto.'+a)}</button>`).join('')}</div>
<p class="expl">${d.autoErr?T('district.autoFailed'):T('district.autoSaved')}</p>
${P.tidy>0&&ai===0&&!NUDGED?`<div class="nudge"><p>${T('district.nudge',{count:P.tidy})}</p><div class="opts"><button class="d-btn d-btn-secondary" data-nd="yes">${T('district.nudgeYes')}</button><button class="d-btn d-btn-ghost" data-nd="no">${T('district.nudgeNo')}</button></div></div>`:''}`}
function topicBlocks(d){
 const row=t=>`<li data-t="${esc(t[0])}">${esc(t[1])}${t[5]?` <span class="rf">${esc(t[5])}</span>`:''}<span>${t[3]?T('map.refinedNode'):T('topic.sources',{count:t[2]})}</span></li>`;
 const cs=d.topics.filter(t=>!t[3]),rs=d.topics.filter(t=>t[3]),more=d.more||[],all=!more.length||KOPEN.has('c:'+d.rid);
 return `<h4>${T('map.conceptsHeading')}</h4>${cs.length?`<ul class="rec">${(all?cs.concat(more):cs).map(row).join('')}</ul>${all?'':`<button type="button" class="d-btn d-btn-ghost" data-kmore="c:${esc(d.rid)}">${T('map.conceptsAll',{count:cs.length+more.length})}</button>`}`:`<p class="empty">${T('map.noConcepts')}</p>`}${rs.length?`<h4>${T('map.refinedHeading')}</h4><ul class="rec">${rs.map(row).join('')}</ul>`:''}`}
function linkSide(k){const end=(id,label,region)=>{const c=ADAPT.concept(id),r=D(RID[region]);return `<li><b>${esc(label)}</b><span>${r?esc(r.l):''}</span></li>${c&&c.description?`<li class="expl">${esc(c.description)}</li>`:''}`};
 return `<small class="over">${T('link.over')}</small><h2>${esc(k.fromLabel)} → ${esc(k.toLabel)}</h2>
<p class="meta">${esc(linkType(k))} · ${esc(linkStatus(k))}${k.cross?' · '+T('link.cross'):''}</p>
${k.confirmed?'':`<p class="expl">${T('link.hypNote')}</p>`}
<h4>${T('link.basis')}</h4><p class="expl">${k.notes?esc(k.notes):T('link.noNotes')}</p><ul class="rec">${end(k.from,k.fromLabel,k.fromRegion)}${end(k.to,k.toLabel,k.toRegion)}</ul>
${k.sources.length?`<h4>${T('link.sources')}</h4><ul class="rec">${k.sources.map(s=>s.go?`<li data-go="${esc(s.go)}"><b>${esc(s.label)}</b></li>`:`<li><b>${esc(s.label)}</b></li>`).join('')}</ul>`:''}
${k.err?`<p class="empty" role="alert">${T('link.rejectFailed')}</p>`:''}
<div class="zrow">${k.confirmed?'':`<button class="d-btn d-btn-secondary" data-kreject${k.busy?' disabled':''}>${T('link.reject')}</button>`}<button class="d-btn d-btn-ghost" data-kclose>${T('link.close')}</button></div>`}
function selLink(id){if(!KALL.some(k=>k.id===id&&!k.gone))return;LSEL=id;starMode();updateUI()}
function rejectLink(k){k.busy=true;k.err=false;renderSide();
 Promise.resolve().then(()=>ADAPT.rejectLink(k.id)).then(()=>{k.gone=true;if(k.g){k.g.remove();k.g=null}if(LSEL===k.id)LSEL=null;updateUI()},()=>{k.busy=false;k.err=true;renderSide()})}
const KOPEN=new Set();
function linksBlock(key,head,list,cap){if(!list.length)return '';const drawn=list.filter(k=>k.g).length,all=KOPEN.has(key)||list.length<=cap;
 return `<h4>${head}</h4><p class="expl">${T('map.linksDrawn',{count:list.length,drawn})}</p><ul class="rec">${(all?list:list.slice(0,cap)).map(linkRow).join('')}</ul>${all?'':`<button type="button" class="d-btn d-btn-ghost" data-kmore="${esc(key)}">${T('map.linksAll',{count:list.length})}</button>`}`}
function setAuto(d,i){NUDGED=true;
 const P=ADAPT.districts&&ADAPT.districts[d.rid];if(!P)return;
 const prev=P.automation;P.automation=AUTO_KEYS[i];d.autoErr=false;renderSide();
 Promise.resolve(ADAPT.setAutomation(d.rid,AUTO_KEYS[i])).catch(()=>{if(P.automation!==AUTO_KEYS[i])return;P.automation=prev;d.autoErr=true;renderSide()})}
/* SAI-383: workspace claims, each claim id once, so a claim in two regions counts once. */
function __claimTotal(){const n=(ADAPT.domains||[]).map(r=>r.totalClaims).find(v=>typeof v==='number');return typeof n==='number'?' · '+T('map.claimsTotal',{count:n}):''}
function renderSide(){const s=$('#mapside');if(FSEL&&LV==='city'){s.innerHTML=frontierSide();return}
 if(LSEL){const k=KALL.find(x=>x.id===LSEL&&!x.gone);if(k){s.innerHTML=linkSide(k);return}LSEL=null}
 if(LV==='city'&&!CSEL){const list=DIST;
  s.innerHTML=`<small class="over">${VIEWMODE==='terrain'?T('map.terrain'):T('map.starMap')}</small><h2>${T('map.now')}</h2><p class="meta">${T('map.areas',{count:list.length})}${__claimTotal()}</p>
${!list.length?`<p class="empty">${T('map.noAreas')}</p><p class="expl"><a class="d-link d-link-hover d-link-primary" data-go="doc:lib">${T('map.importFirst')}</a></p>`:''}
<p class="lead">${T('map.lead')}</p>${__mapStatus()}
<h4>${T('map.style')}</h4><div class="seg" id="vmode"><button type="button" data-vm="star" aria-pressed="${VIEWMODE==='star'}">${T('map.starMap')}</button><button type="button" data-vm="terrain" aria-pressed="${VIEWMODE==='terrain'}">${T('map.terrain')}</button></div>
<p class="expl">${VIEWMODE==='terrain'?T('map.terrainExpl'):T('map.starExpl')}</p>
${frontierList()}${linksBlock('cross',T('map.crossLinks'),kLive().filter(k=>k.cross),12)}${BRIDGES.length?`<h4>${T('map.linksHeading')}</h4><ul class="rec">${BRIDGES.map(b=>`<li data-b="${b.id}"><span class="bl"><i></i>${esc(D(b.a).l)} ↔ ${esc(D(b.b).l)}</span><span>${T('map.sharedSince',{count:b.w,when:b.when})}</span></li>${bridgeNames(b)}`).join('')}</ul>`:''}
<p class="expl" style="margin-top:26px">${T('map.helpHint')}</p>`;return}
 const d=D(FD),brs=BRIDGES.filter(b=>b.a===d.id||b.b===d.id),P=ADAPT.districts?ADAPT.districts[d.rid]:null,
  realLinks=brs.length?`<h4>${T('map.connectsTo')}</h4><ul class="rec">${brs.map(b=>`<li data-b="${b.id}"><span class="bl"><i></i>${esc(D(b.a===d.id?b.b:b.a).l)}</span><span>${T('map.shared',{count:b.w})}</span></li>${bridgeNames(b)}`).join('')}</ul>`:'';
 s.innerHTML=`${LV==='city'?`<div class="zrow"><button class="d-btn d-btn-primary" data-zin>${T('map.enter')}</button><button class="d-btn d-btn-ghost" data-cclose>${T('map.back')}</button></div>`:''}<small class="over">${T('map.area')}</small><h2>${esc(d.l)}</h2>
<p class="meta">${P?esc(districtMeta(d,P)):[T('map.concepts',{count:d.src}),d.nsrc!=null?T('district.sources',{count:d.nsrc}):'',esc(__stockText(d))].filter(Boolean).join(' · ')}</p>
${P?districtBlocks(d,P,realLinks):(d.unp?realLinks:`${realLinks}<p class="empty">${T('map.detailsFailed')}</p>`)}
${d.lkey&&d.nsrc?`<h4>${T('map.originals')}</h4><ul class="rec"><li data-go="shelf:${esc(d.lkey)}">${T('map.seeShelf')}<span>${T('map.shelfCount',{count:d.nsrc})}</span></li><li data-go="shelf:${esc(d.lkey)}" data-to-refine>${T('map.toRefine',{count:d.toRefine||0})}<span>→</span></li>${d.unp&&!ADAPT.library.proposals()?`<li data-go="doc:reorg" data-reorg>${esc(ADAPT.library.reorgLabel())}<span>→</span></li>`:''}</ul>`:''}${topicBlocks(d)}${linksBlock('r:'+d.rid,T('map.conceptLinks'),kLive().filter(k=>k.fromRegion===d.rid||k.toRegion===d.rid),12)}`}
$('#mapside').addEventListener('click',e=>{
 if(e.target.closest('[data-zin]')){CSEL=null;go('district');return}
 if(e.target.closest('[data-cclose]')){clearCsel();return}
 const vm=e.target.closest('[data-vm]');if(vm){setMode(vm.dataset.vm);return}
 const b=e.target.closest('[data-b]');if(b){hlBridge(b.dataset.b);return}
 const km=e.target.closest('[data-kmore]');if(km){KOPEN.add(km.dataset.kmore);renderSide();return}
 if(e.target.closest('[data-kclose]')){LSEL=null;updateUI();return}
 if(e.target.closest('[data-kreject]')){const k=KALL.find(x=>x.id===LSEL);if(k&&!k.busy)rejectLink(k);return}
 const kr=e.target.closest('[data-k]');if(kr){selLink(kr.dataset.k);return}
 const d=D(FD);
 const a=e.target.closest('#auto button');if(a){setAuto(d,+a.dataset.a);return}
 const nd=e.target.closest('[data-nd]');if(nd){if(nd.dataset.nd==='yes')setAuto(d,1);else{NUDGED=true;renderSide()}return}
 const t=e.target.closest('[data-t]');if(t)openMapped(t.dataset.t)});

function setFD(id){FD=id;if(TOP[FT]&&TOP[FT].d!==id)FT=null}
function setFocusClasses(){if(LV!=='city'){CSEL=null;if(TLRESET)TLRESET()}SV.classList.toggle('csel',!!CSEL&&LV==='city');if(LV!=='city'){if(FSEL){FSEL=null;$$('.neb').forEach(n=>n.classList.remove('sel'));FRONTIER.forEach(f=>f.path.classList.remove('on'))}}for(const d of ALL){d.g.classList.toggle('foc',d.id===FD&&(LV!=='city'||!!CSEL));d.g.classList.toggle('open',LV==='district'&&d.id===FD&&!!d.lkey)}declutter(true);const fc=TOP[FT]?.cid;$$('.top').forEach(t=>t.classList.toggle('ft',t.dataset.t===FT||(!!fc&&TOP[t.dataset.t]?.cid===fc)));const on=LV!=='city'||!!CSEL;BRIDGES.forEach(b=>{const x=on&&(b.a===FD||b.b===FD);b.p.classList.toggle('on',x);b.t.classList.toggle('on',x)})
 for(const t of Object.values(TOP))if(t.el)t.el.classList.remove('far');
 for(const k of KLINKS){if(!k.g)continue;const x=on&&(TOP[k.a].d===FD||TOP[k.b].d===FD);k.g.classList.toggle('on',x);k.g.classList.toggle('hl',k.id===LSEL);if(x||k.id===LSEL)for(const e of [k.a,k.b])if(TOP[e].d!==FD)TOP[e].el.classList.add('far')}}
function ctxText(){return T('ctx.about',{name:[docName(DOC),TOP[FT]?.l,D(FD)?.l,T('map.starMap')][ORDER.indexOf(LV)]})}
function updateUI(){

 drawLadder();
 $('#stage').className='lv-'+LV;SV.classList.toggle('lv-city',LV==='city');SV.classList.toggle('lv-district',LV!=='city');
 setFocusClasses();if(LV==='city'||LV==='district')renderSide();
 const hc=$('#hint');if(hc.classList.contains('on')&&hc._h.at!==hintAt())dismissHint();
 $('#ctx').textContent=ctxText();markTL();syncTerrain();v84QueueSync();if(ADAPT.onView)ADAPT.onView(LV==='doc'?DOC:LV)}
$('#ladder').addEventListener('click',e=>{const b=e.target.closest('[data-l]');if(b)go(b.dataset.l)});
function enter(v,from){v.style.transition='none';v.style.transform=from||'none';v.style.opacity=0;v.getBoundingClientRect();/* a layout read, so the transition starts from `from` */v.style.transition='';v.style.transform='none';v.style.opacity=1;v.style.pointerEvents='auto';v.inert=false}
function leave(v,to,origin){v.style.transformOrigin=origin||'50% 45%';v.style.transform=to||'none';v.style.opacity=0;v.style.pointerEvents='none';v.inert=true}
function originOf(e,v){if(!e)return '50% 40%';const r=e.getBoundingClientRect(),q=v.getBoundingClientRect();return `${r.left+r.width/2-q.left}px ${r.top+Math.min(r.height,40)/2-q.top}px`}
async function trans(a,b,fast){const dv=$('#docView'),tv=$('#topicView'),mv=$('#mapView'),T=fast?.6:1;
 if(a==='doc'&&b==='topic'){FD=TOP[FT].d;const s=$('#doc .s.focus')||$(`#doc [data-topic="${FT}"]`),o=originOf(s,dv);leave(dv,'scale(.9)',o);renderTopic();$('#topicView .grid').scrollTop=0;tv.style.transformOrigin=o;enter(tv,'scale(1.06)');LV='topic';updateUI();await sleep(650*T)}
 else if(a==='topic'&&b==='district'){/* No FT: setFD already chose another region. */const t=TOP[FT];if(t)FD=t.d;leave(tv,'scale(.5)',originOf($('#mini'),tv));Object.assign(cam,t?camTopic(t):camDist(D(FD)));LV='district';updateUI();applyCam();enter(mv,'none');await tween(camDist(D(FD)),1150*T)}
 else if(a==='district'&&b==='city'){LV='city';updateUI();await tween(camCity(),950*T)}
 else if(a==='city'&&b==='district'){LV='district';updateUI();await tween(camDist(D(FD)),950*T)}
 else if(a==='district'&&b==='topic'){const p=tween(camTopic(TOP[FT]),800*T);await sleep(430*T);leave(mv,'none');renderTopic();$('#topicView .grid').scrollTop=0;tv.style.transformOrigin='50% 45%';enter(tv,'scale(.86)');LV='topic';updateUI();await p}
 else if(a==='topic'&&b==='doc'){leave(tv,'scale(1.06)');enter(dv,'scale(.92)');LV='doc';updateUI();await sleep(620*T)}}
async function go(lv){if(lv==='topic'&&!TOP[FT])lv='city';else if(lv==='district'&&!D(FD))lv='city';
 if(busy||lv===LV)return;
 if(LV==='doc'&&v84Restart(lv==='city'?{kind:'city'}:lv==='district'?{kind:'district',d:v84Sid(FD)}:{kind:'topic',t:FT}))return;
 busy=true;
 if(lv==='district'){const d=D(FD);if(d&&d.rid)recordDepthEvent(d.rid,'openDistrict')}
 try{const a=ORDER.indexOf(LV),b=ORDER.indexOf(lv);
  if(a>=2&&b===0){leave($('#mapView'),'scale(1.04)');enter($('#docView'),'scale(.92)');LV='doc';updateUI();await sleep(620)}
  else if(b-a>=2){leave(a===0?$('#docView'):$('#topicView'),'scale(.94)');LV=lv;updateUI();Object.assign(cam,lv==='city'?camCity():camDist(D(FD)));applyCam();enter($('#mapView'),'scale(1.04)');await sleep(650)}
  else{const st=b>a?1:-1;for(let i=a;i!==b;i+=st)await trans(ORDER[i],ORDER[i+st],Math.abs(b-a)>1)}}
 finally{busy=false}}
const part=r=>{const i=r.indexOf(':');return i<0?[r,'']:[r.slice(0,i),r.slice(i+1)]};
function here(){return LV==='city'?'city':LV==='district'?'district:'+FD:LV==='topic'?'topic:'+FT:DOC==='shelf'?'shelf:'+LIB.T:DOC==='src'?'src:'+LIB.S:DOC==='refined'?'refined:'+LIB.R:'doc:'+DOC}
const libRoute=(k,id)=>({view:k,shelf:k==='shelf'?id:null,source:k==='src'?id:null,domain:null,refined:k==='refined'?id:null});
const around=(k,id)=>ADAPT.library.around(libRoute(k,id));
const onMap=key=>{const d=DIST.find(x=>x.lkey&&x.lkey===key);return d?'district:'+d.id:'city'};
const drawnRefined=id=>Object.values(TOP).find(t=>t.rf&&t.rf===id);
const UP={
 city:()=>null,
 doc:id=>id==='intake'||id==='reorg'?'doc:lib':null,
 district:()=>'city',
 topic:id=>TOP[id]?'district:'+TOP[id].d:'city',
 shelf:onMap,
 src:id=>{const a=around('src',id);return !a.ready?null:a.shelf?'shelf:'+a.shelf:'city'},
 refined:id=>{const t=drawnRefined(id);if(t)return 'district:'+t.d;const a=around('refined',id);return !a.ready?null:a.shelf?onMap(a.shelf):'city'}};
function districtDown(id){const d=D(id);if(!d)return null;const ts=d.topics,t=TOP[FT]&&TOP[FT].d===id?FT:ts.length===1?ts[0][0]:null;return t?'topic:'+t:!ts.length&&d.lkey?'shelf:'+d.lkey:null}
const DOWN={
 city:()=>CSEL?'district:'+CSEL:null,
 district:districtDown,
 shelf:id=>{const f=around('shelf',id).first;return f?'src:'+f:null},
 src:id=>{const r=around('src',id).refined;return r?'refined:'+r:null}};
function parentOf(r){const[k,id]=part(r);return UP[k]?UP[k](id):'city'}
function childOf(r){const[k,id]=part(r);return DOWN[k]?DOWN[k](id):null}
const zoomable=()=>LV!=='doc'||LIBDOCS.has(DOC);
function zoomOut(){if(!zoomable())return;if(LV==='city'&&CSEL){clearCsel();return}const r=parentOf(here());if(r)v84Go(r)}
function zoomIn(){if(!zoomable())return;const r=childOf(here());if(r)v84Go(r);else if(pickFirst())hint('pick','hint.pick')}
function pickFirst(){return LV==='district'&&!!D(FD)&&D(FD).topics.length>0}
function syncZoom(){$('#zoom').hidden=!zoomable();$('#composer').hidden=LV==='doc'&&DOC==='chats';const h=here(),o=!(LV==='city'&&CSEL)&&!parentOf(h),i=!childOf(h)&&!pickFirst(),zi=$('#zin'),zo=$('#zout');
 zo.setAttribute('aria-disabled',String(o));zi.setAttribute('aria-disabled',String(i));
 zi.dataset.i18nTitle=i&&LV==='city'?'zoom.pickRegion':'zoom.in';zi.title=T(zi.dataset.i18nTitle)}
function drawLadder(){$('#ladder').innerHTML=v84Breadcrumb();syncZoom()}
$('#zout').onclick=zoomOut;$('#zin').onclick=zoomIn;$('#mini').onclick=()=>go('district');
let wheelT=0,drag=null,dragMoved=false;
SV.addEventListener('wheel',e=>{e.preventDefault();const now=Date.now();if(now-wheelT<700||busy)return;wheelT=now;
 const hd=e.target.closest&&e.target.closest('.dist'),ht=e.target.closest&&e.target.closest('.top');
 if(e.deltaY>0)zoomOut();else if(LV==='city'&&hd&&D(hd.dataset.id).side!=='you'){setFD(hd.dataset.id);go('district')}
 else if(LV==='district'){const hit=ht&&TOP[ht.dataset.t]&&TOP[ht.dataset.t].d===FD?ht.dataset.t:null;if(hit)openMapped(hit);else zoomIn()}},{passive:false});
$('#stage').addEventListener('wheel',e=>{if(!e.ctrlKey||LV==='city'||LV==='district')return;e.preventDefault();const now=Date.now();if(now-wheelT<700)return;wheelT=now;if(e.deltaY>0)zoomOut();else zoomIn()},{passive:false});
SV.addEventListener('mousedown',e=>{drag={x:e.clientX,y:e.clientY,cx:cam.x,cy:cam.y};dragMoved=false});
__on(window,'mousemove',e=>{if(!drag)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;if(Math.abs(dx)+Math.abs(dy)>4)dragMoved=true;if(dragMoved){cam.x=drag.cx-dx/cam.k;cam.y=drag.cy-dy/cam.k;applyCam()}});
__on(window,'mouseup',()=>{drag=null;setTimeout(()=>dragMoved=false,0)});
SV.addEventListener('click',e=>{if(dragMoved||busy)return;if(e.target.closest('.intake')){goTo('doc:intake');return}const kl=e.target.closest('.clink');if(kl){selLink(kl.dataset.k);return}const t=e.target.closest('.top'),d=e.target.closest('.dist');
 if(LSEL){LSEL=null;if(!t&&!d){updateUI();return}}
 if(t&&LV==='district'&&TOP[t.dataset.t]&&TOP[t.dataset.t].d===FD){openMapped(t.dataset.t);return}
 if(e.target.closest('[data-ystart]')){ADAPT.startTour();return}
 if(d&&D(d.dataset.id).side==='you'){openYou(D(d.dataset.id));return}
 if(d&&LV==='district'&&d.dataset.id===FD&&D(FD).lkey){goTo('shelf:'+D(FD).lkey);return}
 if(d){if(LV==='city'){CSEL=d.dataset.id;setFD(CSEL);updateUI();const dd=D(CSEL);hint('select','hint.select');if(BRIDGES.some(b=>b.a===dd.id||b.b===dd.id))hint('bridge','hint.bridge');return}setFD(d.dataset.id);updateUI();tween(camDist(D(FD)),800);return}
 if(LV==='city'&&CSEL&&!e.target.closest('.neb'))clearCsel()});
SV.addEventListener('dblclick',e=>{const d=e.target.closest('.dist');if(!d||busy)return;const dd=D(d.dataset.id);if(dd.side==='you')return;CSEL=null;setFD(dd.id);if(LV==='city')go('district');else{updateUI();tween(camDist(dd),800)}});
SV.addEventListener('mouseover',e=>{if(e.target.closest('.neb'))hint('frontier','hint.frontier')});

let FSEL=null;
const NEAR=f=>D(f.near)||{x:0,y:0,l:'Sai'};
const FR_DONE_KEY='sai.frontier.done.v1';
function frDoneLoad(){try{return JSON.parse(wkStore.get(FR_DONE_KEY)||'{}')||{}}catch{return{}}}
function frDoneSave(map){wkStore.set(FR_DONE_KEY,JSON.stringify(map))}
function frKey(u){return String(u.id||u.question||'')}
const FRONTIER=(ADAPT.unknowns||[]).map((u,i,a)=>{
 const done=frDoneLoad()[frKey(u)];
 return{id:'u'+i,key:frKey(u),l:u.question.length>14?u.question.slice(0,14)+'…':u.question,ang:a.length===1?0:-60+i*120/(a.length-1),orb:650,near:RID[u.near]||null,asked:u.asked,q:u.question,state:done?'hidden':undefined};
});
function fpos(f){const a=f.ang*Math.PI/180;return{x:Math.cos(a)*f.orb,y:Math.sin(a)*f.orb*.92}}
const frontierSub=f=>T('frontier.sub',{count:f.asked});
function hideFrontier(f){f.state='hidden';if(f.g){f.g.classList.add('hidden');f.path.classList.add('hidden')}}
function markFrontierDone(f,how){const map=frDoneLoad();map[f.key]=how||'explored';frDoneSave(map);hideFrontier(f)}
function buildFrontier(){
 SV.querySelector('defs').insertAdjacentHTML('beforeend',`<radialGradient id="nebG"><stop offset="0" stop-color="#9d8cff" stop-opacity=".32"/><stop offset=".5" stop-color="#6fd3c4" stop-opacity=".11"/><stop offset="1" stop-color="#6fd3c4" stop-opacity="0"/></radialGradient>`);
 const g=el('g',{id:'frL'});WORLD.insertBefore(g,WORLD.firstChild);const R=rng(5);
 for(const f of FRONTIER){const p=fpos(f),n=NEAR(f);f.x=p.x;f.y=p.y;
  f.path=el('path',{class:'fpath',d:`M${n.x.toFixed(1)} ${n.y.toFixed(1)}L${p.x.toFixed(1)} ${p.y.toFixed(1)}`},g);
  const ng=el('g',{class:'neb','data-fr':f.id,transform:`translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`},g);f.g=ng;
  el('circle',{r:80,fill:'url(#nebG)',class:'nglow'},ng);
  for(let i=0;i<8;i++){const a=R()*6.283,r=12+R()*46;el('circle',{cx:(Math.cos(a)*r).toFixed(1),cy:(Math.sin(a)*r).toFixed(1),r:(.8+R()*1.5).toFixed(1),class:'nstar'},ng)}
  el('circle',{r:28,class:'nring'},ng);el('text',{class:'nq'},ng).textContent='?';
  f.lab=el('text',{x:40,y:-7,class:'nl'},ng);f.lab.textContent=f.l;
  f.sub=el('text',{x:40,y:11,class:'ns'},ng);f.sub.textContent=frontierSub(f);
  if(f.state==='hidden')hideFrontier(f)}
}
function frontierList(){const fs=FRONTIER.filter(f=>f.state!=='hidden');if(!fs.length)return '';
 return `<h4>${T('frontier.heading')}</h4><ul class="rec">${fs.map(f=>`<li data-fr="${f.id}"><span class="bl"><i class="nb"></i>${esc(f.l)}</span><span>${T('frontier.asked',{count:f.asked})}</span></li>`).join('')}</ul>`}
function frontierSide(){const f=FRONTIER.find(x=>x.id===FSEL);if(!f||f.state==='hidden')return '';
 const act=`<div class="opts" style="margin-top:22px" data-testid="v84-frontier-acts"><button type="button" class="d-btn d-btn-primary" data-fx="go">${T('frontier.go')}</button><button type="button" class="d-btn d-btn-secondary" data-fx="add">${T('frontier.add')}</button></div>`;
 return `<small class="over">${T('frontier.over')}</small><h2>${esc(f.l)}</h2><p class="meta">${f.near?T('frontier.near',{name:esc(NEAR(f).l)}):''}${T('frontier.youAsked',{count:f.asked})}</p>
<p class="lead">${T('frontier.lead')}</p>
<h4>${T('frontier.asked2')}</h4><p class="qline2">${T('frontier.question',{q:esc(f.q)})}</p>
<h4>${T('frontier.whyHeading')}</h4><p class="expl">${esc(T('frontier.why',{count:f.asked}))}</p>
<h4>${T('frontier.forward')}</h4><ul class="rec"><li><a class="d-link d-link-hover d-link-primary" data-go="doc:lib">${T('frontier.import')}</a></li></ul>
${act}<div class="opts" style="margin-top:20px"><button type="button" class="d-btn d-btn-ghost" data-fx="close">${T('map.back')}</button></div>`}
function selFrontier(id){CSEL=null;starMode();hint('frontier','hint.frontier');FSEL=id;$$('.neb').forEach(n=>n.classList.toggle('sel',n.dataset.fr===id));
 const f=FRONTIER.find(x=>x.id===id),n=NEAR(f);FRONTIER.forEach(x=>x.path.classList.toggle('on',x.id===id));updateUI();
 const W=SV.clientWidth,H=SV.clientHeight,x0=Math.min(0,n.x,f.x)-140,x1=Math.max(n.x,f.x)+260,y0=Math.min(0,n.y,f.y)-130,y1=Math.max(0,n.y,f.y)+130,k=Math.min(1.25,(W-80)/(x1-x0),(H-220)/(y1-y0));
 tween({x:(x0+x1)/2,y:(y0+y1)/2+40/k,k},900)}
function frClose(){FSEL=null;$$('.neb').forEach(n=>n.classList.remove('sel'));FRONTIER.forEach(x=>x.path.classList.remove('on'));updateUI();tween(camCity(),900)}
function frAct(a){const f=FRONTIER.find(x=>x.id===FSEL);if(!f)return;
 if(a==='close'){frClose();return}
 if(a==='go'){markFrontierDone(f,'explored');ADAPT.send(T('frontier.researchCue',{q:f.q}));frClose();return}
 if(a==='add'){markFrontierDone(f,'importing');frClose();goTo('doc:lib');return}
 renderSide()}
SV.addEventListener('click',e=>{const n=e.target.closest('.neb');if(n&&!dragMoved){const f=FRONTIER.find(x=>x.id===n.dataset.fr);if(f&&f.state==='hidden')return;selFrontier(n.dataset.fr)}});
$('#mapside').addEventListener('click',e=>{
 const fr=e.target.closest('[data-fr]');if(fr){selFrontier(fr.dataset.fr);return}
 const fx=e.target.closest('[data-fx]');if(fx)frAct(fx.dataset.fx)});

const rad=a=>a*Math.PI/180;
let ORB='idle',ORBTXT='',MORB=null;

function orbHTML(c){return `<span class="orbx ${c}"><i class="core"></i><i class="ring"></i><i class="dot"></i><i class="dot"></i><i class="dot"></i><i class="adot"></i></span>`}
function setOrb(s,text){ORB=s;ORBTXT=text||'';ROOT.dataset.orb=s;ROOT.classList.toggle('busy',s==='think'||s==='answer');
 const t=text||T('orb.'+s),p=$('#pstat');if(p.textContent!==t)p.textContent=t;const h=$('#hstat');if(h){if(h.textContent!==t)h.textContent=t;h.dataset.s=s}updateMapOrb()}
function ambient(){setOrb('idle');renderTL()}
function initMapOrb(){const og=$('.orb');if(!og)return;
 SV.querySelector('defs').insertAdjacentHTML('beforeend',`<radialGradient id="ogc" cx="36%" cy="30%" r="78%"><stop offset="0" stop-color="#e2edff"/><stop offset=".3" stop-color="#86b4ff"/><stop offset=".75" stop-color="#3a66d4"/><stop offset="1" stop-color="#1c2e78"/></radialGradient><radialGradient id="oga" cx="36%" cy="30%" r="78%"><stop offset="0" stop-color="#fff1d6"/><stop offset=".3" stop-color="#f6c06a"/><stop offset=".75" stop-color="#c27a1e"/><stop offset="1" stop-color="#6b3c0c"/></radialGradient>`);
 const cg=el('g',{class:'octxg'});WORLD.insertBefore(cg,$('#gdist'));
 MORB={g:og,core:og.querySelector('.ocore'),cg,ell:el('ellipse',{rx:120,ry:36,transform:'rotate(-18)',class:'othink'},og),tp:[0,1,2,3].map(()=>el('circle',{r:4.5,class:'otp'},og)),
  askr:el('circle',{r:100,class:'oaskr'},og),ad:el('circle',{r:6.5,class:'oad'},og)};
 og.appendChild(MORB.core);updateMapOrb()}
function updateMapOrb(){if(!MORB)return;const s=ORB;MORB.core.setAttribute('fill',s==='answer'?'url(#ogc)':s==='new'?'url(#oga)':'url(#og)');
 ['idle','think','answer','new'].forEach(x=>MORB.g.classList.toggle('st-'+x,x===s));
 MORB.cg.innerHTML=''}
function orbLoop(now){const T=RM?0:now/1000,rot=-18*Math.PI/180,cr=Math.cos(rot),sr=Math.sin(rot);
 if(ORB==='think'||ORB==='new')for(const o of $$('.orbx')){const w=o.clientWidth;if(w<20)continue;
  o.querySelectorAll('.dot').forEach((d,i)=>{const a=T*(1.15+i*.22)+i*2.1,x=Math.cos(a)*w*.95,y=Math.sin(a)*w*.31;d.style.transform=`translate(${(x*cr-y*sr).toFixed(1)}px,${(x*sr+y*cr).toFixed(1)}px)`;d.style.zIndex=Math.sin(a)>0?2:0});
  const ad=o.querySelector('.adot'),a=T*.7;ad.style.transform=`translate(${(Math.cos(a)*w*.85).toFixed(1)}px,${(Math.sin(a)*w*.85).toFixed(1)}px)`}
 if(MORB&&(ORB==='think'||ORB==='new')){MORB.tp.forEach((c,i)=>{const a=T*(1.1+i*.18)+i*1.6,x=Math.cos(a)*120,y=Math.sin(a)*36;c.setAttribute('cx',(x*cr-y*sr).toFixed(1));c.setAttribute('cy',(x*sr+y*cr).toFixed(1))});
  const a=T*.55;MORB.ad.setAttribute('cx',(Math.cos(a)*100).toFixed(1));MORB.ad.setAttribute('cy',(Math.sin(a)*100).toFixed(1))}
 __raf(orbLoop)}
__raf(orbLoop);



function drawYou(){const g=el('g',{class:'yside'},$('#gdist')),at=(a,r)=>({x:(YOU.x+Math.cos(rad(a))*r).toFixed(1),y:(Math.sin(rad(a))*r).toFixed(1)});
 const seen=new Set();for(const d of YOU_SIDE){if(seen.has(d.layer))continue;seen.add(d.layer);const p=at(d.capA,d.capR);const lab=el('text',{...p,class:'cap ycap','data-i18n':'map.youLayer.'+d.layer},g);lab.textContent=T('map.youLayer.'+d.layer);YCAPS.push({lab,la:[+p.x,+p.y],lb:null})}
 if(YOU_SIDE.length){const arc=r=>{const p=a=>[(YOU.x+Math.cos(rad(a))*r).toFixed(1),(Math.sin(rad(a))*r).toFixed(1)],[x0,y0]=p(YOU_SPAN[0]-5),[x1,y1]=p(YOU_SPAN[1]+5);return `M${x0} ${y0}A${r} ${r} 0 0 1 ${x1} ${y1}`};
  YOU_RINGS.forEach((r,i)=>{const key='map.youBand.'+['recent','year','past'][i],x=YOU.x+Math.cos(rad(YOU_SPAN[1]+7))*r+8,y=Math.sin(rad(YOU_SPAN[1]+7))*r-8;el('path',{d:arc(r),class:'yring'},g);
   const lab=el('text',{x:x.toFixed(1),y:y.toFixed(1),class:'orbl yl','data-i18n':key},g);lab.textContent=T(key);YCAPS.push({lab,la:[x,y],lb:null})});
  return}
 el('text',{x:YOU.x,y:-36,class:'yempty','data-i18n':ADAPT.you?'map.youEmpty':'map.youFailed'},g);
 if(ADAPT.you)el('text',{x:YOU.x,y:-36,class:'ystart','data-ystart':'','data-i18n':'map.youStart'},g)}
function openYou(d){openClaim(d.claim)}
let CLAIMSEQ=0;
async function openClaim(id){const seq=++CLAIMSEQ;await openDoc('self');const t0=performance.now(),grid=$('#docView .grid');if(grid)grid.scrollTop=0;let tabbed=false;
 const find=()=>{if(__dead||seq!==CLAIMSEQ||DOC!=='self'||LV!=='doc')return;const tab=$('#about-tab-sai');if(tab&&!tabbed){tabbed=true;if(tab.getAttribute('aria-selected')!=='true')tab.click();$('#v84self [data-pending-only][aria-checked="true"]')?.click()}
  const row=$$('#v84self [data-claim-id]').find(x=>x.dataset.claimId===id);
  if(row){row.scrollIntoView({block:'center',behavior:RM?'auto':'smooth'});row.classList.add('v84r-claimfocus');setTimeout(()=>row.classList.remove('v84r-claimfocus'),3200);return}
  if(performance.now()-t0<5000)setTimeout(find,100)};find()}

let VIEWMODE='star';
function starMode(){if(VIEWMODE!=='star'){VIEWMODE='star';syncTerrain()}}
function setMode(m){if(m===VIEWMODE)return;if(TLRESET)TLRESET();if(m==='terrain'){if(FSEL){FSEL=null;$$('.neb').forEach(n=>n.classList.remove('sel'));FRONTIER.forEach(f=>f.path.classList.remove('on'))}}
 VIEWMODE=m;if(m==='star'){Object.assign(cam,camCity());applyCam()}$('#terrain').dataset.ok='';updateUI()}
function syncTerrain(redraw){const t=$('#terrain');if(!t)return;const on=VIEWMODE==='terrain'&&LV==='city';t.classList.toggle('on',on);SV.classList.toggle('dimmed',on);
 if(on){Object.assign(cam,camCity());applyCam();if(redraw||!t.dataset.ok)drawTerrainV8()}}
function drawTerrainV8(){if(TLRESET)TLRESET();const box=$('#terrain'),W=box.clientWidth,H=box.clientHeight;if(!W||!H)return;box.dataset.ok=1;
 const light=ROOT.dataset.theme==='light',list=DIST.filter(d=>d.side==='k');
 let x0=-80,x1=80,y0=-80,y1=80;for(const p of [...list,...FRONTIER.filter(f=>f.state!=='hidden').map(f=>({...fpos(f),r:50}))]){x0=Math.min(x0,p.x-p.r-50);x1=Math.max(x1,p.x+p.r+130);y0=Math.min(y0,p.y-p.r-50);y1=Math.max(y1,p.y+p.r+50)}
 const kk=Math.min(.8,(W-90)/(x1-x0),(H-190)/(y1-y0)),c={x:(x0+x1)/2,y:(y0+y1)/2+30/kk,k:kk},tx=x=>(x-c.x)*c.k+W/2,ty=y=>(y-c.y)*c.k+H/2;
 const pts=list.map(d=>{const known=typeof d.stock==='number'?d.stock:null;const area=Math.max(1,known==null?1:known);const th=d.mat||{peak:0,maturity:null,insufficient:true};const amp=th.maturity==null&&th.peak===0?0:(.35+th.peak)/1.35;return{d,x:tx(d.x),y:ty(d.y),A:amp,sig:(28+Math.sqrt(area)*3.2)*c.k,mat:th,peak:th.peak,stock:known,glow:d.glow??0.25}});
 const g=5,nx=Math.ceil(W/g)+1,ny=Math.ceil(H/g)+1,F=new Float32Array(nx*ny);
 for(let j=0;j<ny;j++)for(let i=0;i<nx;i++){const x=i*g,y=j*g;let v=0;for(const p of pts){const dx=x-p.x,dy=y-p.y,s2=2*p.sig*p.sig;if(dx*dx+dy*dy<s2*9)v+=p.A*Math.exp(-(dx*dx+dy*dy)/s2)}F[j*nx+i]=Math.min(1,v)}
 const PAL=light?[[248,247,252],[237,234,252],[222,216,251],[200,191,247],[172,160,241],[142,127,232],[113,97,221],[88,71,201]]:[[10,10,19],[22,19,48],[36,30,86],[55,45,130],[82,69,178],[118,104,224],[160,148,250],[210,203,255]];
 const ST=[0,.07,.16,.28,.42,.58,.76,.95],col=v=>{let b=0;while(b<ST.length-2&&v>ST[b+1])b++;const f=Math.min(1,Math.max(0,(v-ST[b])/(ST[b+1]-ST[b]))),A=PAL[b],B=PAL[b+1];return[A[0]+(B[0]-A[0])*f,A[1]+(B[1]-A[1])*f,A[2]+(B[2]-A[2])*f]};
 const sm=document.createElement('canvas');sm.width=nx;sm.height=ny;const sx=sm.getContext('2d'),im=sx.createImageData(nx,ny);
 for(let j=0;j<ny;j++)for(let i=0;i<nx;i++){const v=F[j*nx+i],cc=col(v),sl=(F[j*nx+Math.min(nx-1,i+1)]-F[j*nx+Math.max(0,i-1)])-(F[Math.min(ny-1,j+1)*nx+i]-F[Math.max(0,j-1)*nx+i]),sh=light?1:1+Math.max(-.3,Math.min(.3,sl*9)),o=(j*nx+i)*4;
  im.data[o]=cc[0]*sh;im.data[o+1]=cc[1]*sh;im.data[o+2]=cc[2]*sh;im.data[o+3]=light?Math.min(255,v*2200):(v<.02?0:Math.min(255,v*5000))}
 sx.putImageData(im,0,0);const cv=document.createElement('canvas'),dpr=devicePixelRatio||1;cv.width=W*dpr;cv.height=H*dpr;const cx=cv.getContext('2d');cx.imageSmoothingEnabled=true;cx.drawImage(sm,0,0,nx*g*dpr,ny*g*dpr);
 const LVLS=[.06,.14,.24,.36,.5,.66,.82],contour=L=>{let d='';for(let j=0;j<ny-1;j++)for(let i=0;i<nx-1;i++){const a=F[j*nx+i],b=F[j*nx+i+1],e2=F[(j+1)*nx+i+1],e=F[(j+1)*nx+i];const k=(a>L?8:0)|(b>L?4:0)|(e2>L?2:0)|(e>L?1:0);if(k===0||k===15)continue;
  const x=i*g,y=j*g,t=(p,q)=>(L-p)/(q-p),Tp=[x+g*t(a,b),y],Rp=[x+g,y+g*t(b,e2)],Bp=[x+g*t(e,e2),y+g],Lp=[x,y+g*t(a,e)],sg=(p,q)=>{d+=`M${p[0].toFixed(1)} ${p[1].toFixed(1)}L${q[0].toFixed(1)} ${q[1].toFixed(1)}`};
  switch(k){case 1:case 14:sg(Lp,Bp);break;case 2:case 13:sg(Bp,Rp);break;case 3:case 12:sg(Lp,Rp);break;case 4:case 11:sg(Tp,Rp);break;case 5:sg(Lp,Tp);sg(Bp,Rp);break;case 6:case 9:sg(Tp,Bp);break;case 7:case 8:sg(Lp,Tp);break;case 10:sg(Tp,Rp);sg(Lp,Bp);break}}return d};
 let s=`<svg width="${W}" height="${H}"${pts.length>12?' class="dense"':''}>`;LVLS.forEach((L,i)=>{s+=`<path class="tctr${i%2?' major':''}" style="--i:${i}" d="${contour(L)}"/>`});
 for(const b of BRIDGES){const a=D(b.a),bb=D(b.b);if(!a||!bb||a.side!=='k'||bb.side!=='k')continue;const x0=tx(a.x),y0=ty(a.y),x1=tx(bb.x),y1=ty(bb.y);s+=`<path class="tridge" d="M${x0.toFixed(1)} ${y0.toFixed(1)}L${x1.toFixed(1)} ${y1.toFixed(1)}" style="stroke-width:${Math.max(1,edgeStrength(b.w||0)*.6).toFixed(1)}px"/>`}
 for(const p of pts){
  s+=`<g data-dist="${p.d.id}" class="tpeak" style="--tg:${p.glow};--i:${pts.indexOf(p)}"><circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${Math.max(10,8+p.glow*10).toFixed(1)}" class="tglow"/><text x="${p.x.toFixed(1)}" y="${(p.y-7).toFixed(1)}" class="tpk" text-anchor="middle">▲ ${esc(p.d.l)}</text><text x="${p.x.toFixed(1)}" y="${(p.y+10).toFixed(1)}" class="tps" text-anchor="middle">${esc(__stockText(p.d))}</text></g>`}
 for(const f of FRONTIER){if(f.state==='hidden')continue;const q=fpos(f),x=tx(q.x),y=ty(q.y),r=Math.max(22,38*c.k);
  s+=`<g data-fr="${f.id}" class="tfogg"><circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${(r*2.1).toFixed(1)}" class="tfogglow"/><circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r.toFixed(1)}" class="tfog"/><text x="${x.toFixed(1)}" y="${(y+4).toFixed(1)}" class="tfl" text-anchor="middle">${T('map.terrainFog')} · ${esc(f.l)}</text></g>`}
 s+=`<circle cx="${tx(0).toFixed(1)}" cy="${ty(0).toFixed(1)}" r="10" class="tsai"/><text x="${tx(0).toFixed(1)}" y="${(ty(0)+26).toFixed(1)}" class="tps" text-anchor="middle">Sai</text>`;
 s+=tx(YOU.x)>20?`<circle cx="${tx(YOU.x).toFixed(1)}" cy="${ty(0).toFixed(1)}" r="9" class="tyou"/><text x="${tx(YOU.x).toFixed(1)}" y="${(ty(0)+25).toFixed(1)}" class="tps" text-anchor="middle">${T('map.you')}</text></svg>`:`<text x="24" y="${(ty(0)+4).toFixed(1)}" class="tps" style="font-size:12px">${T('map.youLeft')}</text></svg>`;
 box.innerHTML='';cv.style.cssText='position:absolute;inset:0;width:100%;height:100%';const tin=document.createElement('div');tin.className='tin';box.appendChild(tin);tin.appendChild(cv);tin.insertAdjacentHTML('beforeend',s);TZ={x:0,y:0,k:1};applyTZ();box.insertAdjacentHTML('beforeend',`<div class="tcorner">${T('map.terrainHint')}</div>`)}
$('#terrain').addEventListener('click',e=>{if(tMoved)return;const p=e.target.closest('[data-dist]');if(p){CSEL=p.dataset.dist;setFD(CSEL);updateUI();return}
 const f=e.target.closest('[data-fr]');if(f){starMode();selFrontier(f.dataset.fr)}});
__on(window,'resize',()=>{const t=$('#terrain');if(t){t.dataset.ok='';syncTerrain()}});

const CORE={
 idle:{energy:.16,turb:.1,breath:.1,rim:.38,inner:.24,spec:.4,halo:.16,orbit:0,deep:'#14122a',light:'#b9aaff'},
 think:{energy:.55,turb:.34,breath:.24,rim:.7,inner:.52,spec:.5,halo:.32,orbit:.5,deep:'#1a1440',light:'#cbb8ff'},
 answer:{energy:.42,turb:.22,breath:.18,rim:.8,inner:.44,spec:.45,halo:.52,orbit:.45,deep:'#101a33',light:'#8fb4ff'},
 new:{energy:.5,turb:.18,breath:.2,rim:.9,inner:.48,spec:.48,halo:.6,orbit:.6,deep:'#241a0e',light:'#ffc47a'}};
const hex3=h=>[1,3,5].map(i=>parseInt(h.slice(i,i+2),16)/255);
const GLO={gl:null,cv:null,u:{},P:null,deep:null,light:null,el:0,last:0};
const ORINGS=[{tilt:[Math.PI/2.15,0,.42],r:1.52,pts:[0,2.3]},{tilt:[Math.PI/1.72,.5,-.3],r:1.78,pts:[1.1]}];
function initGLOrb(){const S=320,cv=document.createElement('canvas');cv.width=cv.height=S;
 const gl=cv.getContext('webgl',{premultipliedAlpha:true,alpha:true,antialias:false});if(!gl)return;
 const VS='attribute vec2 p;varying vec2 v;void main(){v=p;gl_Position=vec4(p,0.,1.);}';
 const FS=`precision highp float;varying vec2 v;
uniform float uTime,uBreathSpeed,uTurb,uEnergy,uRim,uInner,uSpec,uHalo,uScale;uniform vec3 uDeep,uLight,uIrid;

  vec3 mod289(vec3 x){ return x - floor(x * (1.0 / 289.0)) * 289.0; }
  vec4 mod289(vec4 x){ return x - floor(x * (1.0 / 289.0)) * 289.0; }
  vec4 permute(vec4 x){ return mod289(((x * 34.0) + 1.0) * x); }
  vec4 taylorInvSqrt(vec4 r){ return 1.79284291400159 - 0.85373472095314 * r; }

  float snoise(vec3 v){
    const vec2 C = vec2(1.0 / 6.0, 1.0 / 3.0);
    const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
    vec3 i  = floor(v + dot(v, C.yyy));
    vec3 x0 = v - i + dot(i, C.xxx);
    vec3 g = step(x0.yzx, x0.xyz);
    vec3 l = 1.0 - g;
    vec3 i1 = min(g.xyz, l.zxy);
    vec3 i2 = max(g.xyz, l.zxy);
    vec3 x1 = x0 - i1 + C.xxx;
    vec3 x2 = x0 - i2 + C.yyy;
    vec3 x3 = x0 - D.yyy;
    i = mod289(i);
    vec4 p = permute(permute(permute(
              i.z + vec4(0.0, i1.z, i2.z, 1.0))
            + i.y + vec4(0.0, i1.y, i2.y, 1.0))
            + i.x + vec4(0.0, i1.x, i2.x, 1.0));
    float n_ = 0.142857142857;
    vec3 ns = n_ * D.wyz - D.xzx;
    vec4 j = p - 49.0 * floor(p * ns.z * ns.z);
    vec4 x_ = floor(j * ns.z);
    vec4 y_ = floor(j - 7.0 * x_);
    vec4 x = x_ * ns.x + ns.yyyy;
    vec4 y = y_ * ns.x + ns.yyyy;
    vec4 h = 1.0 - abs(x) - abs(y);
    vec4 b0 = vec4(x.xy, y.xy);
    vec4 b1 = vec4(x.zw, y.zw);
    vec4 s0 = floor(b0) * 2.0 + 1.0;
    vec4 s1 = floor(b1) * 2.0 + 1.0;
    vec4 sh = -step(h, vec4(0.0));
    vec4 a0 = b0.xzyw + s0.xzyw * sh.xxyy;
    vec4 a1 = b1.xzyw + s1.xzyw * sh.zzww;
    vec3 p0 = vec3(a0.xy, h.x);
    vec3 p1 = vec3(a0.zw, h.y);
    vec3 p2 = vec3(a1.xy, h.z);
    vec3 p3 = vec3(a1.zw, h.w);
    vec4 norm = taylorInvSqrt(vec4(dot(p0, p0), dot(p1, p1), dot(p2, p2), dot(p3, p3)));
    p0 *= norm.x; p1 *= norm.y; p2 *= norm.z; p3 *= norm.w;
    vec4 m = max(0.6 - vec4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.0);
    m = m * m;
    return 42.0 * dot(m * m, vec4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3)));
  }

void main(){
 vec2 q=v*2.1;float r=length(q);
 float outside=max(r-1.02*uScale,0.);
 float rim=exp(-pow(outside/0.085,1.7)),bloom=exp(-pow(outside/0.34,1.5)),wash=exp(-pow(outside/1.15,1.35));
 float glow=(rim*.42+bloom*.38+wash*.2)*smoothstep(2.1,1.26,r);
 vec3 hc=mix(uLight,uLight*1.15,rim*.8)*glow*uHalo;float ha=clamp(glow*uHalo,0.,1.);
 vec4 o=vec4(hc,ha);
 float R=1.05*uScale;
 if(r<R){
  vec2 s=q/R;vec3 n=vec3(s,sqrt(max(0.,1.-dot(s,s))));vec3 vd=vec3(0.,0.,1.);vec3 kd=normalize(vec3(-.40,.52,.76));
  float fres=1.-max(dot(n,vd),0.);float rb=pow(fres,2.1);float re=pow(fres,5.5);
  float wr=max((dot(n,kd)+.5)/1.5,0.);
  float t=uTime*uBreathSpeed;vec3 inner=n*1.05-vd*.42;
  float mist=snoise(inner*1.25+vec3(0.,t*.5,t*.25))*.72+snoise(inner*2.4-vec3(t*.3,0.,0.))*.28;mist=mist*.5+.5;
  vec3 c=uDeep*(.5+.5*mist);
  c+=uLight*uInner*mist*.3*(.4+.6*wr);
  c+=uLight*(mist-.5)*uTurb*.3;
  c+=uLight*rb*uRim*1.55;
  c+=mix(uLight,uIrid,.4)*re*uRim*1.8;
  c+=uLight*pow(wr,2.2)*.1;
  vec3 hk=normalize(kd+vd);c+=vec3(1.)*pow(max(dot(n,hk),0.),62.)*uSpec*.3;
  c+=uLight*uEnergy*.07;
  float sa=clamp(.26+rb*.9+uEnergy*.12,0.,1.)*smoothstep(R,R-.025,r);
  o=vec4(min(c,vec3(1.))*sa+hc*(1.-sa),sa+ha*(1.-sa));
 }
 gl_FragColor=o;}`;
 const sh=(t,s)=>{const x=gl.createShader(t);gl.shaderSource(x,s);gl.compileShader(x);if(!gl.getShaderParameter(x,gl.COMPILE_STATUS)){console.warn(gl.getShaderInfoLog(x));return null}return x};
 const vs=sh(gl.VERTEX_SHADER,VS),fs=sh(gl.FRAGMENT_SHADER,FS);if(!vs||!fs)return;
 const pr=gl.createProgram();gl.attachShader(pr,vs);gl.attachShader(pr,fs);gl.linkProgram(pr);if(!gl.getProgramParameter(pr,gl.LINK_STATUS))return;gl.useProgram(pr);
 const b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,1,1]),gl.STATIC_DRAW);
 const lp=gl.getAttribLocation(pr,'p');gl.enableVertexAttribArray(lp);gl.vertexAttribPointer(lp,2,gl.FLOAT,false,0,0);
 for(const n of ['uTime','uBreathSpeed','uTurb','uEnergy','uRim','uInner','uSpec','uHalo','uScale','uDeep','uLight','uIrid'])GLO.u[n]=gl.getUniformLocation(pr,n);
 gl.uniform3fv(GLO.u.uIrid,hex3('#8ed0ff'));
 Object.assign(GLO,{gl,cv,S,P:{...CORE.idle},deep:hex3(CORE.idle.deep),light:hex3(CORE.idle.light)});
 const og=$('.orb');if(og){const fo=el('foreignObject',{x:-114,y:-114,width:228,height:228,class:'orbfo'},og);const c=document.createElementNS('http://www.w3.org/1999/xhtml','canvas');c.id='morbcv';c.width=c.height=456;c.style.cssText='width:228px;height:228px;display:block';fo.appendChild(c)}
 ROOT.classList.add('gl');__raf(glLoop)}
function rot3(v,a){let[x,y,z]=v,c=Math.cos(a[2]),s=Math.sin(a[2]);[x,y]=[x*c-y*s,x*s+y*c];c=Math.cos(a[1]);s=Math.sin(a[1]);[x,z]=[x*c+z*s,-x*s+z*c];c=Math.cos(a[0]);s=Math.sin(a[0]);[y,z]=[y*c-z*s,y*s+z*c];return[x,y,z]}
function drawOrbits(x,px,P,el,sc){const k=px/4.2,cx=px/2,spin=[0,el*.18,Math.sin(el*.12)*.08],L=GLO.light.map(v=>Math.round(Math.min(1,v)*255)).join(',');
 for(const R of ORINGS){const P3=a=>rot3(rot3([Math.cos(a)*R.r*sc,Math.sin(a)*R.r*sc,0],R.tilt),spin);x.lineWidth=Math.max(.8,k*.008);let prev=P3(0);
  for(let i=1;i<=120;i++){const cur=P3(i/120*Math.PI*2),mx=(prev[0]+cur[0])/2,my=(prev[1]+cur[1])/2,mz=(prev[2]+cur[2])/2,hid=mz<0&&Math.hypot(mx,my)<1.05*sc;
   x.strokeStyle=`rgba(${L},${(P.orbit*.34*(hid?.12:1)).toFixed(3)})`;x.beginPath();x.moveTo(cx+prev[0]*k,cx-prev[1]*k);x.lineTo(cx+cur[0]*k,cx-cur[1]*k);x.stroke();prev=cur}
  for(const a of R.pts){const p=P3(a),hid=p[2]<0&&Math.hypot(p[0],p[1])<1.05*sc,r=Math.max(1.3,k*.034);
   x.fillStyle=`rgba(${L},${(P.orbit*(hid?.15:1)).toFixed(3)})`;x.shadowColor=`rgba(${L},${P.orbit.toFixed(3)})`;x.shadowBlur=r*4;x.beginPath();x.arc(cx+p[0]*k,cx-p[1]*k,r,0,7);x.fill();x.shadowBlur=0}}}
function glTarget(c,px,P,el,sc){const x=c.getContext('2d');x.clearRect(0,0,px,px);x.drawImage(GLO.cv,0,0,px,px);if(P.orbit>.01)drawOrbits(x,px,P,el,sc)}
function glLoop(now){__raf(glLoop);if(document.hidden)return;
 const dt=Math.min(.05,(now-(GLO.last||now))/1000);GLO.last=now;const T=CORE[ORB]||CORE.idle,P=GLO.P,damp=RM?1:1-Math.exp(-dt*5);
 for(const k in P)if(typeof P[k]==='number')P[k]+=(T[k]-P[k])*damp;
 const td=hex3(T.deep),tl=hex3(T.light);for(let i=0;i<3;i++){GLO.deep[i]+=(td[i]-GLO.deep[i])*damp;GLO.light[i]+=(tl[i]-GLO.light[i])*damp}
 GLO.el+=RM?0:dt*(ORB==='idle'?.5:1);const el=GLO.el,sc=1+Math.sin(el*(.9+P.energy*1.6))*(.008+P.energy*.012);
 const gl=GLO.gl,u=GLO.u;gl.viewport(0,0,GLO.S,GLO.S);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
 gl.uniform1f(u.uTime,el);gl.uniform1f(u.uBreathSpeed,P.breath);gl.uniform1f(u.uTurb,P.turb);gl.uniform1f(u.uEnergy,P.energy);gl.uniform1f(u.uRim,P.rim);
 gl.uniform1f(u.uInner,P.inner);gl.uniform1f(u.uSpec,P.spec);gl.uniform1f(u.uHalo,P.halo);gl.uniform1f(u.uScale,sc);gl.uniform3fv(u.uDeep,GLO.deep);gl.uniform3fv(u.uLight,GLO.light);
 gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
 const dpr=Math.min(2,devicePixelRatio||1);
 for(const o of document.querySelectorAll('.orbx')){const d=o.clientWidth;if(!d)continue;let c=o.querySelector('canvas.orbcv');if(!c){c=document.createElement('canvas');c.className='orbcv';o.appendChild(c)}
  const px=Math.round(d*2*dpr);if(c.width!==px){c.width=c.height=px}glTarget(c,px,P,el,sc)}
 const mc=document.getElementById('morbcv');if(mc&&(LV==='city'||LV==='district'))glTarget(mc,mc.width,P,el,sc)}

let CSEL=null,RM=matchMedia('(prefers-reduced-motion: reduce)').matches;
function setRM(v){RM=v;ROOT.classList.toggle('rm',v);const t=$('#rmTg');if(t)t.checked=v}
function clearCsel(){if(!CSEL)return;CSEL=null;updateUI()}
const SEEN=new Set(),HQ=[];let HT=0;
const hintAt=()=>LV==='doc'?DOC:LV==='topic'?LV:'map';
function hint(key,text,btn){if(SEEN.has(key)||HQ.some(h=>h.key===key))return;HQ.push({key,text,btn,at:hintAt()});if(!$('#hint').classList.contains('on'))nextHint()}
function hintDraw(){const el=$('#hint'),h=el._h;el.innerHTML=`<small>${T('hint.first')}</small><p>${T(h.text)}</p><div class="opts">${h.btn?`<button class="d-btn d-btn-primary" data-hb>${h.btn[0]}</button>`:''}<button class="d-btn d-btn-ghost" data-hx>${T('hint.gotIt')}</button></div>`}
function nextHint(){let h=HQ.shift();while(h&&h.at!==hintAt())h=HQ.shift();const el=$('#hint');if(!h){el.classList.remove('on');return}
 SEEN.add(h.key);el._h=h;hintDraw();
 el._btn=h.btn;el.classList.add('on');clearTimeout(HT);HT=setTimeout(dismissHint,h.btn?11000:8000)}
function dismissHint(){clearTimeout(HT);$('#hint').classList.remove('on');HT=setTimeout(nextHint,350)}
$('#hint').addEventListener('click',e=>{if(e.target.closest('[data-hb]')){const b=$('#hint')._btn;dismissHint();if(b)b[1]()}else if(e.target.closest('[data-hx]'))dismissHint()});
function toggleHelp(on){const h=$('#help');on=on==null?!h.classList.contains('on'):on;h.classList.toggle('on',on);$('#bHelp').setAttribute('aria-pressed',on)}
$('#bHelp').onclick=()=>toggleHelp();
$('#help').addEventListener('click',e=>{if(e.target.id==='help')toggleHelp(false)});
$('#rmTg').addEventListener('change',e=>setRM(e.target.checked));
let TZ={x:0,y:0,k:1},tDrag=null,tMoved=false;
function applyTZ(){const t=$('#terrain .tin');if(t){t.style.transform=`translate(${TZ.x}px,${TZ.y}px) scale(${TZ.k})`;t.style.setProperty("--tki",1/TZ.k)}}
function terrainZoom(f,cx,cy){const k=Math.max(.6,Math.min(4,TZ.k*f)),r=k/TZ.k;TZ.x=cx-(cx-TZ.x)*r;TZ.y=cy-(cy-TZ.y)*r;TZ.k=k;applyTZ()}
$('#terrain').addEventListener('wheel',e=>{e.preventDefault();const r=$('#terrain').getBoundingClientRect();terrainZoom(e.deltaY<0?1.15:1/1.15,e.clientX-r.left,e.clientY-r.top)},{passive:false});
$('#terrain').addEventListener('mousedown',e=>{tDrag={x:e.clientX,y:e.clientY,tx:TZ.x,ty:TZ.y};tMoved=false});
__on(window,'mousemove',e=>{if(!tDrag)return;const dx=e.clientX-tDrag.x,dy=e.clientY-tDrag.y;if(Math.abs(dx)+Math.abs(dy)>4)tMoved=true;if(tMoved){TZ.x=tDrag.tx+dx;TZ.y=tDrag.ty+dy;applyTZ()}});
__on(window,'mouseup',()=>{tDrag=null;setTimeout(()=>tMoved=false,0)});
$('#terrain').addEventListener('dblclick',e=>{const p=e.target.closest('[data-dist]');if(p){CSEL=null;setFD(p.dataset.dist);go('district')}});
$('#bChats').onclick=()=>{ADAPT.newChat();openDoc('chats')};
function wireArticle(a){a.addEventListener('click',e=>{
 const wk=e.target.closest('[data-wk]');if(wk){if(!wk.disabled)wkLoad(wkShift(WK.data.week.start,7*+wk.dataset.wk));return}const wf=e.target.closest('[data-wkf]');if(wf){WK.f=wf.dataset.wkf;renderDoc();return}if(e.target.id==='wkwrite')wkWrite()})}
wireArticle($('#doc'));wireArticle($('#tdoc'));
__on(document,'click',e=>{
 const g=e.target.closest('[data-go],.d-btn');if(g&&g.dataset.go)goTo(g.dataset.go)});
async function goTo(spec){const[k,id]=spec.split(':');
 if(k==='shelf'||k==='src'||k==='lib'||k==='refined'){await libOpen(k,id);return}
 if(k==='district'){await v84Go(spec);return}
 if(k==='chat'){ADAPT.openChat(id);return}
 if(k==='doc')return openDoc(id);
 if(k!=='topic'||!TOP[id])return;
 await openMapped(id,async()=>{
 if(LV==='topic'){const g=$('#topicView .grid');g.style.opacity=0;await sleep(220);renderTopic();g.scrollTop=0;g.style.opacity=1;updateUI()}
 else if(LV==='doc')go('topic');else{if(LV==='city')await go('district');else{updateUI();await tween(camDist(D(FD)),600)}go('topic')}})}
async function fadeDoc(fn){const g=$('#docView .grid');g.style.opacity=0;await sleep(230);fn();g.scrollTop=0;g.style.opacity=1}
async function openDoc(kind){if(kind==='review'&&wkHidden())kind='letter';if(kind==='review')WK.state='idle';if(kind===DOC&&LV==='doc'&&!LIBDOCS.has(kind))return;DOC=kind;if(LV==='doc'){await fadeDoc(renderDoc);updateUI()}else{renderDoc();await go('doc')}
 if(kind==='lib')setTimeout(()=>{if(LV==='doc'&&DOC==='lib')hint('lib','hint.lib')},700)}
const openReview=()=>{if(wkShown())openDoc('review')};
$('#bReview').onclick=openReview;$('#bLib').onclick=()=>libOpen('lib');$('#bMap').onclick=()=>go('city');
const curTheme=()=>ROOT.dataset.theme||'dark';
function setTheme(t){ROOT.dataset.theme=t;{const tr=$('#terrain');if(tr){tr.dataset.ok='';if(typeof VIEWMODE!=='undefined'&&VIEWMODE==='terrain'&&LV==='city')setTimeout(drawTerrainV8,30)}}try{localStorage.setItem('sai-theme',t)}catch{}if(ADAPT.onTheme)ADAPT.onTheme(t);$('#bTheme').innerHTML=t==='light'?ICON.moon:ICON.sun}
function toggleTheme(){setTheme(curTheme()==='light'?'dark':'light')}
$('#bTheme').onclick=toggleTheme;$('#bSelf').onclick=()=>openDoc('self');$('#bSettings').onclick=()=>openDoc('settings');

async function submitAsk(){const i=$('#cin'),q=i.value.trim();if(!q)return;i.value='';i.blur();ADAPT.send(q)}
$('#cin').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();submitAsk()}});$('#csend').onclick=submitAsk;

function palItems(){const ds=DIST,out=[];for(const d of ds){out.push({k:'d',id:d.id,l:d.l,m:T('map.area')});for(const t of d.topics.concat(d.more||[]))out.push({k:'t',id:t[0],l:t[1],m:T(t[3]?'pal.refined':'pal.concept',{name:d.l})})}
 out.push(...ADAPT.library.palette().map(x=>({k:'g',id:x.go,l:x.label,m:x.meta})),{k:'g',id:'doc:lib',l:T('docName.lib'),m:T('pal.originals')},...(wkShown()?[{k:'g',id:'doc:review',l:T('docName.review'),m:T('pal.doc')}]:[]),{k:'g',id:'doc:self',l:T('docName.self'),m:T('pal.doc')});return out}
function renderPal(q){const it=palItems().filter(x=>!q||x.l.includes(q)||x.m.includes(q)).slice(0,9);
 $('#palList').innerHTML=it.length?it.map(x=>`<li data-k="${x.k}" data-id="${x.id}">${esc(x.l)}<span>${esc(x.m)}</span></li>`).join(''):`<li class="empty">${T('pal.none')}</li>`}
function openPal(){$('#pal').classList.add('on');const i=$('#palIn');i.value='';renderPal('');setTimeout(()=>i.focus(),20)}
function closePal(){$('#pal').classList.remove('on')}
$('#palIn').addEventListener('input',e=>renderPal(e.target.value.trim()));
$('#palIn').addEventListener('keydown',e=>{if(e.key==='Enter'){const f=$('#palList li[data-id]');if(f)f.click()}});
$('#pal').addEventListener('click',async e=>{const li=e.target.closest('li[data-id]');if(!li){if(e.target.id==='pal')closePal();return}closePal();const{k,id}=li.dataset;
 if(k==='g')return goTo(id);if(k==='t')return goTo('topic:'+id);
 setFD(id);if(LV==='city')go('district');else if(LV==='district'){updateUI();tween(camDist(D(FD)),900)}else go('district')});
$('#bFind').onclick=()=>ADAPT.search();

__on(window,'keydown',e=>{
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k')return;
 if(e.key==='Escape'){if($('#help').classList.contains('on'))return toggleHelp(false);if($('#hint').classList.contains('on'))return dismissHint();if(LSEL){LSEL=null;return updateUI()}if(CSEL)return clearCsel();if($('#pal').classList.contains('on'))return closePal();}
 if(e.target.closest('input,textarea,select,[contenteditable]'))return;
 if(e.key==='-'||e.key==='_')zoomOut();else if(e.key==='='||e.key==='+')zoomIn();
 else if(e.key==='/'){e.preventDefault();openPal()}else if(e.key==='?'){toggleHelp()}else if(e.key.toLowerCase()==='t')toggleTheme();else if(e.key.toLowerCase()==='r')openReview()});
__on(window,'resize',()=>{applyCam();renderNotes('doc');if(LV==='topic')renderNotes('topic')});

$('#bTour').onclick=()=>ADAPT.startTour();


const V84ENG=TRAIL?.eng||Math.random().toString(36).slice(2);
const V84={ready:false,restoring:false,queue:null,items:[],index:-1,recent:[],nativeHistory:false};
const v84Match=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
function v84Snapshot(){
 if(LV==='city')return{kind:'city',d:FD,selected:CSEL||null,mode:VIEWMODE};
 if(LV==='district')return{kind:'district',d:FD,mode:VIEWMODE};
 if(LV==='topic')return{kind:'topic',t:FT};
 return{kind:'doc',doc:DOC,lt:DOC==='shelf'?LIB.T:null,ls:DOC==='src'?LIB.S:null,lr:DOC==='refined'?LIB.R:null};
}
const v84Sid=id=>D(id)?.rid||id;
function v84Url(s){
 if(s.kind==='city')return '#/atlas'+(s.selected?'?selected='+encodeURIComponent(v84Sid(s.selected)):'');
 if(s.kind==='district')return '#/atlas/'+encodeURIComponent(v84Sid(s.d));
 if(s.kind==='topic')return '#/atlas/'+encodeURIComponent(v84Sid(TOP[s.t]?.d||''))+'/'+encodeURIComponent(s.t);
 if(s.doc==='letter')return '#/today';
 if(s.doc==='chats')return '#/conversations';
 if(s.doc==='review')return '#/review';
 if(s.doc==='lib')return '#/library';if(s.doc==='shelf')return '#/library/shelf/'+encodeURIComponent(s.lt);if(s.doc==='src')return '#/library/source/'+encodeURIComponent(s.ls);if(s.doc==='intake')return '#/library/intake';if(s.doc==='reorg')return '#/library/reorg';if(s.doc==='refined')return '#/library/refined/'+encodeURIComponent(s.lr);
 if(s.doc==='self')return '#/self';
 if(s.doc==='settings')return '#/settings';
 return '#/today';
}
function v84FromUrl(){const v=decodeURIComponent(location.hash.slice(1));
 if(!v.startsWith('/'))return null;
 if(v==='/today')return{kind:'doc',doc:'letter'};
 if(v==='/review')return{kind:'doc',doc:'review'};
 if(v==='/library')return{kind:'doc',doc:'lib'};if(v==='/library/intake')return{kind:'doc',doc:'intake'};if(v==='/library/reorg')return{kind:'doc',doc:'reorg'};if(v.startsWith('/library/shelf/')&&v.split('/')[3])return{kind:'doc',doc:'shelf',lt:v.split('/')[3]};if(v.startsWith('/library/source/')&&v.split('/')[3])return{kind:'doc',doc:'src',ls:v.split('/')[3]};if(v.startsWith('/library/refined/')&&v.split('/')[3])return{kind:'doc',doc:'refined',lr:v.split('/')[3]};
 if(v==='/self')return{kind:'doc',doc:'self'};
 if(v==='/settings')return{kind:'doc',doc:'settings'};
 if(v==='/conversations')return{kind:'doc',doc:'chats'};
 if(v.startsWith('/conversations/'))return{kind:'doc',doc:'chats'};
 if(v.startsWith('/atlas')){const p=v.split('?')[0].split('/').filter(Boolean);const q=new URLSearchParams(v.split('?')[1]||'');const sel=q.get('selected');if(p.length===1)return{kind:'city',d:FD,selected:sel&&(RID[sel]||sel),mode:'star'};const d=RID[p[1]]||p[1];if(p.length===2&&D(d))return{kind:'district',d};if(p.length===3&&TOP[p[2]])return{kind:'topic',t:p[2]};return{kind:'city',d:FD,selected:null,mode:'star'}}
 return null;
}
function v84Crumb(label,route,icon,current){return `<button type="button" class="v84crumb${current?' current':''}" data-v84route="${esc(route)}" title="${esc(label)}" ${current?'aria-current="page"':''}>${icon||''}<span>${esc(label)}</span></button>`}
function v84Breadcrumb(){
 const b=[v84Crumb('Sai','doc:letter','',false)];
 const add=(label,route,icon,current)=>{if(b.length)b.push('<span class="v84slash" aria-hidden="true">/</span>');b.push(v84Crumb(label,route,icon,current))};
 const chain=[],sel=LV==='city'&&CSEL&&D(CSEL);for(let r=here();r&&chain.length<9;r=parentOf(r))chain.unshift(r);
 chain.forEach((r,i)=>{const[l,ic]=crumbOf(r);add(l,r,ic,i===chain.length-1&&!sel)});
 if(sel)add(T('crumb.selected',{name:sel.l}),'district:'+CSEL,ICON.district,true);
 return b.join('')+(zoomable()?`<span class="v84label">${T('crumb.zoomLevels')}</span>`:'');
}
function crumbOf(r){const[k,id]=part(r),ic=iconOf(r);
 if(k==='city')return[T('map.starMap'),ic];
 if(k==='district')return[D(id)?.l||T('map.area'),ic];
 if(k==='topic')return[TOP[id]?.l||T('crumb.topic'),ic];
 if(k==='shelf'&&parentOf(r)!=='city')return[T('crumb.sources'),ic];
 if(k==='refined'&&drawnRefined(id))return[drawnRefined(id).l,ic];
 if(k==='doc'&&id==='lib')return[T('docName.lib'),ic];
 if(k==='doc'&&!LIBDOCS.has(id))return[docName(id),ic];
 const c=ADAPT.library.crumbs(libRoute(k==='doc'?id:k,id));return[c.length?c[c.length-1].label:T('docName.lib'),ic]}
function v84RouteLabel(s){
 if(s.kind==='city')return s.selected?T('map.starMap')+' · '+(D(s.selected)?.l||T('crumb.select')):T('map.starMap');
 if(s.kind==='district')return D(s.d)?.l||T('map.area');
 if(s.kind==='topic')return TOP[s.t]?.l||T('crumb.topic');
 return docName(s.doc);
}
function v84RenderNav(){
 drawLadder();
 const s=v84Snapshot();
 const target=LV==='city'||LV==='district'||LV==='topic'?'bMap':DOC==='review'?'bReview':DOC==='self'?'bSelf':DOC==='chats'?'bChats':DOC==='settings'?'bSettings':LIBDOCS.has(DOC)?'bLib':'bToday';
 $$('#side .navs .nav').forEach(b=>{b.classList.toggle('on',b.id===target);if(b.id===target)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')});
 $('#v84back').disabled=V84.index<=0;
 $('#v84forward').disabled=V84.index<0||V84.index>=V84.items.length-1;
 const rec=V84.recent.filter(x=>!v84Match(x,s)).slice(0,3);
 $('#v84recent').dataset.syncPending='false';
 $('#v84recent').innerHTML=rec.length?rec.map(r=>`<button class="v84recent" data-recent="${esc(JSON.stringify(r))}" title="${esc(v84RouteLabel(r))}">${iconOf(r.kind==='doc'?'doc:'+r.doc:r.kind)}${esc(v84RouteLabel(r))}</button>`).join(''):`<div class="v84recent" style="cursor:default">${T('crumb.startHere')}</div>`;
 if($('#v84index').classList.contains('on'))v84DrawIndex();
}
function v84QueueSync(){if(__dead||!V84.ready||V84.restoring)return;clearTimeout(V84.queue);$('#v84recent').dataset.syncPending='true';V84.queue=setTimeout(()=>{V84.queue=null;if(__dead)return;if(busy){v84QueueSync();return}v84Commit()},280)}
function v84Commit(){if(!V84.ready||V84.restoring||busy)return;const s=v84Snapshot();
 if(!v84Match(s,V84.items[V84.index].s))v84Push(s);
 v84RenderNav();
}
/* `at` is the entry's place in the browser history. A dropped page leaves a gap there, so ← and → jump by the difference. */
const v84State=()=>({saiV84:true,eng:V84ENG,at:V84.items[V84.index].at});
function v84Push(s){const old=V84.items[V84.index];
 V84.items=[...V84.items.slice(0,V84.index+1),{s,at:old.at+1}];V84.index++;
 V84.recent=v84Uniq([old.s,...V84.recent]).slice(0,8);
 try{history.pushState(v84State(),'',v84Url(s));V84.nativeHistory=true}catch{V84.nativeHistory=false}
}
const v84Uniq=list=>list.filter((x,i)=>list.findIndex(y=>v84Match(y,x))===i);
/* A region's `r_<n>` id is its row on this map, so the trail carries the Workspace's own region id. */
function v84Trail(){const out=s=>({...s,d:v84Sid(s.d),selected:v84Sid(s.selected)});
 return{eng:V84ENG,index:V84.index,nativeHistory:V84.nativeHistory,items:V84.items.map(x=>({...x,s:out(x.s)})),recent:V84.recent.map(out)}}
/* The page as this map knows it, or null when it is gone. */
function v84Known(s){
 if(s.kind==='city')return{...s,d:FD,selected:RID[s.selected]||null};
 if(s.kind==='district')return RID[s.d]?{...s,d:RID[s.d]}:null;
 if(s.kind==='topic'){const t=[s.t,String(s.t).split('~')[0]].find(k=>TOP[k]);return t?{...s,t}:null}
 return LIBDOCS.has(s.doc)&&ADAPT.library.gone?.({view:s.doc,shelf:s.lt,source:s.ls,domain:null,refined:s.lr})?null:s;
}
/* Puts a page, by default the one showing, in the current place, and joins neighbours that became the same page. */
function v84Settle(s=v84Snapshot()){const cur=V84.items[V84.index],as=x=>v84Url(x)===v84Url(s)&&x.mode===s.mode?s:x;
 const items=[];for(const x of V84.items){const y={s:x===cur?s:as(x.s),at:x.at},last=items.at(-1);if(!last||!v84Match(last.s,y.s))items.push(y);else if(x===cur)items[items.length-1]=y}
 V84.items=items;V84.index=items.findIndex(x=>x.at===cur.at);V84.recent=v84Uniq(V84.recent.map(as));
 try{history.replaceState(v84State(),'',v84Url(s))}catch{}
 v84RenderNav()}
async function v84WaitIdle(){let x=0;while(busy&&!__dead&&x++<70)await new Promise(r=>setTimeout(r,30))}
function v84Restart(s){if(!ADAPT.stale?.())return false;clearTimeout(V84.queue);V84.queue=null;v84Commit();V84.ready=false;
 /* ← and → already stand on the map page they opened; anything else adds an entry for it. */
 const path=x=>v84Url(x).split('?')[0];if(!V84.restoring||path(V84.items[V84.index].s)!==path(s))v84Push(s);
 ADAPT.restart();return true}
async function v84Restore(s){if(!s||__dead)return;V84.restoring=true;clearTimeout(V84.queue);V84.queue=null;v84CloseIndex();toggleHelp(false);closePal();
 try{
  await v84WaitIdle();
  if(__dead)return;
  if(s.kind==='doc'){if(s.lt)LIB.T=s.lt;if(s.ls)LIB.S=s.ls;if(s.lr)LIB.R=s.lr;LIB.D=null;
   await openDoc(s.doc||'letter');await v84WaitIdle()
  } else {
   if(s.mode&&s.mode!==VIEWMODE)setMode(s.mode);
   const d=s.kind==='topic'?TOP[s.t]?.d:s.d;
   if(d&&D(d))setFD(d);
   if(s.kind==='topic'){if(TOP[s.t]){await openMapped(s.t);if(TOP[s.t].rf)return}}
   else if(s.kind==='district')await go('district');
   else if(s.kind==='city'){await go('city');CSEL=s.selected&&D(s.selected)?s.selected:null}
  }
  if(!__dead)updateUI();
 }finally{V84.restoring=false;if(!__dead)v84RenderNav()}
}
function v84Move(direction){const i=V84.index+direction;if(i<0||i>=V84.items.length)return;
 if(V84.nativeHistory){history.go(V84.items[i].at-V84.items[V84.index].at);return}
 V84.index=i;const{s}=V84.items[i];try{history.replaceState(v84State(),'',v84Url(s))}catch{}v84Restore(s)}
function v84Back(){v84Move(-1)}
function v84Forward(){v84Move(1)}
async function v84Go(route){v84CloseIndex();if(!route)return;
 await v84WaitIdle();if(__dead)return;
 const [kind,rid]=route.split(':'),id=kind==='district'&&RID[rid]?RID[rid]:rid;
 if(kind==='city'){await go('city');return}
 if(kind==='district'&&D(id)){setFD(id);if(LV==='district'){updateUI();await tween(camDist(D(FD)),600)}else await go('district');return}
 if(kind==='topic'&&TOP[id]){await goTo('topic:'+id);return}
 if(kind==='doc'){await openDoc(id||'letter');return}
 if(kind==='shelf'||kind==='src'||kind==='lib'||kind==='refined'){await libOpen(kind,id);return}
 if(kind==='chat'){ADAPT.openChat(id);return}
 if(kind==='tour'){ADAPT.startTour();return}
 if(kind==='district'&&v84Restart({kind:'district',d:rid}))return;
 if(kind==='district'||kind==='topic')await go('city');
}
const v84Pages=()=>V84PAGES.map(s=>({...s,rows:s.rows.filter(r=>r[0]!=='doc:review'||wkShown())}));
const V84PAGES=[
 {title:'library',rows:[['doc:lib','lib'],['doc:intake','intake'],['doc:reorg','reorg']]},
 {title:'daily',rows:[['doc:letter','letter'],['doc:chats','chats'],['doc:review','review'],['doc:self','self'],['doc:settings','settings']]},
 {title:'map',rows:[['city','city'],['district:'+(FD||'none'),'district',true],['topic:'+(FT||'none'),'topic']]},
 {title:'tour',rows:[['tour:first','tour']]}
];
function v84OpenIndex(){$('#v84index').classList.add('on');$('#v84index').setAttribute('aria-hidden','false');v84DrawIndex();$('#v84close').focus()}
function v84CloseIndex(){$('#v84index').classList.remove('on');$('#v84index').setAttribute('aria-hidden','true')}
function v84DrawIndex(){const s=v84Snapshot();const active=s.kind==='doc'?'doc:'+s.doc:s.kind==='topic'?'topic:'+s.t:s.kind==='district'?'district:'+s.d:'city';
 $('#v84indexList').innerHTML=v84Pages().map(s=>`<section class="v84section"><div class="v84sectiontitle">${T('index.section.'+s.title)}<em>${T('index.entries',{count:s.rows.length})}</em></div>${s.rows.map(([route,key,status])=>`<button class="v84entry${active===route?' current':''}" data-v84nav="${route}">${iconOf(route)}<span class="entryBody"><strong>${T('index.row.'+key+'.title')}</strong><small>${T('index.row.'+key+'.desc')}</small>${status&&ADAPT.dev?`<small class="v84r-status">${T('index.row.'+key+'.status')}</small>`:''}</span><span class="arrow">›</span></button>`).join('')}</section>`).join('')}
function v84Init(){V84.ready=true;const first=v84FromUrl();const initial=v84Snapshot(),cur={s:initial,at:TRAIL?TRAIL.items[TRAIL.index].at:0};
 V84.items=TRAIL?TRAIL.items.map((x,i)=>i===TRAIL.index?cur:{...x,s:v84Known(x.s)}).filter(x=>x.s):[cur];V84.index=V84.items.indexOf(cur);
 if(TRAIL){V84.recent=TRAIL.recent.map(v84Known).filter(Boolean);V84.nativeHistory=TRAIL.nativeHistory}
 if(!first||v84Url(first)===v84Url(initial))v84Settle();
 else{try{history.replaceState(v84State(),'',v84Url(initial))}catch{}v84RenderNav();setTimeout(()=>{if(__dead||!v84Match(v84Snapshot(),initial))return;v84Restore(first).then(()=>{if(!__dead)v84Settle()})},80)}
}
/* No week has ended, so 今天 takes the place of 週回顧. */
function v84NoReview(){const is=s=>s.doc==='review',to=s=>is(s)?{...s,doc:'letter'}:s,listed=V84.items.some(x=>is(x.s))||V84.recent.some(is);
 V84.items=V84.items.map(x=>({...x,s:to(x.s)}));V84.recent=v84Uniq(V84.recent.map(to));
 if(LV==='doc'&&DOC==='review'){DOC='letter';renderDoc();updateUI()}
 if(listed)v84Settle(V84.items[V84.index].s)}
$('#ladder').addEventListener('click',e=>{const c=e.target.closest('[data-v84route]');if(c)v84Go(c.dataset.v84route)});
$('#v84back').onclick=v84Back;$('#v84forward').onclick=v84Forward;
$('#v84indexOpen').onclick=()=>v84OpenIndex();$('#v84close').onclick=v84CloseIndex;
$('#v84index').addEventListener('click',e=>{if(e.target.closest('[data-v84close]')){v84CloseIndex();return}const t=e.target.closest('[data-v84nav]');if(t)v84Go(t.dataset.v84nav)});
$('#v84recent').addEventListener('click',e=>{const t=e.target.closest('[data-recent]');if(t)v84Restore(JSON.parse(t.dataset.recent)).then(v84QueueSync)});
/* Enter or Space on a button becomes a click: flushing on the key would redraw 最近造訪 and drop the focused button. */
const v84Flush=e=>{if(busy||!V84.queue||e.type==='keydown'&&(e.key==='Enter'||e.key===' ')&&e.target.closest?.('button'))return;clearTimeout(V84.queue);V84.queue=null;v84Commit()};__on(window,'click',v84Flush,true);__on(window,'keydown',v84Flush,true);
__on(window,'keydown',e=>{if(e.key==='Escape'&&$('#v84index').classList.contains('on')){e.stopImmediatePropagation();e.preventDefault();v84CloseIndex();return}
 if(e.altKey&&e.key==='ArrowLeft'){e.stopImmediatePropagation();e.preventDefault();v84Back();return}
 if(e.altKey&&e.key==='ArrowRight'){e.stopImmediatePropagation();e.preventDefault();v84Forward();return}
 if(!e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.target.matches('input,textarea')&&e.key.toLowerCase()==='g')v84OpenIndex();},true);
__on(window,'popstate',e=>{const at=e.state?.saiV84&&e.state.eng===V84ENG?e.state.at:null,i=at===null?-1:V84.items.findIndex(x=>x.at===at),s=i<0?v84FromUrl():V84.items[i].s;if(!s)return;
 /* The browser's own back button can reach a dropped page: what its URL opens now takes that place. */
 if(at!==null&&i<0)V84.items=[...V84.items,{s:s.kind==='doc'?{kind:s.kind,doc:s.doc,lt:s.lt||null,ls:s.ls||null,lr:s.lr||null}:s,at}].sort((a,b)=>a.at-b.at);
 V84.index=Math.max(0,V84.items.findIndex(x=>at===null?v84Match(x.s,s):x.at===at));v84Restore(s)});

function applyIcons(){$$('[data-icon]').forEach(x=>{x.outerHTML=ICON[x.dataset.icon]})}
function applyText(){for(const a of ['title','placeholder','aria-label'])$$(`[data-i18n-${a}]`).forEach(x=>x.setAttribute(a,T(x.getAttribute('data-i18n-'+a))));
 $$('[data-i18n]').forEach(x=>{x.innerHTML=T(x.dataset.i18n)});
 ROOT.style.setProperty('--v84r-ask',JSON.stringify(T('css.ask')));ROOT.style.setProperty('--v84r-asked',JSON.stringify(T('css.asked')));const y=$('.youl');if(y)y.style.fontSize=y.textContent.length>1?'calc(var(--sai-fs-13)*var(--ik)*.62)':''}
function relabel(){applyText();for(const c of YCAPS)c.lb=null;setOrb(ORB,ORBTXT);drawSince();
 ORBL.forEach((t,i)=>{t.textContent=T(['map.orbitNear','map.orbitMid','map.orbitFar'][i])});
 for(const b of BRIDGES){b.l=bridgeLabel(b);b.t.textContent=b.l}
 for(const f of FRONTIER)if(!f.state)f.sub.textContent=frontierSub(f);
 for(const d of DIST)for(const t of d.topics){const lb=d.g&&d.g.querySelector(`[data-t="${t[0]}"] .tlb`);if(lb)lb.textContent=topicSat(t)}
 for(const d of ALL)d.lb=null;
 layout();drawIntake();if(GTLTEXT)GTLTEXT();renderTL();
 if(LV==='topic')renderTopic();else if(LV!=='doc')renderSide();
 if(LIBDOCS.has(DOC)||DOC==='self')renderNotes('doc');else renderDoc();
 $('#ctx').textContent=ctxText();v84RenderNav();
 if($('#hint').classList.contains('on'))hintDraw();
 if($('#pal').classList.contains('on'))renderPal($('#palIn').value.trim());}
setTheme(storedTheme());
function drawSince(){const since=$('.since'),x=ADAPT.together;if(x){since.textContent=x.label;since.title=x.title;since.hidden=false}}
drawSince();
applyIcons();$('#pstat').setAttribute('role','status');setRM(RM);buildMap();buildGrowthTL();buildFrontier();drawYou();applyText();tlLoad();
const __first=v84FromUrl();
if(__first?.kind==='doc'){DOC=__first.doc;if(__first.lt)LIB.T=__first.lt;if(__first.ls)LIB.S=__first.ls;if(__first.lr)LIB.R=__first.lr}
else if(__first?.kind==='city'){LV='city';CSEL=__first.selected&&D(__first.selected)?__first.selected:null}
else if(__first?.kind==='district'){LV='district';setFD(__first.d)}
else if(__first?.kind==='topic'&&!TOP[__first.t].rf){LV='topic';FT=__first.t;FD=TOP[FT].d}
renderDoc();if(LV==='topic')renderTopic();initMapOrb();initGLOrb();ambient();
{const shown=LV==='doc'?'#docView':LV==='topic'?'#topicView':'#mapView';['#docView','#topicView','#mapView'].forEach(s=>{if(s===shown)return;const v=$(s);v.style.opacity=0;v.style.pointerEvents='none';v.inert=true})}
updateUI();Object.assign(cam,LV==='district'?camDist(D(FD)):LV==='topic'?camTopic(TOP[FT]):camCity());applyCam();
if(document.fonts)document.fonts.ready.then(()=>renderNotes('doc'));
wkSide();
const WKBOOT=ADAPT.weekly.load().then(d=>{if(!__dead)wkKnow(d)},()=>{});
v84Init();

const __ro=typeof ResizeObserver==='function'?new ResizeObserver(()=>{if(!__dead&&SV.clientWidth)declutter(true)}):null;
if(__ro)__ro.observe(SV);
document.fonts?.ready.then(()=>{if(__dead)return;for(const d of ALL.concat(YCAPS))d.lb=null;declutter(true)});

return { go: v84Go, idle: v84WaitIdle, setOrb(s,text) { if (!__dead && (s!==ORB||(text||'')!==ORBTXT)) setOrb(s,text) }, relabelDomain(id,label) { const d=D(RID[id]); if (!d) return; d.l=label; d.lab.textContent=label; d.tt.textContent=label; d.lb=null; declutter(true); const peak=$(`.tpeak[data-dist="${d.id}"] .tpk`); if (peak) peak.textContent='▲ '+label; if (LV==='city'||LV==='district') renderSide(); else if (LV==='topic'&&FD===d.id) renderTopic(); if (LV==='district'&&FD===d.id) $('#ctx').textContent=ctxText(); v84RenderNav() }, relabel() { if (!__dead) relabel() }, libraryDrawn() { if (__dead || !LIBDOCS.has(DOC) || LV !== 'doc') return; v84RenderNav(); renderNotes('doc') }, redrawTimeline() { if (!__dead) { renderTL(); drawIntake(); if (LV==='city'||LV==='district') renderSide() } }, destroy() { clearTimeout(V84.queue); if (V84.ready && !V84.restoring && !busy) v84Commit(); __dead = true; __ac.abort(); if (__ro) __ro.disconnect(); return v84Trail() } }
}
