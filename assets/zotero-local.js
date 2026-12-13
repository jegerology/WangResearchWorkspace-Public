'use strict';
(() => {
  const button=document.querySelector('#wjZoteroOpen');
  if(!button)return;
  const box=document.querySelector('#wjZoteroPanel');
  const status=box.querySelector('[role=status]');
  const results=box.querySelector('ul');
  let busy=false;
  const el=(tag,text)=>{const node=document.createElement(tag);node.textContent=text;return node;};
  async function read(mode,start=0,collection='',serverId=null) {
    if(busy||!window.confirm('读取本机 Zotero 个人文献库的题录？不会导入、上传或修改文献。'))return;
    busy=true;status.textContent='正在读取本机 Zotero…';results.replaceChildren();
    try {
      const payload={mode,start,confirmed:true};
      if(mode==='items'){payload.collection=collection;payload.server_id=serverId;}
      const response=await fetch('/api/zotero-local/page',{method:'POST',credentials:'same-origin',
        headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      const data=await response.json();
      if(!response.ok)throw new Error(data.error||'无法读取 Zotero');
      if(!box.open)return;
      for(const item of data.items){
        const entry=el('li','');
        if(mode==='collections'){
          const itemButton=el('button',item.data.name||item.key);itemButton.type='button';
          itemButton.addEventListener('click',()=>read('items',0,item.key,data.server_id));entry.append(itemButton);
        }else{
          entry.textContent=[item.data.title||item.key,item.data.date,item.data.publicationTitle,item.data.DOI].filter(Boolean).join(' · ');
        }
        results.append(entry);
      }
      if(data.next_start!==null){
        const item=el('li','');const next=el('button','下一页');next.type='button';next.addEventListener('click',()=>read(mode,data.next_start,collection,serverId));item.append(next);results.append(item);
      }
      status.textContent=data.items.length?'本页 '+data.items.length+' 条。未导入。':'本页没有条目。';
    }catch(e){if(box.open)status.textContent=e.message;}
    finally{busy=false;}
  }
  button.addEventListener('click',()=>box.showModal());
  box.querySelector('#wjZoteroList').addEventListener('click',()=>read('collections'));
  box.querySelector('#wjZoteroClose').addEventListener('click',()=>box.close());
  box.addEventListener('close',()=>{results.replaceChildren();status.textContent='尚未读取。';});
})();
