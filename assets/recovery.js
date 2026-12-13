'use strict';
const $ = id => document.getElementById(id);
const area = $('workspace'), status = $('status');
const controls = [...document.querySelectorAll('nav button[data-view]')];
let data = null, view = 'records', busy = false, formDirty = false, inFlight = false;

function el(tag, value, attrs={}) {
  const node = document.createElement(tag);
  if (value !== undefined && value !== null) node.textContent = typeof value==='object' ? JSON.stringify(value) : String(value);
  for (const [k,v] of Object.entries(attrs)) node.setAttribute(k,String(v));
  return node;
}
function box(parent, children, className, tag='div') {
  const wrap = el(tag, null, className ? {class:className} : {});
  wrap.append(...children);parent.append(wrap);return wrap;
}
function message(text, error=false) {
  status.textContent = text;status.classList.toggle('error',error);
}
function b(title, callback, className) {
  const node=el('button',title,{type:'button',...(className?{class:className}:{})});
  node.addEventListener('click', () => {
    if (inFlight) return;
    inFlight=true;
    Promise.resolve().then(callback).catch(e=>message(e.message,true)).finally(()=>{inFlight=false});
  });
  return node;
}
function h(text, level=2){return el('h'+level,text)}
function label(name,node,inline=false){const l=el('label',null,inline?{class:'inline'}:{});node.setAttribute('aria-label',name);l.append(el('span',name),node);return l}
function dateToday(){
  const d=new Date();return [d.getFullYear(),d.getMonth()+1,d.getDate()].map(x=>String(x).padStart(2,'0')).join('-');
}
function isoMs(s){return typeof s==='string' && /^\d{4}-\d\d-\d\d$/.test(s) ? Date.parse(s+'T00:00:00Z') : NaN}
function utc(d){return new Date(d).toISOString().slice(0,10)}

async function api(path, args) {
  const headers={};
  let method='GET',body;
  if (args!==undefined) {method='POST';headers['Content-Type']='application/json';body=JSON.stringify(args);}
  const response=await fetch(path,{method,headers,body,credentials:'same-origin',cache:'no-store'});
  const r=await response.json();
  if(!response.ok)throw Error(r.error || '本地操作未完成');
  return r;
}
function run(action, extra={}){return api('/api/recovery',{action,rev:data.rev,...extra})}
async function load(){data=await api('/api/recovery');
const entry=new URLSearchParams(location.search).get('entry');
if(entry&&entry.length<=250&&Object.hasOwn(readingState,view)&&data.tables[view].some(r=>r.id===entry&&!r._wj_deleted)){
  Object.assign(readingState[view],{mode:'read',id:entry,focus:true});history.replaceState(null,'',location.pathname+location.hash);
}
message('SQLite 本地工作区 · 版本 '+data.rev);render();}
function adopt(r, msg){data={...data,...r};formDirty=false;message(msg+' · 版本 '+data.rev);render()}
function change(v) {
  if(!data || busy || !preservedDraft()) return;
  if(Object.hasOwn(readingState,view) && readingState[view].mode==='edit'){const s=readingState[view];s.mode=s.id?'read':'list';}
  formDirty=false;view=v;
  const route=Object.keys(routes).find(key=>routes[key]===v);
  if(route)history.replaceState(null,'','#'+route);
  render();
}
function dl(name, value, type='application/json') {
  const a=el('a',null,{download:name});a.href=URL.createObjectURL(new Blob([value],{type:type+';charset=utf-8'}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000)
}
function active(k){return data.tables[k].filter(r=>!r._wj_deleted)}
function updateControls(){for(const n of controls){n.removeAttribute('aria-current');if(n.dataset.view===view)n.setAttribute('aria-current','page')}}
function tidy(v){if(v===null||v===undefined)return '';return typeof v==='object'?JSON.stringify(v):String(v);}

const multi = new Set(['materials','method','result','notes','raw','text','criteria','depends','risk','evidence','note']);
const knowledgeKinds=new Set(['records','methodEdits','researchPlans','samples','inventory','projects']);
const selectors={parent:'samples',record:'records',inventory_id:'inventory',project:'projects'};
function shown(field,value){
  if(field in selectors && typeof value==='string'){
    const r=data.tables[selectors[field]].find(r=>r.id===value);
    return r ? (r.title||r.name||r.id) : value;
  }
  return value;
}

function inputFor(kind,field,value) {
  if(Object.hasOwn(selectors,field)){
    const x=el('select');x.append(el('option','未关联',{value:''}));
    const choices=active(selectors[field]);
    for(const item of choices){
      const display=item.title||item.name||item.id;
      const duplicate=field==='project'&&choices.filter(v=>(v.name||v.id)===display).length>1;
      x.append(el('option',display+(duplicate?' · '+item.id.slice(-8):''),{value:item.id}));
    }
    if(value&&![...x.options].some(o=>o.value===value))x.append(el('option',tidy(value)+'（旧引用）',{value}));
    x.value=value||'';x.addEventListener('input',()=>{formDirty=true});return x;
  }
  const isDate=(field==='date'||field==='expiry'||(kind==='researchPlans'&&['start','end'].includes(field)));
  const type=isDate?'date':(kind==='tasks'||kind==='records')&&['start','end'].includes(field)?'time':'text';
  const x=multi.has(field)?el('textarea'):el('input',null,{type});
  x.value=tidy(value);
  if(['title','name'].includes(field)||(isDate&&field!=='expiry'))x.required=true;
  x.addEventListener('input',()=>{formDirty=true});
  return x;
}

let currentDraft=null;
function draftLink(kind,entry){
  return '/api/daily/drafts?kind='+encodeURIComponent(kind)+(entry===undefined?'':'&entry='+encodeURIComponent(entry));
}
async function setupDraft(kind,entry,row,form,inputs,refs,getKnowledge,place){
  const path=draftLink(kind,entry);
  const r=await api(path);
  if(!place.isConnected)return {closed:true};
  const feedback=el('p','正式保存前，编辑内容会另存为本地草稿。',{role:'status',class:'fine authored-status'});
  form.prepend(feedback);
  const browserDraft={token:r.draft?.token||'',base:r.base,synced:true,entry,kind};
  const raw=()=>({
    values:Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.value])),
    ...(kind==='records'?{linked_sops:refs.filter(x=>x.f.checked).map(x=>x.id)}:{}),
    ...(getKnowledge?{knowledge_ids:getKnowledge()}:{}),
  });
  let timer, version=0, pending=Promise.resolve(), enabled=!r.draft&&r.base!==null;
  async function send(){
    if(!enabled)return;
    clearTimeout(timer);
    const serial=version, payload=raw();
    pending=pending.catch(()=>{}).then(async()=>{
      const saved=await api('/api/daily/drafts',{action:'put',kind,entry,token:browserDraft.token,base:r.base,...payload});
      browserDraft.token=saved.token;
      if(serial===version){browserDraft.synced=true;feedback.textContent='草稿已保存在本机 · '+saved.updated.slice(11,19)+'（未提交）';}
    });
    try{await pending}catch(e){browserDraft.synced=false;feedback.textContent='草稿未保存：'+e.message;throw e}
  }
  function changed(){
    if(!enabled)return;
    ++version;formDirty=true;browserDraft.synced=false;feedback.textContent='草稿保存中…';
    clearTimeout(timer);timer=setTimeout(()=>{send().catch(()=>{})},350);
  }
  browserDraft.flush=async()=>{if(enabled&&!browserDraft.synced)await send();else await pending};
  browserDraft.discard=async()=>{
    clearTimeout(timer);enabled=false;
    try{await pending}catch{}
    if(browserDraft.token)await api('/api/daily/drafts',{action:'discard',kind,entry,token:browserDraft.token});
    browserDraft.token='';browserDraft.synced=true;
  };
  browserDraft.canSave=()=>enabled;
  browserDraft.payload=raw;
  form.addEventListener('input',changed);form.addEventListener('change',changed);
  currentDraft=browserDraft;
  if(r.draft){
    const saved=r.draft;
    const gate=el('div',null,{class:'draft-recovery'});
    gate.append(h('发现未提交草稿',3),el('p',saved.updated+' · '+(saved.stale?'正式版本已改变。可另存草稿文本，但不会覆盖新版本。':'先恢复到编辑器，审阅后再正式保存。')));
    const updateGate=()=>{form.hidden=false;gate.remove();(inputs.title||inputs.name).focus()};
    if(!saved.stale)gate.append(b('恢复草稿',()=>{
      for(const [k,value] of Object.entries(saved.values))if(inputs[k])inputs[k].value=value;
      for(const ref of refs)ref.f.checked=(saved.linked_sops||[]).includes(ref.id);
      for(const opt of form.querySelectorAll('select[data-draft-knowledge] option'))if(saved.knowledge_ids)opt.selected=saved.knowledge_ids.includes(opt.value);
      enabled=true;formDirty=true;feedback.textContent='已恢复本机草稿 · 尚未提交';updateGate();
    },'primary'));
    gate.append(b('另存草稿文字',()=>dl('未提交草稿.txt',Object.entries(saved.values).map(([k,v])=>(data.labels[k]||k)+'\n'+v).join('\n\n'),'text/plain')));
    gate.append(b('丢弃草稿',async()=>{
      if(!confirm('仅删除未提交草稿，正式内容不受影响。继续？'))return;
      await browserDraft.discard();
      if(r.base===null){setReading(kind,'list');return}
      enabled=true;formDirty=false;updateGate();
    }));
    form.hidden=true;place.insertBefore(gate,form);gate.querySelector('button').focus();
  }else if(r.base===null){
    form.hidden=true;place.append(el('p','正式记录已不可编辑。'));
  }else form.hidden=false;
  return browserDraft;
}
function preservedDraft(){
  if(!formDirty)return true;
  if(!currentDraft)return confirm('放弃未保存的编辑？');
  if(currentDraft.synced)return confirm('离开此页？未提交草稿已保存在本机。');
  return confirm('仍有改动尚未写入草稿；离开可能丢失这些改动。继续？');
}
function appendDraftList(k,pane){
  const marker=box(pane,[],'draft-list');
  api(draftLink(k)).then(r=>{
    if(!marker.isConnected||!r.items.length)return;
    marker.append(h('未提交草稿',3));
    for(const v of r.items){
      const row=data.tables[k].find(x=>x.id===v.entry);
      box(marker,[b((row?.title||(v.entry?'已找不到原记录':'新建'+data.collections[k]))+' · 继续草稿',()=>setReading(k,'edit',v.entry)),
          el('span',v.updated+(v.stale?' · 正式记录有变更':''),{class:'fine'})],'row');
    }
  }).catch(e=>{if(marker.isConnected)marker.append(el('p','无法读取本机草稿：'+e.message,{class:'error'}));});
}

