'use strict';
const [lib, article, annotation, status]=['library','article','annotations','status'].map(s=>document.getElementById(s));
const incomingProject=new URLSearchParams(location.search).get('project')||'';
let projectScope='', catalog=null, doc=null, page=null, selection=null, localAI=null, filter='', busy=false, openSequence=0, pageSequence=0;
const readerLayout={left:260,right:300,leftOpen:true,rightOpen:true};
let readerRevision=null,readerChanged=0,readerTimer,readerTail=Promise.resolve();
const readerStatus=()=>document.getElementById('wjReaderSaved');
const readerEdits=new Map();
function watchReaderEdit(input){
  readerEdits.set(input,input.value);
  return input;
}
function discardReaderEdits(inputs){
  for(const input of inputs)if(readerEdits.has(input))input.value=readerEdits.get(input);
  text('已撤销此处未保存的修改');
}
function readerIsDirty(input){
  return input.isConnected&&readerEdits.has(input)&&input.value!==readerEdits.get(input);
}
function hasReaderEdits(){return [...readerEdits.keys()].some(readerIsDirty);}
function pruneReaderEdits(){
  for(const input of readerEdits.keys())if(!input.isConnected)readerEdits.delete(input);
}
async function protectReaderEdits(action,inPlace=false){
  pruneReaderEdits();
  if(!inPlace&&hasReaderEdits())
    throw Error('文献有未保存的修改。请先保存或撤销这些修改，再切换页面或文献。');
  // Hold existing nodes in place while the write/read is pending. The values
  // acknowledged by the server must match those we used to replace the pane.
  const locked=[...readerEdits.keys()].filter(input=>!input.disabled);
  for(const input of locked)input.disabled=true;
  try{return await action();}finally{
    for(const input of locked)input.disabled=false;
    pruneReaderEdits();
  }
}
window.addEventListener('beforeunload',e=>{
  if(hasReaderEdits()){e.preventDefault();e.returnValue='';}
});
function layoutValues(){return {...readerLayout,mode:pdfViewMode,quality:pdfPreviewWidth,zoom:pdfZoom};}
async function loadReaderLayout(){
  try{
    const value=await api('/api/reader-layout');
    if(readerChanged!==0){readerStatus().textContent='已调整当前布局；请重新打开以读取原配置';return;}
    readerRevision=value.revision;
    for(const k of Object.keys(readerLayout))readerLayout[k]=value.values[k];
    pdfViewMode=value.values.mode;pdfPreviewWidth=value.values.quality;pdfZoom=value.values.zoom;
    window.dispatchEvent(new Event('wj:reader-layout'));
    readerStatus().textContent='本地布局已读取';
  }catch(e){readerStatus().textContent='布局读取失败：'+e.message;}
}
function queueReaderSave(immediate=false){
  const seq=++readerChanged;
  clearTimeout(readerTimer);
  readerStatus().textContent='阅读布局待保存';
  function send(){
    const values=layoutValues();
    readerTail=readerTail.catch(()=>{}).then(async()=>{
      if(readerRevision===null)throw Error('尚未读取有效配置，请重新打开文献区');
      const saved=await api('/api/reader-layout',{expected_revision:readerRevision,values});
      readerRevision=saved.revision;
      if(seq===readerChanged)readerStatus().textContent='阅读布局已保存至本机';
    }).catch(e=>{readerStatus().textContent='布局未保存：'+e.message;});
  }
  if(immediate)send();else readerTimer=setTimeout(send,250);
}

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
    const node=b(row.title,async()=>{if(await openArticle(row.id))text('已打开文献')});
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
    await protectReaderEdits(async()=>{
    text('正在本机索引 PDF…');
    let id=existing.value;
    if(chosen)id=(await upload(chosen)).id;
    try{
      const r=await api('/api/lit/catalog',{action:'add',file_id:id,title:title.value,project:project.value});
      filter='';await refreshCatalog();await loadArticle(r.id,1);
      text((r.reused?'已复用原件 · ':'已添加 ')+r.pages+' 页；可选文本页 '+r.selectable_pages+' 页');
    }catch(e){
      await refreshCatalog();throw e;
    }
    });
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
    await protectReaderEdits(async()=>{
      localAI=await api('/api/lit/ai/config',{enabled:true,model:sel.value,confirmed_local:true});
      renderCatalog();renderSelection();text('本机阅读模型已启用，尚未发送任何选区');
    });
  },'primary'),b('关闭本机模型',async()=>{
    await protectReaderEdits(async()=>{
      localAI=await api('/api/lit/ai/config',{enabled:false});
      renderCatalog();renderSelection();text('本机模型已关闭');
    });
  })],'actions');
  lib.append(panel);
}
async function openArticle(id,p){return protectReaderEdits(()=>loadArticle(id,p));}
async function loadArticle(id,p){
  const seq=++openSequence;
  const response=await api('/api/lit/article?id='+esc(id));
  let savedPosition=null,positionError='';
  try{savedPosition=await api('/api/lit/position?id='+esc(id));}
  catch(e){positionError=e.message;}
  if(seq!==openSequence)return false;
  response.readingPosition=savedPosition;response.positionError=positionError;
  await loadPage(p??savedPosition?.page??1,response);renderCatalog();return true;
}
async function gotoPage(n){return protectReaderEdits(()=>loadPage(n));}
async function loadPage(n,nextDoc=doc){
  n=Number(n);
  if(!Number.isInteger(n)||n<1||n>nextDoc.pages)throw Error('请输入 1–'+nextDoc.pages+' 的有效页码');
  const seq=++pageSequence, articleId=nextDoc.id;
  const response=await api('/api/lit/page?id='+esc(articleId)+'&page='+n);
  if(seq!==pageSequence)return;
  doc=nextDoc;page=response;selection=null;
  const params=new URLSearchParams({id:doc.id,page:String(n)});
  if(projectScope)params.set('project',projectScope);
  history.replaceState(null,'','/literature?'+params);
  renderArticle();renderAnnotations();
  const current=doc, indicator=document.getElementById('wjReadingPosition');
  if(!current.readingPosition){
    indicator.textContent='阅读位置未保存：'+current.positionError;
    return;
  }
  indicator.textContent='正在保存阅读位置…';
  try{
    const saved=await api('/api/lit/position',{id:articleId,page:n,expected_revision:current.readingPosition.revision});
    if(doc!==current)return;
    current.readingPosition=saved;
    if(seq===pageSequence)indicator.textContent='阅读位置已保存至本机 · 第 '+n+' 页';
  }catch(e){
    if(doc===current&&seq===pageSequence)indicator.textContent='阅读位置未保存：'+e.message;
  }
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
  article.replaceChildren(title,mk('p','',{id:'wjReadingPosition',class:'muted',role:'status'}));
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
  originalPreview(article);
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
  if(busy||!page||w.rangeCount!==1||w.isCollapsed)return;
  const r=w.getRangeAt(0), pre=document.getElementById('pageText');
  if(!pre||!pre.contains(r.startContainer)||!pre.contains(r.endContainer))return;
  const priorNote=document.querySelector('#selection textarea');
  if(priorNote&&readerIsDirty(priorNote)){
    text('当前选区批注尚未保存，保留原选区及文字。请先保存或撤销。',true);
    return;
  }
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
  pruneReaderEdits();
  if(!selection){node.append(mk('p','在正文拖选或键盘选取文本。',{class:'muted'}));return}
  const s=selection;
  node.append(mk('blockquote',s.quote,{class:'quote'}));
  const note=watchReaderEdit(textarea('',2)), termOut=mk('div',null,{'aria-live':'polite'});
  node.append(label('选区批注（可留空）',note));
  div(node,[b('保存高亮和批注',()=>protectReaderEdits(async()=>{
    const saved=note.value;
    await api('/api/lit/mark',{action:'add',...s,note:saved});
    readerEdits.set(note,saved);
    if(selection===s)selection=null;
    renderSelection();
    if(!hasReaderEdits()){
      try{await loadArticle(s.article_id,s.page);}catch(e){throw Error('高亮与批注已保存，但读取刷新失败：'+e.message);}
    }
    text('高亮与批注已保存'+(hasReaderEdits()?'；其他编辑仍未保存，完成后刷新标记。':''));
  },true),'primary'),b('撤销选区批注修改',()=>discardReaderEdits([note])),b('离线查词',async()=>{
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
    const n=watchReaderEdit(textarea(m.note,2));
    const card=div(d,[mk('blockquote',m.quote,{class:'quote'}),label('批注正文',n)],'card');
    div(card,[b('保存批注',()=>protectReaderEdits(async()=>{
      const saved=n.value;
      const result=await api('/api/lit/mark',{action:'edit',article_id:doc.id,id:m.id,rev:m.rev,note:saved});
      m.rev=result.rev;
      readerEdits.set(n,saved);
      if(!hasReaderEdits()){
        try{await loadArticle(doc.id,page.page_no);}catch(e){throw Error('批注已保存，但读取刷新失败：'+e.message);}
      }
      text('批注已更新');
    },true)),b('撤销此批注修改',()=>discardReaderEdits([n])),b('删除高亮',()=>protectReaderEdits(async()=>{
      if(!confirm('删除此高亮和批注？'))return;
      await api('/api/lit/mark',{action:'remove',article_id:doc.id,id:m.id,rev:m.rev});
      await loadArticle(doc.id,page.page_no);text('已删除所选批注');
    }))],'actions');
  }
  annotation.append(d);
  const index=mk('details');index.append(mk('summary','全部批注索引（'+doc.marks.length+'）'));
  for(const m of doc.marks){
    const short=m.quote.length>52?m.quote.slice(0,51)+'…':m.quote;
    index.append(div(mk('div'),[b('第 '+m.page_no+' 页 · '+short,()=>gotoPage(m.page_no))],'card'));
  }
  annotation.append(index);
  const meta=mk('details');meta.append(mk('summary','题名、项目与读书摘要'));meta.open=true;
  const title=watchReaderEdit(field(doc.title)),authors=watchReaderEdit(field(doc.authors)),
        ref=watchReaderEdit(field(doc.reference)),project=projectOptions(),digest=watchReaderEdit(textarea(doc.digest,5));
  const metadata=[title,authors,ref,digest];
  meta.append(label('题名',title),label('作者',authors),label('标识或来源（文本）',ref),
              label('读书摘要',digest),b('保存摘要与资料',()=>protectReaderEdits(async()=>{
    const result=await api('/api/lit/catalog',{action:'update',id:doc.id,rev:doc.rev,title:title.value,authors:authors.value,
      reference:ref.value,digest:digest.value});
    doc.rev=result.rev;
    for(const input of metadata)readerEdits.set(input,input.value);
    if(!hasReaderEdits()){
      try{await refreshCatalog();await loadArticle(doc.id,page.page_no);}catch(e){throw Error('读书摘要与资料已保存，但读取刷新失败：'+e.message);}
    }
    text('读书摘要与资料已保存');
  },true),'primary'),b('撤销资料和摘要修改',()=>discardReaderEdits(metadata)));
  const associate=mk('details');associate.append(mk('summary','项目关联（多选）'));
  if(doc.legacy_project_label)associate.append(mk('p','待映射旧标签：'+doc.legacy_project_label));
  associate.append(label('关联项目',project),b('添加项目关联',()=>protectReaderEdits(async()=>{
    if(!project.value)throw Error('请选择活动项目');
    await api('/api/project-links',{kind:'article',id:doc.id,project_id:project.value,action:'attach'});
    await refreshCatalog();await loadArticle(doc.id,page.page_no);text('项目关联已添加');
  })));
  for(const id of doc.project_ids){
    const p=catalog.projects.find(x=>x.id===id);
    const name=(p?.name||'已归档项目')+' · '+id.slice(-8);
    div(associate,[mk('span',name),b('移除关联 · '+name,()=>protectReaderEdits(async()=>{
      await api('/api/project-links',{kind:'article',id:doc.id,project_id:id,action:'detach'});
      await refreshCatalog();await loadArticle(doc.id,page.page_no);text('项目关联已移除；原件及批注保留');
    }))],'actions');
  }
  annotation.append(meta,associate);
}
window.addEventListener('selectionchange',rememberSelection);
(async()=>{
  await loadReaderLayout();
  try{localAI=await api('/api/lit/ai/status')}catch{}
  await refreshCatalog();
  const q=new URLSearchParams(location.search);
  const id=q.get('id');
  if(id){await openArticle(id,q.has('page')?Number(q.get('page')):undefined);}
  else {
    article.append(mk('h1','选择一篇本地文献'),mk('p','使用左栏导入英文 PDF。打开后可按页查找、选词、高亮、添加批注或写阅读摘要。'));
    annotation.append(mk('h2','阅读笔记'),mk('p','选择文章后显示。',{class:'muted'}));
  }
  text();
})().catch(e=>text(e.message,true));


// Reader layout is independent of scientific state and never reloads the panels.
function readerPanelWidths(available,left,right,leftOpen,rightOpen){
  const handles=(Number(leftOpen)+Number(rightOpen))*12;
  const budget=Math.max(0,available-400-handles);
  const min=180,max=600;
  const l=leftOpen?Math.min(max,Math.max(min,left)):0;
  const r=rightOpen?Math.min(max,Math.max(min,right)):0;
  if(l+r<=budget)return {left:l,right:r,stacked:false};
  if(budget<(Number(leftOpen)+Number(rightOpen))*min)return {left:l,right:r,stacked:true};
  const extra=budget-(Number(leftOpen)+Number(rightOpen))*min;
  const totalExtra=(leftOpen?l-min:0)+(rightOpen?r-min:0);
  const le=leftOpen&&totalExtra?Math.floor(extra*(l-min)/totalExtra):0;
  return {left:leftOpen?min+le:0,right:rightOpen?min+extra-le:0,stacked:false};
}
(()=>{
  const layout=document.getElementById('layout');
  const left=document.getElementById('library'),right=document.getElementById('annotations');
  const lt=document.getElementById('wjReaderLeft'),rt=document.getElementById('wjReaderRight');
  const lg=document.getElementById('wjReaderLeftGrip'),rg=document.getElementById('wjReaderRightGrip');
  const reset=document.getElementById('wjReaderReset');
  if(!layout||!left||!right||!lt||!rt||!lg||!rg||!reset)return;
  const state=readerLayout;
  let measured=null;
  function render(){
    const css=getComputedStyle(layout);
    const available=layout.clientWidth-parseFloat(css.paddingLeft||0)-parseFloat(css.paddingRight||0);
    measured=readerPanelWidths(available,state.left,state.right,state.leftOpen,state.rightOpen);
    layout.classList.toggle('wj-reader-layout',!measured.stacked||matchMedia('(max-width:1100px)').matches);
    if(measured.stacked)layout.classList.add('wj-reader-stack');
    else layout.classList.remove('wj-reader-stack');
    for(const [side,panel,button,grip,label] of [['left',left,lt,lg,'文献库'],['right',right,rt,rg,'批注']]){
      const open=state[side+'Open'];
      panel.hidden=!open;grip.hidden=!open||measured.stacked;
      button.textContent=(open?'折叠':'展开')+label;
      button.setAttribute('aria-expanded',String(open));
      grip.setAttribute('aria-valuenow',String(Math.round(measured[side])));
      layout.style.setProperty('--wj-'+side,measured[side]+'px');
      layout.style.setProperty('--wj-'+side+'-grip',open?'12px':'0px');
    }
  }
  function adjust(side,value){
    state[side]=Math.min(600,Math.max(180,Math.round(value)));
    render();
  }
  for(const [side,button,grip] of [['left',lt,lg],['right',rt,rg]]){
    button.addEventListener('click',()=>{state[side+'Open']=!state[side+'Open'];render();queueReaderSave();});
    grip.addEventListener('dblclick',()=>{adjust(side,side==='left'?260:300);queueReaderSave();});
    grip.addEventListener('keydown',event=>{
      if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
      event.preventDefault();
      const direction=(event.key==='ArrowRight'?1:-1)*(side==='left'?1:-1);
      adjust(side,event.key==='Home'?180:event.key==='End'?600:measured[side]+direction*(event.shiftKey?48:16));queueReaderSave();
    });
    let drag=null;
    grip.addEventListener('pointerdown',event=>{
      if(event.button!==0||!event.isPrimary)return;
      const ratio=layout.getBoundingClientRect().width/layout.offsetWidth||1;
      drag={id:event.pointerId,x:event.clientX,width:measured[side],ratio};
      grip.setPointerCapture(event.pointerId);event.preventDefault();
    });
    grip.addEventListener('pointermove',event=>{
      if(!drag||event.pointerId!==drag.id)return;
      adjust(side,drag.width+(event.clientX-drag.x)/drag.ratio*(side==='left'?1:-1));
    });
    for(const name of ['pointerup','pointercancel','lostpointercapture'])grip.addEventListener(name,()=>{if(drag){drag=null;queueReaderSave(true);}});
  }
  reset.addEventListener('click',()=>{Object.assign(state,{left:260,right:300,leftOpen:true,rightOpen:true});render();queueReaderSave();});
  document.getElementById('wjReaderSave')?.addEventListener('click',()=>queueReaderSave(true));
  window.addEventListener('wj:reader-layout',render);
  new ResizeObserver(render).observe(layout);
  window.addEventListener('resize',render);
  render();
})();

// Adjacent physical pages; no synthetic page or duplicate on an odd final page.
function pdfSpreadPages(page,total,mode,available){
  const two=mode==='double'||(mode==='auto'&&available>=820);
  return two&&page<total?[page,page+1]:[page];
}
let pdfViewMode='text',pdfPreviewWidth='1600',pdfZoom=100,pdfObserver=null;
function originalPreview(parent){
  if(pdfObserver){pdfObserver.disconnect();pdfObserver=null;}
  const id=doc.id, first=page.page_no, total=doc.pages;
  const preview=mk('section',null,{class:'pdf-original-preview','aria-label':'PDF 原版预览'});
  const mode=mk('select',null,{'aria-label':'PDF 阅读模式'});
  for(const [v,label] of [['text','仅文字与批注'],['single','原版单页'],['double','原版双页'],['auto','原版自适应']])mode.append(mk('option',label,{value:v}));
  mode.value=pdfViewMode;
  const quality=mk('select',null,{'aria-label':'PDF 渲染清晰度'});
  for(const [v,label] of [['1000','标准'],['1600','清晰'],['2400','高分辨率']])quality.append(mk('option',label,{value:v}));
  quality.value=pdfPreviewWidth;
  const zoom=field(pdfZoom,{type:'range',min:50,max:200,step:1,'aria-label':'PDF 页面缩放'});
  const zoomText=mk('span',pdfZoom+'%');
  const info=mk('p','',{role:'status',class:'muted'});
  const pages=mk('div',null,{class:'pdf-spread'});
  const prev=b('上一组',()=>gotoPage(Math.max(1,first-(pdfViewMode==='double'||(pdfViewMode==='auto'&&preview.clientWidth>=820)?2:1))));
  const next=b('下一组',()=>gotoPage(first+pdfSpreadPages(first,total,pdfViewMode,preview.clientWidth).length));
  div(preview,[label('PDF 阅读模式',mode),label('PDF 渲染清晰度',quality),label('PDF 页面缩放',zoom),zoomText,b('适合宽度',()=>{zoom.value='100';zoom.dispatchEvent(new Event('input'));}),prev,next],'actions');
  preview.append(info,pages);parent.append(preview);
  // Resolve the fit width against the viewport, not the overflowing grid tracks.
  // Explicit pixel tracks avoid percentage grid sizing cycles at zoom above 100%.
  function resizeTracks(count){
    const viewport=preview.clientWidth;
    if(!viewport)return;
    const gap=Number.parseFloat(getComputedStyle(pages).columnGap)||0;
    const fitWidth=Math.max(1,(viewport-(count-1)*gap)/count);
    const width=fitWidth*pdfZoom/100;
    pages.style.setProperty('--pdf-page-width',width+'px');
  }
  zoom.addEventListener('input',()=>{
    pdfZoom=Number(zoom.value);zoomText.textContent=pdfZoom+'%';
    resizeTracks(pdfSpreadPages(first,total,pdfViewMode,preview.clientWidth).length);
    queueReaderSave();
  });
  let signature='';
  function draw(){
    if(!preview.isConnected||doc?.id!==id||page?.page_no!==first)return;
    const visible=pdfViewMode!=='text';
    pages.hidden=!visible;quality.disabled=zoom.disabled=!visible;prev.hidden=next.hidden=!visible;
    if(!visible){pages.replaceChildren();signature='';info.textContent='文字阅读与原有批注功能保持不变。';return;}
    const selected=pdfSpreadPages(first,total,pdfViewMode,preview.clientWidth);
    prev.disabled=first===1;next.disabled=first+selected.length>total;
    pages.classList.toggle('two',selected.length===2);
    resizeTracks(selected.length);
    const sig=selected.join(',')+':'+pdfPreviewWidth;
    if(signature===sig)return;signature=sig;
    pages.replaceChildren();
    info.textContent='原版物理页 '+selected.join('、')+' / '+total+'；文字批注仍定位当前页。点击页码切换批注页。';
    for(const n of selected){
      const figure=mk('figure',null,{class:'pdf-page'});
      const caption=b('第 '+n+' 页'+(n===first?' · 当前批注页':''),()=>gotoPage(n));
      const state=mk('p','正在本机渲染…',{class:'muted'});
      const image=mk('img',null,{alt:'PDF 原版第 '+n+' 页',decoding:'async'});
      image.addEventListener('load',()=>{state.hidden=true;});
      image.addEventListener('error',()=>{image.hidden=true;state.textContent='原版渲染失败：组件未安装、文件损坏或超出限制。请继续文字阅读或下载原件。';});
      figure.append(caption,state,image);pages.append(figure);
      image.src='/api/lit/page-image?id='+esc(id)+'&page='+n+'&width='+pdfPreviewWidth;
    }
  }
  mode.addEventListener('change',()=>{pdfViewMode=mode.value;draw();queueReaderSave();});
  quality.addEventListener('change',()=>{pdfPreviewWidth=quality.value;draw();queueReaderSave();});
  pdfObserver=new ResizeObserver(draw);pdfObserver.observe(preview);draw();
}
