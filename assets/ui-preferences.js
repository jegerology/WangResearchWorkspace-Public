(() => {
  'use strict';
  const defaults={text_size:'standard',reading_width:'standard',density:'comfortable',reduce_motion:false,theme:'system',zoom:'100',surface_opacity:'100',font_family:'system',line_spacing:'standard',font_px:'auto',line_height_pct:'auto',reading_width_px:'auto',control_padding_pct:'100'};
  const options={text_size:[['small','小'],['standard','标准'],['large','较大'],['extra_large','特大'],['huge','超大']],
    reading_width:[['narrow','窄版'],['standard','标准'],['wide','宽版']],
    density:[['comfortable','舒适'],['compact','紧凑']],theme:[['system','跟随系统'],['light','浅色'],['dark','深色']],
    zoom:['80','90','100','110','125'].map(v=>[v,v+'%']),surface_opacity:['85','90','95','100'].map(v=>[v,v+'%']),
    font_family:[['system','系统默认'],['sans','无衬线（雅黑 / Arial）'],['serif','衬线（宋体 / Times New Roman）'],['mono','等宽（Consolas）']],
    line_spacing:[['compact','紧凑'],['standard','标准'],['relaxed','宽松']]};
  const el=(tag,text,attrs={})=>{const n=document.createElement(tag);if(text!==null)n.textContent=text;for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);return n;};
  let effective=defaults;
  const systemTheme=matchMedia('(prefers-color-scheme: dark)');
  const apply=v=>{
    effective=v;
    const root=document.documentElement;
    root.dataset.wjTextSize=v.text_size;root.dataset.wjReadingWidth=v.reading_width;
    root.dataset.wjDensity=v.density;root.dataset.wjReduceMotion=String(v.reduce_motion);
    root.dataset.wjTheme=v.theme==='system'?(systemTheme.matches?'dark':'light'):v.theme;
    root.dataset.wjZoom=v.zoom;root.dataset.wjSurfaceOpacity=v.surface_opacity;
    root.dataset.wjFontFamily=v.font_family;root.dataset.wjLineSpacing=v.line_spacing;
    root.style.setProperty('--wj-zoom',Number(v.zoom)/100);
    root.style.setProperty('--wj-surface',v.surface_opacity+'%');
    root.style.setProperty('--wj-control-pad',Number(v.control_padding_pct)/100);
    root.dataset.wjCustomControlPadding=String(v.control_padding_pct!=='100');
    for(const [key,prop,unit] of [['font_px','--wj-custom-font','px'],['line_height_pct','--wj-custom-line','%'],['reading_width_px','--wj-custom-width','px']]){
      if(v[key]==='auto')root.style.removeProperty(prop);else root.style.setProperty(prop,v[key]+unit);
      root.dataset['wjCustom'+key.replace(/(^|_)([a-z])/g,(_,a,c)=>c.toUpperCase())]=String(v[key]!=='auto');
    }
    if(v.font_px==='auto')root.style.removeProperty('--wj-font-scale');else root.style.setProperty('--wj-font-scale',Number(v.font_px)/16);
  };
  async function request(body){
    const response=await fetch('/api/ui-preferences',{method:body===undefined?'GET':'POST',credentials:'same-origin',cache:'no-store',
      ...(body===undefined?{}:{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})});
    const value=await response.json();
    if(!response.ok)throw Error(value.error||'显示设置未完成');
    return value;
  }
  const refresh=async()=>{try{apply((await request()).values);}catch(e){console.warn('显示设置读取失败',e.message);}};
  let opening=false;
  async function open(){
    if(opening||document.getElementById('wjUiPrefs'))return;
    opening=true;trigger.disabled=true;
    try{
      const state=await request();apply(state.values);
      const dialog=el('dialog',null,{id:'wjUiPrefs','aria-label':'显示与阅读设置'});
      const form=el('form',null),controls={};
      dialog.append(el('h2','显示与阅读设置'),el('p','适用于当前工作区。只改变显示，不改变科研数据、模型权限或导出格式。'),form);
      for(const [key,caption] of [['font_family','全局字体'],['text_size','全局字号'],['line_spacing','正文行距'],['reading_width','阅读宽度'],['density','操作密度'],['theme','界面主题']]){
        const select=el('select',null);
        for(const [v,t] of options[key])select.append(el('option',t,{value:v}));
        select.value=state.values[key];controls[key]=select;
        const label=el('label',caption+' ');label.append(select);form.append(label);
      }
      const ranges=[
        ['font_px','精细字号（px）',10,32,16,true],['line_height_pct','精细行距（%）',110,240,165,true],
        ['reading_width_px','正文宽度（px）',480,2400,1200,true],['zoom','界面缩放（%）',50,200,100,false],
        ['surface_opacity','面板背景浓度（%）',60,100,100,false],['control_padding_pct','控件间距（%）',60,160,100,false]
      ], numeric=[];
      for(const [key,caption,min,max,fallback,allowAuto] of ranges){
        const range=el('input',null,{type:'range',min,max,step:1,'aria-label':caption+'滑块'});
        const number=el('input',null,{type:'number',min,max,step:1,required:'','aria-label':caption+'数值'});
        const auto=allowAuto?el('input',null,{type:'checkbox','aria-label':caption+'使用预设'}):null;
        const row=el('div',null,{class:'wj-range-row'});
        const line=el('label',caption);line.append(range,number);row.append(line);
        if(auto){const a=el('label','使用预设 / 自动');a.append(auto);row.append(a);}
        const sync=()=>{range.disabled=number.disabled=Boolean(auto?.checked);};
        const set=v=>{if(auto)auto.checked=v==='auto';range.value=number.value=v==='auto'?String(fallback):v;sync();};
        const value=()=>auto?.checked?'auto':number.value;
        range.oninput=()=>{number.value=range.value;};
        number.oninput=()=>{if(number.validity.valid)range.value=number.value;};
        if(auto)auto.onchange=sync;
        set(state.values[key]);numeric.push({key,range,number,auto,set,value,sync});form.append(row);
      }
      const motion=el('input',null,{type:'checkbox'});motion.checked=state.values.reduce_motion;
      const label=el('label','减少动态效果 ');label.append(motion);form.append(label);
      const status=el('p','',{role:'status'});
      const buttons=el('div',null,{class:'wj-prefs-actions'});
      const save=el('button','保存',{type:'submit',class:'primary'}),reset=el('button','恢复默认值',{type:'button'}),close=el('button','取消',{type:'button'});
      let saving=false;
      reset.onclick=()=>{for(const k of Object.keys(controls))controls[k].value=defaults[k];motion.checked=defaults.reduce_motion;for(const n of numeric)n.set(defaults[n.key]);status.textContent='默认值已填入，保存后生效。';};
      close.onclick=()=>{if(!saving)dialog.close();};
      dialog.addEventListener('cancel',e=>{if(saving)e.preventDefault();});
      dialog.addEventListener('close',()=>{dialog.remove();trigger.focus();});
      form.onsubmit=async e=>{
        e.preventDefault();if(saving)return;
        const values={...Object.fromEntries(Object.entries(controls).map(([k,n])=>[k,n.value])),...Object.fromEntries(numeric.map(n=>[n.key,n.value()])),reduce_motion:motion.checked};
        saving=true;for(const n of [save,reset,close,...Object.values(controls),motion,...numeric.flatMap(x=>[x.range,x.number,...(x.auto?[x.auto]:[])])])n.disabled=true;
        try{const value=await request({expected_revision:state.revision,values});apply(value.values);dialog.close();}
        catch(err){status.textContent=err.message;}
        finally{saving=false;for(const n of [save,reset,close,...Object.values(controls),motion,...numeric.flatMap(x=>[x.range,x.number,...(x.auto?[x.auto]:[])])])n.disabled=false;for(const n of numeric)n.sync();}
      };
      buttons.append(save,reset,close);form.append(buttons,status);document.body.append(dialog);dialog.showModal();
    }catch(e){alert(e.message);}
    finally{opening=false;trigger.disabled=false;}
  }
  const trigger=el('button','显示设置',{type:'button','aria-label':'显示与阅读设置'});
  const anchor=document.querySelector('[data-context-ai]');
  if(anchor){anchor.insertAdjacentElement('afterend',trigger);trigger.onclick=open;}
  systemTheme.addEventListener('change',()=>apply(effective));
  refresh();
  window.addEventListener('focus',()=>{if(!document.getElementById('wjUiPrefs'))refresh();});
})();

