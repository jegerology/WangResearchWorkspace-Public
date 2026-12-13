'use strict';
// Actual Store/HTTP/CSP; only the explicit policy outage is intercepted.
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawn}=require('node:child_process'),{once}=require('node:events');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'..');
const scratch=fs.mkdtempSync(path.join(os.tmpdir(),'wj-long-editor-合成-'));
const {setTimeout:delay}=require('node:timers/promises');

let child,browser;
async function start(port=0){
  child=spawn(process.env.PYTHON||'python',['-u','app.py','--no-browser','--data-dir',scratch,'--port',String(port)],{cwd:root,env:{...process.env,LOCALAPPDATA:path.join(scratch,'config')},stdio:['ignore','pipe','pipe']});
  let capture='';
  child.stderr.on('data',data=>{capture+=data;});
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(Error('real backend did not start: '+capture)),8000);
    child.on('error',e=>{clearTimeout(timer);reject(e);});
    child.on('exit',code=>{clearTimeout(timer);reject(Error('real backend exited: '+code+' '+capture));});
    let stdout='';child.stdout.on('data',chunk=>{
      stdout+=chunk;
      if(stdout.includes('\n')){clearTimeout(timer);resolve(new URL(stdout.match(/http:\/\/127\.0\.0\.1:\d+\/_launch\/[\w-]+/)[0]));}
    });
  });
}
async function stop(signal='SIGTERM'){
  if(!child||child.exitCode!==null||child.signalCode!==null)return;
  const done=once(child,'exit');child.kill(signal);await done;assert.equal(child.signalCode,signal);
}
async function main(){
  let launch=await start();
  browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:['--no-sandbox']});
  const page=await browser.newPage({viewport:{width:1460,height:920}});
  page.on('dialog',d=>d.accept());page.setDefaultTimeout(9000);
  let uploads=0;page.on('request',r=>{if(new URL(r.url()).pathname==='/api/upload')uploads++;});
  await page.route('**/*', r=>new URL(r.request().url()).origin===launch.origin?r.continue():r.abort());
  await page.goto(launch.href);
  const service=async(fn,args)=>page.evaluate(fn,args);
  const api=(url,body)=>service(async({url,body})=>{
    const r=await fetch(url,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    return {status:r.status,value:await r.json()};
  },{url,body});
  const b=(name)=>page.getByRole('button',{name,exact:true});
  assert.equal((await api('/api/archive-policy',{expected_revision:0,max_file_bytes:256})).status,200);
  await page.route('**/api/archive-policy',r=>r.fulfill({status:503,json:{error:'synthetic policy unavailable'}}));
  await page.locator('#newNote').click();
  await page.getByText('未取得有效的原件策略。', {exact:false}).waitFor();
  assert.ok(await page.locator('#noteUpload').isDisabled());
  assert.equal(await page.getByRole('button',{name:'选择附件'}).count(),0);
  await page.unroute('**/api/archive-policy');
  await b('刷新原件策略').click();
  await page.getByText('单件原件上限 256 字节。', {exact:false}).waitFor();
  const group=page.getByRole('group',{name:'拖拽或粘贴附件'});
  await group.getByRole('button',{name:'选择附件'}).waitFor();
  await page.locator('[name=title]').fill('Synthetic retained draft');
  const body=page.locator('#editForm textarea[name=body]');
  await body.fill('local draft source');
  await group.locator('input[type=file]').setInputFiles({name:'oversized.txt',mimeType:'text/plain',buffer:Buffer.alloc(257,97)});
  await group.getByText(/超过当前原件容量设置/).waitFor();
  assert.equal(uploads,0);
  await group.evaluate((node,bytes)=>{
    const dt=new DataTransfer();
    dt.items.add(new File([new Uint8Array(bytes)],'image.png',{type:'image/png'}));
    node.querySelector('.wj-attachment-input').dispatchEvent(new ClipboardEvent('paste',{bubbles:true,cancelable:true,clipboardData:dt}));
  },await page.evaluate(async()=>{
    const canvas=document.createElement('canvas');
    canvas.width=2;canvas.height=1;
    const ctx=canvas.getContext('2d');
    ctx.fillStyle='#305070';ctx.fillRect(0,0,2,1);
    const image = new Image();
    image.src = canvas.toDataURL('image/png');
    await image.decode();
    if(image.naturalWidth!==2 || image.naturalHeight!==1) throw Error('Synthetic image dimensions');
    ctx.clearRect(0,0,2,1);
    ctx.drawImage(image,0,0);
    if(ctx.getImageData(0,0,1,1).data.join(',')!=='48,80,112,255') throw Error('Synthetic pixel mismatch');
    return Array.from(atob(image.src.split(',')[1]),x=>x.charCodeAt(0));
  }));
  await group.locator('img').waitFor();
  await group.evaluate(node=>{
    const dt=new DataTransfer();dt.items.add(new File(['synthetic text'],'extra.txt',{type:'text/plain'}));
    node.querySelector('.wj-attachment-input').dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:dt}));
  });
  await group.getByText('extra.txt',{exact:true}).waitFor();
  assert.equal(uploads,0);
  await page.locator('#noteImport').click();
  await page.getByText('原件登记及草稿引用已确认', {exact:false}).waitFor();
  assert.equal(uploads,2);
  const existing=await api('/api/note-drafts');
  assert.equal(existing.value.items.length,1);
  const entry=existing.value.items[0].entry;
  const files=(await api('/api/files')).value;
  assert.equal(files.length,2);
  assert.equal(await body.isVisible(),true);
  assert.equal(existing.value.items[0].values?.body ?? (await api('/api/note-drafts?entry='+entry)).value.draft.values.body,'local draft source');
  const duration=Number(process.env.WJ_EDITOR_MIN_SECONDS||'48');
  assert(Number.isFinite(duration)&&duration>=24&&duration<=600);
  await body.evaluate(el=>{el.dataset.wjAcceptanceOriginal='unreplaced';});
  const started=Date.now();
  let expected='local draft source';
  let token=(await api('/api/note-drafts?entry='+entry)).value.draft.token;
  for(let i=1;i<=12;i++){
    await delay(duration*1000/12);
    const append='\n合成连续编辑 '+i+'\n'+('实验记录 abc 123\n'.repeat(220));
    await body.press('Control+End');
    assert.equal(await body.evaluate(el=>document.activeElement===el&& !el.disabled&&el.selectionStart===el.value.length),true);
    await page.keyboard.insertText(append);
    expected+=append;
    let persisted;
    for(let attempt=0;attempt<40;attempt++){
      persisted=(await api('/api/note-drafts?entry='+entry)).value.draft;
      if(persisted.values.body===expected)break;
      await delay(200);
    }
    assert.equal(persisted.values.body,expected);
    assert.notEqual(persisted.token,token);
    token=persisted.token;
    assert.equal(persisted.values.attachments.length,2);
    assert.equal(await body.getAttribute('data-wj-acceptance-original'),'unreplaced');
    console.log('Autosave confirmed '+i+'/12; body bytes='+Buffer.byteLength(expected));
  }
  const elapsed=(Date.now()-started)/1000;
  assert(elapsed>=duration);
  console.log('12 durable autosave check-ins in one active editor; retained both attachments and same DOM node; elapsed_s='+elapsed);
  // Actual new Store/server process, same on-disk workspace but new session.
  await stop('SIGKILL');
  const previousOrigin=launch.origin; launch=await start(); assert.notEqual(launch.origin,previousOrigin);
  await page.goto(launch.href);
  await page.locator('#wjDrafts').click();
  await b('恢复编辑').click();
  await body.waitFor();
  assert.equal(await body.inputValue(),expected);
  assert.equal(await page.locator('[name=attachments] option:checked').count(),2);
  const draft=(await api('/api/note-drafts?entry='+entry)).value.draft;
  const competing={...draft.values,body:'winner from second editor'};
  assert.equal((await api('/api/note-drafts',{action:'put',entry,base:0,token:draft.token,values:competing})).status,200);
  await body.fill('unpublished local edit');
  await b('另存为新草稿').waitFor();
  assert.equal((await api('/api/note-drafts?entry='+entry)).value.draft.values.body,'winner from second editor');
  assert.equal(await body.inputValue(),'unpublished local edit');
  await b('另存为新草稿').click();
  await page.waitForFunction(()=>document.querySelector('#editForm textarea[name=body]')?.value==='unpublished local edit');
  await b('保存新版本').click();
  await page.locator('#modal').waitFor({state:'hidden'});
  const list=(await api('/api/note-drafts')).value.items;
  assert.equal(list.length,1);assert.equal(list[0].entry,entry);
  const noteId=await page.locator('#detail [data-edit]').first().getAttribute('data-edit');
  const result=(await api('/api/note?id='+noteId)).value;
  assert.equal(result.body,'unpublished local edit');assert.equal(result.attachments.length,2);
  assert.equal(result.version,1);
  await page.goto(launch.origin+'/');
  await b('个人').click();
  await b('新建个人笔记').click();
  assert.equal(await page.locator('#editForm [name=category]').inputValue(),'个人笔记');
  console.log('PASS real app.py SIGKILL with draft editor open, restarted on different port: archive-policy fail closed/current limit, local paste/drop/preview, registration, server restart, conflict preservation, publish, personal editor');
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(async()=>{await browser?.close();await stop();fs.rmSync(scratch,{force:true,recursive:true});});
