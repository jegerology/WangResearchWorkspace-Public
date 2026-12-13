const $=id=>document.getElementById(id), E=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])), enc=encodeURIComponent;
const view=$('mainView');let currentView='home',chosen='',filterCat='',filterQuery='',data=[],files=[],modalDirty=false,shareSet=new Set(),toastTimer,requestSeq=0,detailSeq=0;
const labels={home:'工作台',literature:'文献与解读',media:'图示与资料',knowledge:'专业知识',archive:'原始经验档案',scripts:'脚本与输入模板',files:'原始资料与图片',share:'选择性分享',settings:'存储与备份',assistant:'智能检索与助手'};
const categories=['生物信息学','多组学','结构与分子对接','分子动力学','量子化学','分子实验','天然产物','科研计算','科研产出'];
function toast(t){$('toast').textContent=t;$('toast').style.display='block';clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').style.display='none',4500)}
async function api(path,method='GET',body){let res=await fetch(path,{method,headers:{...(body!==undefined?{'Content-Type':'application/json'}:{})},body:body===undefined?undefined:JSON.stringify(body)});let val=await res.json();if(!res.ok)throw Object.assign(Error(val.error||'请求失败'),{status:res.status});return val}
function download(name,text,type='text/plain;charset=utf-8'){api('/api/export','POST',{name,text}).then(v=>toast('已归档：'+v.path)).catch(e=>toast('本地归档失败：'+e.message));let a=document.createElement('a'),u=URL.createObjectURL(new Blob([text],{type}));a.href=u;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),1000)}
function fname(t){return String(t).replace(/[\\/:*?"<>|]/g,'_').slice(0,100)}
function mdText(n){return `# ${n.title}\n\n分类：${n.category}\n状态：${n.status}\n来源：${n.source}\n版本：R${n.version}\n\n${n.body}${n.code?'\n\n```'+n.ext+'\n'+n.code+'\n```':''}`}
function renderMD(text){let out=[],code=[],inCode=false,para=[];const flush=()=>{if(para.length){out.push('<p>'+E(para.join('\n'))+'</p>');para=[]}};for(const l of String(text||'').split('\n')){if(/^```/.test(l)){if(inCode){out.push('<pre>'+E(code.join('\n'))+'</pre>');code=[];inCode=false}else{flush();inCode=true}continue}if(inCode){code.push(l);continue}let h=l.match(/^(#{1,4})\s+(.+)/);if(h){flush();let tag=h[1].length<=2?'h2':'h3';out.push(`<${tag}>${E(h[2])}</${tag}>`)}else if(!l.trim())flush();else para.push(l)}flush();if(code.length)out.push('<pre>'+E(code.join('\n'))+'</pre>');return out.join('')}
function safeLinks(text){return E(text).replace(/https?:\/\/[^\s<]+/g,u=>{let plain=u.replace(/&amp;/g,'&');try{let url=new URL(plain);if(!['http:','https:'].includes(url.protocol))return u;return `<a href="${E(url.href)}" target="_blank" rel="noopener noreferrer">${u}</a>`}catch{return u}})}
let activeNoteEditor=null, knowledgeIntakeBusy=false;
window.addEventListener('beforeunload',e=>{if(activeNoteEditor?.protect()){e.preventDefault();e.returnValue='';}});
function openModal(title,body){if(knowledgeIntakeBusy)throw Error('原件仍在登记中。');if(activeNoteEditor)throw Error('请先关闭当前知识编辑器。');$('modalTitle').textContent=title;$('modalBody').innerHTML=body;modalDirty=false;if(!$('modal').open)$('modal').showModal()}
function closeModal(){if(knowledgeIntakeBusy)return;if(activeNoteEditor){activeNoteEditor.close();return;}if(modalDirty&&!confirm('尚未保存修改，确定关闭？'))return;modalDirty=false;$('modal').close()}
$('closeModal').onclick=closeModal;$('modal').addEventListener('cancel',e=>{e.preventDefault();closeModal()});
function navigate(v,cat=''){if(knowledgeIntakeBusy)return;if(activeNoteEditor){activeNoteEditor.close(()=>navigate(v,cat));return;}if(v==='literature'){const p=projectScope||persistedProject();location.assign('/literature'+(p?'?project='+enc(p):''));return;}document.body.classList.remove('document-focus');currentView=v;filterCat=cat;filterQuery='';chosen='';++detailSeq;++requestSeq;document.body.classList.remove('menu-open');$('toggleNav').setAttribute('aria-expanded','false');document.querySelectorAll('[data-view]').forEach(b=>{b.classList.toggle('active',b.dataset.view===v);if(b.dataset.view===v)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')});$('bread').textContent='科研工作台 / '+labels[v];if(v==='home')home();else if(['knowledge','archive','scripts'].includes(v))library();else if(v==='files')fileView();else if(v==='media')localShelf(v);else if(v==='share')shareView();else if(v==='assistant')assistantView();else settings();window.scrollTo(0,0)}

const shellModules=[
  {title:'项目与甘特图',desc:'拆解里程碑、检查进度',url:'/legacy#researchplan',icon:'▤',tone:'blue'},
  {title:'实验记录',desc:'记录过程、链接 SOP 快照',url:'/legacy#eln',icon:'▥',tone:'teal'},
  {title:'SOP 方法库',desc:'阅读全文、管理修订版本',url:'/legacy#soplib',icon:'☷',tone:'plum'},
  {title:'实验日历',desc:'安排任务与资源',url:'/legacy#labcalendar',icon:'□',tone:'sand'},
  {title:'专业知识',desc:'原理、方法、科研常识',go:'knowledge',icon:'◇',tone:'teal'},
  {title:'文献与解读',desc:'PDF 原件与解读笔记',go:'literature',icon:'▱',tone:'blue'},
  {title:'图示与资料',desc:'查看已导入示意图与图片',go:'media',icon:'▧',tone:'plum'},
  {title:'科研计算',desc:'配液、定量与小工具',url:'/legacy#computekb',icon:'±',tone:'sand'}
];
const domainDescriptions=['序列、比对与进化','表达谱与数据整合','结构、配体与口袋','轨迹与构象分析','电子结构与计算方法','实验原理、方法与常识','代谢物和生物合成','环境配置与复现','写作、绘图与归档'];
let projectScope='';
const persistedProject=()=>{try{return sessionStorage.getItem('wj.project')||''}catch{return ''}};
const storeProject=v=>{try{sessionStorage.setItem('wj.project',v)}catch{}};
const localToday=()=>{const d=new Date();return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')};
const typeOf=f=>/\.pdf$/i.test(f.name)?'pdf':/\.(?:png|jpg|jpeg|webp)$/i.test(f.name)?'image':'other';
function moduleCards(){return shellModules.map(m=>{
 const tag=m.url?'a':'button', action=m.url?'href="'+m.url+'"':'type="button" data-go="'+m.go+'"';
 return '<'+tag+' class="module-card '+m.tone+'" '+action+'><span class="module-symbol" aria-hidden="true">'+m.icon+'</span><span><strong>'+m.title+'</strong><small>'+m.desc+'</small></span><span class="module-arrow" aria-hidden="true">↗</span></'+tag+'>';
}).join('')}
function domainCards(){return categories.map((c,i)=>'<button type="button" class="domain-card" data-category="'+E(c)+'"><strong>'+E(c)+'</strong><small>'+E(domainDescriptions[i])+'</small></button>').join('')}
function projectDeskLink(href, id){
 const url=new URL(href,location.origin);
 if(url.origin!==location.origin||url.pathname!=='/legacy'||!['#eln','#researchplan','#soplib','#labcalendar'].includes(url.hash))return href;
 if(id)url.searchParams.set('project',id);
 else url.searchParams.delete('project');
 return url.pathname+url.search+url.hash;
}
function recordLink(k,r){
 const hash={records:'eln',methodEdits:'soplib',tasks:'labcalendar',researchPlans:'researchplan'}[k];
 return '/legacy'+(['records','methodEdits'].includes(k)?'?entry='+enc(r.id):'')+'#'+hash;
}
function deskRow(r){return '<a class="resume-item" href="'+E(r.url)+'"><span class="resume-kind">'+E(r.group)+'</span><span class="resume-title">'+E(r.title)+'</span><time>'+E(r.date||'')+'</time><span aria-hidden="true">↗</span></a>'}
async function home(){
 const seq=requestSeq;
 const humanDate=new Intl.DateTimeFormat('zh-CN',{month:'long',day:'numeric',weekday:'long'}).format(new Date());
 view.innerHTML='<section class="desk-hero" aria-labelledby="deskTitle"><div class="desk-intro"><p class="desk-kicker">RESEARCH DESK <span></span> '+E(humanDate)+'</p><h1 id="deskTitle">我的工作台</h1><p>科研、日常安排、知识与工具，集中在本机。</p><div class="desk-hero-actions"><a class="desk-cta" href="/legacy#eln">打开实验记录 <span aria-hidden="true">↗</span></a><button class="desk-alt" data-go="literature">打开文献区</button></div></div><svg aria-hidden="true" viewBox="0 0 300 200" class="desk-diagram"><g fill="none" stroke="currentColor" stroke-width="3"><rect x="52" y="41" width="153" height="108" rx="12"/><path d="M82 116L111 82L139 105L171 63M82 130H181M223 69V148H115"/></g><g fill="currentColor"><circle cx="171" cy="63" r="6"/><circle cx="223" cy="148" r="6"/></g></svg></section>'+
 '<section class="desk-project"><label for="projectScope">项目视图</label><select id="projectScope" disabled><option value="">全部项目</option></select><span id="scopeStatus">筛选实验记录与日历任务</span><a href="/legacy#researchplan">项目与甘特图 ↗</a></section>'+
 '<section class="desk-card" id="personal-agenda" aria-label="日历待办"></section>'+
 '<div class="desk-columns"><section class="desk-card" id="recent-work" aria-label="最近工作"><div class="desk-card-title"><div><div class="desk-kicker">RESUME</div><h2>最近工作</h2></div><span class="surface-tag">最近更新</span></div><div id="recent-items" class="desk-rows"><p class="sub">正在读取本地记录…</p></div></section><section class="desk-card" aria-label="今日安排"><div class="desk-card-title"><div><div class="desk-kicker">TODAY</div><h2>今日安排</h2></div><a href="/legacy#labcalendar">打开日历 ↗</a></div><div class="desk-rows" id="today-items"><p class="sub">正在读取本地日历…</p></div></section></div>'+
 '<section class="desk-section"><div class="desk-section-head"><div><div class="desk-kicker">MODULES</div><h2>按工作找工具</h2></div><span>记录、查阅、计算</span></div><div class="module-grid">'+moduleCards()+'</div></section>'+
 '<section class="desk-section"><div class="desk-section-head"><div><div class="desk-kicker">KNOWLEDGE</div><h2>按主题查资料</h2></div><button data-go="knowledge">打开知识库 ↗</button></div><div class="domain-grid">'+domainCards()+'</div></section>';
 mountWJDeskTabs(view);
 const [notes,recovery]=await Promise.all([api('/api/notes').catch(()=>null),api('/api/recovery').catch(()=>null)]);
 if(currentView!=='home'||seq!==requestSeq||!$('projectScope'))return;
 const active=k=>(recovery?.tables?.[k]||[]).filter(r=>!r._wj_deleted);
 const projects=new Map(active('projects').filter(p=>typeof p.id==='string'&&!p.archived).map(p=>[p.id,p.name||p.id]));
 const scope=$('projectScope');
 for(const [id,name] of [...projects].sort((a,b)=>a[1].localeCompare(b[1],'zh-CN')))scope.add(new Option(name+([...projects.values()].filter(v=>v===name).length>1?' · '+id.slice(-8):''),id));
 const params=new URLSearchParams(location.search);
 const requested=params.get('project')||persistedProject();
 projectScope=projects.has(requested)?requested:'';
 storeProject(projectScope);
 if(params.has('project')){
   params.delete('project');
   window.history.replaceState(null,'',location.pathname+(params.size?'?'+params:'')+location.hash);
 }
 scope.value=projectScope;scope.disabled=projects.size===0;
 const followAgendaProject=mountAgenda($('personal-agenda'),projects,projectScope,()=>refreshToday().catch(()=>{}));
 const render=async()=>{
  const p=projectScope;
  for(const a of document.querySelectorAll('#mainView a[href^="/legacy"], #workspaceNav a[href^="/legacy"]'))a.setAttribute('href',projectDeskLink(a.getAttribute('href'),p));
  const objects=p?await api('/api/project-objects?project_id='+enc(p)).catch(()=>null):null;
  if(p!==projectScope||currentView!=='home'||seq!==requestSeq||!$('recent-items'))return;
  const matches=r=>!projectScope||r.project===projectScope;
  $('scopeStatus').textContent=projectScope?'显示该项目的记录、计划、任务、文献和资料':'全部项目 · SOP 和知识条目只在全局显示';
  const recent=[
    ...(!projectScope?(notes||[]).map(n=>({title:n.title,date:String(n.updated||'').slice(0,10),key:n.updated,group:n.kind,url:'/?knowledge='+enc(n.id)})):[]),
    ...['records',...(!projectScope?['methodEdits']:[])].flatMap(k=>active(k).filter(matches).map(r=>({title:r.title,date:String(r.updated||r.date||'').slice(0,10),key:r.updated||r.date,group:k==='records'?'实验记录':'SOP',url:recordLink(k,r)})))
  ].sort((x,y)=>String(y.key||'').localeCompare(String(x.key||''))).slice(0,5);
  const related=[
    ...(objects?.articles||[]).slice(0,5).map(r=>({title:r.title,date:'',group:'文献',url:'/literature?project='+enc(p)+'&id='+enc(r.id)})),
    ...(objects?.assets||[]).slice(0,5).map(r=>({title:r.name,date:'',group:'资料',url:'/api/file/'+enc(r.id)+'?download=1'})),
    ...(p?active('researchPlans').filter(matches).slice(0,5).map(r=>({title:r.title,date:r.start||'',group:'计划',url:'/legacy#researchplan'})):[])
  ];
  $('recent-items').innerHTML=[...recent,...related].map(r=>deskRow({...r,url:projectDeskLink(r.url,p)})).join('')||'<p class="sub">'+(notes===null&&recovery===null?'暂无法读取本地记录。':'没有可继续的记录。')+'</p>';
  drawToday(active('tasks'),Boolean(recovery),p);
 };
 function drawToday(tasks, available, p){
  if(currentView!=='home'||seq!==requestSeq||p!==projectScope||!$('today-items'))return;
  const today=tasks.filter(r=>r.date===localToday()&&(!p||r.project===p)).sort((a,b)=>String(a.start||'').localeCompare(String(b.start||'')));
  $('today-items').innerHTML=today.slice(0,5).map(r=>deskRow({title:r.title,date:r.start||'',group:r.status||'安排',url:projectDeskLink(recordLink('tasks',r),p)})).join('')||'<p class="sub">'+(available?'今天没有日历任务。到实验日历添加安排。':'暂无法读取本地日历。')+'</p>';
  if(today.length>5)$('today-items').insertAdjacentHTML('beforeend','<p class="sub">另有 '+(today.length-5)+' 条，见实验日历。</p>');
 }
 async function refreshToday(){const p=projectScope;const fresh=await api('/api/recovery');if(currentView!=='home'||seq!==requestSeq||p!==projectScope)return;if(recovery?.tables)recovery.tables.tasks=fresh.tables.tasks;drawToday((fresh.tables.tasks||[]).filter(r=>!r._wj_deleted),true,p);}
 scope.onchange=()=>{projectScope=scope.value;storeProject(projectScope);followAgendaProject?.(projectScope);render()};render();
}
async function localShelf(kind){
 const isLit=kind==='literature', seq=requestSeq;
 view.innerHTML='<div class="hub-heading"><div class="desk-kicker">'+(isLit?'LITERATURE':'MEDIA & ASSETS')+'</div><h1>'+(isLit?'文献与解读':'图示与资料')+'</h1><p>'+(isLit?'集中查看已导入的 PDF。原件和解读笔记保留关联。':'浏览本地工作区已导入的示意图、图片和其他原件。')+'</p><div class="actions"><button class="primary" data-go="files">管理 / 导入原件</button>'+(isLit?'<a hidden id="nativeReader" href="/literature">进入文献阅读器 ↗</a>':'')+'</div></div>'+
 '<div class="desk-card shelf-panel"><label for="shelfSearch">按文件名查找</label><input id="shelfSearch" type="search" placeholder="输入关键词"><div class="resource-grid" id="assetShelf"><p class="sub">正在读取本地原件…</p></div></div>'+
 (isLit?'<p class="sub" id="readerNote">当前入口可查看 PDF 原件、建立解读笔记。未启用实时翻译或自动解读。</p>':'<p class="sub">此处列的是已导入原件；未迁移的旧示意图和交互动画不会在这里自动出现。</p>');
 if(isLit)fetch('/api/lit/capabilities',{credentials:'same-origin',cache:'no-store'}).then(async r=>{
  if(!r.ok||!(r.headers.get('content-type')||'').includes('application/json'))return;
  const capabilities=await r.json();
  if(seq!==requestSeq||currentView!==kind||!$('nativeReader')||capabilities.reader!==true)return;
  $('nativeReader').hidden=false;
  if(capabilities.offline_glossary===true&&capabilities.sentence_translation!==true)$('readerNote').textContent='阅读器支持文本选择、摘录与离线术语解释；句子翻译和自动解读未启用。';
 }).catch(()=>{});
 try {
 const all=await api('/api/files');
 if(seq!==requestSeq||currentView!==kind||!$('assetShelf'))return;
 files=all;
 const pool=all.filter(f=>isLit?typeOf(f)==='pdf':typeOf(f)==='image');
 const render=()=>{
   const query=$('shelfSearch').value.trim().toLocaleLowerCase();
   const matched=pool.filter(f=>String(f.name).toLocaleLowerCase().includes(query));
   $('assetShelf').innerHTML=matched.map(f=>{
     const id=E(f.id), name=E(f.name), uri='/api/file/'+enc(f.id);
     const visual=isLit?'<span class="file-cover" aria-hidden="true">PDF</span>':'<img loading="lazy" decoding="async" src="'+uri+'" alt="">';
     return '<article class="resource-card">'+visual+'<div><h2>'+name+'</h2><div class="actions"><button data-asset="'+id+'">'+(isLit?'打开原件':'查看图片')+'</button>'+(isLit?'<button data-lit-note="'+id+'">写解读笔记</button>':'')+'</div></div></article>';
   }).join('')||'<p class="sub">'+(query?'没有同名资料。':'还没有对应原件，从「管理 / 导入原件」添加。')+'</p>';
 };
 $('shelfSearch').oninput=render;render();
 }catch(e){if(seq===requestSeq&&$('assetShelf'))$('assetShelf').textContent='无法读取本地原件：'+e.message}
}
function library(){view.innerHTML=`<header id="libraryHeading" class="library-heading"><div class="eyebrow">KNOWLEDGE LIBRARY</div><h1>${labels[currentView]}</h1><p class="sub">${currentView==='archive'?'保留来源、原始步骤与案例，不默认认定历史方法正确。':currentView==='scripts'?'可编辑、可复制、可导出，禁止在网页中自动执行。':'按科研问题整理：原理、流程、验收、证据边界与参考。'}</p></header><section id="libraryList">${currentView==='knowledge'?`<div class="knowledge-entry"><div class="entry-title"><strong>找知识</strong><small>从常用主题筛查，也可以直接搜正文。</small></div><div class="topic-chips">${categories.map(c=>`<button type="button" data-cat-filter="${E(c)}" ${filterCat===c?'aria-pressed="true"':'aria-pressed="false"'}>${E(c)}</button>`).join('')}</div><div class="actions"><button data-go="literature">文献与解读 ↗</button><button data-go="media">示意图与图片 ↗</button><button data-go="archive">查看原始经验 ↗</button><button type="button" data-learning-bundle>导入图文资料包</button></div></div>`:''}<div class="toolbar"><input id="query" type="search" aria-label="搜索知识条目" placeholder="搜索正文、标题、脚本、来源..." value="${E(filterQuery)}"><select id="cat" aria-label="研究领域"><option value="">全部领域</option>${categories.map(c=>`<option ${c===filterCat?'selected':''}>${E(c)}</option>`).join('')}</select><span id="count" class="sub"></span></div><div id="list" class="list focus-list"></div></section><article id="detail" class="article focus-reader" hidden></article>`;$('query').oninput=()=>{filterQuery=$('query').value;loadList()};$('cat').onchange=()=>{filterCat=$('cat').value;view.querySelectorAll('[data-cat-filter]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.catFilter===filterCat)));loadList()};loadList()}
async function loadList(){let seq=++requestSeq;let kind=currentView==='knowledge'?'专业知识':currentView==='archive'?'原始经验':'';try{let arr=await api('/api/notes?q='+enc(filterQuery)+'&cat='+enc(filterCat)+'&kind='+enc(kind));if(seq!==requestSeq||!['knowledge','archive','scripts'].includes(currentView))return;if(currentView==='scripts'){arr=arr.filter(a=>a.has_code||a.kind==='脚本');if(seq!==requestSeq||currentView!=='scripts')return}data=arr;for(let a of arr){if(![...$('cat').options].some(o=>o.value===a.category)){let op=document.createElement('option');op.value=a.category;op.textContent=a.category;$('cat').append(op)}}$('count').textContent=arr.length+' 条';$('list').innerHTML=arr.map(n=>`<button class="item ${n.id===chosen?'active':''}" data-note="${E(n.id)}"><strong>${E(n.title)}</strong><small>${E(n.category)} · R${n.version}</small></button>`).join('')||'<div class="empty">没有匹配条目</div>';}catch(e){toast(e.message)}}
async function detail(id){if(!$("detail"))return;const seq=++detailSeq;try{let n=await api('/api/note?id='+enc(id));if(seq!==detailSeq||!$('detail'))return;chosen=id;$('detail').innerHTML=`<div class="actions"><button data-list-back>返回列表</button></div><div class="eyebrow">${E(n.category)} / ${E(n.kind)} · R${n.version}</div><h1 tabindex="-1">${E(n.title)}</h1><span class="pill">${E(n.status)}</span><div class="actions"><button class="primary" data-edit="${E(id)}">编辑</button><button data-history="${E(id)}">版本历史</button><button data-md="${E(id)}">导出 Markdown</button><button data-word="${E(id)}" data-version="${n.version}">导出 Word</button><button data-snapshot="${E(id)}" data-version="${n.version}">生成本地笔记目录</button>${n.code?`<button data-code="${E(id)}">导出 ${E(n.ext)}</button><button data-copy="${E(id)}">复制脚本</button>`:''}${n.file||n.file_id?`<button data-asset="${E(n.file_id||n.file)}" data-page="${n.page||0}">打开原始资料${n.page?' · 第 '+n.page+' 页':''}</button>`:''}</div><div id="wjBundleBody" class="content">${renderMD(n.body)}</div><section id="inlineAttachments"></section>${(n.attachments||[]).length?`<h2>补充附件</h2><div class="actions">${(n.attachments||[]).map((a,i)=>`<button data-asset="${E(a)}">附件 ${i+1}</button>`).join("")}</div>`:""}${n.code?`<h2>脚本 / 输入模板</h2><pre>${E(n.code)}</pre>`:''}<div class="source"><strong>来源与审查依据</strong><p>${safeLinks(n.source||'用户添加')}</p><p>更新：${E(n.updated)} ${E(n.editor||'')} ${E(n.change||'')}</p></div>`;$('libraryList').hidden=true;$('libraryHeading').hidden=true;$('detail').hidden=false;document.body.classList.add('document-focus');$('detail').querySelector('h1').focus();renderInlineAttachments(n,seq);wjRenderLearningBundle(n,seq);}catch(e){toast(e.message)}}
function noteAttachmentElement(tag,text=null,attrs={}){
  const el=document.createElement(tag);
  if(text!==null)el.textContent=text;
  for(const [name,value] of Object.entries(attrs))el.setAttribute(name,value);
  return el;
}
function noteAttachmentButton(text,action){
  const el=noteAttachmentElement('button',text,{type:'button'});el.onclick=action;return el;
}
function notePdfPosition(total,requested){
  return Number.isInteger(requested)&&requested>=1&&requested<=total?requested:1;
}
async function inlineNotePdf(panel,file,requested,download){
  const status=noteAttachmentElement('p','正在查找阅读器中的原件…',{role:'status'});
  const original=noteAttachmentElement('a','下载原件',{href:download+'?download=1'});
  panel.append(status,original);
  try{
    const {article}=await api('/api/lit/source-for-file?file_id='+enc(file.id));
    if(!panel.isConnected)return;
    if(!article){
      status.textContent='此 PDF 尚未登记到文献阅读器。登记时可选择已有原件，无需再次上传。';
      panel.append(noteAttachmentElement('a','打开文献阅读器',{href:'/literature'}));return;
    }
    let page=notePdfPosition(article.pages,requested);
    const reader=noteAttachmentElement('a','在文献阅读器打开此页');
    const img=noteAttachmentElement('img',null,{class:'note-pdf-page',loading:'lazy',decoding:'async'});
    const prev=noteAttachmentButton('上一页',()=>{if(page>1){page--;draw();}});
    const next=noteAttachmentButton('下一页',()=>{if(page<article.pages){page++;draw();}});
    const controls=noteAttachmentElement('div',null,{class:'actions'});controls.append(prev,next,reader);panel.append(controls,img);
    img.addEventListener('error',()=>{img.hidden=true;status.textContent='原版预览未加载；可用阅读器或下载原件。';});
    function draw(){
      prev.disabled=page<=1;next.disabled=page>=article.pages;
      reader.href='/literature?id='+enc(article.id)+'&page='+page;
      img.alt=file.name+' · 第 '+page+' 页';img.hidden=false;
      status.textContent='第 '+page+' 页 / '+article.pages+(requested>article.pages&&page===1?' · 标注页超出范围，显示首页':'');
      img.src='/api/lit/page-image?id='+enc(article.id)+'&page='+page+'&width=1000';
    }
    draw();
  }catch(e){if(panel.isConnected)status.textContent='无法读取 PDF 预览：'+e.message;}
}
async function renderInlineAttachments(note,seq){
  try{const rows=await api('/api/files');if(seq!==detailSeq||!$('inlineAttachments'))return;
    const byName=!note.file_id&&note.file?rows.filter(f=>f.name===note.file):[];
    const primary=rows.find(f=>f.id===note.file_id)||(byName.length===1?byName[0]:null);
    const ids=[...new Set([primary?.id,...(note.attachments||[])].filter(Boolean))],host=$('inlineAttachments');
    for(const id of ids){const f=rows.find(row=>row.id===id);if(!f)continue;
      const ext=f.name.split('.').pop().toLowerCase(),url='/api/file/'+enc(f.id);
      if(!['pdf','png','jpg','jpeg','webp'].includes(ext))continue;
      const panel=noteAttachmentElement('details'),label=noteAttachmentElement('summary',f.name);panel.append(label);host.append(panel);
      let opened=false;
      panel.addEventListener('toggle',()=>{
        if(!panel.open||opened)return;
        opened=true;
        if(ext==='pdf'){inlineNotePdf(panel,f,primary?.id===id?Number(note.page):1,url);return;}
        panel.append(noteAttachmentElement('img',null,{class:'note-attachment-image',alt:f.name,src:url}));
      });
    }
  }catch(e){if(seq===detailSeq)toast(e.message)}
}
async function exportNoteWord(id,version){
  const r=await fetch('/api/note/word',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id,version})});
  if(!r.ok)throw Error((await r.json()).error||'Word 导出失败');
  const u=URL.createObjectURL(await r.blob()),a=document.createElement('a');a.href=u;a.download='WJ-note-R'+version+'.docx';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),1000);toast('Word 已保存到本地导出目录');
}

let noteOpening=false;
async function editNote(id='',preset={},resume=false){
if(activeNoteEditor||noteOpening||$('modal').open)return toast('请先完成当前编辑');
noteOpening=true;try{
const entry=id||wjNewNoteID();
const current=await api('/api/note-drafts?entry='+enc(entry));
if(!Number.isSafeInteger(current.base)||current.base<0)throw Error('正式笔记已不可用，请从草稿列表下载保留。');
if(current.draft?.stale||current.draft&&current.draft.base!==current.base)throw Error('原草稿版本已过期。请从草稿列表查阅，不能自动覆盖。');
if(current.draft&&!resume&&!confirm('检测到已保存草稿，恢复该草稿继续编辑？'))return;
let n=current.draft?{...current.draft.values,version:current.base}:id?await api('/api/note?id='+enc(id)):{version:0,title:'',category:filterCat||'科研计算',kind:'专业知识',status:'用户新增 · 待审查',source:'',body:'',code:'',ext:'txt',file:'',file_id:'',page:0,...preset};
if(n.version!==current.base)throw Error('正式笔记已变化，请重新打开。');
files=await api('/api/files');
const fv=n.file_id||'',profile=await api('/api/profile');
if($('modal').open)return;
openModal(id?'编辑知识条目 · R'+n.version:'新建知识条目',`<form id="editForm"><div class="formgrid"><div class="field full"><label>标题</label><input name="title" required value="${E(n.title)}"></div><div class="field"><label>领域</label><input name="category" list="categories" value="${E(n.category)}"><datalist id="categories">${categories.map(c=>`<option value="${E(c)}">`).join('')}</datalist></div><div class="field"><label>资产类型</label><select name="kind">${['专业知识','原始经验','脚本'].map(k=>`<option ${n.kind===k?'selected':''}>${k}</option>`).join('')}</select></div><div class="field full"><label>审查状态</label><input name="status" value="${E(n.status)}"></div><div class="field full"><label>正文（Markdown / 自由文本）</label><textarea name="body" rows="18">${E(n.body)}</textarea></div><div class="field full"><label>来源（文献、原笔记行号、软件版本）</label><textarea name="source" rows="3">${E(n.source)}</textarea></div><div class="field full"><label>关联本地原件或图片</label><select name="file_id"><option value="">不关联</option>${n.file_id&&!files.some(f=>f.id===n.file_id)?`<option value="${E(n.file_id)}" selected>保留未列出的原件</option>`:''}${files.map(f=>`<option value="${E(f.id)}" ${fv===f.id?'selected':''}>${E(f.name)}</option>`).join('')}</select></div><div class="field full"><label>直接导入并关联附件</label><input id="noteUpload" type="file" multiple><button type="button" id="noteImport">导入选中文件</button></div><div class="field full"><label>其他关联原件（Ctrl/Shift 多选）</label><select name="attachments" multiple size="5">${files.map(f=>`<option value="${E(f.id)}" ${(n.attachments||[]).includes(f.id)?'selected':''}>${E(f.name)}</option>`).join('')}</select></div><div class="field"><label>PDF定位页（可空）</label><input name="page" type="number" min="0" value="${E(n.page||0)}"></div><div class="field"><label>脚本扩展名</label><input name="ext" value="${E(n.ext||'txt')}"></div><div class="field full"><label>独立脚本 / 配置内容（可空）</label><textarea name="code" rows="6">${E(n.code)}</textarea></div><div class="field"><label>编辑人（可空）</label><input name="editor" value="${E((current.draft?n.editor:n.editor||profile.name)||'')}"></div><div class="field"><label>修改原因</label><input name="change" value="${E(n.change||'')}" placeholder="新增依据或更正内容"></div></div><div class="actions"><button class="primary" type="submit">保存新版本</button><button type="button" id="discard">取消</button></div></form>`);
const form=$('editForm'),dismiss=$('discard'),persist=form.querySelector('[type=submit]');
for(const key of ['title','category','status','source','body','code','ext','change'])if(typeof n[key]==='string')form.elements[key].value=n[key];
if(n.kind&&!Array.from(form.elements.kind.options).some(o=>o.value===n.kind))form.elements.kind.add(new Option(n.kind,n.kind,true,true));
const legacyFile=n.file||'', known=new Set(files.map(f=>f.id));
const unlisted=(n.attachments||[]).filter(x=>!known.has(x));
const message=noteAttachmentElement('p','草稿尚未写入',{role:'status','aria-live':'polite'});
const retry=noteAttachmentButton('重试写入草稿',()=>{try{stage();writer.retry().catch(()=>{});}catch(e){message.textContent=e.message;}});
const exportCopy=noteAttachmentButton('下载当前未提交内容',()=>{try{wjDownloadDraft(wjSnapshot(form,legacyFile,unlisted));}catch(e){message.textContent=e.message;}});
const fork=noteAttachmentButton('另存为新草稿',()=>{
  if(!confirm('用当前内容新建一份独立草稿？原草稿与正式版本不会改动。'))return;
  try{const values=wjSnapshot(form,legacyFile,unlisted);finish();editNote('',values);}catch(e){message.textContent=e.message;}
});
retry.hidden=fork.hidden=true;dismiss.textContent='保留草稿并关闭';
form.append(message,retry,exportCopy,fork);
let frozen=false, importing=false, invalid=false, pendingAttachments=[], attachmentHost=null;
const setFrozen=(next)=>{
  frozen=next;
  for(const c of form.querySelectorAll('input,select,textarea,button'))c.disabled=next;
  if(!next&&!attachmentHost?.ready()){ $('noteUpload').disabled=true; $('noteImport').disabled=true; }
};
const report=(state,error)=>{
  modalDirty=state!=='saved';
  message.textContent={pending:'修改尚未写入…',saved:'草稿已写入本地工作区，尚未发布',conflict:'草稿或正式版本在其他窗口改变；未覆盖。可下载或另存为新草稿。',error:error?.message||'写入失败'}[state];
  retry.hidden=state!=='error';fork.hidden=state!=='conflict';
};
const writer=wjNoteWriter({entry,base:current.base,token:current.draft?.token||'',request:payload=>api('/api/note-drafts','POST',payload),report});
function stage(){try{writer.stage(wjSnapshot(form,legacyFile,unlisted));invalid=false;}catch(e){invalid=true;message.textContent=e.message;throw e;}}
function finish(){writer.dispose();attachmentHost?.destroy();activeNoteEditor=null;modalDirty=false;$('modal').close();}
activeNoteEditor={
  protect:()=>frozen||importing||invalid||writer.needsProtection()||Boolean(pendingAttachments.length||$('noteUpload')?.files.length),
  close:async continuation=>{
    if(frozen||importing)return;
    if(invalid||writer.conflict()){message.textContent='内容尚未写入。请修正、另存或下载后再关闭。';return;}
    if((pendingAttachments.length||[...$('noteUpload').files].some(file=>!registeredFiles.has(file)))&&!confirm('尚未登记的附件不会写入草稿。仍关闭吗？'))return;
    setFrozen(true);
    try{await writer.flush();finish();continuation?.();}
    catch(e){message.textContent=e.message;}
    finally{if(form.isConnected)setFrozen(false);}
  }
};
form.oninput=e=>{if(e.target.id==='noteUpload'||e.target.closest('[data-wj-local-attachments]'))return;try{stage();}catch{}};
if(unlisted.length)form.append(noteAttachmentElement('p','有 '+unlisted.length+' 个历史附件引用未在文件列表中显示，保留原引用。'));
if(current.draft)message.textContent='已恢复本地草稿，尚未发布。';
else if(!id)stage();
const host=noteAttachmentElement('div',null,{'data-wj-local-attachments':''});
$('noteUpload').before(host);
const registeredFiles=new WeakSet(), picker=$('noteUpload'), registerButton=$('noteImport');
const cancelSelection=noteAttachmentButton('清除未登记选择',()=>{
  if(importing||frozen)return;
  picker.value='';
  attachmentHost?.clear();
});
host.after(cancelSelection);
attachmentHost=mountWJAttachmentHost(host,files=>{pendingAttachments=files.filter(file=>!registeredFiles.has(file));},picker,registerButton);
$('noteImport').onclick=async()=>{
  if(importing||frozen)return;
  const btn=$('noteImport'),input=$('noteUpload'),selected=form.elements.attachments,primary=form.elements.file_id;
  const items=[...new Set([...input.files,...pendingAttachments])].filter(file=>!registeredFiles.has(file));
  if(!items.length)return toast('请先选择文件');
  if(!confirm('将所选原件登记到本地工作区并加入笔记草稿？不会发送给 AI。'))return;
  importing=true;attachmentHost.lock(true);btn.disabled=cancelSelection.disabled=input.disabled=true;
  let done=0;
  try{
    const policy=await attachmentHost.refresh();
    const oversized=items.find(file=>policy.max_file_bytes!==0&&file.size>policy.max_file_bytes);
    if(oversized)throw Error('超过当前单件原件上限：'+oversized.name);
    for(const file of items){
      message.textContent='正在登记原件 '+(done+1)+' / '+items.length;
      const res=await fetch('/api/upload?name='+enc(file.name),{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file}),item=await res.json();
      if(!res.ok)throw Error(item.error||'登记失败');
      for(const sel of [selected,primary]){
        let op=[...sel.options].find(o=>o.value===item.id);
        if(!op){op=new Option(item.name,item.id);sel.add(op);}
        if(sel===selected)op.selected=true;
      }
      registeredFiles.add(file);pendingAttachments=pendingAttachments.filter(candidate=>candidate!==file);
      done++;stage();
    }
    input.value='';attachmentHost?.clear();await writer.flush();
    toast('原件登记及草稿引用已确认，尚未发布笔记');
  }catch(e){message.textContent='已登记 '+done+' 项；未完成：'+e.message;}
  finally{importing=false;attachmentHost.lock(false);cancelSelection.disabled=false;btn.disabled=input.disabled=!attachmentHost.ready();}
};
dismiss.onclick=closeModal;
form.onsubmit=async e=>{
  e.preventDefault();if(frozen||importing)return;
  if(pendingAttachments.length||[...$('noteUpload').files].some(file=>!registeredFiles.has(file))){
    message.textContent='还有未登记的附件。请先导入或移除，再发布。';return;
  }
  try{stage();}catch{return;}
  if(!confirm('确认将当前草稿发布为正式知识版本？'))return;
  setFrozen(true);
  try{
    const saved=await writer.finalize();finish();toast('已写入本地 SQLite · R'+saved.version);
    api('/api/note/files','POST',{id:saved.id,version:saved.version}).catch(err=>toast('数据库已保存；本地副本未生成：'+err.message));
    if(current.base>0&&['knowledge','archive','scripts'].includes(currentView)&&$('detail'))loadList();
    else navigate(saved.kind==='原始经验'?'archive':saved.kind==='脚本'?'scripts':'knowledge',saved.category);
    detail(saved.id);
  }catch(err){if(!writer.conflict())message.textContent=err.message;}
  finally{if(form.isConnected)setFrozen(false);}
};
}catch(e){toast(e.message)}finally{noteOpening=false;}}
async function noteHistory(id){let n=await api('/api/note?id='+enc(id)),h=await api('/api/history?id='+enc(id));openModal('版本历史 · '+n.title,`<p>当前版本 R${n.version}</p>${h.map((r,i)=>`<details><summary>R${r.version} · ${E(r.updated)} · ${E(r.editor||'')}</summary><p>${E(r.change||'历史版本')}</p><pre>${E(r.body.slice(0,6000))}</pre><button data-restore="${i}">恢复为新版本</button></details>`).join('')||'<p class="sub">暂无修改记录。</p>'}`);$('modalBody').querySelectorAll('[data-restore]').forEach(b=>b.onclick=async()=>{if(!confirm('恢复历史正文并创建新版本？'))return;try{let old=h[Number(b.dataset.restore)];await api('/api/note','POST',{...old,version:n.version,change:'恢复 R'+old.version});$('modal').close();detail(id);toast('已创建恢复版本')}catch(e){toast(e.message)}})}
async function fileView(){view.innerHTML='<div class="eyebrow">SOURCE VAULT</div><h1>原始资料与图片</h1><p class="sub">原件独立保存，按需打开。导入后的文件不会自动进入共享HTML。</p><div class="toolbar"><input id="fq" type="search" placeholder="搜索文件名或已索引文本"><input id="upload" type="file" multiple accept=".pdf,.png,.jpg,.jpeg,.webp,.txt,.md,.sh,.py,.r,.inp,.mdp,.pml,.csv,.tsv,.xvg,.fasta,.faa,.fa,.pdb,.cif,.json,.zip,.docx,.xlsx,.pptx"><button id="up" class="primary">导入选中文件</button><button id="wjImportKnowledge" type="button">登记单份图文原件</button><button type="button" data-learning-bundle>导入图文资料包</button></div><div class="notice">原笔记图片仍可补充：导入 PNG/JPG 后，编辑对应知识条目选择关联原件；原始PDF可直接定位页码。文字脚本不会自动执行。</div><div id="fileList" class="rowlist" style="margin-top:16px"></div>';$('fq').oninput=loadFiles;$('wjImportKnowledge').onclick=wjKnowledgeIntake;$('up').onclick=async()=>{let input=$('upload');if(!input.files.length)return toast('请先选择文件');$('up').disabled=true;try{for(let f of input.files){let r=await fetch('/api/upload?name='+enc(f.name),{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:f}),v=await r.json();if(!r.ok)throw Error(v.error);toast('已保存：'+v.name)}input.value='';await loadFiles()}catch(e){toast(e.message)}finally{$('up').disabled=false}};loadFiles()}
async function loadFiles(){try{files=await api('/api/files?q='+enc($('fq')?.value||''));if(!$('fileList'))return;$('fileList').innerHTML=files.map(f=>`<div class="file-row"><div><strong>${E(f.name)}</strong><small>${E(f.category)} · ${(f.size/1024/1024).toFixed(2)} MiB</small></div><div class="actions"><button data-asset="${E(f.id)}">查看 / 下载</button><button data-file-note="${E(f.id)}">建立知识条目</button><button data-asset-projects="${E(f.id)}">项目关联</button></div></div>`).join('')||'<div class="empty">暂无资料</div>'}catch(e){toast(e.message)}}
async function asset(id,page=0){let all=await api('/api/files'),f=all.find(x=>x.id===id||x.name===id);if(!f)return toast('未找到原件，请先在原始资料中导入');let url='/api/file/'+enc(f.id);let ext=f.name.split('.').pop().toLowerCase();openModal(f.name,`<div class="actions"><a href="${url}${page?'#page='+Number(page):''}" target="_blank" rel="noopener">新窗口打开 ↗</a><a href="${url}?download=1">下载原件</a><button id="assetRecordLinks" type="button">查看关联实验</button></div><div id="assetRecordList"></div>${ext==='pdf'?`<iframe class="docviewer" src="${url}${page?'#page='+Number(page):''}" title="原始 PDF"></iframe>`:['png','jpg','jpeg','webp'].includes(ext)?`<img class="asset" src="${url}" alt="${E(f.name)}">`:'<p>此格式保留原件，点击下载或新建知识条目后编辑。</p>'}`);const btn=$('assetRecordLinks'),list=$('assetRecordList');btn.onclick=async()=>{btn.disabled=true;list.textContent='正在查询…';try{const x=await api('/api/experiment-results/by-file?file_id='+enc(f.id));if(!list.isConnected)return;list.replaceChildren();for(const record of x.records){const link=document.createElement('a');link.href='/legacy?record='+enc(record.id);link.textContent=[record.title,record.date,record.archived?'已归档':''].filter(Boolean).join(' · ');const p=document.createElement('p');p.append(link);list.append(p);}if(!x.records.length)list.textContent='暂无关联实验';if(x.truncated){const p=document.createElement('p');p.textContent='仅显示前100条';list.append(p);}}catch(e){list.textContent=e.message;}finally{btn.disabled=false;}};}
async function shareView(){let arr=await api('/api/notes');shareSet=new Set();view.innerHTML='<div class="eyebrow">SHARE / HTML</div><h1>选择性分享</h1><p class="sub">默认不选择任何内容。只将选中的知识正文、可选脚本写入静态 HTML。PDF、图片、历史版本、实验记录、个人档案都不会嵌入。原有 SOP 与实验记录的选择性分享继续在原版工作台内操作。</p><div class="toolbar"><input id="shq" type="search" placeholder="筛选待分享条目"><button id="shExport" class="primary">生成选择性 HTML</button><span id="shCount">0 项</span></div><label><input type="checkbox" id="shCode"> 同时包含选中条目的脚本</label><div class="rowlist" id="shList" style="margin-top:16px"></div>';$('shq').oninput=render;$('shExport').onclick=async()=>{if(!shareSet.size)return toast('请先勾选需要分享的内容');if(!confirm('确认已检查所选正文不含私人信息？不会分享任何原件或历史。'))return;try{let selected=await Promise.all([...shareSet].map(id=>api('/api/note?id='+enc(id))));let code=$('shCode').checked,body=selected.map(n=>`<article><h2>${E(n.title)}</h2><p>${E(n.category)} · ${E(n.status)} · R${n.version}</p><div>${renderMD(n.body)}</div>${code&&n.code?`<pre>${E(n.code)}</pre>`:''}<p>来源：${E(n.source)}</p></article>`).join('');download('WJ_精选知识.html','<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>科研知识分享</title><style>body{max-width:920px;margin:30px auto;padding:20px;font:15px/1.8 sans-serif;color:#213a33}article{border-top:1px solid #bdcfc5;padding:20px 0;overflow-wrap:anywhere}p,pre{white-space:pre-wrap;overflow-wrap:anywhere}pre{background:#eef3ef;padding:15px}</style><h1>科研知识 · 精选分享</h1>'+body+'</html>','text/html;charset=utf-8');toast('已生成选定内容的 HTML')}catch(e){toast(e.message)}};function render(){let q=$('shq').value.toLowerCase();$('shList').innerHTML=arr.filter(n=>(n.title+' '+n.category).toLowerCase().includes(q)).map(n=>`<label class="checkrow"><input type="checkbox" data-share="${E(n.id)}" ${shareSet.has(n.id)?'checked':''}><span>${E(n.title)}<small>${E(n.category)} · ${E(n.kind)}</small></span></label>`).join('');$('shList').querySelectorAll('input').forEach(x=>x.onchange=()=>{x.checked?shareSet.add(x.dataset.share):shareSet.delete(x.dataset.share);$('shCount').textContent=shareSet.size+' 项'})}render()}
const recoveryStateNames={not_checked:'本次运行尚未检查备份',existing_unverified:'今日已有备份，本次未重新校验',created:'已创建并校验新恢复点',failed:'本次备份失败'};
function wjBackupLabel(value){
 if(!value||!Object.hasOwn(recoveryStateNames,value.state))throw Error('无法确认备份状态');
 return recoveryStateNames[value.state]+(value.state==='created'&&typeof value.path==='string'?'：'+value.path:'。');
}
function wjStartupResult(value){
 if(value?.checked===false)return null;
 const r=value?.result;
 if(value?.checked!==true||!Number.isSafeInteger(r?.quarantined)||r.quarantined<0||!Number.isSafeInteger(r?.unrecognized)||r.unrecognized<0)throw Error('无法确认启动恢复状态');
 return r;
}
let recoveryNoticeSeq=0;
async function wjDeskRecoveryNotice(results,seq=++recoveryNoticeSeq){
 const [backup,startup]=results||await Promise.allSettled([api('/api/backup-status'),api('/api/startup-recovery')]);
 if(seq!==recoveryNoticeSeq)return;
 let warnings=[];
 try{if(backup.status==='fulfilled'&&backup.value.state==='failed')warnings.push('本次自动备份失败，请检查并手动重试。');}catch{}
 try{const r=startup.status==='fulfilled'?wjStartupResult(startup.value):null;
   if(r?.quarantined||r?.unrecognized)warnings.push('检测到上次未完成的导入，原件暂存项已保留。');}catch{}
 let host=$('wjDeskRecoveryNotice');
 if(!warnings.length){host?.remove();return;}
 if(!host){host=document.createElement('aside');host.id='wjDeskRecoveryNotice';host.className='notice';host.setAttribute('aria-label','数据保护提示');view.before(host);}
 const t=document.createElement('span'),button=document.createElement('button');
 t.textContent=warnings.join(' ');t.setAttribute('role','status');
 button.type='button';button.textContent='查看数据保护';button.onclick=()=>{navigate('settings');};
 host.replaceChildren(t,document.createTextNode(' '),button);
}
function wjMountRecoveryStatus(host){
 const backup=host.querySelector('#wjBackupState'),startup=host.querySelector('#wjStartupState');
 const retry=host.querySelector('#backupNow'),refresh=host.querySelector('#wjRecoveryRefresh');
 let busy=false;
 async function load(){
   const seq=++recoveryNoticeSeq;
   const [b,s]=await Promise.allSettled([api('/api/backup-status'),api('/api/startup-recovery')]);
   let state=null;
   try{
     if(b.status==='rejected')throw b.reason;
     backup.textContent=wjBackupLabel(b.value);
     state=b.value.state;
     if(state==='failed')backup.textContent+=' 检查磁盘和工作空间，修复后可在此重试。未确认生成新恢复点。';
   }catch{backup.textContent='无法读取备份状态，未确认新的恢复点；可重新读取或手动重试。';}
   try{
     if(s.status==='rejected')throw s.reason;
     const r=wjStartupResult(s.value);
     startup.textContent=r===null?'本次运行未提供启动恢复检查结果。':r.quarantined||r.unrecognized?
       '本次启动隔离 '+r.quarantined+' 个暂存项，位置：工作空间 / logs / abandoned-imports。另有 '+r.unrecognized+' 个未识别或无法移动的暂存项留在工作空间根目录。程序未删除或登记这些项；如需保留内容，请单独复制。ZIP 不包含该目录。':
       '本次启动未发现需要隔离的导入暂存项。';
   }catch{startup.textContent='未能读取启动恢复状态；请重新读取，不要据此清理原件。';}
   await wjDeskRecoveryNotice([b,s],seq);
   return state;
 }
 async function run(write){
   if(busy)return;
   busy=true;retry.disabled=refresh.disabled=true;
   if(write)backup.textContent='正在创建并校验新的恢复点…';
   try{
     let failed=false;
     if(write){try{await api('/api/daily-backup','POST',{});}catch{failed=true;}}
     const state=await load();
     if(write&&failed&&state!=='failed')backup.textContent='没有收到本次备份成功确认，请检查并重试。 '+backup.textContent;
     if(write&&!failed&&state!=='created')backup.textContent+=' 未能复核本次创建的状态，请刷新确认。';
   }finally{busy=false;retry.disabled=refresh.disabled=false;}
 }
 retry.onclick=()=>run(true);refresh.onclick=()=>run(false);
 run(false);
}
async function settings(){
const seq=requestSeq;
let [info,profile]=await Promise.all([api('/api/info').catch(()=>null),api('/api/profile').catch(()=>null)]);
if(seq!==requestSeq||currentView!=='settings')return;
view.innerHTML=`<div class="eyebrow">LOCAL WORKSPACE / 13 ALPHA</div><h1>设置与数据</h1>
<div class="panel"><h2>个人档案</h2><p class="sub">本地档案，不是云账号或数据库加密。新知识编辑可调用姓名；旧实验模块仍使用原用户设置。</p><form id="profileForm" class="formgrid">
<div class="field"><label>姓名</label><input name="name" value="${E(profile?.name)}"></div><div class="field"><label>简称</label><input name="initials" value="${E(profile?.initials)}"></div><div class="field full"><label>单位</label><input name="organization" value="${E(profile?.organization)}"></div><button class="primary" ${profile?'':'disabled'}>保存个人档案</button>${profile?'':'<p role="status">无法读取档案，暂不允许覆盖；请重新进入设置。</p>'}</form></div>
<div class="panel"><h2>当前工作空间</h2><p class="path">${E(info?.dir||'无法读取工作空间路径')}</p><p class="sub">工作空间标识：${E(info?.workspaceId||'未确认')}</p><p>数据库：database/workspace.db。原件自动归档至 library 下的分类目录，知识正文和版本保存在数据库。</p><p>迁移建议：先创建已校验的备份，复制到另一块盘，在新目录恢复并核对记录和原件。直接复制工作空间前须彻底退出 WJ。新目录确认可用前，不删除或覆盖原工作空间。</p></div>
<section class="panel" id="wjDataRecovery" aria-labelledby="wjDataRecoveryHeading">
<h2 id="wjDataRecoveryHeading">备份与启动恢复</h2>
<p id="wjBackupState" role="status" aria-live="polite">正在读取本次备份状态…</p>
<p id="wjStartupState" role="status" aria-live="polite">正在读取本次启动恢复状态…</p>
<div class="actions"><button id="backupNow" type="button" class="primary">立即备份 / 重试</button><button id="wjRecoveryRefresh" type="button">重新读取状态</button><a href="/api/backup">下载完整备份 ZIP</a><a href="/legacy#settings">恢复到新目录 / 导入旧记录 →</a></div>
<p class="sub">直接下载的 ZIP 包含私人资料；请保存到可信位置。恢复校验不替换当前工作空间。</p></section>
<section class="panel" id="wjArchivePolicy" aria-labelledby="wjArchiveHeading"><h2 id="wjArchiveHeading" tabindex="-1">原件大小策略</h2>
<p>适用于通用原件和实验附件。不会改动已保存的原件。导入时检查可用空间，保留 256 MiB；不是磁盘空间预留。</p>
<form class="formgrid"><label>原件大小 <select name="mode"><option value="limit">设置单件上限</option><option value="unlimited">无应用层上限</option></select></label>
<label>数值 <input name="amount" inputmode="numeric" value="512"></label><label>单位 <select name="unit"><option value="bytes">字节</option><option>MiB</option><option>GiB</option></select></label>
<div class="actions"><button name="save" class="primary">保存策略</button><button name="reset" type="button">填入默认</button><button name="reload" type="button">读取当前策略</button></div></form>
<p role="status"></p><p class="sub">独立限制不变：文献上传及自动索引 20 MiB；大 PDF 可仅存原件，后续按页处理。知识草稿 16 MiB；超过 512 MiB 的备份用离线恢复。图片解码、AI 上下文、内存和磁盘仍有限制。</p></section>
<section class="panel" id="wjLocalIndex" aria-labelledby="wjLocalIndexHeading"><h2 id="wjLocalIndexHeading">本地知识索引</h2>
<p>仅在本机提取文字，不联网、不调用 AI。处理过程中请勿退出程序或同时编辑资料。扫描版、图片及超限文件可能仅保存原件。</p>
<p id="wjIndexCoverage" role="status" aria-live="polite">正在读取索引状态…</p>
<div class="actions"><button id="wjIndexResume" type="button" disabled>继续下一批索引</button><button id="wjIndexRetry" type="button" disabled>重试未提取项</button><button id="wjIndexRefresh" type="button">刷新索引状态</button></div>
<p id="wjIndexResult" role="status" aria-live="polite"></p><p class="sub">单批最多100项、128 MiB；统计是有提取文字的文件数，不表示全部页已索引，不含 OCR 或语义检索。</p></section>
<div class="panel"><h2>数据与隐私</h2><p>启动和正常退出尝试创建恢复点；今日已有文件时启动可跳过，本次不视为重新校验。当前候选版不自动删除旧恢复点；请关注磁盘空间，定期将已核验备份另存至独立位置。备份包括数据库、已登记原件及项目/导出文件。恢复时解压到新目录。导出知识的文本、脚本、HTML会自动归档；原版PDF仍使用浏览器打印另存。</p><p>本地助手默认仅检索，不调用模型。外部 API 仅在确认实际发送内容后调用，密钥不保存。不要把活跃 SQLite 放入多设备网盘同步目录。</p><p class="notice">此版本为开发预览：Windows桌面窗口、独立EXE和全套旧界面回归尚待Windows验收；真正云同步尚未实现。</p></div>`;
mountArchivePolicy($('wjArchivePolicy'));
mountLocalIndex($('wjLocalIndex'));
if(new URLSearchParams(location.search).get('wj-settings')==='storage')$('wjArchiveHeading').focus();
$('profileForm').onsubmit=async e=>{e.preventDefault();if(!profile)return;try{await api('/api/profile','POST',Object.fromEntries(new FormData(e.target)));toast('个人档案已保存')}catch(e){toast(e.message)}};
wjMountRecoveryStatus($('wjDataRecovery'));
}
function qaNoteDraft(result,question){
  if(!result||result.state!=='draft'||typeof result.answer!=='string'||!result.answer.trim())throw Error('没有可保存的回答');
  const title='问答｜'+String(question).trim().replace(/\s+/g,' ').slice(0,100);
  const refs=(result.sources||[]).map(s=>[s.label,s.title,'条目 '+s.note_id,'版本 '+s.revision,'片段 SHA-256 '+s.quote_sha256].join(' · '));
  const source=['本地模型：'+String(result.model||'未知'),'模型 SHA-256：'+String(result.model_digest||'未知'),...refs].join('\n');
  const body=['## 问题',String(question),'## 回答（AI 草稿，待核验）',result.notice||'',result.answer].filter(Boolean).join('\n\n');
  return {title,category:'智能问答',kind:'专业知识',status:'AI 问答草稿 · 待核验',source,body};
}

async function assistantView(){
view.innerHTML='<div class="eyebrow">ASSISTANT / LOCAL FIRST</div><h1>智能助手</h1><p class="sub">默认检索本地知识；找不到时明确标注一般性回答。</p><div class="panel"><div class="formgrid"><div class="field full"><label for="qaQuestion">问题</label><textarea id="qaQuestion" rows="5"></textarea></div><div class="field"><label for="qaModel">已批准的本地模型</label><select id="qaModel"></select></div><div class="field"><label for="qaProfile">资源档位</label><select id="qaProfile"><option value="light">轻量 · CPU</option><option value="balanced">均衡 · CPU</option><option value="performance">性能 · 可选GPU</option></select></div></div><label class="checkrow"><input id="qaGPU" type="checkbox" disabled>允许 GPU（仅性能档）</label><label class="checkrow"><input type="checkbox" disabled>联网检索请使用全局上下文助手</label><label class="checkrow"><input type="checkbox" disabled>Zotero 全文（待接入）</label><label class="checkrow"><input id="qaConsent" type="checkbox">允许本次问题与检索片段发送至已验证的本机 Ollama</label><div class="actions"><button id="qaSend" class="primary" disabled>提问</button><button id="qaSave" type="button" disabled>生成笔记草稿</button></div><p id="qaNotice" role="status"></p><pre id="qaAnswer" style="white-space:pre-wrap"></pre><div id="qaSources"></div></div>';
const q=$('qaQuestion'),m=$('qaModel'),p=$('qaProfile'),g=$('qaGPU'),c=$('qaConsent'),b=$('qaSend'),ans=$('qaAnswer'),notice=$('qaNotice'),sources=$('qaSources');
const save=$('qaSave');let last=null;
save.onclick=()=>{if(last&&!$('modal').open)editNote('',qaNoteDraft(last.result,last.question));};
p.onchange=()=>{g.disabled=p.value!=='performance';if(g.disabled)g.checked=false;c.checked=false};for(const el of [q,m,g])el.oninput=()=>c.checked=false;
try{const state=await api('/api/lit/ai/status');if(!m.isConnected)return;for(const item of state.choices)m.add(new Option(item.name,item.name));if(state.model)m.value=state.model;b.disabled=!m.options.length}catch(e){notice.textContent=e.message}
b.onclick=async()=>{if(!c.checked||!q.value.trim())return toast('请确认本次本机模型调用');b.disabled=true;save.disabled=true;last=null;const asked=q.value;ans.textContent='正在处理…';notice.textContent='';sources.replaceChildren();
try{const x=await api('/api/qa','POST',{question:asked,model:m.value,profile:p.value,confirmed:true,gpu_allowed:g.checked});ans.textContent=x.answer||x.state;if(x.state==='draft'&&typeof x.answer==='string'&&x.answer.trim()){last={result:x,question:asked};save.disabled=false;}notice.textContent=[x.notice,'模型回答及引用尚未验证科学结论。'].filter(Boolean).join(' ');
for(const row of x.sources||[]){const link=document.createElement('a');link.href='/?knowledge='+enc(row.note_id);link.textContent=row.label+' · '+row.title;const line=document.createElement('p');line.append(link);sources.append(line)}}catch(e){ans.textContent=e.message}finally{b.disabled=false;c.checked=false}};
}

document.addEventListener('click',async e=>{let b=e.target.closest('button,a');if(!b)return;let d=b.dataset;try{if(d.view)navigate(d.view);else if(d.go)navigate(d.go);else if(Object.hasOwn(d,'learningBundle'))wjLearningBundleView();else if(d.category)navigate('knowledge',d.category);else if(d.catFilter&&$('cat')){$('cat').value=$('cat').value===d.catFilter?'':d.catFilter;$('cat').dispatchEvent(new Event('change'));}else if(d.litNote){const f=files.find(x=>x.id===d.litNote);if(f)editNote('',{title:'文献解读｜'+f.name,file_id:f.id,source:'本地 PDF 原件',body:'## 研究问题\n\n## 主要证据\n\n## 适用边界\n\n## 待核实\n'});}else if(Object.hasOwn(d,'listBack')){++detailSeq;document.body.classList.remove('document-focus');$('detail').hidden=true;$('libraryHeading').hidden=false;$('libraryList').hidden=false;([...$('list').querySelectorAll('button')].find(x=>x.dataset.note===chosen)||$('query')).focus();}else if(d.note)detail(d.note);else if(d.edit)editNote(d.edit);else if(d.history)noteHistory(d.history);else if(d.word){await exportNoteWord(d.word,Number(d.version))}else if(d.snapshot){let x=await api('/api/note/files','POST',{id:d.snapshot,version:Number(d.version)});toast('本地笔记：'+x.note)}else if(d.md){let n=await api('/api/note?id='+enc(d.md));download(fname(n.title)+'.md',mdText(n))}else if(d.code){let n=await api('/api/note?id='+enc(d.code));download(fname(n.title)+'.'+(n.ext||'txt'),n.code)}else if(d.copy){let n=await api('/api/note?id='+enc(d.copy));await navigator.clipboard.writeText(n.code);toast('已复制脚本')}else if(d.asset)asset(d.asset,d.page||0);else if(d.fileNote){let f=files.find(x=>x.id===d.fileNote);editNote('',{title:f?.name||'',file_id:d.fileNote,kind:'原始经验',source:'本地导入资料'})}}catch(err){toast(err.message)}});
$('toggleNav').onclick=()=>{const open=document.body.classList.toggle('menu-open');$('toggleNav').setAttribute('aria-expanded',String(open));if(open)$('workspaceNav').querySelector('[data-view]').focus();};
async function reviewImportView(){
  if($('modal').open)return toast('请先完成当前编辑');
  try{
    const rows=await api('/api/files');if($('modal').open)return;
    openModal('导入精读报告','<p>选择 Work 或 GitHub 交接返回的 request.json 与 result.json。结果保存为待核验笔记，不覆盖已编辑内容。</p><form id="reviewForm"><div class="formgrid"><div class="field full"><label>任务文件<input name="request" type="file" accept=".json" required></label></div><div class="field full"><label>结果文件<input name="result" type="file" accept=".json" required></label></div><div class="field full"><label>笔记标题<input name="title" required maxlength="200"></label></div><div class="field"><label>知识分类<input name="category" value="文献精读" required maxlength="100"></label></div><div class="field"><label>本地原文（仅 Work 本地任务需要）<select name="file_id"><option value="">DOI 任务无需选择</option></select></label></div></div><label class="checkrow"><input name="confirmed" type="checkbox" required>确认导入所选任务和报告；内容仍需核验</label><button class="primary" type="submit">导入为笔记</button><p id="reviewStatus" role="status"></p></form>');
    const form=$('reviewForm'),status=$('reviewStatus');
    for(const f of rows.filter(f=>f.name.toLowerCase().endsWith('.pdf')))form.elements.file_id.add(new Option(f.name,f.id));
    form.oninput=()=>modalDirty=true;
    form.onsubmit=async e=>{
      e.preventDefault();const f=new FormData(form),rq=f.get('request'),rs=f.get('result'),btn=form.querySelector('button[type=submit]');
      if(rq.size>65536||rs.size>524288)return status.textContent='文件超过大小限制';
      btn.disabled=true;status.textContent='正在核对并导入…';
      try{
        const parsed=JSON.parse(await rq.text()),task=parsed.task||parsed;
        const x=await api('/api/review/import','POST',{task,result:await rs.text(),title:f.get('title'),category:f.get('category'),file_id:f.get('file_id'),confirmed:f.get('confirmed')==='on'});
        if(!form.isConnected||!$('modal').open)return;
        modalDirty=false;$('modal').close();navigate('knowledge');await detail(x.note_id);
        toast(x.snapshot_warning|| (x.state==='unchanged'?'已打开已有精读笔记；未覆盖':'已导入待核验的精读笔记'));
      }catch(err){status.textContent=err.message}finally{btn.disabled=false}
    };
  }catch(e){toast(e.message)}
}

$('reviewImport').onclick=reviewImportView;
document.addEventListener('keydown',e=>{
  if(e.defaultPrevented||e.repeat||e.isComposing||$('modal').open)return;
  const el=e.target;if(el&& (el.matches?.('input,textarea,select')||el.isContentEditable))return;
  if((e.ctrlKey||e.metaKey)&&!e.shiftKey&&!e.altKey&&e.key.toLowerCase()==='k'){e.preventDefault();navigate('assistant');$('qaQuestion')?.focus();}
  if((e.ctrlKey||e.metaKey)&&e.shiftKey&&!e.altKey&&e.key.toLowerCase()==='n'){e.preventDefault();editNote();}
});
$('newNote').onclick=()=>editNote();$('wjDrafts').onclick=wjOpenDrafts;api('/api/info').then(i=>$('localstate').textContent='已连接 · 本地保存').catch(e=>$('localstate').textContent='连接失败：'+e.message);
const linkedNote=new URLSearchParams(location.search).get('knowledge');
queueMicrotask(()=>{if(linkedNote&&linkedNote.length<=250){navigate('knowledge');detail(linkedNote);}else navigate('home');wjDeskRecoveryNotice();});

async function assetProjects(id){
 try{
   const data=await api('/api/project-links?kind=asset&id='+enc(id));
   const linked=new Set(data.project_ids);
   const name=p=>p.name+' · '+p.id.slice(-8)+(p.archived?'（已归档）':'');
   openModal('资料项目关联',`<p>同一原件可供多个项目使用；移除关联不会删除文件。</p>
      <div id="asset-project-list">${data.projects.filter(p=>linked.has(p.id)).map(p=>`<p>${E(name(p))} <button data-detach-project="${E(p.id)}">移除关联</button></p>`).join('')}</div>
      <label>活动项目 <select id="asset-project-choice"><option value="">请选择</option>${data.projects.filter(p=>!p.archived).map(p=>`<option value="${E(p.id)}">${E(name(p))}</option>`).join('')}</select></label>
      <button id="attachAssetProject">添加关联</button>`);
   const update=async(action,project_id)=>{if(!project_id)return;try{
     await api('/api/project-links','POST',{kind:'asset',id,project_id,action});await assetProjects(id);
   }catch(e){toast(e.message)}};
   $('attachAssetProject').onclick=()=>update('attach',$('asset-project-choice').value);
   $('asset-project-list').querySelectorAll('[data-detach-project]').forEach(b=>b.onclick=()=>update('detach',b.dataset.detachProject));
 }catch(e){toast(e.message)}
}
document.addEventListener('click',e=>{const target=e.target.closest('[data-asset-projects]');if(target)assetProjects(target.dataset.assetProjects)});


function mountAgenda(host,projects,initialProject,onChanged){
  if(!host)return;
  const n=(tag,text,attrs={})=>{const a=document.createElement(tag);if(text!==null)a.textContent=text;for(const [k,v] of Object.entries(attrs))a.setAttribute(k,v);return a;};
  const button=(title,fn)=>{const a=n('button',title,{type:'button'});a.onclick=async()=>{try{await fn();}catch(e){if(host.isConnected)status.textContent=e.message;}};return a;};
  const field=(title,x)=>{const a=n('label',title+' ');a.append(x);return a;};
  const scope=n('select',null,{'aria-label':'日历显示范围'});
  scope.add(new Option('全部日程','all'));scope.add(new Option('未分配项目（可含私人事项）','unassigned'));
  for(const [id,title] of projects)scope.add(new Option(title,'p:'+id));
  scope.value=initialProject?'p:'+initialProject:'all';
  const day=n('input',null,{type:'date','aria-label':'选择日程日期'});day.value=localToday();
  const month=n('input',null,{type:'month','aria-label':'查看月份'});month.value=day.value.slice(0,7);
  const title=n('input',null,{type:'text',maxlength:'200',placeholder:'输入待办或日程事项','aria-label':'待办标题'});
  const time=n('input',null,{type:'time','aria-label':'可选开始时间'});
  const end=n('input',null,{type:'time','aria-label':'可选结束时间'});
  const target=n('select',null,{'aria-label':'新事项归属'});
  target.add(new Option('请选择归属','?'));target.add(new Option('未分配项目',''));
  for(const [id,name] of projects)target.add(new Option(name,id));
  target.value=initialProject||'?';
  const status=n('p','',{role:'status'}), grid=n('div',null,{class:'wj-agenda-grid'}), items=n('div',null,{class:'wj-agenda-items'});
  let current=null, serial=0, saving=false;
  function params(start,finish){
    const p=scope.value.startsWith('p:')?scope.value.slice(2):'';
    return new URLSearchParams({start,end:finish,scope:p?'project':scope.value,project_id:p});
  }
  function bounds(){
    if(!/^\d{4}-\d{2}$/.test(month.value))throw Error('请选择月份');
    const [y,m]=month.value.split('-').map(Number);
    if(y<1900||y>9998||m<1||m>12)throw Error('月份超出范围');
    const count=new Date(Date.UTC(y,m,0)).getUTCDate();
    return [month.value+'-01',month.value+'-'+String(count).padStart(2,'0'),count,new Date(Date.UTC(y,m-1,1)).getUTCDay()];
  }
  async function load(){
    const token=++serial, [start,finish,count,weekday]=bounds();
    current=null;status.textContent='正在读取本地日程…';
    const x=await api('/api/agenda?'+params(start,finish));
    if(token!==serial||!host.isConnected)return;
    current=x;grid.replaceChildren();items.replaceChildren();
    for(const w of ['一','二','三','四','五','六','日'])grid.append(n('strong',w));
    for(let i=0;i<(weekday+6)%7;i++)grid.append(n('span',''));
    for(let i=1;i<=count;i++){
      const d=month.value+'-'+String(i).padStart(2,'0');
      const count=x.items.filter(t=>t.date===d).length;
      const cell=button(String(i)+(count?' · '+count:''),()=>{day.value=d;drawDay();});
      cell.setAttribute('aria-label',d+'，'+count+' 项');cell.dataset.date=d;grid.append(cell);
    }
    drawDay();status.textContent='日历与实验日程共用同一份本地数据。';
  }
  async function changeArchive(task, action, rev){
    if(saving)return;
    const restoring=action==='unarchive';
    if(!confirm((restoring?'恢复到日历：':'移入历史档案（不删除）：')+task.title+'？'))return;
    saving=true;
    try{
      let failure=null;
      try{await api('/api/recovery','POST',{action,kind:'tasks',id:task.id,rev});onChanged?.();}
      catch(e){failure=e;}
      const saved=restoring?'已恢复到日历，历史仍保留。':'已归档，仍可在历史档案中查看或恢复。';
      try{
        await load();
        if(archive.open)await searchHistory(0);
        status.textContent=failure?'操作未确认，请查看当前状态：'+failure.message:saved;
      }catch(e){
        status.textContent=(failure?'操作未确认。':saved)+' 刷新失败：'+e.message;
      }
    }finally{saving=false;}
  }
  function drawDay(){
    if(!current)return;
    items.replaceChildren(n('h3',day.value+' · 待办与日程'));
    for(const a of grid.querySelectorAll('button'))a.setAttribute('aria-pressed',String(a.dataset.date===day.value));
    const tasks=current.items.filter(x=>x.date===day.value);
    for(const task of tasks){
      const row=n('div',null,{class:'wj-agenda-task'});
      const complete=n('input',null,{type:'checkbox','aria-label':'完成 '+task.title});complete.checked=task.status==='已完成';
      complete.onchange=async()=>{
        if(saving||!current){complete.checked=task.status==='已完成';return;}
        const value=complete.checked?'已完成':'待办';saving=true;complete.disabled=true;
        try{await api('/api/recovery','POST',{action:'save',kind:'tasks',id:task.id,rev:current.rev,values:{status:value}});onChanged?.();await load();if(archive.open)await searchHistory(0);}
        catch(e){complete.checked=task.status==='已完成';status.textContent=e.message;}
        finally{saving=false;complete.disabled=false;}
      };
      const rev=current.rev;
      row.append(complete,n('span',[task.start,task.title,task.project_name,task.status].filter(Boolean).join(' · ')),
                 button('归档',()=>changeArchive(task,'archive',rev)));items.append(row);
    }
    if(!tasks.length)items.append(n('p','该日期暂无事项。'));
  }
  day.onchange=()=>{if(day.value.slice(0,7)!==month.value){month.value=day.value.slice(0,7);load().catch(e=>status.textContent=e.message);}else drawDay();};
  month.onchange=()=>{day.value=month.value+'-01';load().catch(e=>status.textContent=e.message);};
  scope.onchange=()=>{load().catch(e=>status.textContent=e.message);if(archive.open)searchHistory(0);};
  const add=button('添加待办 / 日程',async()=>{
    if(saving)return;
    if(!title.value.trim()||!day.value||target.value==='?')throw Error('请填写事项、日期并选择归属');
    if(!current)throw Error('请先刷新日历');
    if(!confirm('保存到 '+day.value+'，归属 '+target.options[target.selectedIndex].text+'？'))return;
    saving=true;add.disabled=true;
    try{
      await api('/api/recovery','POST',{action:'save',kind:'tasks',id:'',rev:current.rev,values:{title:title.value.trim(),date:day.value,project:target.value,start:time.value,end:end.value,status:'待办'}});
      title.value='';time.value='';end.value='';onChanged?.();await load();if(archive.open)await searchHistory(0);
    }finally{saving=false;add.disabled=false;}
  });
  const ai=button('AI 整理所选日期',async()=>{
    if(!day.value)throw Error('请选择日期');
    const requested=params(day.value,day.value).toString();
    const x=await api('/api/agenda?'+requested);
    if(!host.isConnected||params(day.value,day.value).toString()!==requested)return;
    const text=JSON.stringify({date:x.start,scope:x.scope,project_id:x.project_id,rev:x.rev,digest:x.digest,items:x.items},null,1);
    if(new TextEncoder().encode(text).length>3500)throw Error('当日日程超出本地助手文字限制，请缩小项目范围');
    document.dispatchEvent(new CustomEvent('wj:agenda-context',{detail:{text}}));
  });
  const actions=n('div',null,{class:'wj-agenda-controls'});
  actions.append(field('日程范围',scope),field('月份',month),field('日期',day),button('今天',async()=>{day.value=localToday();month.value=day.value.slice(0,7);await load();}),button('刷新',load),ai);
  const form=n('div',null,{class:'wj-agenda-controls'});form.append(field('事项',title),field('归属',target),field('开始',time),field('结束',end),add);

  const archive=n('details',null,{class:'wj-agenda-history'});
  archive.append(n('summary','历史档案（包括已完成、已归档和修改前的记录）'));
  const keyword=n('input',null,{type:'search',maxlength:'200',placeholder:'搜索标题、说明、资源或状态','aria-label':'历史关键词'});
  const from=n('input',null,{type:'date','aria-label':'历史起始日期'}),to=n('input',null,{type:'date','aria-label':'历史结束日期'});
  const historyStatus=n('p','',{role:'status'}),historyRows=n('div',null);
  let historyPage=null,historySerial=0;
  const historyParams=()=>{const p=scope.value.startsWith('p:')?scope.value.slice(2):'';return {scope:p?'project':scope.value,project_id:p,q:keyword.value,start:from.value,end:to.value};};
  async function searchHistory(offset=0){
    const serial=++historySerial,filters=historyParams(),key=JSON.stringify(filters);
    if(offset&&(!historyPage||historyPage.key!==key))offset=0;
    historyStatus.textContent='正在读取历史…';
    try{
      const result=await api('/api/agenda/history?'+new URLSearchParams({...filters,offset:String(offset)}));
      if(!host.isConnected||serial!==historySerial||key!==JSON.stringify(historyParams()))return;
      if(offset&&historyPage.rev!==result.rev){historyPage=null;return searchHistory(0);}
      historyPage={key,rev:result.rev};historyRows.replaceChildren();
      for(const item of result.items){
        const entry=n('details',null,{class:'wj-agenda-history-item'});
        entry.append(n('summary',[item.date,item.title,item.status||'未标状态',item.archived?'已归档':'',item.current?'当前记录':'历史修订 '+(item.revision_index+1)].filter(Boolean).join(' · ')));
        for(const [caption,value] of [['归属',item.project_name],['安排时间',[item.start,item.end].filter(Boolean).join('–')],['说明',item.note],['资源',item.resource],['保存时间（非实际完成时间）',item.saved_at],['记录 ID',item.id]]){
          if(value)entry.append(n('p',caption+'：'+value));
        }
        if(item.current&&item.archived)entry.append(button('恢复到日历',()=>changeArchive(item,'unarchive',result.rev)));
        historyRows.append(entry);
      }
      if(!result.items.length)historyRows.append(n('p','没有符合条件的历史记录。'));
      const nav=n('div',null,{class:'wj-agenda-controls'});
      if(offset>0)nav.append(button('上一页',()=>searchHistory(Math.max(0,offset-40))));
      if(offset+result.items.length<result.total)nav.append(button('下一页',()=>searchHistory(offset+40)));
      historyRows.append(nav);historyStatus.textContent='共 '+result.total+' 条记录及历史修订；当前范围：'+scope.options[scope.selectedIndex].text+'。';
    }catch(e){if(serial===historySerial){historyPage=null;historyRows.replaceChildren();historyStatus.textContent=e.message;}}
  }
  const historyControls=n('div',null,{class:'wj-agenda-controls'});
  historyControls.append(field('关键词',keyword),field('起始日期',from),field('结束日期',to),button('查询历史',()=>searchHistory(0)));
  archive.append(n('p','日期筛选使用当时的安排日期。完成和归档都不会删除记录；旧版本只读。'),historyControls,historyStatus,historyRows);
  const clearHistory=()=>{++historySerial;historyPage=null;historyRows.replaceChildren();historyStatus.textContent='查询条件已变化，请重新查询。';};
  for(const control of [scope,keyword,from,to])control.addEventListener('input',clearHistory);
  archive.addEventListener('toggle',()=>{if(archive.open)searchHistory(0);});

  const open=n('a','打开完整日历',{href:'/legacy#labcalendar'});
  host.replaceChildren(n('h2','日历与待办'),n('p','按日期提前安排；未分配项目不自动认定为私人事项。'),actions,grid,items,form,status,open,archive);
  load().catch(e=>status.textContent=e.message);
  return nextProject=>{
    scope.value=nextProject?'p:'+nextProject:'all';
    target.value=nextProject||'?';
    clearHistory();
    if(archive.open)searchHistory(0);
    load().catch(e=>status.textContent=e.message);
  };
}


// Local host contracts, kept in the existing static bundle.
function archiveBytes(value, unit) {
  const rates={bytes:1,MiB:1048576,GiB:1073741824};
  if(!/^[1-9]\d*$/.test(String(value))||!Object.hasOwn(rates,unit))throw Error('请输入正整数，可切换到字节精确设置。');
  const bytes=Number(value)*rates[unit];
  if(!Number.isSafeInteger(bytes))throw Error('超出可精确表示的字节范围。');
  return bytes;
}
let wjIndexBusy=false;
function mountLocalIndex(host){
  const coverage=host.querySelector('#wjIndexCoverage'),result=host.querySelector('#wjIndexResult');
  const resume=host.querySelector('#wjIndexResume'),retry=host.querySelector('#wjIndexRetry'),refresh=host.querySelector('#wjIndexRefresh');
  let known=null,loading=false;
  function lock(){
    resume.disabled=loading||wjIndexBusy||!known||!known.pending;
    retry.disabled=loading||wjIndexBusy||!known||!known.original_only;
    refresh.disabled=loading||wjIndexBusy;
  }
  function show(state){
    for(const key of ['files','with_extracted_text','pending','original_only','notes','note_categories']){
      if(!Number.isSafeInteger(state[key])||state[key]<0)throw Error('索引状态无效');
    }
    if(state.with_extracted_text+state.pending+state.original_only!==state.files)throw Error('索引计数不一致');
    known=state;
    coverage.textContent='原件 '+state.files+' · 有提取文字 '+state.with_extracted_text+' · 待处理 '+state.pending+' · 仅原件 '+state.original_only+'；笔记 '+state.notes+'，分类 '+state.note_categories+'。索引统计不代表原件完整性校验。';
  }
  async function load(){
    if(loading||wjIndexBusy)return;
    loading=true;lock();
    try{show(await api('/api/local-index'));}catch{known=null;coverage.textContent='无法读取索引状态，请刷新。';}
    finally{loading=false;lock();}
  }
  async function run(retryFailed){
    if(wjIndexBusy||loading||!known)return;
    if(!confirm(retryFailed?'重试未提取项？仅在本地处理，不修改原件。':'继续处理一批本地索引？请保持程序开启。'))return;
    wjIndexBusy=true;lock();result.textContent='正在本地处理本批，完成前请勿退出…';
    const guard=e=>{e.preventDefault();e.returnValue='';};
    window.addEventListener('beforeunload',guard);
    try{
      const state=await api('/api/local-index','POST',{confirmed:true,retry:retryFailed});
      show(state);
      result.textContent='本批新增提取 '+state.newly_indexed+' 项；剩余待处理 '+state.pending+' 项。';
    }catch{known=null;result.textContent='未收到本批成功确认，请刷新状态并核查原件。';}
    finally{
      window.removeEventListener('beforeunload',guard);wjIndexBusy=false;lock();
      // Another settings view may have been mounted while this request ran.
      if(!host.isConnected){const current=document.getElementById('wjLocalIndex');if(current)mountLocalIndex(current);}
      else await load();
    }
  }
  resume.onclick=()=>run(false);retry.onclick=()=>run(true);refresh.onclick=load;load();
}
function mountArchivePolicy(host){
  const form=host.querySelector('form'), field=form.elements, status=host.querySelector('[role=status]');
  let current=null, busy=false;
  const lock=()=>{for(const key of ['mode','amount','unit','save','reset'])field[key].disabled=busy||!current||(['amount','unit'].includes(key)&&field.mode.value==='unlimited');field.reload.disabled=busy;};
  const failure=e=>{status.textContent=e.message;};
  async function reload(){
    const state=await api('/api/archive-policy');
    if(!Number.isSafeInteger(state.revision)||state.revision<0||!Number.isSafeInteger(state.max_file_bytes)||state.max_file_bytes<0)throw Error('原件策略无法精确读取，未修改设置。');
    current=state;
    field.mode.value=state.max_file_bytes?'limit':'unlimited';
    field.unit.value=state.max_file_bytes%1048576?'bytes':'MiB';
    field.amount.value=state.max_file_bytes?(field.unit.value==='bytes'?state.max_file_bytes:state.max_file_bytes/1048576):512;
    status.textContent=state.max_file_bytes?('当前生效：'+state.max_file_bytes.toLocaleString('zh-CN')+' 字节（'+(state.max_file_bytes/1048576).toLocaleString('zh-CN',{maximumFractionDigits:4})+' MiB）'):'当前生效：不设应用层单件原件大小上限；仍受磁盘空间限制。';
  }
  async function run(fn){if(busy)return;busy=true;lock();try{await fn();}catch(e){failure(e);}finally{busy=false;lock();}}
  field.mode.onchange=lock;
  field.reload.onclick=()=>run(reload);
  field.reset.onclick=()=>{field.mode.value='limit';field.unit.value='MiB';field.amount.value=512;lock();status.textContent='已填入默认 512 MiB，保存后生效。';};
  form.onsubmit=e=>{e.preventDefault();if(!current)return;run(async()=>{
    const max=field.mode.value==='unlimited'?0:archiveBytes(field.amount.value,field.unit.value);
    if(!max&&!confirm('取消应用层原件大小上限？预览、AI 和磁盘限制仍然有效。'))return;
    try{await api('/api/archive-policy','POST',{expected_revision:current.revision,max_file_bytes:max});}
    catch(err){if(err.status===409){await reload();status.textContent+='。其他窗口已修改策略，请核对后再改。';return;}throw err;}
    current=null;await reload();
  });};
  run(reload);
}

function wjNoteWriter({entry,base,token='',request,report,delay=420,maximum=2200}){
  let pending=null, active=null, quiet=null, ceiling=null, failed=null, sealed=false;
  const stop=()=>{clearTimeout(quiet);clearTimeout(ceiling);quiet=ceiling=null;};
  function flush(){
    stop();
    if(active)return active;
    if(failed)return Promise.reject(failed);
    if(!pending)return Promise.resolve(token);
    active=(async()=>{
      while(pending){
        const values=pending;pending=null;
        try{
          const saved=await request({action:'put',entry,base,token,values});
          if(typeof saved.token!=='string'||!saved.token)throw Error('草稿回执缺少版本令牌');
          token=saved.token;
        }catch(e){if(!pending)pending=values;failed=e;report(e.status===409?'conflict':'error',e);throw e;}
      }
      report('saved');return token;
    })().finally(()=>{active=null;});
    return active;
  }
  const background=()=>flush().catch(()=>{});
  return {
    stage(values){if(sealed)throw Error('正在发布');pending=values;if(failed)return;report('pending');clearTimeout(quiet);quiet=setTimeout(background,delay);if(!ceiling)ceiling=setTimeout(background,maximum);},
    flush,
    retry(){if(failed?.status===409)return Promise.reject(failed);failed=null;return flush();},
    needsProtection:()=>Boolean(pending||active||failed||sealed),
    conflict:()=>failed?.status===409,
    async finalize(){if(sealed)throw Error('正在发布');sealed=true;try{await flush();if(!token)throw Error('没有已确认的草稿');return await request({action:'finalize',entry,token});}
      catch(e){if(e.status===409)failed=e;report(e.status===409?'conflict':'error',e);throw e;}finally{sealed=false;}},
    dispose:stop
  };
}
function wjNewNoteID(){return 'U-'+crypto.randomUUID().replaceAll('-','');}
function wjDownloadDraft(values){
  const url=URL.createObjectURL(new Blob([JSON.stringify(values,null,2)],{type:'application/json;charset=utf-8'}));
  const a=document.createElement('a');a.href=url;a.download='WJ-note-unsaved.json';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1500);
}
function wjSnapshot(form,legacyFile,unlisted){
  const d=new FormData(form),out={};
  for(const k of ['title','category','kind','status','source','body','code','ext','file_id','editor','change'])out[k]=String(d.get(k)??'');
  out.file=legacyFile;out.page=Number(d.get('page')||0);
  if(!Number.isSafeInteger(out.page)||out.page<0||out.page>2147483647)throw Error('请输入有效的 PDF 页码。');
  out.attachments=[...new Set([...d.getAll('attachments'),...unlisted])];
  return out;
}

function mountWJAttachmentHost(host,onChange,picker,register){
  let child=null, disposed=false, current=null, locked=false;
  let policyMessage='正在读取本地原件策略…',componentMessage='';
  const status=noteAttachmentElement('p',policyMessage,{role:'status'});
  const paintStatus=()=>{if(!disposed)status.textContent=policyMessage+componentMessage;};
  const unavailable=()=>{componentMessage=' 拖拽和粘贴组件载入失败；可在读取有效策略后使用文件选择。';paintStatus();};
  const stage=noteAttachmentElement('fieldset',null,{'aria-label':'拖拽或粘贴附件'});
  const refreshButton=noteAttachmentButton('刷新原件策略',()=>refresh().catch(()=>{}));
  stage.inert=stage.disabled=true;picker.disabled=register.disabled=true;host.replaceChildren(status,refreshButton,stage);
  const suppressStaleInput=e=>{if(!current||locked){e.preventDefault();e.stopImmediatePropagation();}};
  for(const name of ['drop','paste','change'])stage.addEventListener(name,suppressStaleInput,true);
  const change=e=>{if(host.contains(e.target))onChange(child?.files()||[]);};
  host.addEventListener('wj-attachments-change',change);
  function attach(){
    if(disposed||child||!current||!host.isConnected||!window.WJAttachmentInput?.mount)return;
    try{child=window.WJAttachmentInput.mount(stage,current);componentMessage='';paintStatus();}
    catch{unavailable();}
  }
  if(!window.WJAttachmentInput?.mount){
    let loader=document.getElementById('wjAttachmentBundle');
    if(!loader){
      const css=noteAttachmentElement('link',null,{rel:'stylesheet',href:'/wj-attachment-input.css'});document.head.append(css);
      loader=noteAttachmentElement('script',null,{id:'wjAttachmentBundle',src:'/wj-attachment-input.js'});
      loader.addEventListener('error',()=>{loader.dataset.wjAttachmentState='failed';},{once:true});
      // A successful HTTP load without the expected API is also an unavailable component.
      loader.addEventListener('load',()=>{if(!window.WJAttachmentInput?.mount)loader.dataset.wjAttachmentState='failed';},{once:true});
      document.head.append(loader);
    }
    if(loader.dataset.wjAttachmentState==='failed')unavailable();
    else{
      loader.addEventListener('load',()=>loader.dataset.wjAttachmentState==='failed'?unavailable():attach(),{once:true});
      loader.addEventListener('error',unavailable,{once:true});
    }
  }
  let refreshInFlight=null;
  function refresh(){
    if(refreshInFlight)return refreshInFlight;
    refreshInFlight=(async()=>{
      refreshButton.disabled=true;
      try{
        const p=await api('/api/archive-policy');
        if(disposed)throw Error('附件编辑已关闭。');
        if(!Number.isSafeInteger(p.max_file_bytes)||p.max_file_bytes<0)throw Error('服务返回的原件策略无效。');
        current={max_file_bytes:p.max_file_bytes};
        if(child)child.setArchivePolicy(current);
        stage.inert=stage.disabled=locked;
        policyMessage=(p.max_file_bytes?'单件原件上限 '+p.max_file_bytes.toLocaleString('zh-CN')+' 字节。':'原件不设应用层单件上限。')+' 本地预览仍受独立限制，不调用 AI。';
        paintStatus();attach();
        return current;
      }catch(e){
        if(!disposed){current=null;stage.inert=stage.disabled=true;picker.disabled=register.disabled=true;policyMessage='未取得有效的原件策略。所选文件不会被清除，也不会登记；请刷新策略。'+e.message;paintStatus();}
        throw e;
      }finally{refreshButton.disabled=locked;}
    })().finally(()=>{refreshInFlight=null;});
    return refreshInFlight;
  }
  refresh().then(()=>{if(!disposed)picker.disabled=register.disabled=false;}).catch(()=>{});
  refreshButton.onclick=async()=>{try{await refresh();if(!disposed)picker.disabled=register.disabled=false;}catch{}};
  return {refresh,ready:()=>Boolean(current),lock(value){locked=value;stage.inert=stage.disabled=locked||!current;refreshButton.disabled=locked||Boolean(refreshInFlight);},clear(){child?.clear();onChange([]);},destroy(){disposed=true;host.removeEventListener('wj-attachments-change',change);child?.destroy();onChange([]);}};
}

async function wjOpenDrafts(){
  if(activeNoteEditor||noteOpening||$('modal').open)return toast('请先完成当前编辑');
  try{
    const {items}=await api('/api/note-drafts');if(activeNoteEditor||noteOpening||$('modal').open)return;
    openModal('恢复知识草稿','<p>从本地工作区恢复已确认的快照。过期草稿不覆盖正式版本。</p><div id="wjDraftRows"></div>');
    const rows=$('wjDraftRows');
    if(!items.length){rows.textContent='没有已保存的草稿。';return;}
    for(const row of items){
      const item=noteAttachmentElement('section',null,{class:'file-row'});
      item.append(noteAttachmentElement('span',(row.title||'未命名')+' · '+row.updated+(row.stale?' · 有冲突':'')));
      if(!row.stale)item.append(noteAttachmentButton('恢复编辑',()=>{$('modal').close();editNote(row.entry,{},true);}));
      item.append(noteAttachmentButton('下载快照',async()=>{
        try{const {draft}=await api('/api/note-drafts?entry='+enc(row.entry));if(!draft)throw Error('未找到草稿');wjDownloadDraft(draft.values);}
        catch(e){toast(e.message);}
      }));
      rows.append(item);
    }
  }catch(e){toast(e.message);}
}

const wjDeskCards={'project':'项目视图','agenda':'日历与待办','recent':'最近工作','today':'今日安排','tools':'快捷工具','topics':'知识主题','ai':'本地 AI','personalNote':'个人笔记'};
const wjDeskDefault={
  all:{title:'综合',cards:Object.keys(wjDeskCards)},
  research:{title:'科研',cards:['project','recent','tools','topics','ai']},
  schedule:{title:'日程',cards:['agenda','today','project']},
  personal:{title:'个人',cards:['agenda','today','personalNote','ai']},
};
function wjDeskViews(raw){
  const defaults=Object.entries(wjDeskDefault).map(([id,v])=>({id,title:v.title,cards:[...v.cards],hidden:false}));
  if(!Array.isArray(raw))return defaults;
  const ids=new Set(), out=[];
  for(const v of raw.slice(0,12)){
    if(!v||typeof v.id!=='string'||!(/^[a-z]+$|^v-[0-9a-f]{32}$/.test(v.id))||ids.has(v.id)||(!Object.hasOwn(wjDeskDefault,v.id)&&!v.id.startsWith('v-')))continue;
    if(typeof v.title!=='string'||!v.title.trim()||/[\x00-\x1f\x7f]/.test(v.title)||!Array.isArray(v.cards))continue;
    ids.add(v.id);out.push({id:v.id,title:v.title.trim().slice(0,24),cards:[...new Set(v.cards.filter(k=>typeof k==='string'&&Object.hasOwn(wjDeskCards,k)))],hidden:v.hidden===true});
  }
  const missing=defaults.filter(v=>!ids.has(v.id));
  if(out.length+missing.length>12){for(let i=out.length-1;i>=0&&out.length+missing.length>12;i--)if(out[i].id.startsWith('v-'))out.splice(i,1);}
  out.push(...missing);
  if(out.every(v=>v.hidden))out[0].hidden=false;
  return out;
}
function mountWJDeskTabs(root){
  let rows=wjDeskViews(null);
  try{rows=wjDeskViews(JSON.parse(localStorage.getItem('wj.home.views.v1')||'null'));}catch{}
  const n=noteAttachmentElement,b=noteAttachmentButton;
  const header=n('section',null,{class:'wj-home-tabs','aria-label':'首页视图'}), nav=n('div',null,{class:'actions'}), panel=n('div',null,{class:'wj-home-card-stack'});
  const settings=n('details',null,{class:'wj-home-view-editor'}), summary=n('summary','管理首页视图'), manage=n('div'), status=n('p',null,{role:'status'});
  settings.append(summary,manage,status);header.append(nav,settings);
  const nodes={
    project:root.querySelector('.desk-project'), agenda:root.querySelector('#personal-agenda'),recent:root.querySelector('#recent-work'),
    today:root.querySelector('#today-items').closest('section'),tools:root.querySelectorAll('.desk-section')[0],topics:root.querySelectorAll('.desk-section')[1],ai:n('section',null,{class:'desk-card'}),personalNote:n('section',null,{class:'desk-card'})
  };
  nodes.ai.append(n('h2','本地 AI'),n('p','沿用现有助手权限；首页不自动调用模型或上传附件。'),n('button','打开上下文 AI',{type:'button','data-context-ai':''}),n('button','智能检索',{type:'button','data-go':'assistant'}));
  nodes.personalNote.append(n('h2','个人笔记'),n('p','沿用本地草稿、附件和历史版本。'),b('新建个人笔记',()=>editNote('',{category:'个人笔记'})));
  for(const node of Object.values(nodes))panel.append(node);
  root.querySelector('.desk-columns').remove();root.append(header,panel);
  let selected=rows.find(v=>!v.hidden).id;
  try{const prev=localStorage.getItem('wj.home.active');if(rows.some(v=>v.id===prev&&!v.hidden))selected=prev;}catch{}
  const info=n('p','正在读取工作空间布局…',{role:'status','data-home-layout-state':''});
  const controls=n('div',null,{class:'actions'}), use=n('button','保存当前布局到工作空间',{type:'button'}), load=n('button','读取工作空间布局',{type:'button'});
  controls.append(use,load);settings.append(controls,info);
  let revision=null, configured=false, dirty=false, pending=null, working=false, ready=false;
  const snapshot=()=>({views:rows.map(r=>({...r,cards:[...r.cards]})),active:selected});
  function local(){
    try{localStorage.setItem('wj.home.views.v1',JSON.stringify(rows));localStorage.setItem('wj.home.active',selected);status.textContent='本机显示偏好已保存。';}
    catch{status.textContent='此会话可用；浏览器未允许持久保存。';}
  }
  function setButtons(){use.disabled=working||!ready||revision===null;load.disabled=working||!ready;}
  async function get(){
    const r=await api('/api/workbench-layout?scope=home');
    if(!Number.isSafeInteger(r?.revision)||r.revision<0||(!r.revision)!==(r.values===null))throw Error('无效布局版本');
    if(r.values!==null&&(!Array.isArray(r.values?.views)||typeof r.values.active!=='string'||!wjDeskViews(r.values.views).some(v=>v.id===r.values.active&&!v.hidden)))throw Error('无效布局内容');
    return r;
  }
  async function read(force){
    if(working)return;working=true;setButtons();
    try{
      const r=await get();
      revision=r.revision;configured=r.values!==null;
      if(r.values&&(force||!dirty)){rows=wjDeskViews(r.values.views);selected=r.values.active;dirty=false;render();local();}
      info.textContent=configured?(dirty?'已保留当前本机更改；确认后可保存到工作空间。':'工作空间布局已读取。'):'尚无工作空间布局。可手动保存当前布局；未自动迁移。';
    }catch{
      revision=null;configured=false;info.textContent='工作空间布局服务不可用，当前原点的本机设置仍可用。';
    }finally{ready=true;working=false;setButtons();}
  }
  async function write(){
    if(working||revision===null)return;
    working=true;setButtons();
    try{
      while(pending&&revision!==null){
        const values=pending;pending=null;
        try{
          const x=await api('/api/workbench-layout','POST',{scope:'home',expected_revision:revision,values});
          if(!Number.isSafeInteger(x?.revision)||x.revision<revision||x.revision<1)throw Error('无效保存回执');
          revision=x.revision;configured=true;dirty=Boolean(pending);info.textContent='工作空间布局已保存。';
        }catch(e){
          pending=null;dirty=true;
          if(e.status===409){configured=false;revision=null;info.textContent='另一窗口改过布局。当前修改留在本机，未覆盖工作空间；请读取最新版本再编辑。';}
          else {configured=false;revision=null;info.textContent='未确认保存到工作空间，当前修改留在本机。请重新读取后重试。';}
        }
      }
    }finally{working=false;setButtons();}
  }
  const save=()=>{dirty=true;local();if(configured&&revision!==null){pending=snapshot();write();}};
  use.onclick=()=>{if(revision===null)return;if(!configured&&!confirm('将当前首页布局存入工作空间？只迁移显示设置。'))return;pending=snapshot();write();};
  load.onclick=()=>{if(dirty&&!confirm('读取工作空间布局可能替换此窗口尚未同步的首页布局。继续？'))return;read(true);};
  setButtons();
  function render(){
    if(!rows.some(v=>v.id===selected&&!v.hidden))selected=rows.find(v=>!v.hidden).id;
    const v=rows.find(x=>x.id===selected);
    nav.replaceChildren(...rows.filter(x=>!x.hidden).map(x=>{
      const button=b(x.title,()=>{selected=x.id;render();save();nav.querySelector('[aria-pressed=true]')?.focus();});
      button.setAttribute('aria-pressed',String(x.id===selected));return button;
    }));
    for(const [key,node] of Object.entries(nodes)){
      node.hidden=!v.cards.includes(key);
      node.style.order=v.cards.includes(key)?String(v.cards.indexOf(key)):'99';
    }
    manage.replaceChildren();
    const rowtools=n('div',null,{class:'actions'});
    const select=n('select',null,{'aria-label':'选择管理的视图'});
    for(const x of rows)select.add(new Option(x.title+(x.hidden?'（隐藏）':''),x.id));
    select.value=v.id;
    function editor(){
      const chosen=rows.find(x=>x.id===select.value)||v;
      function saveAgain(){const what=chosen.id;render();save();const current=manage.querySelector('select');if(rows.some(x=>x.id===what))current.value=what;current.dispatchEvent(new Event('change'));}
      const rename=b('重命名',()=>{const title=prompt('视图名称',chosen.title)?.trim();if(title&&!/[\x00-\x1f\x7f]/.test(title)){chosen.title=title.slice(0,24);saveAgain();}});
      const visibility=b(chosen.hidden?'恢复显示':'隐藏视图',()=>{
        if(!chosen.hidden&&rows.filter(x=>!x.hidden).length===1){status.textContent='至少保留一个可见视图。';return;}
        chosen.hidden=!chosen.hidden;saveAgain();
      });
      const move=(key,step)=>{const list=key?chosen.cards:rows,i=key?list.indexOf(key):list.indexOf(chosen);if(i<0||i+step<0||i+step>=list.length)return;[list[i],list[i+step]]=[list[i+step],list[i]];saveAgain();};
      cardlist.replaceChildren(rename,visibility,b('视图左移',()=>move(null,-1)),b('视图右移',()=>move(null,1)));
      for(const key of [...chosen.cards,...Object.keys(nodes).filter(k=>!chosen.cards.includes(k))]){
        const section=n('div',null,{class:'actions'}),visible=chosen.cards.includes(key);
        section.append(n('span',wjDeskCards[key]),b(visible?'隐藏卡片':'恢复卡片',()=>{chosen.cards=visible?chosen.cards.filter(k=>k!==key):[...chosen.cards,key];saveAgain();}));
        if(visible)section.append(b('上移',()=>move(key,-1)),b('下移',()=>move(key,1)));
        cardlist.append(section);
      }
    }
    const cardlist=n('div');select.onchange=editor;
    rowtools.append(select,b('新增视图',()=>{if(rows.length>=12){status.textContent='已达 12 个视图。';return;}
      const title=prompt('新视图名称')?.trim();if(title&&!/[\x00-\x1f\x7f]/.test(title)){selected='v-'+crypto.randomUUID().replaceAll('-','');rows.push({id:selected,title:title.slice(0,24),cards:[...v.cards],hidden:false});render();save();}
    }),b('恢复默认布局',()=>{if(confirm('恢复默认视图及卡片？不会改变任何科研记录。')){rows=wjDeskViews(null);selected='all';render();save();}}));
    manage.append(rowtools,cardlist);editor();
  }
  render();read(false);
}

function wjRelativeImages(markdown){
  const refs=new Set();
  // Common Markdown image form only: no HTML, URLs, traversal or assumed file matches.
  for(const m of markdown.matchAll(/!\[[^\]\r\n]*\]\(([^\s)]+)\)/g)){
    const raw=m[1];let path;
    try{path=decodeURIComponent(raw);}catch{continue;}
    if(!path||/^[/\\#]/.test(path)||/[:\\?\x00-\x1f]/.test(path)||path.split('/').some(x=>!x||x==='..'))continue;
    if(/\.(png|jpe?g|webp)$/i.test(path))refs.add(path.replace(/^\.\//,''));
  }
  return [...refs];
}
function wjKnowledgeIntake(){
  if($('modal').open)return;
  openModal('整理图文原件','<p>保留原始 DOCX 或 Markdown。Markdown 可提取本地相对路径用于核对；图片按你确认登记为附件。此入口不提取 DOCX 内嵌图片；若有带清单的 ZIP，请使用「导入图文资料包」。</p><form id="wjIntake"><label>原文 <input type="file" name="sourceFile" accept=".md,.docx" required></label><label>额外图片 <input type="file" name="images" accept=".png,.jpeg,.jpg,.webp" multiple></label><label>标题 <input name="title" required></label><label>分类 <input name="category" value="科研计算" required></label><label>来源 <textarea name="provenance" rows="2"></textarea></label><p id="wjIntakeRefs"></p><button class="primary">确认登记并建立草稿</button><p role="status"></p></form>');
  const form=$('wjIntake'), f=form.elements, status=form.querySelector('[role=status]');
  let busy=false;
  f.sourceFile.onchange=async()=>{
    const file=f.sourceFile.files[0];$('wjIntakeRefs').textContent='';
    if(!file)return;
    if(!f.title.value)f.title.value=file.name.replace(/\.[^.]+$/,'');
    try{
      if(!/\.md$/i.test(file.name)||file.size>2*1048576)return;
      const refs=wjRelativeImages(await file.text());
      if(f.sourceFile.files[0]!==file)return;
      $('wjIntakeRefs').textContent=refs.length?'原文相对图片路径（只提示，不自动匹配）：'+refs.slice(0,20).join('、')+(refs.length>20?' 等 '+refs.length+' 项':''):'未识别到常见格式的相对图片路径。';
    }catch(e){status.textContent=e.message;}
  };
  form.onsubmit=async e=>{
    e.preventDefault();if(busy)return;
    const src=f.sourceFile.files[0],images=[...f.images.files];
    if(!src||!/\.(md|docx)$/i.test(src.name)||images.length>98){status.textContent='选择 DOCX 或 Markdown；附件不得超过 98 张。';return;}
    if(images.some(file=>!/\.(png|jpe?g|webp)$/i.test(file.name))){status.textContent='仅登记 PNG、JPEG 或 WebP 图片。';return;}
    if(!confirm('确认把这些原件登记到本地并创建草稿？不调用 AI 或外部服务。'))return;
    const title=f.title.value,category=f.category.value,source=f.provenance.value;let done=0;
    busy=knowledgeIntakeBusy=true;modalDirty=true;for(const control of form.elements)control.disabled=true;
    const guard=e=>{e.preventDefault();e.returnValue='';};window.addEventListener('beforeunload',guard);
    const close=$('closeModal');close.disabled=true;
    try{
      let body='原始资料见关联原件。';
      if(/\.md$/i.test(src.name)&&src.size<=2*1048576)body=await src.text();
      else if(/\.md$/i.test(src.name))body='超过此界面 2 MiB 文本读取上限；保留原件，不自动写入正文。';
      const ids=[];
      for(const file of [src,...images]){
        status.textContent='本地登记 '+(done+1)+' / '+(1+images.length);
        const response=await fetch('/api/upload?name='+enc(file.name),{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file});
        const v=await response.json();if(!response.ok)throw Error(v.error||'登记失败');
        ids.push(v.id);done++;
      }
      modalDirty=false;knowledgeIntakeBusy=false;$('modal').close();
      await editNote('',{title,category,source:[source,'本地原件：'+src.name].filter(Boolean).join('\n'),body,file_id:ids[0],attachments:ids.slice(1)});
      if(!activeNoteEditor)toast('原件已登记；草稿未打开，可在原始资料中重新关联。');
    }catch(err){status.textContent='已登记 '+done+' 项；未完成：'+err.message;}
    finally{busy=knowledgeIntakeBusy=false;for(const control of form.elements)control.disabled=false;close.disabled=false;window.removeEventListener('beforeunload',guard);}
  };
  // Both keyboard Escape and the header button obey the active registration guard.
  const lockClose=e=>{if(busy&&e.type==='cancel'){e.stopImmediatePropagation();e.preventDefault();}};
  $('modal').addEventListener('cancel',lockClose,true);
  $('modal').addEventListener('close',()=>$('modal').removeEventListener('cancel',lockClose,true),{once:true});
}

function wjBundleAsset(row){
  return !!row&&typeof row.id==='string'&&/^[a-f0-9]{32}$/.test(row.id)
    &&typeof row.sha256==='string'&&/^[a-f0-9]{64}$/.test(row.sha256)
    &&Number.isSafeInteger(row.size)&&row.size>=0;
}
function wjBundleImagePath(path){
  return typeof path==='string'&&/^images\/[^/\\:?%#\x00-\x1f()]+\.(?:png|jpe?g|webp)$/i.test(path)&&path.startsWith('images/');
}
// The original Markdown remains untouched. Only a standalone image line outside code
// is eligible, and only via the authenticated local API and the current note attachments.
function wjBundleBody(body,bundle,attachments){
  const registered=new Set(Array.isArray(bundle.image_references)?bundle.image_references:[]);
  const allowed=new Set(attachments),out=[],part=[];
  const flush=()=>{out.push(renderMD(part.join('\n')));part.length=0;};
  let fence=false;
  for(const line of String(body||'').split(/\r?\n/)){
    if(/^\s*(?:```|~~~)/.test(line)){fence=!fence;part.push(line);continue;}
    const match=!fence&&line.match(/^\s*!\[([^\]\r\n]*)\]\(([^()\r\n]+)\)\s*$/);
    if(!match){part.push(line);continue;}
    flush();
    const path=match[2];
    const row=wjBundleImagePath(path)&&registered.has(path)&&Object.hasOwn(bundle.files||{},path)?bundle.files[path]:null;
    if(!wjBundleAsset(row)||!allowed.has(row.id)){
      out.push('<p class="notice">图片未显示：缺少可用的本地映射。</p>');
      continue;
    }
    out.push('<figure><img class="note-attachment-image" loading="lazy" decoding="async" alt="'+E(match[1])+'" data-wj-bundle-image="'+row.id+'" data-wj-bundle-size="'+row.size+'"></figure>');
  }
  flush();return out.join('');
}
// Probe only a bounded prefix; uncertainty leaves the immutable original downloadable.
async function wjBundlePreviewPixels(url,size){
  const end=Math.min(size,256*1024)-1;
  const res=await fetch(url,{headers:{Range:'bytes=0-'+end},redirect:'error',credentials:'same-origin'});
  if(res.status!==206||res.headers.get('Content-Range')!=='bytes 0-'+end+'/'+size||
     Number(res.headers.get('Content-Length'))!==end+1){await res.body?.cancel();return 0;}
  const b=new DataView(await res.arrayBuffer());
  if(b.byteLength!==end+1)return 0;
  const u=i=>b.getUint8(i),be=i=>b.getUint16(i),le=i=>b.getUint16(i,true);
  const tag=i=>String.fromCharCode(u(i),u(i+1),u(i+2),u(i+3));
  const type=res.headers.get('Content-Type');
  let w=0,h=0;
  if(type==='image/png'&&tag(0)==='\x89PNG'&&tag(4)==='\r\n\x1a\n'&&b.getUint32(8)===13&&tag(12)==='IHDR'){
    for(let i=33;i+8<=b.byteLength;i+=b.getUint32(i)+12){
      const t=tag(i+4);
      if(t==='acTL'||t==='IHDR')return 0;
      if(t==='IDAT'){w=b.getUint32(16);h=b.getUint32(20);break;}
    }
  }else if(type==='image/jpeg'&&be(0)===0xffd8){
    for(let i=2;i<b.byteLength;){
      if(u(i)!==0xff)return 0;
      while(u(i)===0xff)i++;
      const t=u(i++),n=be(i);
      if(n<2||i+n>b.byteLength)return 0;
      if([0xc0,0xc1,0xc2].includes(t)&&n>=11){w=be(i+5);h=be(i+3);break;}
      if(!(t>=0xe0&&t<=0xef)&&![0xfe,0xc4,0xdb,0xdd].includes(t))return 0;
      i+=n;
    }
  }else if(type==='image/webp'&&tag(0)==='RIFF'&&tag(8)==='WEBP'&&b.getUint32(4,true)+8===size){
    let i=12,cw,ch;
    if(tag(i)==='VP8X'){
      if(b.getUint32(16,true)!==10||(u(20)&2))return 0;
      cw=1+le(24)+u(26)*65536;ch=1+le(27)+u(29)*65536;i=30;
      while(['ICCP','ALPH'].includes(tag(i))){const n=b.getUint32(i+4,true);i+=8+n+n%2;}
    }
    if(tag(i)==='VP8 '&&tag(i+10).slice(1)==='\x9d\x01\x2a'){w=le(i+14)&0x3fff;h=le(i+16)&0x3fff;}
    else if(tag(i)==='VP8L'&&u(i+8)===0x2f){const n=b.getUint32(i+9,true);w=1+(n&0x3fff);h=1+((n>>>14)&0x3fff);}
    if(cw&&(cw!==w||ch!==h))return 0;
  }
  return w>0&&h>0&&w<=16384&&h<=16384?w*h:0;
}
async function wjRenderLearningBundle(note,seq){
  const root=$('wjBundleBody');
  if(!root)return;
  try{
    const {bundle}=await api('/api/learning-bundle?id='+enc(note.id));
    if(!root.isConnected||seq!==detailSeq||!bundle||typeof bundle!=='object')return;
    root.innerHTML=wjBundleBody(note.body,bundle,[note.file_id,...(note.attachments||[])]);
    let remaining=12_000_000, attempted=0;
    for(const img of root.querySelectorAll('figure img[data-wj-bundle-image]')){
      if(!root.isConnected||seq!==detailSeq)return;
      const id=img.dataset.wjBundleImage,size=Number(img.dataset.wjBundleSize),url='/api/file/'+id;
      const missing=()=>{
        const notice=noteAttachmentElement('p','超出预览预算或无法确认静态图片。',{class:'notice'});
        notice.append(' ',noteAttachmentElement('a','下载原件',{href:url+'?download=1'}));
        img.replaceWith(notice);
      };
      if(remaining<=0||attempted>=32||size<=0||size>16*1048576){missing();continue;}
      attempted++;
      let pixels=0;
      try{pixels=await wjBundlePreviewPixels(url,size);}catch{}
      if(!root.isConnected||seq!==detailSeq)return;
      if(!pixels||pixels>remaining){missing();continue;}
      remaining-=pixels;
      img.addEventListener('error',missing,{once:true});img.src=url;
    }
  }catch{
    // Legacy, offline and errored mapping requests keep the original inert body.
  }
}
async function wjSendLearningBundle(file,mode,digest,signal){
  const headers={'Content-Type':'application/zip','X-WJ-Learning':mode};
  if(mode==='import')headers['X-WJ-Bundle-SHA256']=digest;
  const res=await fetch('/api/learning-bundle',{method:'POST',credentials:'same-origin',headers,body:file,signal});
  let value;
  try{value=await res.json();}catch{throw Error('本地导入服务返回无效响应（HTTP '+res.status+'）。');}
  if(!res.ok)throw Error(typeof value?.error==='string'?value.error:'本地导入失败（HTTP '+res.status+'）。');
  return value;
}
function wjLearningBundleView(){
  if($('modal').open)return toast('请先完成当前编辑');
  openModal('导入图文资料包','<p>选择含清单、原始 Word、Markdown 和本地图片的 ZIP。先预检，确认后才登记原件并建立知识条目。</p><form id="wjBundleForm"><label>资料包 <input name="zip" type="file" accept=".zip,application/zip" required></label><div class="actions"><button class="primary" type="submit">预检资料包</button><button id="wjBundleCommit" type="button" disabled>确认导入到知识库</button><button id="wjBundleCancelPreview" type="button" hidden>取消预检</button></div><p id="wjBundleStatus" role="status"></p><div id="wjBundlePlan"></div></form>');
  const modal=$('modal'), form=$('wjBundleForm'), input=form.elements.zip, close=$('closeModal');
  const start=form.querySelector('[type=submit]'), commit=$('wjBundleCommit'), cancel=$('wjBundleCancelPreview'), status=$('wjBundleStatus'), plan=$('wjBundlePlan');
  let request=null, approved=null, importing=false;
  const unload=e=>{e.preventDefault();e.returnValue='';};
  const lock=e=>{if(importing){e.preventDefault();e.stopImmediatePropagation();}};
  modal.addEventListener('cancel',lock,true);
  modal.addEventListener('close',()=>{request?.abort();modal.removeEventListener('cancel',lock,true);},{once:true});
  function reset(){
    request?.abort();request=null;approved=null;plan.replaceChildren();status.textContent='';commit.disabled=true;start.disabled=false;cancel.hidden=true;
  }
  function line(label,text){plan.append(noteAttachmentElement('p',label+text));}
  input.onchange=reset;
  cancel.onclick=()=>{reset();status.textContent='预检已取消。没有登记原件或创建知识条目。';};
  form.onsubmit=async e=>{
    e.preventDefault();if(request||importing)return;
    const file=input.files[0];if(!file)return;
    reset(); const controller=new AbortController();request=controller;start.disabled=true;cancel.hidden=false;
    status.textContent='正在本机预检…';
    try{
      const x=await wjSendLearningBundle(file,'preview',null,controller.signal);
      if(request!==controller||!form.isConnected||input.files[0]!==file)return;
      if(x?.state!=='preview'||!/^[a-f0-9]{64}$/.test(x.bundle_sha256)||!x.files||typeof x.files!=='object'||!Array.isArray(x.image_references))
        throw Error('预检响应不完整，未启用导入。');
      const rows=Object.entries(x.files);
      line('标题：',x.title);line('分类：',x.category);
      line('原始 Word：',x.source);line('Markdown 正文：',x.markdown);
      line('文件及容量：',rows.length+' 个文件，'+rows.reduce((sum,[,row])=>sum+(Number.isSafeInteger(row?.size)?row.size:0),0)+' 字节；ZIP '+file.size+' 字节。');
      line('原件 SHA-256：',x.bundle_sha256);
      line('正文图片：',x.image_references.length?x.image_references.join('、'):'无');
      line('注意：','原始 ZIP 和清单中全部原件均保留；重复导入同一 ZIP 不覆盖已编辑笔记。');
      approved={file,digest:x.bundle_sha256};commit.disabled=false;status.textContent='预检通过；尚未登记原件。';
    }catch(err){if(request===controller&&!controller.signal.aborted)status.textContent=err.message;}
    finally{if(request===controller){request=null;start.disabled=false;cancel.hidden=true;}}
  };
  commit.onclick=async()=>{
    if(importing||!approved||approved.file!==input.files[0])return;
    importing=knowledgeIntakeBusy=true;commit.disabled=input.disabled=start.disabled=close.disabled=true;
    window.addEventListener('beforeunload',unload);
    status.textContent='正在登记原件与知识条目，请勿关闭。';
    let next=null;
    try{
      const x=await wjSendLearningBundle(approved.file,'import',approved.digest);
      if(x?.state==='import_incomplete'){
        status.textContent='导入未完成。已登记原件不会删除；请保留同一 ZIP 并重试。'+(typeof x.message==='string'?' '+x.message:'');
        const rows=Object.entries(x.catalog||{}).filter(([,asset])=>wjBundleAsset(asset));
        plan.querySelector('[data-wj-recovery]')?.remove();
        if(rows.length){
          const box=noteAttachmentElement('section',null,{'data-wj-recovery':''});
          box.append(noteAttachmentElement('h3','已保留的原件'));
          for(const [name,asset] of rows){
            const p=noteAttachmentElement('p');
            p.append(noteAttachmentElement('a',name,{href:'/api/file/'+asset.id+'?download=1'}));box.append(p);
          }
          plan.append(box);
        }
        return;
      }
      if(!['imported','already_imported'].includes(x?.state)||!/^U-[a-f0-9]{32}$/.test(x.note_id))throw Error('服务未确认导入。请保留同一 ZIP 并重试。');
      next=x;
    }catch(err){status.textContent='未收到导入确认：'+err.message+' 保留同一 ZIP 后可重试。';}
    finally{
      importing=knowledgeIntakeBusy=false;input.disabled=start.disabled=close.disabled=false;
      commit.disabled=!approved;window.removeEventListener('beforeunload',unload);
      if(next){
        modalDirty=false;modal.close();navigate('knowledge');await detail(next.note_id);
        toast(next.state==='already_imported'?'已打开此前导入的笔记；未覆盖编辑。':'资料包及原件已导入。');
      }
    }
  };
}
