'use strict';
(() => {
  const el=(tag,text,attrs={})=>{const n=document.createElement(tag);if(text!==null)n.textContent=text;for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);return n;};
  const post=async(path,body)=>{const res=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const x=await res.json();if(!res.ok)throw Error(x.error||'请求失败');return x;};
  const button=(label,fn)=>{const b=el('button',label,{type:'button'});b.addEventListener('click',fn);return b;};
  const label=(text,node)=>{const l=el('label',null);l.append(el('span',text),node);return l;};
  const select=(choices)=>{const s=el('select',null);for(const [name,value] of choices)s.add(new Option(name,value));return s;};
  const section=(title)=>{const d=el('details',null);d.append(el('summary',title));return d;};
  let captured=null, lastField=null, running=false, prefsReady=false;
  function capture(){
    const a=document.activeElement;
    const f=a?.tagName==='TEXTAREA'&&!a.closest('#wjContextDialog')?a:lastField;
    const read=window.getSelection()?.toString()||'';
    if(a?.tagName!=='TEXTAREA'&&read)return {text:read,field:null};
    if(f?.isConnected&&!f.disabled&&!f.readOnly&&f.offsetParent!==null){
      const value=f.value, start=f.selectionStart??0,end=f.selectionEnd??0;
      return {field:f,value,start:start===end?0:start,end:start===end?value.length:end,text:start===end?value:value.slice(start,end)};
    }
    return {text:read,field:null};
  }
  document.addEventListener('focusin',e=>{if(e.target.tagName==='TEXTAREA'&&!e.target.closest('#wjContextDialog'))lastField=e.target;});
  const dialog=el('dialog',null,{id:'wjContextDialog','aria-label':'上下文 AI 助手'});
  const title=el('h2','上下文 AI 助手'),close=button('关闭',()=>{if(!running)dialog.close();});
  const question=el('textarea',null,{rows:'3',placeholder:'例如：将此段转为 SOP 步骤，保留浓度和单位'});
  const selection=el('textarea',null,{rows:'5',readonly:'',placeholder:'选中文字或当前编辑字段'});
  const operation=select([['提问','ask'],['文本优化','polish'],['格式整理','format'],['翻译','translate']]);
  const model=select([]), profile=select([['轻量','light'],['均衡','balanced'],['性能','performance']]);
  const gpu=el('input',null,{type:'checkbox',disabled:''}),consent=el('input',null,{type:'checkbox'});
  const result=el('pre','',{id:'wjContextResult'}),status=el('p','',{role:'status'});
  const sourceLinks=el('div',null,{'aria-label':'文献原文入口'});
  const local=button('生成本地草稿',()=>invoke(false)),library=button('问整个知识库',()=>invoke(true));
  const apply=button('应用到当前未保存字段',()=>{
    const c=captured;
    if(!draft||!c?.field?.isConnected||c.field.value!==c.value||c.field.disabled||c.field.readOnly)return status.textContent='原字段已变化或不可编辑，请重新选择';
    if(!window.confirm('核对数值、单位和内容后，将建议应用到当前草稿？正式记录不会自动保存。'))return;
    c.field.setRangeText(draft,c.start,c.end,'end');c.field.dispatchEvent(new Event('input',{bubbles:true}));c.field.dispatchEvent(new Event('change',{bubbles:true}));
    draft=null;apply.disabled=true;dialog.close();c.field.focus();
  });
  let draft=null;
  function busy(value){running=value;local.disabled=value||!model.options.length;library.disabled=value||!model.options.length;close.disabled=value;search.disabled=value||!prefsReady||!net.checked;net.disabled=value||!prefsReady;calc.disabled=value;}
  profile.onchange=()=>{gpu.disabled=profile.value!=='performance';if(gpu.disabled)gpu.checked=false;consent.checked=false;};
  for(const f of [question,operation,model,gpu])f.addEventListener('input',()=>consent.checked=false);
  async function invoke(all){
    if(running||!consent.checked)return status.textContent='请确认本次本地模型调用';
    const q=question.value;
    if(all&&!q.trim())return status.textContent='请输入知识库问题';
    draft=null;apply.disabled=true;busy(true);status.textContent='本地模型处理中…';result.textContent='';sourceLinks.replaceChildren();
    try{
      const common={question:q,model:model.value,profile:profile.value,gpu_allowed:gpu.checked,confirmed:true};
      const x=all?await post('/api/qa',common):await post('/api/context/draft',{...common,operation:operation.value,selection:selection.value});
      result.textContent=[x.notice,x.text||x.answer||x.state,...(x.sources||[]).map(s=>s.label+' · '+s.title)].filter(Boolean).join('\n\n');
      status.textContent=x.numeric_change_warning?'检测到数字变化，必须逐项核对！':'结果待核验；不会自动保存。';
      if(!all&&x.state==='draft'&&typeof x.text==='string'&&captured?.field){draft=x.text;apply.disabled=false;}
    }catch(e){status.textContent=e.message;}finally{busy(false);consent.checked=false;}
  }
  const net=el('input',null,{type:'checkbox',disabled:''}), publicTerm=el('input',null,{type:'text',placeholder:'仅输入可以公开的关键词、题名或 DOI'});
  const provider=select([['Crossref + PubMed','both'],['Crossref','crossref'],['PubMed','pubmed']]);
  const search=button('搜索公开文献',async()=>{
    if(running||!prefsReady||!net.checked||!publicTerm.value.trim())return status.textContent='请开启联网并填写公开检索词';
    busy(true);draft=null;apply.disabled=true;result.textContent='';sourceLinks.replaceChildren();status.textContent='正在查询公开文献元数据…';
    try{const x=await post('/api/context/search-multi',{public_query:publicTerm.value,provider:provider.value,confirmed:true});
      result.textContent=x.items.map(p=>p.title+'\n'+p.records.map(r=>r.provider+' · '+r.metadata.title+' · '+(r.metadata.journal||'')+(r.metadata.pmid?' · PMID: '+r.metadata.pmid:'')+(r.metadata.doi?' · DOI: '+r.metadata.doi:'')).join('\n')).join('\n\n')||(x.state==='unavailable'?'检索服务暂不可用':'未检索到结果');
      for(const p of x.items){
        const anchors=new Map();
        if(typeof p.doi==='string'&&/^10\.[0-9]{4,9}\/[^\s\x00-\x1f\x7f]{1,250}$/.test(p.doi)){
          anchors.set('DOI','https://doi.org/'+p.doi.split('/').map(encodeURIComponent).join('/'));
        }
        for(const rec of p.records){const pmid=rec.metadata.pmid;if(rec.provider==='pubmed'&&typeof pmid==='string'&&/^[1-9][0-9]{0,11}$/.test(pmid))anchors.set('PubMed '+pmid,'https://pubmed.ncbi.nlm.nih.gov/'+pmid+'/');}
        if(anchors.size){const line=el('p',p.title+' · ');for(const [name,url] of anchors){line.append(el('a',name,{href:url,target:'_blank',rel:'noopener noreferrer'}),document.createTextNode('  '));}sourceLinks.append(line);}
      }
      status.textContent=Object.entries(x.providers).map(([k,v])=>k+': '+(v==='ok'?'成功':'不可用')).join('；')+'。仅元数据，非全文、非 IF/分区证据。';
    }catch(e){status.textContent=e.message;}finally{busy(false);}
  });
  net.onchange=async()=>{
    if(running||!prefsReady)return;
    const wanted=net.checked;busy(true);if(!wanted)sourceLinks.replaceChildren();
    try{const x=await post('/api/context/preferences',{public_search_enabled:wanted});if(typeof x.public_search_enabled!=='boolean')throw Error('设置响应无效');net.checked=x.public_search_enabled;status.textContent=net.checked?'已开启公开检索；仅发送单独填写的公开检索词。':'已关闭公开联网检索。';}
    catch(e){prefsReady=false;net.checked=false;status.textContent='设置未确认，请关闭并重新打开助手：'+e.message;}
    finally{busy(false);}
  };
  const web=section('公开文献检索（按工作区实际设置，未授权默认关闭）');web.append(label('允许公开检索',net),label('单独填写公开检索词，不发送编辑内容',publicTerm),label('检索来源',provider),search);
  const conc=[['mol/L','mol/L'],['mmol/L','mmol/L'],['µmol/L','µmol/L']],vol=[['mL','mL'],['µL','µL'],['L','L']];
  const fields={};
  const calculation=section('试剂稀释计算（确定性公式）');
  for(const [key,caption,units] of [['stock','储液浓度',conc],['target','目标浓度',conc],['final','目标终体积',vol]]){
    const v=el('input',null,{type:'text',inputmode:'decimal'}),u=select(units);fields[key]={v,u};calculation.append(label(caption,v),label('单位',u));
  }
  const calc=button('核对并计算',async()=>{
    if(running)return;const inputs=Object.fromEntries(Object.entries(fields).map(([k,f])=>[k,{value:f.v.value,unit:f.u.value}]));
    if(!window.confirm('按明确填写的数值与单位计算终体积稀释？'))return;
    busy(true);draft=null;apply.disabled=true;status.textContent='计算中…';sourceLinks.replaceChildren();
    try{const x=await post('/api/context/dilution',{inputs,confirmed:true});
      result.textContent='公式版本：'+x.formula_version+'\n'+x.assumption+'\n'+Object.entries(x.results).map(([k,v])=>k+'：'+v.display+' '+v.unit).join('\n');
      status.textContent='仅计算预览。正式实验回填仍使用现有 SOP 审计流程。';
    }catch(e){status.textContent=e.message;}finally{busy(false);}
  });
  calculation.append(calc);
  apply.disabled=true;local.disabled=true;library.disabled=true;
  dialog.append(title,close,label('本次选中文字（本机）',selection),label('操作',operation),label('问题或要求',question),label('模型',model),label('资源档位',profile),label('允许GPU',gpu),label('确认本次本机读取',consent),local,library,web,calculation,status,result,sourceLinks,apply);
  dialog.addEventListener('cancel',e=>{if(running)e.preventDefault();});
  document.body.append(dialog);
  async function open(c){
    if(dialog.open)return;captured=c;selection.value=c.text;question.value='';result.textContent='';sourceLinks.replaceChildren();draft=null;apply.disabled=true;consent.checked=false;status.textContent='选择操作；只发送上方所选文本至本机。';dialog.showModal();prefsReady=false;net.checked=false;busy(true);
    try{const r=await fetch('/api/context/preferences'),x=await r.json();if(!r.ok||typeof x.public_search_enabled!=='boolean')throw Error(x.error||'无法读取联网设置');net.checked=x.public_search_enabled;prefsReady=true;}catch(e){status.textContent='公开检索不可用：'+e.message;}
    if(!model.options.length){try{const r=await fetch('/api/lit/ai/status'),x=await r.json();if(!r.ok)throw Error(x.error);for(const i of x.choices)model.add(new Option(i.name,i.name));if(x.model)model.value=x.model;}catch(e){status.textContent=e.message;}}
    busy(false);question.focus();
  }
  document.addEventListener('wj:agenda-context',async e=>{
    const text=e.detail?.text;
    if(dialog.open||typeof text!=='string'||new TextEncoder().encode(text).length>3500)return;
    await open({text,field:null});
    operation.value='ask';question.value='根据所选真实日程，列出待办与时间冲突，提出安排建议，不要虚构事项或自动修改日历。';
    consent.checked=false;status.textContent='已读取所选日期和范围的本地日程；确认后仅交给本机模型，建议不会修改日历。';
  });
  for(const b of document.querySelectorAll('[data-context-ai]')){
    let saved=null;b.addEventListener('pointerdown',()=>saved=capture());
    b.addEventListener('click',()=>{open(saved||capture());saved=null;});
  }
  document.addEventListener('keydown',e=>{if(e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&e.key.toLowerCase()==='j'&&!e.repeat&&!e.isComposing){e.preventDefault();open(capture());}});
})();