async function editor(place,kind,row,focused=false,draftEntry=row?.id??'') {
  if(formDirty&&!confirm('放弃未保存的编辑？'))return;
  place.replaceChildren(h(row?'编辑'+data.collections[kind]:'新建'+data.collections[kind]));
  const form=el('form',null,focused?{class:'reading-form'}:{}), inputs={};
  const list=box(form,[],focused?'reading-fields':'grid');
  const meta=el('details',null,{class:'reading-meta'});meta.append(el('summary','其他记录字段'));
  const extra=box(meta,[],'grid');
  const essentials=kind==='records'?new Set(['title','date','project','materials','method','result','notes']):new Set(['title','version','text']);
  for(const k of data.fields[kind]) {
    const preset=(k==='date'||(kind==='researchPlans'&&['start','end'].includes(k)))&&!row?dateToday():'';
    const x=inputs[k]=inputFor(kind,k,row?.[k]??preset);(focused&&!essentials.has(k)?extra:list).append(label(data.labels[k],x));
  }
  if(focused)form.append(meta);
  const refs=[];
  let knowledgeChoices=null;
  if(knowledgeKinds.has(kind)){
    const area=el('fieldset');area.append(el('legend','工作台知识关联'));form.append(area);
    const pins=row?.knowledge||[];
    for(const v of pins)if(v.id)area.append(el('a',(v.title||v.id)+' · 打开当前条目（关联时 R'+tidy(v.version)+'）',{href:'/?knowledge='+encodeURIComponent(v.id)}),el('br'));
    const notes=await api('/api/notes');
    if(!place.isConnected)return;
    const index=new Map(notes.map(v=>[v.id,v]));
    for(const v of pins)if(!index.has(v.id))index.set(v.id,v);
    if(index.size){
      const picker=el('select',null,{multiple:'',size:Math.min(5,index.size),'data-draft-knowledge':''});
      for(const v of index.values()){
        const opt=el('option',v.title||v.id,{value:v.id});
        opt.selected=pins.some(p=>p.id===v.id);
        picker.append(opt);
      }
      picker.addEventListener('change',()=>{formDirty=true});area.append(label('知识条目（可多选）',picker));
      knowledgeChoices=()=>[...picker.selectedOptions].map(x=>x.value);
    } else area.append(el('p','尚无本地知识条目；可从主工作台新建。'));
  }
  if(kind==='records'){
    const link=el('fieldset');link.append(el('legend','SOP 关联（保存时固定快照）'));
    const prior=row?.linkedSops||[];
    if(prior.length)link.append(el('p','已保存：'+prior.map(v=>[v.title||v.id,v.version].filter(Boolean).join(' · ')).join('；')));
    for(const sop of active('methodEdits').filter(x=>!prior.some(y=>x.id===y.id))){
      const f=el('input',null,{type:'checkbox'});
      f.addEventListener('change',()=>{formDirty=true});
      refs.push({f,id:sop.id});link.append(label([sop.title,sop.version].filter(Boolean).join(' · '),f,true));
    }
    if(!refs.length&&!prior.length)link.append(el('p','暂无可关联 SOP'));
    form.append(link);
  }
  const save=el('button','保存',{type:'submit',class:'primary'});
  let draft;
  const cancel=b('取消',async()=>{
    if(formDirty&&!confirm(focused?'丢弃本次未提交的改动和本机草稿？':'放弃未保存的编辑？'))return;
    if(draft?.discard)await draft.discard();
    formDirty=false;if(focused)setReading(kind,row?'read':'list',row?.id);else place.replaceChildren();
  });
  box(form,[save,cancel],focused?'row reading-save':'row');place.append(form);
  if(focused){form.hidden=true;draft=await setupDraft(kind,draftEntry,row,form,inputs,refs,knowledgeChoices,place);if(draft.closed)return;}
  form.addEventListener('submit',async e=>{
    e.preventDefault();
    if(busy||(draft&&!draft.canSave()))return;
    busy=true;save.disabled=true;
    const controls=[...form.querySelectorAll('input,textarea,select,button')].filter(x=>!x.disabled);
    for(const node of controls)node.disabled=true;
    try {
      if(draft)await draft.flush();
      const values=Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.value]));
      const authored_draft=draft?.token?{kind,entry:draft.entry,token:draft.token}:undefined;
      const before=new Set(data.tables[kind].map(r=>r.id));
      const saved=await run('save',{kind,id:row?.id??'',values,authored_draft,...(kind==='records'?{linked_sops:refs.filter(x=>x.f.checked).map(x=>x.id)}:{}),...(knowledgeChoices?{knowledge_ids:knowledgeChoices()}:{} )});
      if(focused){const created=saved.tables[kind].filter(r=>!before.has(r.id));const id=row?.id??(created.length===1?created[0].id:'');readingState[kind].mode=id?'read':'list';readingState[kind].id=id;readingState[kind].focus=true;}
      adopt(saved,'已保存');
    } catch(e){message(e.message,true)}
    finally {busy=false;save.disabled=false;for(const node of controls)node.disabled=false}
  });
  if(!form.hidden)(inputs.title||inputs.name).focus();
}