/* UI-only shells. Never rebuild or reparent an editor when adjusting layout. */
function wjShellGeometry(width,left,right,enabledL,enabledR){
  const narrow=width<1020;
  if(narrow)return {narrow,left:0,right:0};
  const cap=(value,max)=>Math.max(160,Math.min(max,Math.round(value)));
  const budget=Math.max(320,width-530);
  let l=enabledL?cap(left,420):0,r=enabledR?cap(right,420):0;
  if(l+r>budget){
    if(l&&r){const excess=l+r-budget;const take=Math.min(l-160,Math.ceil(excess/2));l-=take;r=Math.max(160,r-(excess-take));if(l+r>budget)l=budget-r;}
    else if(l)l=Math.min(l,budget);
    else r=Math.min(r,budget);
  }
  return {narrow,left:l,right:r};
}
function wjSettingsEntries(){
  return [
    ['appearance','常规与外观','主题、字体字号、缩放、阅读宽度、行距、背景浓度、控件间距','显示设置','display'],
    ['workflow','工作流与模板','项目、实验、SOP 与模板。由原科研工作区维护。','打开科研工作流','/legacy#soplib'],
    ['ai','AI与检索','本地模型与公开检索。视觉推理未接通。','打开上下文 AI','ai'],
    ['connections','连接与授权','Zotero 当前为文献页只读入口。Einstein 未连接，NAS 尚未接通；本地工作区照常可用。','打开文献区','/literature'],
    ['components','组件与更新','插件安装、实际升级与回滚尚未验收；此处不提供安装开关。','',''],
    ['storage','存储与数据保护','设置原件大小、容量上限及备份。预览、内存和 AI 限制独立；NAS 未接通。','原件大小与备份','desk-storage'],
    ['privacy','隐私与安全','浏览本地原件不会自动上传；公开检索只提交单独填写的公开词。自动上传与桌面接管未启用。','',''],
    ['diagnostics','高级与诊断','通过现有存储页查看工作区位置、版本和备份状态。','查看工作区信息','desk-storage'],
  ];
}
function wjSettingsMatches(rows,query){
  const words=String(query).trim().toLowerCase().split(/\s+/).filter(Boolean);
  return rows.filter(row=>words.every(w=>row.join(' ').toLowerCase().includes(w)));
}
(() => {
  'use strict';
  const el=(tag,text='',attrs={})=>{const node=document.createElement(tag);if(text)node.textContent=text;for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);return node;};
  const btn=(text,fn)=>{const node=el('button',text,{type:'button'});node.addEventListener('click',fn);return node;};
  const settings=el('dialog','',{class:'wj-settings-directory','aria-labelledby':'wjSettingsHeading'});
  const title=el('h2','设置中心',{id:'wjSettingsHeading'});
  const search=el('input','',{type:'search','aria-label':'搜索设置',placeholder:'例如：字体、备份、Zotero'});
  const sections=el('div'),feedback=el('p','',{role:'status'});
  const close=btn('关闭设置',()=>settings.close());
  settings.append(title,search,close,feedback,sections);document.body.append(settings);
  function renderSettings(filter='',active=''){
    sections.replaceChildren();
    const rows=wjSettingsMatches(wjSettingsEntries(),filter);
    feedback.textContent=rows.length?'':'没有匹配的设置。';
    for(const [id,name,desc,label,action] of rows){
      const section=el('section','',{id:'wj-setting-'+id});const heading=el('h3',name,{tabindex:'-1'});
      section.append(heading,el('p',desc));
      if(action.startsWith('/'))section.append(el('a',label,{href:action}));
      else if(action)section.append(btn(label,()=>{
        if(action==='desk-storage'){
          const control=document.querySelector('button[data-view="settings"]');
          if(control){settings.close();control.click();}else location.assign('/?wj-settings=storage');
          return;
        }
        const control=document.querySelector(action==='display'?'button[aria-label="显示与阅读设置"]':'[data-context-ai]');
        if(control){settings.close();control.click();}
        else feedback.textContent='当前页面没有这个配置入口。';
      }));
      sections.append(section);
      if(id===active)queueMicrotask(()=>{heading.focus({preventScroll:true});section.scrollIntoView({block:'nearest'});});
    }
  }
  function openSettings(id){
    search.value='';if(!settings.open)settings.showModal();renderSettings('',id);
    if(!wjSettingsEntries().some(row=>row[0]===id))search.focus();
  }
  search.addEventListener('input',()=>renderSettings(search.value));
  document.addEventListener('click',e=>{const control=e.target.closest('[data-wj-settings]');if(control){e.preventDefault();openSettings(control.dataset.wjSettings);}});
  const root=document.getElementById('wjPanels'),toolbar=document.querySelector('[data-wj-panel-tools]');
  if(!root||!toolbar){
    const anchor=document.querySelector('[data-context-ai]');
    if(anchor){const b=btn('设置中心',()=>openSettings('connections'));anchor.insertAdjacentElement('afterend',b);}
    return;
  }
  const rail=el('div','',{class:'wj-shell-tools','aria-label':'工作区布局工具'});
  let state={left:true,right:true,leftWidth:238,rightWidth:240,focus:false},last=null;
  const scope=root.classList.contains('wj-desk-panels')?'desk':'research';
  const key='wj.layout.v2.'+scope;
  const widthKeys=['leftWidth','rightWidth'];
  const clean=value=>{
    if(!value||Object.keys(value).sort().join(',')!=='left,leftWidth,right,rightWidth'||
       typeof value.left!=='boolean'||typeof value.right!=='boolean'||
       widthKeys.some(k=>!Number.isInteger(value[k])||value[k]<160||value[k]>420))return null;
    return {left:value.left,right:value.right,leftWidth:value.leftWidth,rightWidth:value.rightWidth};
  };
  let localLayout=null;
  try{localLayout=clean(JSON.parse(localStorage.getItem(key)||sessionStorage.getItem('wj.layout.session.'+scope)||'null'));}catch{}
  if(localLayout)Object.assign(state,localLayout);
  const narrowState={left:false,right:false};
  let narrow=false,revision=null,confirmed=null,migration=Boolean(localLayout),edited=0;
  let pending=false,saving=false,blocked=false,readPending=false;
  const saveLayout=btn('保存此布局',()=>{void persistLayout(true);});
  saveLayout.hidden=true;
  const layoutStatus=el('span','',{role:'status',class:'wj-layout-state'});
  const values=()=>{const {focus,...layout}=state;return layout;};
  const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  function say(text,showSave=false){layoutStatus.textContent=text;saveLayout.hidden=!showSave;}
  async function requestLayout(body){
    const response=await fetch('/api/workbench-layout'+(body?'':'?scope='+scope),{credentials:'same-origin',cache:'no-store',
      ...(body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})});
    if(!response.ok)throw Object.assign(Error('布局接口请求失败'),{status:response.status});
    const value=await response.json();
    if(!Number.isSafeInteger(value?.revision)||value.revision<0||
       (value.revision===0?value.values!==null:!clean(value.values)))throw Error('布局响应无效');
    return {revision:value.revision,values:clean(value.values)};
  }
  function remember(){
    try{localStorage.setItem(key,JSON.stringify(values()));}catch{}
  }
  async function restoreLayout(apply=true){
    const before=edited;
    readPending=true;
    try{
      const remote=await requestLayout();
      revision=remote.revision;confirmed=remote.values;
      if(apply&&before===edited&&!last&&confirmed){
        Object.assign(state,confirmed);
        migration=false;
        remember();draw();say('工作区布局已读取');
      }else if(migration||edited!==before||last||(!apply&&pending)){
        say(revision===0?'当前浏览器布局尚未保存到工作区':'当前布局尚未保存到工作区',true);
      }else say(confirmed?'工作区布局已读取':'使用布局默认值');
    }catch{
      revision=null;confirmed=null;
      say('工作区布局未连接；当前布局仅在此浏览器保存',true);
    }finally{readPending=false;}
    return revision!==null;
  }
  async function persistLayout(manual=false){
    if(saving||readPending)return;
    if(!manual&&(blocked||migration||revision===null)){
      say(revision===null?'工作区布局未连接；当前布局仅在此浏览器保存':'布局尚未保存到工作区',true);
      return;
    }
    if(manual&&(blocked||revision===null)){
      if(!await restoreLayout(false))return;
      if(confirmed&&!equal(confirmed,values())&&!window.confirm('工作区已有不同的布局。用当前界面的布局替换它？'))return;
      blocked=false;
    }
    saving=true;saveLayout.disabled=true;
    try{
      while(manual||pending){
        manual=false;pending=false;
        const snapshot=values(),seq=edited;
        if(revision===0||!equal(confirmed,snapshot)){
          const saved=await requestLayout({scope,expected_revision:revision,values:snapshot});
          if(!equal(saved.values,snapshot))throw Error('保存的布局与请求不一致');
          revision=saved.revision;confirmed=saved.values;
        }
        migration=false;
        if(seq===edited)say('工作区布局已保存');
      }
    }catch(e){
      pending=true;
      blocked=e.status===409;
      if(!blocked)revision=null;
      say(blocked?'另一个窗口已更新布局；当前界面未被覆盖':'布局未保存到工作区；当前界面仍可使用',true);
    }finally{saving=false;saveLayout.disabled=false;}
  }
  function layoutChanged(){edited++;pending=true;remember();void persistLayout();}
  const controls={};
  const focus=btn('专注模式',()=>{state.focus=!state.focus;draw();});
  const gear=btn('⚙ 设置',()=>{const active=document.querySelector('nav [aria-current="page"]')?.dataset.view;
    const section={restore:'storage',settings:'storage',assistant:'ai',literature:'connections',records:'workflow',methodEdits:'workflow',researchPlans:'workflow',tasks:'workflow',projects:'workflow',samples:'workflow',inventory:'workflow',researchTemplates:'workflow',calculators:'workflow'}[active];
    openSettings(section||'appearance');
  });
  function draw(){
    const g=wjShellGeometry(root.clientWidth,state.leftWidth,state.rightWidth,state.left&&!state.focus,state.right&&!state.focus);
    if(narrow!==g.narrow){narrowState.left=false;narrowState.right=false;}
    narrow=g.narrow;
    root.dataset.wjNarrow=String(narrow);root.dataset.wjLayout='ready';
    for(const side of ['left','right']){
      const c=controls[side],shown=(narrow?narrowState[side]:state[side])&&!state.focus;
      if(!shown&&c.panel.contains(document.activeElement))c.toggle.focus();
      c.panel.hidden=!shown;c.split.hidden=!shown||g.narrow;
      c.toggle.setAttribute('aria-expanded',String(shown));
      c.split.setAttribute('aria-valuenow',String(g[side]||Math.max(160,Math.min(420,state[side+'Width']))));
      root.style.setProperty('--wj-'+side,(shown?g[side]:0)+'px');
    }
    focus.setAttribute('aria-pressed',String(state.focus));
  }
  function toggleSide(side){
    // The input can arrive before ResizeObserver after a viewport change.
    // Reconcile the breakpoint before choosing which preference to change.
    if((root.clientWidth<1020)!==narrow)draw();
    state.focus=false;
    const target=narrow?narrowState:state;
    target[side]=!target[side];
    if(narrow&&target[side])target[side==='left'?'right':'left']=false;
    draw();
    if(!narrow)layoutChanged();
    else if(target[side])controls[side].panel.scrollIntoView({block:'nearest'});
  }
  for(const side of ['left','right']){
    const panel=root.querySelector('[data-wj-panel="'+side+'"]'),split=root.querySelector('[data-wj-split="'+side+'"]');
    const caption=side==='left'?'导航':'工具栏', size=side+'Width',baseline=side==='left'?238:240,direction=side==='left'?1:-1;
    const toggle=side==='left'&&document.getElementById('toggleNav')||btn(caption,()=>toggleSide(side));
    if(toggle.id==='toggleNav'){toggle.onclick=()=>toggleSide('left');toggle.textContent='导航';}
    else rail.append(toggle);
    toggle.setAttribute('aria-controls',panel.id);
    split.tabIndex=0;split.setAttribute('role','separator');split.setAttribute('aria-orientation','vertical');
    split.setAttribute('aria-label','调整'+caption+'宽度');split.setAttribute('aria-controls',panel.id);
    split.setAttribute('aria-valuemin','160');split.setAttribute('aria-valuemax','420');
    function commit(value){state[size]=Math.min(420,Math.max(160,Math.round(value)));draw();}
    split.onkeydown=e=>{
      if(!['ArrowLeft','ArrowRight','Home','End','Enter'].includes(e.key))return;
      e.preventDefault();const w=parseInt(split.getAttribute('aria-valuenow'),10);
      commit(e.key==='Home'?160:e.key==='End'?420:e.key==='Enter'?baseline:w+(e.key==='ArrowLeft'?-1:1)*direction*(e.shiftKey?32:12));layoutChanged();
    };
    split.ondblclick=()=>{commit(baseline);layoutChanged();};
    split.onpointerdown=e=>{
      if(e.button!==0||!e.isPrimary)return;
      last={side,id:e.pointerId,x:e.clientX,width:split.getAttribute('aria-valuenow')*1,requested:state[size]};
      split.setPointerCapture(e.pointerId);e.preventDefault();
    };
    split.onpointermove=e=>{if(last?.side===side&&last.id===e.pointerId){const z=root.getBoundingClientRect().width/root.clientWidth||1;
      commit(last.width+direction*(e.clientX-last.x)/z);
    }};
    split.onlostpointercapture=e=>{if(last?.side===side&&last.id===e.pointerId){const changed=state[size]!==last.requested;last=null;if(changed)layoutChanged();}};
    controls[side]={panel,split,toggle};
  }
  rail.append(focus,gear,saveLayout,layoutStatus);toolbar.append(rail);
  document.addEventListener('keydown',e=>{
    if(e.key!=='Escape'||e.defaultPrevented||e.isComposing||root.dataset.wjNarrow!=='true')return;
    // Modal cancellation owns Escape while a dialog is active.
    if(document.querySelector('dialog[open]')||state.focus)return;
    const side=narrowState.left?'left':narrowState.right?'right':null;
    if(!side)return;
    narrowState[side]=false;
    document.body.classList.remove('menu-open');
    draw();
    controls[side].toggle.focus();
    e.preventDefault();
  });
  controls.left.panel.addEventListener('click',e=>{
    const item=e.target.closest('button[data-view], a[href]');
    if(!narrow||!item||item.disabled)return;
    queueMicrotask(()=>{narrowState.left=false;draw();});
  });
  const observe=new ResizeObserver(draw);observe.observe(root);draw();void restoreLayout();
  if(new URLSearchParams(location.search).get('wj-settings')==='storage'){
    document.querySelector('button[data-view="settings"]')?.click();
  }
})();
