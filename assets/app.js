const $=id=>document.getElementById(id), E=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])), enc=encodeURIComponent;
const view=$('mainView');let currentView='home',chosen='',filterCat='',filterQuery='',data=[],files=[],modalDirty=false,shareSet=new Set(),toastTimer,requestSeq=0,detailSeq=0;
const labels={home:'工作台',literature:'文献与解读',media:'图示与资料',knowledge:'专业知识',archive:'原始经验档案',scripts:'脚本与输入模板',files:'原始资料与图片',share:'选择性分享',settings:'存储与备份',assistant:'智能检索与助手'};
const categories=['生物信息学','多组学','结构与分子对接','分子动力学','量子化学','分子实验','天然产物','科研计算','科研产出'];
function toast(t){$('toast').textContent=t;$('toast').style.display='block';clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').style.display='none',4500)}
async function api(path,method='GET',body){let res=await fetch(path,{method,headers:{...(body!==undefined?{'Content-Type':'application/json'}:{})},body:body===undefined?undefined:JSON.stringify(body)});let val=await res.json();if(!res.ok)throw Error(val.error||'请求失败');return val}
function download(name,text,type='text/plain;charset=utf-8'){api('/api/export','POST',{name,text}).then(v=>toast('已归档：'+v.path)).catch(e=>toast('本地归档失败：'+e.message));let a=document.createElement('a'),u=URL.createObjectURL(new Blob([text],{type}));a.href=u;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),1000)}
function fname(t){return String(t).replace(/[\\/:*?"<>|]/g,'_').slice(0,100)}
function mdText(n){return `# ${n.title}\n\n分类：${n.category}\n状态：${n.status}\n来源：${n.source}\n版本：R${n.version}\n\n${n.body}${n.code?'\n\n```'+n.ext+'\n'+n.code+'\n```':''}`}
function renderMD(text){let out=[],code=[],inCode=false,para=[];const flush=()=>{if(para.length){out.push('<p>'+E(para.join('\n'))+'</p>');para=[]}};for(const l of String(text||'').split('\n')){if(/^```/.test(l)){if(inCode){out.push('<pre>'+E(code.join('\n'))+'</pre>');code=[];inCode=false}else{flush();inCode=true}continue}if(inCode){code.push(l);continue}let h=l.match(/^(#{1,4})\s+(.+)/);if(h){flush();let tag=h[1].length<=2?'h2':'h3';out.push(`<${tag}>${E(h[2])}</${tag}>`)}else if(!l.trim())flush();else para.push(l)}flush();if(code.length)out.push('<pre>'+E(code.join('\n'))+'</pre>');return out.join('')}
function safeLinks(text){return E(text).replace(/https?:\/\/[^\s<]+/g,u=>{let plain=u.replace(/&amp;/g,'&');try{let url=new URL(plain);if(!['http:','https:'].includes(url.protocol))return u;return `<a href="${E(url.href)}" target="_blank" rel="noopener noreferrer">${u}</a>`}catch{return u}})}
function openModal(title,body){$('modalTitle').textContent=title;$('modalBody').innerHTML=body;modalDirty=false;if(!$('modal').open)$('modal').showModal()}
function closeModal(){if(modalDirty&&!confirm('尚未保存修改，确定关闭？'))return;modalDirty=false;$('modal').close()}
$('closeModal').onclick=closeModal;$('modal').addEventListener('cancel',e=>{e.preventDefault();closeModal()});
function navigate(v,cat=''){if(v==='literature'){const p=projectScope||persistedProject();location.assign('/literature'+(p?'?project='+enc(p):''));return;}document.body.classList.remove('document-focus');currentView=v;filterCat=cat;filterQuery='';chosen='';++detailSeq;++requestSeq;document.body.classList.remove('menu-open');$('toggleNav').setAttribute('aria-expanded','false');document.querySelectorAll('[data-view]').forEach(b=>{b.classList.toggle('active',b.dataset.view===v);if(b.dataset.view===v)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')});$('bread').textContent='科研工作台 / '+labels[v];if(v==='home')home();else if(['knowledge','archive','scripts'].includes(v))library();else if(v==='files')fileView();else if(v==='media')localShelf(v);else if(v==='share')shareView();else if(v==='assistant')assistantView();else settings();window.scrollTo(0,0)}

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
function recordLink(k,r){
 const hash={records:'eln',methodEdits:'soplib',tasks:'labcalendar',researchPlans:'researchplan'}[k];
 return '/legacy'+(['records','methodEdits'].includes(k)?'?entry='+enc(r.id):'')+'#'+hash;
}
function deskRow(r){return '<a class="resume-item" href="'+E(r.url)+'"><span class="resume-kind">'+E(r.group)+'</span><span class="resume-title">'+E(r.title)+'</span><time>'+E(r.date||'')+'</time><span aria-hidden="true">↗</span></a>'}
async function home(){
 const seq=requestSeq;
 const humanDate=new Intl.DateTimeFormat('zh-CN',{month:'long',day:'numeric',weekday:'long'}).format(new Date());
 view.innerHTML='<section class="desk-hero" aria-labelledby="deskTitle"><div class="desk-intro"><p class="desk-kicker">RESEARCH DESK <span></span> '+E(humanDate)+'</p><h1 id="deskTitle">科研工作台</h1><p>接着手头的项目做，实验记录、文献和方法都在这里。</p><div class="desk-hero-actions"><a class="desk-cta" href="/legacy#eln">打开实验记录 <span aria-hidden="true">↗</span></a><button class="desk-alt" data-go="literature">打开文献区</button></div></div><svg aria-hidden="true" viewBox="0 0 300 200" class="desk-diagram"><g fill="none" stroke="currentColor" stroke-width="3"><rect x="52" y="41" width="153" height="108" rx="12"/><path d="M82 116L111 82L139 105L171 63M82 130H181M223 69V148H115"/></g><g fill="currentColor"><circle cx="171" cy="63" r="6"/><circle cx="223" cy="148" r="6"/></g></svg></section>'+
 '<section class="desk-project"><label for="projectScope">项目视图</label><select id="projectScope" disabled><option value="">全部项目</option></select><span id="scopeStatus">筛选实验记录与日历任务</span><a href="/legacy#researchplan">项目与甘特图 ↗</a></section>'+
 '<div class="desk-columns"><section class="desk-card" id="recent-work" aria-label="最近工作"><div class="desk-card-title"><div><div class="desk-kicker">RESUME</div><h2>最近工作</h2></div><span class="surface-tag">最近更新</span></div><div id="recent-items" class="desk-rows"><p class="sub">正在读取本地记录…</p></div></section><section class="desk-card" aria-label="今日安排"><div class="desk-card-title"><div><div class="desk-kicker">TODAY</div><h2>今日安排</h2></div><a href="/legacy#labcalendar">打开日历 ↗</a></div><div class="desk-rows" id="today-items"><p class="sub">正在读取本地日历…</p></div></section></div>'+
 '<section class="desk-section"><div class="desk-section-head"><div><div class="desk-kicker">MODULES</div><h2>按工作找工具</h2></div><span>记录、查阅、计算</span></div><div class="module-grid">'+moduleCards()+'</div></section>'+
 '<section class="desk-section"><div class="desk-section-head"><div><div class="desk-kicker">KNOWLEDGE</div><h2>按主题查资料</h2></div><button data-go="knowledge">打开知识库 ↗</button></div><div class="domain-grid">'+domainCards()+'</div></section>';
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
 const render=async()=>{
  const p=projectScope;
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
  $('recent-items').innerHTML=[...recent,...related].map(deskRow).join('')||'<p class="sub">'+(notes===null&&recovery===null?'暂无法读取本地记录。':'没有可继续的记录。')+'</p>';
  const today=active('tasks').filter(r=>r.date===localToday()&&matches(r)).sort((a,b)=>String(a.start||'').localeCompare(String(b.start||'')));
  $('today-items').innerHTML=today.slice(0,5).map(r=>deskRow({title:r.title,date:r.start||'',group:r.status||'安排',url:recordLink('tasks',r)})).join('')||'<p class="sub">'+(recovery?'今天没有日历任务。到实验日历添加安排。':'暂无法读取本地日历。')+'</p>';
  if(today.length>5)$('today-items').insertAdjacentHTML('beforeend','<p class="sub">另有 '+(today.length-5)+' 条，见实验日历。</p>');
 };
 scope.onchange=()=>{projectScope=scope.value;storeProject(projectScope);render()};render();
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
function library(){view.innerHTML=`<header id="libraryHeading" class="library-heading"><div class="eyebrow">KNOWLEDGE LIBRARY</div><h1>${labels[currentView]}</h1><p class="sub">${currentView==='archive'?'保留来源、原始步骤与案例，不默认认定历史方法正确。':currentView==='scripts'?'可编辑、可复制、可导出，禁止在网页中自动执行。':'按科研问题整理：原理、流程、验收、证据边界与参考。'}</p></header><section id="libraryList">${currentView==='knowledge'?`<div class="knowledge-entry"><div class="entry-title"><strong>找知识</strong><small>从常用主题筛查，也可以直接搜正文。</small></div><div class="topic-chips">${categories.map(c=>`<button type="button" data-cat-filter="${E(c)}" ${filterCat===c?'aria-pressed="true"':'aria-pressed="false"'}>${E(c)}</button>`).join('')}</div><div class="actions"><button data-go="literature">文献与解读 ↗</button><button data-go="media">示意图与图片 ↗</button><button data-go="archive">查看原始经验 ↗</button></div></div>`:''}<div class="toolbar"><input id="query" type="search" aria-label="搜索知识条目" placeholder="搜索正文、标题、脚本、来源..." value="${E(filterQuery)}"><select id="cat" aria-label="研究领域"><option value="">全部领域</option>${categories.map(c=>`<option ${c===filterCat?'selected':''}>${E(c)}</option>`).join('')}</select><span id="count" class="sub"></span></div><div id="list" class="list focus-list"></div></section><article id="detail" class="article focus-reader" hidden></article>`;$('query').oninput=()=>{filterQuery=$('query').value;loadList()};$('cat').onchange=()=>{filterCat=$('cat').value;view.querySelectorAll('[data-cat-filter]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.catFilter===filterCat)));loadList()};loadList()}
async function loadList(){let seq=++requestSeq;let kind=currentView==='knowledge'?'专业知识':currentView==='archive'?'原始经验':'';try{let arr=await api('/api/notes?q='+enc(filterQuery)+'&cat='+enc(filterCat)+'&kind='+enc(kind));if(seq!==requestSeq||!['knowledge','archive','scripts'].includes(currentView))return;if(currentView==='scripts'){arr=arr.filter(a=>a.has_code||a.kind==='脚本');if(seq!==requestSeq||currentView!=='scripts')return}data=arr;for(let a of arr){if(![...$('cat').options].some(o=>o.value===a.category)){let op=document.createElement('option');op.value=a.category;op.textContent=a.category;$('cat').append(op)}}$('count').textContent=arr.length+' 条';$('list').innerHTML=arr.map(n=>`<button class="item ${n.id===chosen?'active':''}" data-note="${E(n.id)}"><strong>${E(n.title)}</strong><small>${E(n.category)} · R${n.version}</small></button>`).join('')||'<div class="empty">没有匹配条目</div>';}catch(e){toast(e.message)}}
async function detail(id){if(!$("detail"))return;const seq=++detailSeq;try{let n=await api('/api/note?id='+enc(id));if(seq!==detailSeq||!$('detail'))return;chosen=id;$('detail').innerHTML=`<div class="actions"><button data-list-back>返回列表</button></div><div class="eyebrow">${E(n.category)} / ${E(n.kind)} · R${n.version}</div><h1 tabindex="-1">${E(n.title)}</h1><span class="pill">${E(n.status)}</span><div class="actions"><button class="primary" data-edit="${E(id)}">编辑</button><button data-history="${E(id)}">版本历史</button><button data-md="${E(id)}">导出 Markdown</button>${n.code?`<button data-code="${E(id)}">导出 ${E(n.ext)}</button><button data-copy="${E(id)}">复制脚本</button>`:''}${n.file||n.file_id?`<button data-asset="${E(n.file_id||n.file)}" data-page="${n.page||0}">打开原始资料${n.page?' · 第 '+n.page+' 页':''}</button>`:''}</div><div class="content">${renderMD(n.body)}</div>${(n.attachments||[]).length?`<h2>补充附件</h2><div class="actions">${(n.attachments||[]).map((a,i)=>`<button data-asset="${E(a)}">附件 ${i+1}</button>`).join("")}</div>`:""}${n.code?`<h2>脚本 / 输入模板</h2><pre>${E(n.code)}</pre>`:''}<div class="source"><strong>来源与审查依据</strong><p>${safeLinks(n.source||'用户添加')}</p><p>更新：${E(n.updated)} ${E(n.editor||'')} ${E(n.change||'')}</p></div>`;$('libraryList').hidden=true;$('libraryHeading').hidden=true;$('detail').hidden=false;document.body.classList.add('document-focus');$('detail').querySelector('h1').focus();}catch(e){toast(e.message)}}
async function editNote(id='',preset={}){try{let n=id?await api('/api/note?id='+enc(id)):{id:'',version:0,title:'',category:filterCat||'科研计算',kind:'专业知识',status:'用户新增 · 待审查',source:'',body:'',code:'',ext:'txt',file:'',file_id:'',page:0,...preset};files=await api('/api/files');let fv=n.file_id||n.file;let profile=await api('/api/profile');openModal(id?'编辑知识条目 · R'+n.version:'新建知识条目',`<form id="editForm"><div class="formgrid"><div class="field full"><label>标题</label><input name="title" required value="${E(n.title)}"></div><div class="field"><label>领域</label><input name="category" list="categories" value="${E(n.category)}"><datalist id="categories">${categories.map(c=>`<option value="${E(c)}">`).join('')}</datalist></div><div class="field"><label>资产类型</label><select name="kind">${['专业知识','原始经验','脚本'].map(k=>`<option ${n.kind===k?'selected':''}>${k}</option>`).join('')}</select></div><div class="field full"><label>审查状态</label><input name="status" value="${E(n.status)}"></div><div class="field full"><label>正文（Markdown / 自由文本）</label><textarea name="body" rows="18">${E(n.body)}</textarea></div><div class="field full"><label>来源（文献、原笔记行号、软件版本）</label><textarea name="source" rows="3">${E(n.source)}</textarea></div><div class="field full"><label>关联本地原件或图片</label><select name="file_id"><option value="">不关联</option>${files.map(f=>`<option value="${E(f.id)}" ${fv===f.id||fv===f.name?'selected':''}>${E(f.name)}</option>`).join('')}</select></div><div class="field full"><label>其他关联原件（Ctrl/Shift 多选）</label><select name="attachments" multiple size="5">${files.map(f=>`<option value="${E(f.id)}" ${(n.attachments||[]).includes(f.id)?'selected':''}>${E(f.name)}</option>`).join('')}</select></div><div class="field"><label>PDF定位页（可空）</label><input name="page" type="number" min="0" value="${n.page||0}"></div><div class="field"><label>脚本扩展名</label><input name="ext" value="${E(n.ext||'txt')}"></div><div class="field full"><label>独立脚本 / 配置内容（可空）</label><textarea name="code" rows="6">${E(n.code)}</textarea></div><div class="field"><label>编辑人（可空）</label><input name="editor" value="${E(n.editor||profile.name||'')}"></div><div class="field"><label>修改原因</label><input name="change" placeholder="新增依据或更正内容"></div></div><div class="actions"><button class="primary" type="submit">保存新版本</button><button type="button" id="discard">取消</button></div></form>`);$('editForm').oninput=()=>modalDirty=true;$('discard').onclick=closeModal;$('editForm').onsubmit=async e=>{e.preventDefault();let form=new FormData(e.target),o=Object.fromEntries(form);o.attachments=form.getAll('attachments');try{let saved=await api('/api/note','POST',{...o,id:n.id,version:n.version,page:Number(o.page)||0});modalDirty=false;$('modal').close();toast('已写入本地 SQLite · R'+saved.version);if(id&&['knowledge','archive','scripts'].includes(currentView)&&$('detail'))loadList();else navigate(saved.kind==='原始经验'?'archive':saved.kind==='脚本'?'scripts':'knowledge',saved.category);detail(saved.id)}catch(err){toast(err.message)}}}catch(e){toast(e.message)}}
async function noteHistory(id){let n=await api('/api/note?id='+enc(id)),h=await api('/api/history?id='+enc(id));openModal('版本历史 · '+n.title,`<p>当前版本 R${n.version}</p>${h.map((r,i)=>`<details><summary>R${r.version} · ${E(r.updated)} · ${E(r.editor||'')}</summary><p>${E(r.change||'历史版本')}</p><pre>${E(r.body.slice(0,6000))}</pre><button data-restore="${i}">恢复为新版本</button></details>`).join('')||'<p class="sub">暂无修改记录。</p>'}`);$('modalBody').querySelectorAll('[data-restore]').forEach(b=>b.onclick=async()=>{if(!confirm('恢复历史正文并创建新版本？'))return;try{let old=h[Number(b.dataset.restore)];await api('/api/note','POST',{...old,version:n.version,change:'恢复 R'+old.version});$('modal').close();detail(id);toast('已创建恢复版本')}catch(e){toast(e.message)}})}
async function fileView(){view.innerHTML='<div class="eyebrow">SOURCE VAULT</div><h1>原始资料与图片</h1><p class="sub">原件独立保存，按需打开。导入后的文件不会自动进入共享HTML。</p><div class="toolbar"><input id="fq" type="search" placeholder="搜索文件名或已索引文本"><input id="upload" type="file" multiple accept=".pdf,.png,.jpg,.jpeg,.webp,.txt,.md,.sh,.py,.r,.inp,.mdp,.pml,.csv,.tsv,.xvg,.fasta,.faa,.fa,.pdb,.cif,.json,.zip"><button id="up" class="primary">导入选中文件</button></div><div class="notice">原笔记图片仍可补充：导入 PNG/JPG 后，编辑对应知识条目选择关联原件；原始PDF可直接定位页码。文字脚本不会自动执行。</div><div id="fileList" class="rowlist" style="margin-top:16px"></div>';$('fq').oninput=loadFiles;$('up').onclick=async()=>{let input=$('upload');if(!input.files.length)return toast('请先选择文件');$('up').disabled=true;try{for(let f of input.files){let r=await fetch('/api/upload?name='+enc(f.name),{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:f}),v=await r.json();if(!r.ok)throw Error(v.error);toast('已保存：'+v.name)}input.value='';await loadFiles()}catch(e){toast(e.message)}finally{$('up').disabled=false}};loadFiles()}
async function loadFiles(){try{files=await api('/api/files?q='+enc($('fq')?.value||''));if(!$('fileList'))return;$('fileList').innerHTML=files.map(f=>`<div class="file-row"><div><strong>${E(f.name)}</strong><small>${E(f.category)} · ${(f.size/1024/1024).toFixed(2)} MiB</small></div><div class="actions"><button data-asset="${E(f.id)}">查看 / 下载</button><button data-file-note="${E(f.id)}">建立知识条目</button><button data-asset-projects="${E(f.id)}">项目关联</button></div></div>`).join('')||'<div class="empty">暂无资料</div>'}catch(e){toast(e.message)}}
async function asset(id,page=0){let all=await api('/api/files'),f=all.find(x=>x.id===id||x.name===id);if(!f)return toast('未找到原件，请先在原始资料中导入');let url='/api/file/'+enc(f.id);let ext=f.name.split('.').pop().toLowerCase();openModal(f.name,`<div class="actions"><a href="${url}${page?'#page='+Number(page):''}" target="_blank" rel="noopener">新窗口打开 ↗</a><a href="${url}?download=1">下载原件</a></div>${ext==='pdf'?`<iframe class="docviewer" src="${url}${page?'#page='+Number(page):''}" title="原始 PDF"></iframe>`:['png','jpg','jpeg','webp'].includes(ext)?`<img class="asset" src="${url}" alt="${E(f.name)}">`:'<p>此格式保留原件，点击下载或新建知识条目后编辑。</p>'}`)}
async function shareView(){let arr=await api('/api/notes');shareSet=new Set();view.innerHTML='<div class="eyebrow">SHARE / HTML</div><h1>选择性分享</h1><p class="sub">默认不选择任何内容。只将选中的知识正文、可选脚本写入静态 HTML。PDF、图片、历史版本、实验记录、个人档案都不会嵌入。原有 SOP 与实验记录的选择性分享继续在原版工作台内操作。</p><div class="toolbar"><input id="shq" type="search" placeholder="筛选待分享条目"><button id="shExport" class="primary">生成选择性 HTML</button><span id="shCount">0 项</span></div><label><input type="checkbox" id="shCode"> 同时包含选中条目的脚本</label><div class="rowlist" id="shList" style="margin-top:16px"></div>';$('shq').oninput=render;$('shExport').onclick=async()=>{if(!shareSet.size)return toast('请先勾选需要分享的内容');if(!confirm('确认已检查所选正文不含私人信息？不会分享任何原件或历史。'))return;try{let selected=await Promise.all([...shareSet].map(id=>api('/api/note?id='+enc(id))));let code=$('shCode').checked,body=selected.map(n=>`<article><h2>${E(n.title)}</h2><p>${E(n.category)} · ${E(n.status)} · R${n.version}</p><div>${renderMD(n.body)}</div>${code&&n.code?`<pre>${E(n.code)}</pre>`:''}<p>来源：${E(n.source)}</p></article>`).join('');download('WJ_精选知识.html','<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>科研知识分享</title><style>body{max-width:920px;margin:30px auto;padding:20px;font:15px/1.8 sans-serif;color:#213a33}article{border-top:1px solid #bdcfc5;padding:20px 0;overflow-wrap:anywhere}p,pre{white-space:pre-wrap;overflow-wrap:anywhere}pre{background:#eef3ef;padding:15px}</style><h1>科研知识 · 精选分享</h1>'+body+'</html>','text/html;charset=utf-8');toast('已生成选定内容的 HTML')}catch(e){toast(e.message)}};function render(){let q=$('shq').value.toLowerCase();$('shList').innerHTML=arr.filter(n=>(n.title+' '+n.category).toLowerCase().includes(q)).map(n=>`<label class="checkrow"><input type="checkbox" data-share="${E(n.id)}" ${shareSet.has(n.id)?'checked':''}><span>${E(n.title)}<small>${E(n.category)} · ${E(n.kind)}</small></span></label>`).join('');$('shList').querySelectorAll('input').forEach(x=>x.onchange=()=>{x.checked?shareSet.add(x.dataset.share):shareSet.delete(x.dataset.share);$('shCount').textContent=shareSet.size+' 项'})}render()}
async function settings(){
let [info,profile]=await Promise.all([api('/api/info'),api('/api/profile')]);
view.innerHTML=`<div class="eyebrow">LOCAL WORKSPACE / 13 ALPHA</div><h1>设置与数据</h1>
<div class="panel"><h2>个人档案</h2><p class="sub">本地档案，不是云账号或数据库加密。新知识编辑可调用姓名；旧实验模块仍使用原用户设置。</p><form id="profileForm" class="formgrid">
<div class="field"><label>姓名</label><input name="name" value="${E(profile.name)}"></div><div class="field"><label>简称</label><input name="initials" value="${E(profile.initials)}"></div><div class="field full"><label>单位</label><input name="organization" value="${E(profile.organization)}"></div><button class="primary">保存个人档案</button></form></div>
<div class="panel"><h2>当前工作空间</h2><p class="path">${E(info.dir)}</p><p class="sub">工作空间标识：${E(info.workspaceId)}</p><p>数据库：database/workspace.db。原件自动归档至 library 下的分类目录，知识正文和版本保存在数据库。</p><p>程序移动后仍记住原位置。移动数据目录或更换电脑时，关闭程序后复制整个工作空间，再使用「选择数据目录」启动；不会直接删除旧目录。</p>
<div class="actions"><button id="backupNow" class="primary">立即备份至工作空间</button><a href="/api/backup">下载完整备份 ZIP</a><a href="/legacy#settings">旧版实验记录导入 →</a></div></div>
<div class="panel"><h2>数据与隐私</h2><p>启动和正常退出生成每日恢复点，保留30日。备份包括数据库、已登记原件及项目/导出文件。恢复时解压到新目录。导出知识的文本、脚本、HTML会自动归档；原版PDF仍使用浏览器打印另存。</p><p>本地助手默认仅检索，不调用模型。外部 API 仅在确认实际发送内容后调用，密钥不保存。不要把活跃 SQLite 放入多设备网盘同步目录。</p><p class="notice">此版本为开发预览：Windows桌面窗口、独立EXE和全套旧界面回归尚待Windows验收；真正云同步尚未实现。</p></div>`;
$('profileForm').onsubmit=async e=>{e.preventDefault();try{await api('/api/profile','POST',Object.fromEntries(new FormData(e.target)));toast('个人档案已保存')}catch(e){toast(e.message)}};
$('backupNow').onclick=async()=>{try{let x=await api('/api/daily-backup','POST',{});toast('备份已写入：'+x.path)}catch(e){toast(e.message)}};
}
async function assistantView(){
view.innerHTML=`<div class="eyebrow">ASSISTANT / LOCAL FIRST</div><h1>智能检索与助手</h1><p class="sub">先查个人知识正文和文件索引，再选择是否调用模型。所有资料默认留在本机。</p>
<div class="panel"><h2>1. 查找知识</h2><div class="toolbar"><input id="aiQuery" placeholder="搜索示例：蓝色方块、编号 042"><button class="primary" id="aiSearch">检索</button></div><div id="aiResults" class="rowlist"></div></div>
<div class="panel"><h2>2. 模型辅助（可选）</h2><p class="notice">此页不包含模型权重。可连接已启动的本地 Ollama / llama.cpp 兼容服务，或用户提供的外部 OpenAI-compatible HTTPS API。不会自动执行命令、修改实验数据或调用工具。</p><div class="formgrid">
<div class="field"><label>运行方式</label><select id="aiMode"><option value="local">本地模型</option><option value="external">外部 API</option></select></div>
<div class="field"><label>模型名称</label><input id="aiModel" placeholder="填写已部署模型名"></div>
<div class="field full"><label>API base URL（/v1）</label><input id="aiEndpoint" value="http://127.0.0.1:11434/v1"></div>
<div class="field full"><label>API 密钥（本次调用，不保存）</label><input id="aiKey" type="password" autocomplete="off"></div>
<div class="field full"><label>问题</label><textarea id="aiQuestion" rows="3" placeholder="根据这些资料，整理方法或核对需要验证的内容"></textarea></div>
<div class="field full"><label>实际发送的上下文（可编辑；只选需要的资料）</label><textarea id="aiContext" rows="8" placeholder="从上方检索结果选择片段后填入"></textarea></div></div>
<label class="checkrow"><input type="checkbox" id="aiConsent"> 我确认问题及上方资料可发送到所填服务。</label><div class="actions"><button class="primary" id="aiSend">请求模型</button></div><pre id="aiAnswer" style="white-space:pre-wrap"></pre></div>`;
let results=[];
$('aiMode').onchange=()=>{$('aiEndpoint').value=$('aiMode').value==='local'?'http://127.0.0.1:11434/v1':'';$('aiConsent').checked=false};
for(let id of ['aiEndpoint','aiQuestion','aiContext','aiModel','aiKey'])$(id).oninput=()=>$('aiConsent').checked=false;
$('aiSearch').onclick=async()=>{try{results=await api('/api/search?q='+enc($('aiQuery').value));$('aiResults').innerHTML=results.map((r,i)=>`<div class="file-row"><div><strong>${E(r.title)}</strong><small>${E(r.kind==='file'?'原始资料':r.excerpt.slice(0,150))}</small></div>${r.kind==='note'?`<button data-ai-add="${i}">加入上下文</button>`:`<button data-asset="${E(r.id)}">查看原件</button>`}</div>`).join('')||'<p>无匹配，尝试更短的关键词。</p>';document.querySelectorAll('[data-ai-add]').forEach(b=>b.onclick=()=>{let r=results[Number(b.dataset.aiAdd)];let a=$('aiContext');a.value+=(a.value?'\n\n':'')+r.title+'\n'+r.excerpt+'\n来源：'+r.source;$('aiConsent').checked=false});}catch(e){toast(e.message)}};
$('aiSend').onclick=async()=>{if(!$('aiConsent').checked)return toast('请确认实际发送内容');let btn=$('aiSend');btn.disabled=true;$('aiAnswer').textContent='正在请求已选模型…';try{let x=await api('/api/assistant','POST',{mode:$('aiMode').value,endpoint:$('aiEndpoint').value,model:$('aiModel').value,key:$('aiKey').value,question:$('aiQuestion').value,context:$('aiContext').value,approved:true});$('aiAnswer').textContent=x.text}catch(e){$('aiAnswer').textContent=e.message}finally{if($('aiKey'))$('aiKey').value='';if($('aiConsent'))$('aiConsent').checked=false;btn.disabled=false}};
}
document.addEventListener('click',async e=>{let b=e.target.closest('button,a');if(!b)return;let d=b.dataset;try{if(d.view)navigate(d.view);else if(d.go)navigate(d.go);else if(d.category)navigate('knowledge',d.category);else if(d.catFilter&&$('cat')){$('cat').value=$('cat').value===d.catFilter?'':d.catFilter;$('cat').dispatchEvent(new Event('change'));}else if(d.litNote){const f=files.find(x=>x.id===d.litNote);if(f)editNote('',{title:'文献解读｜'+f.name,file_id:f.id,source:'本地 PDF 原件',body:'## 研究问题\n\n## 主要证据\n\n## 适用边界\n\n## 待核实\n'});}else if(Object.hasOwn(d,'listBack')){++detailSeq;document.body.classList.remove('document-focus');$('detail').hidden=true;$('libraryHeading').hidden=false;$('libraryList').hidden=false;([...$('list').querySelectorAll('button')].find(x=>x.dataset.note===chosen)||$('query')).focus();}else if(d.note)detail(d.note);else if(d.edit)editNote(d.edit);else if(d.history)noteHistory(d.history);else if(d.md){let n=await api('/api/note?id='+enc(d.md));download(fname(n.title)+'.md',mdText(n))}else if(d.code){let n=await api('/api/note?id='+enc(d.code));download(fname(n.title)+'.'+(n.ext||'txt'),n.code)}else if(d.copy){let n=await api('/api/note?id='+enc(d.copy));await navigator.clipboard.writeText(n.code);toast('已复制脚本')}else if(d.asset)asset(d.asset,d.page||0);else if(d.fileNote){let f=files.find(x=>x.id===d.fileNote);editNote('',{title:f?.name||'',file_id:d.fileNote,kind:'原始经验',source:'本地导入资料'})}}catch(err){toast(err.message)}});
$('toggleNav').onclick=()=>{const open=document.body.classList.toggle('menu-open');$('toggleNav').setAttribute('aria-expanded',String(open));if(open)$('workspaceNav').querySelector('[data-view]').focus();};document.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.body.classList.contains('menu-open')){$('toggleNav').click();$('toggleNav').focus();}});
$('newNote').onclick=()=>editNote();api('/api/info').then(i=>$('localstate').textContent='已连接 · 本地保存').catch(e=>$('localstate').textContent='连接失败：'+e.message);
const linkedNote=new URLSearchParams(location.search).get('knowledge');
if(linkedNote&&linkedNote.length<=250){navigate('knowledge');detail(linkedNote);}
else navigate('home');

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