const readingState=Object.fromEntries(['records','methodEdits'].map(k=>[k,{mode:'list',id:'',query:'',archive:false,focus:false}]));
function setReading(k,mode,id=''){
  if(busy || !preservedDraft())return;
  formDirty=false;Object.assign(readingState[k],{mode,id,focus:true});render();
}
function readingCollection(k){
  const s=readingState[k], row=data.tables[k].find(r=>r.id===s.id);
  const pane=box(area,[],'pane reading-pane','section');
  const projectLabel=id=>data.tables.projects?.find(p=>p.id===id)?.name||id;
  if(s.mode==='edit'){
    box(pane,[b(row?'返回预览':'返回列表',()=>setReading(k,row?'read':'list',row?.id))],'row');
    const editorArea=box(pane,[],'reading-editor');editor(editorArea,k,row,true,s.id).catch(e=>message(e.message,true));s.focus=false;return;
  }
  if(s.mode==='read'&&row){
    const title=el('h2',row.title,{tabindex:'-1'});
    const nav=box(pane,[b('返回列表',()=>setReading(k,'list',row.id))],'row');
    if(!row._wj_deleted)nav.append(b('编辑',()=>setReading(k,'edit',row.id),'primary'));
    nav.append(b(row._wj_deleted?'取消归档':'归档',async()=>{
      if(!confirm(row._wj_deleted?'取消归档？':'归档该条记录？资料保存在本地。'))return;
      s.archive=!row._wj_deleted;s.focus=true;
      adopt(await run(row._wj_deleted?'unarchive':'archive',{kind:k,id:row.id}),'已更新归档状态');
    }));
    const projectName=id=>data.tables.projects?.find(p=>p.id===id)?.name||id;
    pane.append(title,el('p',[row.date,projectName(row.project),row.version,row._wj_deleted?'已归档':''].filter(Boolean).join(' · '),{class:'fine'}));
    const fields=k==='records'?['materials','method','result','notes']:['text','notes'];
    const sections=[];
    for(const f of fields){
      if(!tidy(row[f]).trim())continue;
      const content=tidy(row[f]);
      let groups=[[data.labels[f],content]];
      if(f==='text'){
        const lines=content.split('\n'), starts=[];
        for(const [i,line] of lines.entries())if(/^(?:#{1,3}\s+|[一二三四五六七八九十]+、)/.test(line.trim()))starts.push(i);
        if(starts.length>=2){
          groups=[];
          if(starts[0]>0)groups.push([data.labels[f],lines.slice(0,starts[0]).join('\n')]);
          for(const [j,i] of starts.entries())groups.push([lines[i],lines.slice(i+1,starts[j+1]??lines.length).join('\n')]);
        }
      }
      for(const [label,text] of groups)sections.push([el('h3',label,{tabindex:'-1'}),el('div',text,{class:'reading-text'})]);
    }
    if(sections.length>1){
      const jump=el('details');jump.append(el('summary','跳转到本记录章节'));
      box(jump,sections.map(([heading])=>b(heading.textContent,()=>{heading.focus({preventScroll:true});heading.scrollIntoView({block:'start'});})), 'row');pane.append(jump);
    }
    for(const pair of sections)box(pane,pair,'reading-section','section');
    if(!sections.length)pane.append(el('p','尚未填写正文。',{class:'fine'}));
    const meta=el('details',null,{class:'reading-meta'});meta.append(el('summary','完整记录信息与关联'));
    for(const f of data.fields[k])if(f!=='title'&&!fields.includes(f)&&tidy(row[f]).trim())meta.append(el('h3',data.labels[f]),el('div',tidy(f==='project'?projectName(row[f]):row[f]),{class:'reading-text'}));
    for(const pinned of row.knowledge||[])if(pinned.id)meta.append(el('a',(pinned.title||pinned.id)+' · 打开当前知识条目',{href:'/?knowledge='+encodeURIComponent(pinned.id)}),el('br'));
    for(const ref of row.linkedSops||[]){const d=el('details');d.append(el('summary',[ref.title||ref.id,ref.version,'已保存快照'].filter(Boolean).join(' · ')),el('div',tidy(ref.text),{class:'reading-text'}));meta.append(d);}
    if(row.updated)meta.append(el('p','更新：'+row.updated,{class:'fine'}));
    pane.append(meta);
    if(k==='records'&&!row._wj_deleted){
      selectiveRecord(pane,row);
      experimentEvidence(pane,row);
      sopExperimentPanel(pane,row);
    }
    if(k==='methodEdits'&&!row._wj_deleted)sopVersionSetup(pane,row);
    if(row.history?.length){
      const history=el('details',null,{class:'reading-meta'});history.append(el('summary','版本历史（'+row.history.length+'）'));
      for(const v of [...row.history].reverse())history.append(b((v.version||v.updated||('版本 '+(v.index+1)))+' · 恢复',async()=>{
        if(!confirm('将该旧版本复制为当前版本？当前内容也会保留在历史中。'))return;
        adopt(await run('restore_version',{kind:k,id:row.id,index:v.index}),'已恢复为新版本');
      }));
      pane.append(history);
    }
    if(s.focus){s.focus=false;title.focus();}
    return;
  }
  pane.append(h(data.collections[k]));
  appendDraftList(k,pane);
  if(k==='records')sopExperimentSetup(pane);
  const q=el('input',null,{type:'search',placeholder:'检索标题、项目、日期或正文','aria-label':'检索记录'});q.value=s.query;
  const archive=el('input',null,{type:'checkbox'});archive.checked=s.archive;
  const list=el('div',null,{class:'reading-results'});
  box(pane,[q,label('查看归档',archive,true),b('新建',()=>setReading(k,'edit'),'primary')],'row reading-search');pane.append(list);
  const populate=()=>{
    s.query=q.value;s.archive=archive.checked;list.replaceChildren();
    for(const r of data.tables[k]){
      if(Boolean(r._wj_deleted)!==s.archive)continue;
      if(!data.fields[k].map(f=>tidy(f==='project'?projectLabel(r[f]):r[f])).join(' ').toLocaleLowerCase().includes(s.query.trim().toLocaleLowerCase()))continue;
      const open=b(r.title,()=>setReading(k,'read',r.id),'reading-open');open.dataset.rowId=r.id;
      box(list,[open,el('span',[r.date,projectLabel(r.project),r.version].filter(Boolean).join(' · '),{class:'fine'})],'reading-result');
    }
    if(!list.childElementCount)list.append(el('p',s.archive?'没有符合条件的归档':'没有符合条件的记录',{class:'fine'}));
  };
  q.oninput=populate;archive.onchange=populate;populate();
  if(s.focus){s.focus=false;([...list.querySelectorAll('button')].find(x=>x.dataset.rowId===s.id)||q).focus();}
}

function collection(k) {
  const edit=el('section',null,{class:'pane'});edit.hidden=true;
  const q=el('input',null,{type:'search',placeholder:'按标题、项目或日期检索','aria-label':'检索记录'});
  const toggle=el('input',null,{type:'checkbox'});
  const tbl=el('div',null,{class:'scroll'});
  const panel=box(area,[h(data.collections[k]),box(el('div'),[q,label('查看归档',toggle,true),b('新建',()=>{edit.hidden=false;return editor(edit,k,null)},'primary')],'row'),tbl],'pane');
  const renderList=()=>{
    tbl.replaceChildren();
    const entries=data.tables[k].filter(r=>Boolean(r._wj_deleted)===toggle.checked &&
      [r.title,r.project,r.date,r.start,r.number].map(tidy).join(' ').toLocaleLowerCase().includes(q.value.trim().toLocaleLowerCase()));
    if(!entries.length){tbl.append(el('p',toggle.checked?'暂无归档记录':'没有符合条件的记录'));return}
    const table=el('table'), head=el('tr'), body=el('tbody');
    for(const name of ['标题','日期 / 开始','项目 / 版本','操作'])head.append(el('th',name,{scope:'col'}));
    box(table,[head],null,'thead');table.append(body);
    for(const r of entries){
      const tr=el('tr'), buttons=el('td');
      tr.append(el('td',r.title),el('td',r.date??r.start??''),el('td',k==='samples'?r.code+' · '+tidy(shown('parent',r.parent)):k==='inventory'?tidy(r.quantity)+(r.expiry&&r.expiry<dateToday()?' · 已过期':''):tidy(shown('project',r.project??r.version??''))));
      if(!r._wj_deleted)buttons.append(b('编辑',()=>{edit.hidden=false;return editor(edit,k,r)}));
      if(!r._wj_deleted&&k==='researchTemplates') {
        const when=el('input',null,{type:'date','aria-label':'模板起始日期'});when.value=dateToday();
        buttons.append(when,b('复制到计划',async()=>{
          if(!when.value||!confirm('从模板复制目标和持续时间，仅创建计划；不改变实验安排。'))return;
          adopt(await run('apply_template',{id:r.id,date:when.value,confirm:true}),'计划已创建');
        }));
      }
      if(!r._wj_deleted&&k==='researchPlans')buttons.append(b('加入日历',async()=>{
        if(!confirm('将计划起始日加入日历？这不是实际实验记录。'))return;
        adopt(await run('add_plan_calendar',{id:r.id,confirm:true}),'日历任务已创建');
      }));
      buttons.append(b(r._wj_deleted?'取消归档':'归档',async()=>{
        if(formDirty&&!confirm('放弃未保存的编辑？'))return;
        if(!confirm(r._wj_deleted?'取消归档？':'归档该条记录？资料仍保存在本地。'))return;
        adopt(await run(r._wj_deleted?'unarchive':'archive',{kind:k,id:r.id}),'已更新归档状态');
      }));
      if(r.history?.length){
        const det=el('details');det.append(el('summary','版本历史（'+r.history.length+'）'));
        for(const v of [...r.history].reverse()) {
          det.append(b((v.version||v.updated||('版本 '+(v.index+1)))+' · 恢复',async()=>{
            if(!confirm('将该旧版本复制为当前版本？当前内容也会保留在历史中。'))return;
            adopt(await run('restore_version',{kind:k,id:r.id,index:v.index}),'已恢复为新版本');
          }));
        }
        buttons.append(det);
      }
      tr.append(buttons);body.append(tr);
    }
    tbl.append(table);
  };
  q.addEventListener('input',renderList);toggle.addEventListener('change',renderList);renderList();
  area.append(edit);
  if(k==='researchPlans')gantt();
  if(k==='tasks')calendar();
}
function svgNode(tag,attrs={},txt) {
  const n=document.createElementNS('http://www.w3.org/2000/svg',tag);
  for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);
  if(txt!==undefined)n.textContent=txt;return n;
}
function gantt() {
  const p=box(area,[h('甘特图')],'pane scroll');
  const items=active('researchPlans').filter(r=>Number.isFinite(isoMs(r.start))&&Number.isFinite(isoMs(r.end))&&r.start<=r.end).sort((a,b)=>a.start.localeCompare(b.start));
  if(!items.length){p.append(el('p','暂无带有效日期的计划'));return}
  const d=86400000, left=240, width=840, lo=Math.min(...items.map(x=>isoMs(x.start))),hi=Math.max(...items.map(x=>isoMs(x.end)))+d;
  const height=items.length*32+63, scale=n=>left+(n-lo)/(hi-lo)*(width-left-18);
  const s=svgNode('svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-label':'按日期绘制的项目计划甘特图'});
  for(let i=0;i<=4;i++){
    const t=lo+Math.max(0,Math.round((hi-lo-d)*i/(4*d)))*d, x=scale(t);
    const times=[...s.querySelectorAll('text[data-tick]')];
    if(times.some(k=>k.dataset.tick===String(t)))continue;
    s.append(svgNode('line',{x1:x,x2:x,y1:45,y2:height-10,class:'axis'}),svgNode('text',{x,y:32,class:'tick','text-anchor':i===4?'end':'start','data-tick':t},utc(t)));
  }
  items.forEach((r,i)=>{
    const y=52+i*32, x=scale(isoMs(r.start)), w=Math.max(1,scale(isoMs(r.end)+d)-x), pct=Math.min(100,Math.max(0,Number(r.progress)||0));
    const g=svgNode('g');
    const rtitle=tidy(r.title);g.append(svgNode('title',{},`${rtitle} | ${r.start} – ${r.end} | ${pct}%`),
      svgNode('text',{x:1,y:y+15,class:'tick'},rtitle.length>26?rtitle.slice(0,25)+'…':rtitle),
      svgNode('rect',{x,y,width:w,height:19,rx:3,class:'bar'}));
    if(pct)g.append(svgNode('rect',{x,y,width:w*pct/100,height:19,rx:3,class:'progress'}));
    s.append(g);
  });p.append(s);
}
function calendar(){
  const p=box(area,[h('月历')],'pane scroll'), m=el('input',null,{type:'month','aria-label':'选择月份'}), g=box(p,[],'calendar');
  p.insertBefore(m,g);m.value=dateToday().slice(0,7);
  function fill(){
    g.replaceChildren();for(const x of ['一','二','三','四','五','六','日'])g.append(el('strong',x));
    const first=isoMs(m.value+'-01');if(!Number.isFinite(first))return;
    const start=new Date(first), days=new Date(Date.UTC(start.getUTCFullYear(),start.getUTCMonth()+1,0)).getUTCDate();
    for(let i=0;i<((start.getUTCDay()+6)%7);i++)g.append(el('span'));
    for(let i=1;i<=days;i++){
      const day=utc(first+(i-1)*86400000), cell=box(g,[el('time',String(i),{datetime:day})],'day');
      for(const t of active('tasks').filter(r=>r.date===day))cell.append(el('div',t.title));
    }
  }
  m.addEventListener('change',fill);fill();
}
const calcs={
  dilution:['溶液稀释（浓度与体积单位分别一致）',[['c1','母液浓度'],['c2','目标浓度'],['v2','目标体积']]],
  rcf:['离心相对力',[['rpm','转速（rpm）'],['radius','半径（cm）']]],
  memory:['内存预算估计',[['ram','总内存（GiB）'],['cpus','并行进程数'],['percent','分配比例（%）']]],
  energy:['能量单位换算',[['value','数值'],['unit','输入单位']]],
  xvg:['两列 XVG 检查和预览',[['text','两列数值（可上传 XVG 或 TXT）']]],
  mw_mass:['摩尔浓度与称量',[['molar','浓度（mol/L）'],['ml','体积（mL）'],['mw','摩尔质量（g/mol）']]],
  mass_fraction:['质量体积浓度',[['mg','质量（mg）'],['ml','体积（mL）']]],
  weighted_mean:['两份体积加权值（如 OD）',[['x1','第一份测量值'],['v1','第一份体积'],['x2','第二份测量值'],['v2','第二份体积']]],
  rate:['平均变化速率',[['t0','起点时间'],['y0','起点测量值'],['t1','终点时间'],['y1','终点测量值']]],
  carrier_volume:['流量与累计体积',[['flow','流量（mL/min）'],['min','时间（min）']]],
  linear:['线性方程反算',[['slope','斜率 a'],['intercept','截距 b'],['response','观测 y']]],
  rpm:['由相对离心力反算转速',[['g','相对离心力（×g）'],['radius','半径（cm）']]],
  relative_expression:['相对表达计算（等效率假设）',[['target','样品目标 Ct'],['reference','样品参考 Ct'],['control','对照目标 Ct'],['control_ref','对照参考 Ct']]],
  curve_efficiency:['标准曲线斜率换算效率',[['slope','标准曲线斜率']]],
  signal_fractions:['两个非负输入的份额',[['first','第一项'],['second','第二项']]],
  replicate_scale:['单份量和总量换算',[['count','份数'],['per','单份用量'],['extra','附加比例（%）']]],
  fixed_mix:['固定已有体积 · 加入高浓度母液',[
    ['initial','已有液体浓度'],['stock','母液浓度'],['target','目标浓度'],['volume','已有液体体积']]],
  recipe_batch:['批量组分纯换算',[['count','份数'],['excess','附加比例（%）'],['text','组分 CSV：name,each,unit']]],
  protein_mass:['蛋白质量',[['concentration','浓度（mg/mL）'],['volume','体积（μL）']]],
  protein_load:['目标蛋白质量所需体积',[['concentration','浓度（mg/mL）'],['mass','目标质量（μg）']]],
  concentration_ratio:['质量浓度单位换算',[['amount','浓度数值'],['source_unit','原单位'],['target_unit','目标单位']]],
  fit_curve:['线性标准曲线与范围内反算',[['text','校准点 CSV：x,y'],['response','待反算响应（可留空）']]],


};
function calculations(){
  const p=box(area,[h('科研计算')],'pane'), selector=el('select'), sub=el('section');
  for(const [key,[name]] of Object.entries(calcs))selector.append(el('option',name,{value:key}));
  p.append(label('计算类型',selector),sub);
  function fill(){
    const kind=selector.value, inputs={}, out=el('div',null,{class:'output','aria-live':'polite'});
    sub.replaceChildren();
    const notes={
      fixed_mix:'三个浓度使用相同单位。假设混合体积可加，且只加入更高浓度母液；输出体积沿用输入单位。',
      recipe_batch:'首行 name,each,unit；后续为你填写的组分名、单份量和 L/mL/μL/uL/nL。只计算数量，不生成配方或实验条件。',
      fit_curve:'首行 x,y，至少 3 行数据；使用未加权最小二乘。仅在拟合校准范围内反算，不给通过门槛。'
    };
    if(notes[kind])sub.append(el('p',notes[kind],{class:'fine'}));
    for(const [k,title] of calcs[kind][1]){
      const type=k==='text'?'textarea': ['unit','source_unit','target_unit'].includes(k)?'select':'input';
      const n=inputs[k]=el(type, null, type==='input'?{type:'text',inputmode:'decimal'}:{});
      if(type==='select'){
        const options=k==='unit'?['Hartree','eV','kJ/mol','kcal/mol']:
          ['g/L','mg/mL','μg/μL','mg/L','μg/mL','ng/μL','ng/mL'];
        if(k!=='unit')n.append(el('option','请选择',{value:''}));
        for(const u of options)n.append(el('option',u,{value:u}));
      }
      sub.append(label(title,n));
      if(k==='text'){
        const f=el('input',null,{type:'file',accept:kind==='xvg'?'.xvg,.txt,text/plain':'.csv,.txt,text/csv,text/plain'});
        f.addEventListener('change',async()=>{try{const z=f.files[0];if(z){if(z.size>(kind==='xvg'?4*1024*1024:256000))throw Error('文件超过该工具的输入限额');n.value=await z.text();}}catch(e){message(e.message,true)}});
        sub.append(label('本地文本文件',f));
      }
    }
    sub.append(b('计算',async()=>{
      out.replaceChildren();
      const r=await api('/api/recovery-calc',{kind,values:Object.fromEntries(Object.entries(inputs).map(([k,n])=>[k,n.value]))});
      const {plot,...results}=r;out.replaceChildren(...Object.entries(results).map(([k,v])=>el('p',k+'：'+(typeof v==='number'?Number(v.toPrecision(10)):v))));
      if(plot)out.append(plotSvg(plot));
      message('计算完成，仅在本地显示');
    },'primary'),out);
  }
  selector.addEventListener('change',fill);fill();
}
function plotSvg(rows){
  const w=680,h=270,right=w-35,left=45,top=25,bottom=h-32;
  let ymin=rows[0][1],ymax=ymin;
  for(const p of rows){ymin=Math.min(ymin,p[1]);ymax=Math.max(ymax,p[1])}
  const xmin=rows[0][0],xmax=rows.at(-1)[0];
  const normalized=(val,lo,hi)=>{if(lo===hi)return .5;if(Number.isFinite(hi-lo))return (val-lo)/(hi-lo);const s=Math.max(Math.abs(lo),Math.abs(hi),Number.MIN_VALUE);return ((val/s)-(lo/s))/((hi/s)-(lo/s))};
  const pick=rows.length>1200?rows.filter((_,i)=> i===0||i===rows.length-1||i%Math.ceil(rows.length/1200)===0):rows;
  const points=pick.map(([x,y])=>[left+(right-left)*normalized(x,xmin,xmax),bottom-(bottom-top)*normalized(y,ymin,ymax)].join(',')).join(' ');
  const s=svgNode('svg',{viewBox:`0 0 ${w} ${h}`,role:'img','aria-label':'两列数值预览折线图（长序列可能抽样）'});
  s.append(svgNode('line',{x1:left,y1:top,x2:left,y2:bottom,class:'axis'}),svgNode('line',{x1:left,y1:bottom,x2:right,y2:bottom,class:'axis'}),svgNode('polyline',{points,class:'plot'}));
  return s;
}
function selectShare(){
  const p=box(area,[h('选择性 HTML'),el('p','初始不选任何内容。只导出勾选的字段，不带原始文件、附件、历史或其他模块。')],'pane');
  const picks=[];
  for(const [k, entries] of Object.entries(data.tables)){
    const section=el('details');section.append(el('summary',data.collections[k]));
    for(const r of entries.filter(r=>!r._wj_deleted)){
      const row=el('details');row.append(el('summary',r.title||r.id));
      for(const key of data.fields[k]){
        const flag=el('input',null,{type:'checkbox'});
        picks.push({flag,k,i:r.id,key});row.append(label(data.labels[key],flag,true));
      }
      section.append(row);
    }
    p.append(section);
  }
  const preview=box(p,[],'output'), chosen=()=>{
    const map=new Map();
    for(const x of picks.filter(x=>x.flag.checked)){
      const hash=JSON.stringify([x.k,x.i]);
      if(!map.has(hash))map.set(hash,{kind:x.k,id:x.i,fields:[]});
      map.get(hash).fields.push(x.key);
    }
    return [...map.values()];
  };
  p.insertBefore(b('生成预览',async()=>{
    preview.replaceChildren();
    const selection=chosen(), r=await run('export_preview',{selection});
    const doc=new DOMParser().parseFromString(r.html,'text/html');
    // Never attach parsed elements. Rebuild the preview using only text nodes.
    const blocks=[...doc.querySelectorAll('article')].map(a=>{
      const group=el('section',null,{class:'pane'});
      group.append(h(a.querySelector('h2').textContent,3));
      for(const dt of a.querySelectorAll('dt')){
        const dl=el('p',null,{class:'summary-row'});
        dl.append(el('strong',dt.textContent),el('span',dt.nextElementSibling.textContent));group.append(dl);
      }
      return group;
    });
    preview.append(...blocks,b('保存且下载已预览 HTML',async()=>{
      if(JSON.stringify(selection)!==JSON.stringify(chosen()))throw Error('选择已变化，请重新预览');
      await run('export_save',{selection,digest:r.digest,confirm:true});dl('Wang_selected.html',r.html,'text/html');
      message('所选内容已导出并归档在工作区。');
    },'primary'));
  },'primary'),preview);
}

