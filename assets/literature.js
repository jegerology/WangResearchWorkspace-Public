'use strict';
const [lib, article, annotation, status]=['library','article','annotations','status'].map(s=>document.getElementById(s));
const incomingProject=new URLSearchParams(location.search).get('project')||'';
let projectScope='', catalog=null, doc=null, page=null, selection=null, localAI=null, filter='', busy=false, openSequence=0, pageSequence=0;

function mk(tag, value=null,attrs={}){
  const n=document.createElement(tag);if(value!==null)n.textContent=String(value);
  for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));return n;
}
function div(parent,items=[],className='',tag='div'){
  const n=mk(tag,null,className?{class:className}:{});n.append(...items);parent.append(n);return n;
}
function text(msg='本地文献库已就绪',err=false){
  status.textContent=msg;status.classList.toggle('error',err);
}
function b(title,handler,style=''){
  const node=mk('button',title,{type:'button',...(style?{class:style}:{})});
  node.addEventListener('click',async()=>{
    if(busy)return;busy=true;
    try{await handler()}catch(e){text(e.message,true)}finally{busy=false}
  });
  return node;
}
function label(name,n){
  const l=mk('label');n.setAttribute('aria-label',name);l.append(mk('span',name),n);return l;
}
function field(value='',opts={}){
  const x=mk('input',null,opts);x.value=value;return x;
}
function textarea(value='',rows=4){
  const n=mk('textarea',null,{rows});n.value=value;return n;
}
function esc(s){return encodeURIComponent(s)}
async function api(path,data){
  const opts={credentials:'same-origin',cache:'no-store'};
  if(data!==undefined){opts.method='POST';opts.headers={'Content-Type':'application/json'};opts.body=JSON.stringify(data);}
  const r=await fetch(path,opts), d=await r.json();if(!r.ok)throw Error(d.error||'操作失败');return d;
}
async function upload(f){
  if(f.size<1||f.size>20*1024*1024||!/\.pdf$/i.test(f.name))throw Error('请选择 20 MiB 以内的本地 PDF');
  const r=await fetch('/api/lit/upload?name='+esc(f.name),
                      {method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/pdf'},body:f});
  const d=await r.json();if(!r.ok)throw Error(d.error);return d;
}
function projectOptions(current=''){
  const p=mk('select');p.append(mk('option','不关联',{value:''}));
  for(const r of catalog.projects){
    const dup=catalog.projects.filter(x=>x.name===r.name).length>1;
    p.append(mk('option',r.name+(dup?' · '+r.id.slice(-8):''),{value:r.id}));
  }
  if(current&&!catalog.projects.some(x=>x.id===current))p.append(mk('option','已归档或旧项目',{value:current}));
  p.value=current;return p;
}
async function refreshCatalog(){
  catalog=await api('/api/lit/catalog?q='+esc(filter));
  const project=catalog.projects.find(p=>p.id===incomingProject);
  projectScope=project?.id||'';
  if(projectScope)catalog=await api('/api/lit/catalog?q='+esc(filter)+'&project='+esc(projectScope));
  const back=document.getElementById('returnDesk');
  back.href=projectScope?'/?project='+esc(projectScope):'/';
  back.textContent=projectScope?'← 返回项目工作台':'← 返回工作台';
  document.getElementById('readerScope').textContent=project?'项目：'+project.name+' · 本机 PDF、批注与摘要':'本机 PDF、批注与摘要';
  renderCatalog();
}
function renderCatalog(){
  lib.replaceChildren(mk('h2','文献目录'));
  const search=field(filter,{type:'search',placeholder:'题名、作者、摘要…'});
  const searchBtn=b('检索目录',async()=>{filter=search.value;await refreshCatalog()});
  search.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();searchBtn.click()}});
  lib.append(label('目录检索',search),searchBtn);
  const list=div(lib,[],'list');
  const visible=catalog.articles.filter(row=>!projectScope||row.project_ids.includes(projectScope));
  for(const row of visible){
    const node=b(row.title,async()=>{if(await openArticle(row.id,1))text('已打开文献')});
    if(doc?.id===row.id)node.setAttribute('aria-current','true');
    node.append(mk('small',' · '+row.pages+' 页'));list.append(node);
  }
  if(!visible.length)list.append(mk('p','没有符合条件的文献。'));
  const details=mk('details');details.append(mk('summary','添加本地 PDF'));
  const file=mk('input',null,{type:'file',accept:'application/pdf,.pdf'});
  const existing=mk('select');existing.append(mk('option','无选择',{value:''}));
  for(const f of catalog.choices)existing.append(mk('option',f.name,{value:f.id}));
  const title=field(), project=projectOptions(projectScope);
  details.append(mk('p','从电脑选择 PDF 或选用已导入文件。内容只留在选定的本地工作区。',{class:'muted'}),
    label('从电脑选择 PDF',file),label('已导入 PDF（可选）',existing),
    label('题名（可留空）',title),label('关联项目（可选）',project));
  details.append(b('导入并打开',async()=>{
    const chosen=file.files[0];
    if(chosen&&existing.value)throw Error('请选择一种导入来源');
    if(!chosen&&!existing.value)throw Error('请选择本地 PDF 或已有 PDF');
    text('正在本机索引 PDF…');
    let id=existing.value;
    if(chosen)id=(await upload(chosen)).id;
    try{
      const r=await api('/api/lit/catalog',{action:'add',file_id:id,title:title.value,project:project.value});
      filter='';await refreshCatalog();await openArticle(r.id,1);
      text((r.reused?'已复用原件 · ':'已添加 ')+r.pages+' 页；可选文本页 '+r.selectable_pages+' 页');
    }catch(e){
      await refreshCatalog();throw e;
    }
  },'primary'));
  lib.append(details);
  renderLocalAISetup();
}
function renderLocalAISetup(){
  const panel=mk('details');
  panel.append(mk('summary','本机阅读模型（可选）'));
  if(!localAI){
    panel.append(mk('p','本机模型设置不可用；仍可查词。',{class:'muted'}));lib.append(panel);return;
  }
  const banner=localAI.enabled?'已启用 · '+localAI.model:'已关闭，不连接模型；离线查词仍可用。';
  const sel=mk('select');
  for(const opt of localAI.choices){
    sel.append(mk('option',opt.name+' · '+opt.size,{value:opt.name}));
  }
  if(localAI.model)sel.value=localAI.model;
  const confirmed=mk('input',null,{type:'checkbox',class:'checkbox'});
  panel.append(mk('p',banner,{class:'muted'}),mk('p',
    '需自行安装 Ollama、预先取得指定模型，并用 OLLAMA_NO_CLOUD=1 重启。本工作台不会安装、下载模型或改设置。',{class:'muted'}),
    mk('p','服务固定为 '+localAI.endpoint+'。'+localAI.required_runtime+'，旧版不自动降级。',{class:'muted'}),
    label('选择本机指定模型',sel),label('我已在本机启动 Ollama 并关闭云功能',confirmed));
  div(panel,[b('验证并启用',async()=>{
    if(!confirmed.checked)throw Error('请先明确确认本机和关闭云功能');
    localAI=await api('/api/lit/ai/config',{enabled:true,model:sel.value,confirmed_local:true});
    renderCatalog();renderSelection();text('本机阅读模型已启用，尚未发送任何选区');
  },'primary'),b('关闭本机模型',async()=>{
    localAI=await api('/api/lit/ai/config',{enabled:false});
    renderCatalog();renderSelection();text('本机模型已关闭');
  })],'actions');
  lib.append(panel);
}
async function openArticle(id,p){
  const seq=++openSequence;
  const response=await api('/api/lit/article?id='+esc(id));
  if(seq!==openSequence)return false;
  doc=response;page=null;selection=null;await gotoPage(p);renderCatalog();return true;
}
async function gotoPage(n){
  n=Number(n);
  if(!Number.isInteger(n)||n<1||n>doc.pages)throw Error('请输入 1–'+doc.pages+' 的有效页码');
  const seq=++pageSequence, articleId=doc.id;
  const response=await api('/api/lit/page?id='+esc(articleId)+'&page='+n);
  if(seq!==pageSequence||doc?.id!==articleId)return;
  page=response;selection=null;
  const params=new URLSearchParams({id:doc.id,page:String(n)});
  if(projectScope)params.set('project',projectScope);
  history.replaceState(null,'','/literature?'+params);
  renderArticle();renderAnnotations();
}
function renderHighlight(pre){
  const chars=Array.from(page.body), cuts=new Set([0,chars.length]);
  for(const m of page.marks){if(m.text_hash===page.text_hash){cuts.add(m.start_at);cuts.add(m.end_at)}}
  const sorted=[...cuts].sort((a,b)=>a-b);
  for(let j=1;j<sorted.length;j++){
    const lo=sorted[j-1],hi=sorted[j],s=chars.slice(lo,hi).join('');
    if(page.marks.some(m=>m.text_hash===page.text_hash&&m.start_at<=lo&&m.end_at>=hi)){
      pre.append(mk('mark',s));
    }else pre.append(document.createTextNode(s));
  }
}
function renderArticle(){
  const title=mk('h1',doc.title);
  article.replaceChildren(title);
  const linkedNames=doc.project_ids.map(id=>catalog.projects.find(x=>x.id===id)?.name||'已归档项目');
  article.append(mk('p',[doc.authors,doc.reference,...linkedNames].filter(Boolean).join(' · '),
                    {class:'meta'}));
  const num=field(page.page_no,{type:'number',min:1,max:doc.pages,step:1});
  const prev=b('上一页',()=>gotoPage(page.page_no-1)),next=b('下一页',()=>gotoPage(page.page_no+1));
  prev.disabled=page.page_no===1;next.disabled=page.page_no===doc.pages;
  div(article,[prev,label('PDF 页码',num),mk('span','/ '+doc.pages+' 实体页'),b('跳转',()=>gotoPage(num.value)),next,
    mk('a','下载原始 PDF',{href:'/api/lit/original?id='+esc(doc.id)})],'page-line');
  const find=mk('details');find.append(mk('summary','搜索本文可选文本'));
  const term=field('',{type:'search'}), found=mk('ul');
  find.append(label('本文查找',term),b('查找',async()=>{
    const q=term.value.trim();if(!q)throw Error('请输入检索词');
    const r=await api('/api/lit/search?id='+esc(doc.id)+'&q='+esc(q));
    found.replaceChildren();
    for(const a of r.results)div(found,[b('第 '+a.page_no+' 页',()=>gotoPage(a.page_no)),mk('p',a.snippet)],'','li');
    if(!r.results.length)found.append(mk('li','没有命中文本页。'));
  }),found);
  article.append(find,mk('p','按 PDF 物理页码定位。抽取顺序不保证与排版一致；图表、扫描页请核对原件。',{class:'muted'}));
  if(!page.body.trim()){
    article.append(mk('p','本页没有可选文本。可能为扫描页、图像或空白页；本版不做 OCR，也不会猜测正文。',{class:'card'}));
  }else{
    const pre=mk('pre',null,{id:'pageText',class:'doc','aria-label':'PDF 可选文本'});
    renderHighlight(pre);article.append(pre);
    pre.addEventListener('mouseup',rememberSelection);
    pre.addEventListener('keyup',rememberSelection);
  }
  article.append(mk('p','本机抽取：'+doc.extraction+' · 文本锚点 '+page.text_hash.slice(0,12),{class:'muted article-source'}));
}
function rememberSelection(){
  const w=window.getSelection();
  if(!page||w.rangeCount!==1||w.isCollapsed)return;
  const r=w.getRangeAt(0), pre=document.getElementById('pageText');
  if(!pre||!pre.contains(r.startContainer)||!pre.contains(r.endContainer))return;
  const prefix=r.cloneRange();prefix.selectNodeContents(pre);prefix.setEnd(r.startContainer,r.startOffset);
  const quote=r.toString(),start=Array.from(prefix.toString()).length,end=start+Array.from(quote).length;
  if(!quote.trim()){selection=null;renderSelection();return}
  if(end-start>2000){selection=null;renderSelection();text('选区超过 2000 字符，请缩小范围',true);return}
  if(Array.from(page.body).slice(start,end).join('')!==quote){
    selection=null;renderSelection();text('选区无法对应原文，请重新选择',true);return;
  }
  if(selection&&selection.start===start&&selection.end===end&&selection.quote===quote)return;
  selection={article_id:doc.id,page:page.page_no,start,end,quote,text_hash:page.text_hash};
  renderSelection();
}
function renderSelection(){
  const node=document.getElementById('selection');
  if(!node)return;
  node.replaceChildren(mk('h3','当前选区'));
  if(!selection){node.append(mk('p','在正文拖选或键盘选取文本。',{class:'muted'}));return}
  const s=selection;
  node.append(mk('blockquote',s.quote,{class:'quote'}));
  const note=textarea('',2), termOut=mk('div',null,{'aria-live':'polite'});
  node.append(label('选区批注（可留空）',note));
  div(node,[b('保存高亮和批注',async()=>{
    await api('/api/lit/mark',{action:'add',...s,note:note.value});
    await openArticle(doc.id,page.page_no);text('高亮与批注已保存');
  },'primary'),b('离线查词',async()=>{
    const answer=await api('/api/lit/glossary',{selection:s.quote});
    termOut.replaceChildren(mk('p','仅术语对照，不是句子翻译。',{class:'muted'}));
    if(!answer.matches.length){termOut.append(mk('p','内置词表未命中。'));return}
    const dl=mk('dl',null,{class:'lookup'});
    for(const m of answer.matches)dl.append(mk('dt',m.term),mk('dd',m.gloss));
    termOut.append(dl);
  })],'actions');
  node.append(termOut);
  if(!localAI?.enabled){
    node.append(mk('p','本机阅读模型未启用。离线查词只访问本机内置词表。',{class:'muted'}));return;
  }
  const ai=mk('section',null,{class:'card'});
  ai.append(mk('h3','本机模型草稿'),mk('p','仅提交当前原文选区；不读取附件、全文、笔记或其他资料。输出是待核对的草稿，不自动保存。',{class:'muted'}));
  if(s.end-s.start>localAI.max_selection){
    ai.append(mk('p','本机模型最多接受 '+localAI.max_selection+' 个字符；请缩短选区。'));
    node.append(ai);return;
  }
  const consent=mk('input',null,{type:'checkbox',class:'checkbox'}),
        answer=mk('div',null,{'aria-live':'polite'});
  ai.append(label('仅把上方选区交给本机模型处理',consent));
  const run=async operation=>{
    if(!consent.checked)throw Error('请先勾选本次选区许可');
    answer.replaceChildren(mk('p','本机模型正在生成，首次加载可能较慢…',{class:'muted'}));
    let result;
    try{result=await api('/api/lit/ai/draft',{operation,...s,confirmed_local:true})}
    catch(e){answer.replaceChildren(mk('p','没有生成草稿。可继续查词。',{class:'muted'}));throw e}
    if(!answer.isConnected)return;
    const preview=textarea(result.draft,6);preview.readOnly=true;
    answer.replaceChildren(mk('p',
      '待核对 · '+result.model+' · PDF 第 '+result.anchor.page+' 页 · 文本定位 '+result.anchor.text_hash.slice(0,12)+
      (result.truncated?' · 输出截断':'')+' · 未保存',{class:'muted'}),
      label('未保存的本机草稿',preview),
      b('复制草稿',async()=>{await navigator.clipboard.writeText(result.draft);text('仅复制到剪贴板，未保存为笔记')}));
    consent.checked=false;
    text('本机草稿已显示，未写入笔记或摘要');
  };
  div(ai,[b('英译中（本机）',()=>run('translate'),'primary'),b('解释选区（本机）',()=>run('explain'))],'actions');
  ai.append(answer);node.append(ai);
}
function renderAnnotations(){
  annotation.replaceChildren(mk('h2','高亮与摘要'));
  const selectionBox=mk('div',null,{id:'selection'});annotation.append(selectionBox);renderSelection();
  const d=mk('details');d.append(mk('summary','本页批注（'+page.marks.length+'）'));d.open=!!page.marks.length;
  for(const m of page.marks){
    const n=textarea(m.note,2);
    const card=div(d,[mk('blockquote',m.quote,{class:'quote'}),label('批注正文',n)],'card');
    div(card,[b('保存批注',async()=>{
      await api('/api/lit/mark',{action:'edit',article_id:doc.id,id:m.id,rev:m.rev,note:n.value});
      await openArticle(doc.id,page.page_no);text('批注已更新');
    }),b('删除高亮',async()=>{
      if(!confirm('删除此高亮和批注？'))return;
      await api('/api/lit/mark',{action:'remove',article_id:doc.id,id:m.id,rev:m.rev});
      await openArticle(doc.id,page.page_no);text('已删除所选批注');
    })],'actions');
  }
  annotation.append(d);
  const index=mk('details');index.append(mk('summary','全部批注索引（'+doc.marks.length+'）'));
  for(const m of doc.marks){
    const short=m.quote.length>52?m.quote.slice(0,51)+'…':m.quote;
    index.append(div(mk('div'),[b('第 '+m.page_no+' 页 · '+short,()=>gotoPage(m.page_no))],'card'));
  }
  annotation.append(index);
  const meta=mk('details');meta.append(mk('summary','题名、项目与读书摘要'));meta.open=true;
  const title=field(doc.title),authors=field(doc.authors),ref=field(doc.reference),project=projectOptions(),
        digest=textarea(doc.digest,5);
  meta.append(label('题名',title),label('作者',authors),label('标识或来源（文本）',ref),
              label('读书摘要',digest),b('保存摘要与资料',async()=>{
    await api('/api/lit/catalog',{action:'update',id:doc.id,rev:doc.rev,title:title.value,authors:authors.value,
      reference:ref.value,digest:digest.value});
    await refreshCatalog();await openArticle(doc.id,page.page_no);text('读书摘要与资料已保存');
  },'primary'));
  const associate=mk('details');associate.append(mk('summary','项目关联（多选）'));
  if(doc.legacy_project_label)associate.append(mk('p','待映射旧标签：'+doc.legacy_project_label));
  associate.append(label('关联项目',project),b('添加项目关联',async()=>{
    if(!project.value)throw Error('请选择活动项目');
    await api('/api/project-links',{kind:'article',id:doc.id,project_id:project.value,action:'attach'});
    await refreshCatalog();await openArticle(doc.id,page.page_no);text('项目关联已添加');
  }));
  for(const id of doc.project_ids){
    const p=catalog.projects.find(x=>x.id===id);
    const name=(p?.name||'已归档项目')+' · '+id.slice(-8);
    div(associate,[mk('span',name),b('移除关联 · '+name,async()=>{
      await api('/api/project-links',{kind:'article',id:doc.id,project_id:id,action:'detach'});
      await refreshCatalog();await openArticle(doc.id,page.page_no);text('项目关联已移除；原件及批注保留');
    })],'actions');
  }
  annotation.append(meta,associate);
}
window.addEventListener('selectionchange',rememberSelection);
(async()=>{
  try{localAI=await api('/api/lit/ai/status')}catch{}
  await refreshCatalog();
  const q=new URLSearchParams(location.search);
  const id=q.get('id');
  if(id){await openArticle(id,Number(q.get('page')||1));}
  else {
    article.append(mk('h1','选择一篇本地文献'),mk('p','使用左栏导入英文 PDF。打开后可按页查找、选词、高亮、添加批注或写阅读摘要。'));
    annotation.append(mk('h2','阅读笔记'),mk('p','选择文章后显示。',{class:'muted'}));
  }
  text();
})().catch(e=>text(e.message,true));