function selectiveRecord(parent,row){
  const panel=el('details',null,{class:'reading-meta record-output'});
  panel.append(el('summary','选择字段导出 / 打印'));
  panel.append(el('p','仅选择允许脱敏的正文。不会含内部 ID、关联原件、项目字段、历史或草稿。',{class:'fine'}));
  const choices=['title','date','materials','method','result','notes'].map(k=>{
    const x=el('input',null,{type:'checkbox'});x.checked=k==='title'||k==='date';return {k,x};
  });
  box(panel,choices.map(({k,x})=>label(data.labels[k],x,true)),'row');
  const result=box(panel,[],'record-export-preview');
  const selected=()=>choices.filter(v=>v.x.checked).map(v=>v.k);
  for(const {x} of choices)x.addEventListener('change',()=>result.replaceChildren());
  panel.append(b('预览所选字段',async()=>{
    const fields=selected();
    result.replaceChildren();
    const preview=await run('record_export_preview',{id:row.id,fields});
    const still=()=>JSON.stringify(fields)===JSON.stringify(selected())&&result.isConnected;
    if(!still())return;
    const lines=()=>{
      const dl=el('dl');
      for(const [name,value] of preview.fields)dl.append(el('dt',name),el('dd',value||''));
      return dl;
    };
    result.append(h('导出预览',3),lines());
    box(result,[b('保存 TXT',async()=>{
      if(!still()||!confirm('确认仅导出预览中显示的字段？'))return;
      const rendered=await run('record_export_txt',{id:row.id,fields,digest:preview.digest,confirm:true});
      dl('实验记录_精选.txt',rendered.text,'text/plain');
      message('已保存仅含预览字段的 TXT');
    }),b('打印 / 另存 PDF',()=>{
      if(!still()||!confirm('确认仅打印预览中显示的字段？'))return;
      document.getElementById('dailyPrintSheet')?.remove();
      const sheet=el('article',null,{id:'dailyPrintSheet'});
      sheet.append(lines());document.body.append(sheet);
      document.body.classList.add('daily-print');
      window.addEventListener('afterprint',()=>{sheet.remove();document.body.classList.remove('daily-print')},{once:true});
      window.print();
    })],'row');
  }));
  parent.append(panel);
}
function freshZip(parent){
  const panel=box(parent,[h('从完整工作区 ZIP 恢复',3),
    el('p','先用 SHA-256 清单核对 ZIP，再恢复到当前工作区旁的全新目录。不替换、不切换当前工作区。重新启动时手动选择新路径。'),
    el('p','此入口支持 512 MiB 内的 ZIP；更大备份用离线恢复。完整 ZIP 可能包含私人资料和未提交草稿。',{class:'fine'})],'restore-zip');
  const choose=el('input',null,{type:'file',accept:'.zip,application/zip'});
  const output=el('div',null,{role:'status'});
  panel.append(label('选择完整工作区 ZIP',choose),b('校验并恢复到新目录',async()=>{
    const zip=choose.files[0];
    if(!zip||!zip.name.toLowerCase().endsWith('.zip')||zip.size>512*1024*1024)throw Error('请选择 512 MiB 内的 ZIP');
    if(!confirm('确认校验所选 ZIP 并在旁边创建全新恢复目录？当前工作区不受影响。'))return;
    output.textContent='正在校验与恢复…';
    try{
      const r=await fetch('/api/daily/restore',{method:'POST',headers:{'Content-Type':'application/zip','X-WJ-Restore':'fresh-directory'},body:zip,credentials:'same-origin',cache:'no-store'});
      const answer=await r.json();
      if(!r.ok)throw Error(answer.error||'恢复失败');
      output.textContent='已恢复至：'+answer.path+'。当前工作区未改动；重开程序后可选择该目录。';
    }catch(e){output.textContent='恢复失败：'+e.message;throw e}
  }),output);
}

function recovery(){
  const p=box(area,[h('备份与迁移'),el('p','支持显式选择的 V7/V8 JSON。导入会替换旧记录子系统；先查看数量，再确认。原始文件不修改。')],'pane');
  const choose=el('input',null,{accept:'.json,application/json',type:'file'}), preview=el('div',null,{class:'output'});
  p.append(box(el('div'),[b('下载完整记录 JSON（含私人内容）',async()=>{const r=await run('backup_json');dl('Wang_records_private.json',JSON.stringify(r.data,null,2))}),
    el('a','下载完整工作区 ZIP',{href:'/api/backup',download:'Wang_workspace_private.zip'})],'row'));
  freshZip(p);
  p.append(label('选择旧版 JSON',choose),b('预览导入',async()=>{
    preview.replaceChildren();
    const f=choose.files[0];if(!f||f.size>16*1024*1024)throw Error('选择不大于 16 MiB 的 JSON');
    let source;
    try{source=JSON.parse(await f.text())}catch{throw Error('JSON 无效；原工作区保持不变')}
    const r=await run('import_preview',{source});
    preview.append(el('p',Object.entries(r.counts).map(([k,v])=>data.collections[k]+'：'+v).join(' · ')),
      b('确认替换并保留导入前备份',async()=>{
        if(choose.files[0]!==f)throw Error('文件选择已改变，请重新预览');
        if(!confirm('确认用所选内容替换当前记录？替换前会创建独立工作区备份。'))return;
        adopt(await run('import_apply',{source,digest:r.digest,confirm:true}),'导入完成，旧工作区 ZIP 已备份');
      },'primary'));
  }),preview);
}
function render(){
  currentDraft=null;
  updateControls();area.replaceChildren();
  if(Object.hasOwn(readingState,view))readingCollection(view);
  else if(Object.hasOwn(data.fields,view))collection(view);
  else if(view==='restore')recovery();
  else if(view==='calculators')calculations();
  else if(view==='share')selectShare();
}
for(const n of controls)n.addEventListener('click',()=>change(n.dataset.view));
const routes={settings:'restore',researchplan:'researchPlans',soplib:'methodEdits',eln:'records',labcalendar:'tasks',computekb:'calculators',share:'share'};
const hash=location.hash.slice(1);if(Object.hasOwn(routes,hash))view=routes[hash];
window.addEventListener('beforeunload',e=>{if(formDirty&&!currentDraft?.synced){e.preventDefault();e.returnValue=''}});
load().catch(e=>{message(e.message,true);area.append(b('重新读取本地工作区',load))});

/* WJ-006: local, explicit SOP version and registered calculator only. */
function sopCalc(action, args={}) {return api('/api/sop-calc',{action,rev:data.rev,...args})}
function sopSelect(options){
  const control=el('select');control.append(el('option','请选择…',{value:''}));
  for(const [key,title] of options)control.append(el('option',title,{value:key}));
  return control;
}
function sopVersionName(v){return (v.title||'SOP')+' · '+(v.version||'无显示版本')+' · 历史序号 '+v.ordinal}
function sopSection(pane,title){
  const details=el('details',null,{class:'reading-meta'});details.append(el('summary',title));
  pane.append(details);return [details,box(details,[],'grid')];
}
function sopVersionSetup(pane,row){
  const [details,body]=sopSection(pane,'计算器与历史版本');
  const load=async()=>{
    const r=await sopCalc('versions',{id:row.id});
    if(!body.isConnected)return;
    const select=sopSelect(r.versions.map(v=>[v.token,sopVersionName(v)+(v.bound?'（已绑定）':'')]));
    const approve=el('input',null,{type:'checkbox'});
    body.replaceChildren(label('SOP 版本',select),el('p',r.schema.assumption+' 无科研默认数值。'),
      label('确认此版本使用已登记的理想稀释 1.0.0',approve,true),b('绑定选定版本',async()=>{
        if(!select.value||!approve.checked)throw Error('请选择准确版本并确认。');
        const out=await sopCalc('bind',{id:row.id,token:select.value,confirm:true});
        data.rev=out.rev;message('已保存该 SOP 版本的公式绑定');await load();
      }));
  };
  details.addEventListener('toggle',()=>{if(details.open&&!body.childElementCount)load().catch(e=>message(e.message,true))});
}
function sopExperimentSetup(pane){
  const [,body]=sopSection(pane,'从指定 SOP 历史版本创建实验');
  const s=sopSelect(active('methodEdits').map(x=>[x.id,x.title])), v=sopSelect([]);
  const p=sopSelect(active('projects').map(x=>[x.id,x.name]));
  const title=el('input',null,{type:'text',maxlength:500}), date=el('input',null,{type:'date'});
  const yes=el('input',null,{type:'checkbox'}), msg=el('p');
  s.onchange=async()=>{
    const id=s.value;v.replaceChildren(el('option','请选择…',{value:''}));yes.checked=false;msg.textContent='';
    if(!id)return;
    try {
      const r=await sopCalc('versions',{id});
      if(!body.isConnected||id!==s.value)return;
      for(const one of r.versions.filter(x=>x.bound))v.append(el('option',sopVersionName(one),{value:one.token}));
      if(v.options.length===1)msg.textContent='没有已绑定的版本；请先到 SOP 绑定。';
    }catch(e){message(e.message,true)}
  };
  body.append(label('选择标准 SOP',s),label('锁定 SOP 版本',v),label('活动项目',p),
    label('实验标题',title),label('实验日期',date),label('确认复制完整 SOP 正文与配置，标准 SOP 保持原样',yes,true),
    msg,b('创建带计算器的实验',async()=>{
      if(!yes.checked||!title.value.trim()||!date.value||!s.value||!v.value||!p.value)throw Error('请填写标题日期、项目和明确的版本，再确认。');
      const r=await sopCalc('create',{id:s.value,token:v.value,project:p.value,title:title.value,date:date.value,confirm:true});
      Object.assign(readingState.records,{id:r.id,mode:'read',focus:true});
      adopt(await api('/api/recovery'),'已创建实验，原 SOP 未改变');
    },'primary'));
}
function sopExperimentPanel(pane,row){
  if(!row.linkedSops?.length)return;
  const [details,body]=sopSection(pane,'已绑定的实验内计算器');
  const load=async()=>{
    const id=row.id, r=await sopCalc('status',{id});
    if(!body.isConnected)return;
    if(!r.bound){body.replaceChildren(el('p','此实验没有锁定计算设置。'));return;}
    const schema=r.snapshot.schema,last=r.events.at(-1),result=el('div');
    body.replaceChildren(el('p',sopVersionName(r.snapshot.source)+' · '+schema.calculator+' '+schema.formula_version),
      el('p',schema.assumption+' 无科研默认数值；如上次为应用，预填其实际值。'));
    const reads=Object.entries(schema.inputs).map(([key,field])=>{
      const v=el('input',null,{type:'text',inputmode:'decimal',maxlength:48}),u=sopSelect(field.units.map(x=>[x,x]));
      if(last?.kind==='apply'){v.value=last.inputs[key].value;u.value=last.inputs[key].unit}
      v.oninput=u.onchange=()=>result.replaceChildren();
      box(body,[label(field.label,v),label(field.label+'单位',u)],'row');
      return ()=>[key,{value:v.value.trim(),unit:u.value}];
    });
    const input=()=>Object.fromEntries(reads.map(f=>f()));
    const prompt=(preview,apply,fields)=>{
      result.replaceChildren(h('回填位置：实际方法 / 配液计算',3));
      const grid=box(result,[],'grid');
      for(const [title,value] of [['当前内容',preview.before_block],['确认后内容',preview.after_block]])
        box(grid,[h(title,4),el('pre',value||'（无段落）',{class:'reading-text'})],'reading-text');
      if(preview.no_change){result.append(el('p','同样输入已应用；不会重复。'));return}
      const undo=apply==='undo', why=el('input',null,{type:'text',maxlength:500}), manual=el('input',null,{type:'checkbox'});
      if(preview.conflict)result.append(label('人工改动冲突：已核查前后差异，确认覆盖该计算段',manual,true));
      result.append(label(undo?'撤销理由':'修订理由',why),b(undo?'确认撤销':'确认应用预览',async()=>{
        if(!why.value.trim()||(preview.conflict&&!manual.checked))throw Error('请填写理由并单独确认人工改动。');
        await sopCalc(apply,{id,...fields,preview:preview.preview,reason:why.value,confirm:true,confirm_conflict:manual.checked});
        adopt(await api('/api/recovery'),undo?'已撤销，修订仍保留':'已更新实际方法并记入计算审计');
      },'primary'));
    };
    body.append(b('试算并预览回填',async()=>{
      result.replaceChildren();
      const inputs=input(), preview=await sopCalc('preview',{id,inputs});
      if(result.isConnected&&JSON.stringify(input())===JSON.stringify(inputs))prompt(preview,'apply',{inputs});
    }));
    if(last?.kind==='apply')body.append(b('预览撤销末次应用',async()=>{
      result.replaceChildren();const v=await sopCalc('undo_preview',{id});if(result.isConnected)prompt(v,'undo',{});
    }));
    body.append(result);
    if(r.events.length){
      const audit=el('details');audit.append(el('summary','本地计算审计（'+r.events.length+'）'));
      for(const event of [...r.events].reverse()){
        const item=el('details');item.append(el('summary','修订 '+event.revision+' · '+(event.kind==='undo'?'撤销':'应用')+' · '+event.time),
          el('p',event.reason),el('pre',JSON.stringify(event,null,2),{class:'reading-text'}));audit.append(item);
      }
      body.append(audit);
    }
  };
  details.addEventListener('toggle',()=>{if(details.open&&!body.childElementCount)load().catch(e=>message(e.message,true))});
}

/* Evidence is explicit and immutable; never use it as an output field by default. */
function experimentEvidence(pane,row){
  const details=el('details',null,{class:'reading-meta'});
  details.append(el('summary','文献证据与结果原件'));
  const content=box(details,[],'grid');pane.append(details);
  const record=encodeURIComponent(row.id);
  const selector=(items,id,name)=>{
    const c=el('select');c.append(el('option','请选择',{value:''}));
    for(const item of items)c.append(el('option',name(item),{value:id(item)}));
    return c;
  };
  const loadEvidence=async()=>{
    const r=await api('/api/experiment-refs?record_id='+record);
    if(!content.isConnected)return;
    const a=selector(r.articles,x=>x.id,x=>x.title),m=selector([],x=>x.id,x=>x.quote);
    const f=selector(r.assets,x=>x.id,x=>x.name);
    a.onchange=async()=>{
      const value=a.value;
      try{
        const article=value?await api('/api/lit/article?id='+encodeURIComponent(value)):null;
        if(a.value!==value||!m.isConnected)return;
        const next=selector(article?.marks||[],x=>x.id,x=>'第 '+x.page_no+' 页 · '+x.quote);
        m.replaceChildren(...next.options);
      }catch(e){message(e.message,true)}
    };
    const pin=async(kind,options)=>{
      if(!Object.values(options).every(Boolean))throw Error('请选定活动项目内的证据');
      if(!confirm('固定所选证据快照？此操作不会改动原件。'))return;
      await api('/api/experiment-refs',{record_id:row.id,kind,confirm:true,...options});
      await loadEvidence();message('证据快照已保存');
    };
    const items=r.evidence.map(x=>{
      const link=x.kind==='mark'?'/literature?project='+encodeURIComponent(x.project_id)+'&id='+encodeURIComponent(x.article_id)+'&page='+x.page
        :'/api/file/'+encodeURIComponent(x.file_id)+'?download=1';
      return box(el('div'),[
        el('a',x.title,{href:link,target:'_blank',rel:'noopener'}),
        el('p',x.kind==='mark'?'第 '+x.page+' 页 · '+x.quote:'结果原件 · SHA-256 '+x.file_sha.slice(0,12))
      ],'reading-meta');
    });
    content.replaceChildren(...items);
    if(!r.project_id){
      content.append(el('p','先选择一个活动项目。现有快照不受项目归档或改名影响。'));return;
    }
    content.append(label('证据文献',a),label('文献批注与选区',m),b('固定文献证据',()=>pin('mark',{article_id:a.value,mark_id:m.value})),
      label('项目结果原件',f),b('固定结果原件',()=>pin('result',{file_id:f.value})));
  };
  details.addEventListener('toggle',()=>{if(details.open)loadEvidence().catch(e=>message(e.message,true))});
}
