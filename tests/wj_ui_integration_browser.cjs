// Synthetic loopback host. Run with Playwright installed and Chromium available.
const {createServer}=require('node:http');
const {readFileSync}=require('node:fs');
const {resolve}=require('node:path');
const assert=require('node:assert/strict');
const {chromium}=require('playwright-core');
let current={revision:0,max_file_bytes:536870912}, draft=null, finalized=null, originals=[];
// Exercise the legacy fallback explicitly as well as the integrated bundle.
const fallback=process.argv.includes('--without-attachment');
const assets=resolve(__dirname,'../assets');
const server=createServer(async(req,res)=>{
  const url=new URL(req.url,'http://localhost'), p=url.pathname;
  const json=(v,code=200)=>{res.writeHead(code,{'Content-Type':'application/json'});res.end(JSON.stringify(v));};
  if(p==='/api/archive-policy'){
    if(req.method==='POST'){let raw='';for await(const c of req)raw+=c;const {expected_revision,max_file_bytes}=JSON.parse(raw);
      if(expected_revision!==current.revision)return json({error:'stale'},409);
      current={revision:current.revision+1,max_file_bytes};}
    return json(current);
  }
  if(p==='/api/note-drafts'){
    if(req.method==='GET')return json(url.searchParams.has('entry')?{base:0,draft:draft?.entry===url.searchParams.get('entry')?draft:null}:{items:draft?[{entry:draft.entry,title:draft.values.title,updated:'today',stale:false}]:[]});
    let raw='';for await(const c of req)raw+=c;const o=JSON.parse(raw);
    if(draft&&o.token!==draft.token)return json({error:'stale'},409);
    if(o.action==='finalize'){finalized=draft.values;const saved={id:o.entry,category:finalized.category,kind:finalized.kind,version:1};draft=null;return json(saved);}
    draft={...o,token:String(Date.now())};return json({token:draft.token});
  }
  if(p==='/api/info')return json({dir:'synthetic',workspaceId:'test'});
  if(p==='/api/profile')return json({name:'',initials:'',organization:''});
  if(p==='/api/recovery')return json({tables:{projects:[],tasks:[]}});
  if(p==='/api/agenda')return json({items:[]});
  if(p==='/api/notes')return json([]);
  if(p==='/api/files')return json(originals);
  if(p==='/api/upload'){for await(const chunk of req)void chunk;const file={id:'F-'+originals.length,name:url.searchParams.get('name')};originals.push(file);return json(file);}
  if(p==='/api/note')return json({id:'U-test',title:'synthetic',body:'',version:1});
  if(p==='/api/note/files')return json({note:'synthetic'});
  if(p==='/api/ui-preferences')return json({revision:0,values:{text_size:'standard',reading_width:'standard',density:'comfortable',reduce_motion:false,theme:'system',zoom:'100',surface_opacity:'100',font_family:'system',line_spacing:'standard',font_px:'auto',line_height_pct:'auto',reading_width_px:'auto',control_padding_pct:'100'}});
  if(fallback && p==='/wj-attachment-input.js')return json({},404);
  const name=p==='/'?'index.html':p.slice(1);
  if(!/^[\w-]+\.(html|js|css)$/.test(name))return json({},404);
  try{const data=readFileSync(resolve(assets,name));res.writeHead(200,{'Content-Type':name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});res.end(data);}
  catch{return json({},404);}
});
(async()=>{
  await new Promise(r=>server.listen(0,'127.0.0.1',r));
  let browser;
  try{
    const executablePath=process.env.CHROMIUM_PATH;
    browser=await chromium.launch({...(executablePath&&{executablePath}),args:['--no-sandbox']});
    const page=await browser.newPage({viewport:{width:1320,height:850}}), errors=[];
    page.on('dialog',d=>d.accept());page.on('pageerror',e=>errors.push(e.message));
    const addr='http://127.0.0.1:'+server.address().port;
    await page.goto(addr);
    await page.getByRole('button',{name:'科研',exact:true}).click();
    assert.equal(await page.locator('#personal-agenda').isVisible(),false);
    await page.getByRole('button',{name:'综合',exact:true}).click();
    assert.equal(await page.locator('#personal-agenda').isVisible(),true);
    await page.getByRole('button',{name:'⚙ 设置',exact:true}).click();
    await page.getByRole('searchbox',{name:'搜索设置'}).fill('原件大小');
    await page.getByRole('button',{name:'原件大小与备份'}).click();
    const policy=page.locator('#wjArchivePolicy');
    await policy.locator('[name=mode]').selectOption('unlimited');
    await policy.getByRole('button',{name:'保存策略'}).click();
    await policy.getByText(/当前生效：不设应用层/).waitFor();
    assert.equal(current.max_file_bytes,0);
    await policy.getByRole('button',{name:'填入默认'}).click();
    await policy.getByRole('button',{name:'保存策略'}).click();
    await policy.getByText(/当前生效：536,870,912/).waitFor();
    await page.locator('#newNote').click();
    const form=page.locator('#editForm');
    await form.locator('[name=title]').fill('合成笔记');
    await form.locator('[name=body]').fill('第一行\n第二行');
    await form.getByText('草稿已写入本地工作区，尚未发布').waitFor();
    await page.setViewportSize({width:440,height:850});
    assert.equal(await form.locator('[name=body]').inputValue(),'第一行\n第二行');
    await form.getByRole('button',{name:'保留草稿并关闭'}).click();
    await page.reload();
    await page.locator('#wjDrafts').click();
    await page.getByRole('button',{name:'恢复编辑'}).click();
    assert.equal(await form.locator('[name=body]').inputValue(),'第一行\n第二行');
    await form.locator('[name=body]').fill('重启后更改');
    await form.getByRole('button',{name:'保存新版本'}).click();
    await page.waitForFunction(()=>!document.querySelector('#modal').open);
    assert.equal(finalized?.body,'重启后更改');
    assert.equal(draft,null);
    await page.locator('#wjDeskTools button[data-view=files]').evaluate(el=>el.click());
    await page.getByRole('button',{name:'登记单份图文原件',exact:true}).click();
    const intake=page.locator('#wjIntake');
    await intake.locator('[name=sourceFile]').setInputFiles({name:'synthetic.md',mimeType:'text/markdown',buffer:Buffer.from('# 合成资料\n![本地图](figures/one.png)')});
    await intake.getByText(/figures\/one.png/).waitFor();
    await intake.locator('[name=images]').setInputFiles({name:'one.png',mimeType:'image/png',buffer:Buffer.from('synthetic fixture')});
    await intake.getByRole('button',{name:'确认登记并建立草稿'}).click();
    const host=form.locator('[data-wj-local-attachments]');
    await host.getByRole('status').filter({hasText:/536,870,912 字节/}).waitFor();
    await form.locator('#noteUpload:enabled').waitFor({state:'attached'});
    assert.equal(await form.locator('#noteImport').isEnabled(),true);
    if(fallback){
      await host.getByRole('status').filter({hasText:'拖拽和粘贴组件载入失败'}).waitFor();
      assert.equal(await form.locator('.wj-attachment-input').count(),0);
    }else{
      await form.locator('.wj-attachment-input input[type=file]:enabled').waitFor({state:'attached'});
    }
    await form.getByText('草稿已写入本地工作区，尚未发布').waitFor();
    assert.deepEqual(originals.map(x=>x.name),['synthetic.md','one.png']);
    assert.equal(draft.values.file_id,'F-0');
    assert.deepEqual(draft.values.attachments,['F-1']);
    assert.equal(draft.values.body,'# 合成资料\n![本地图](figures/one.png)');
    assert.deepEqual(errors,[]);
    console.log(fallback?'fallback':'integrated', 'PASS: home + archive + draft close/reload/finalize + Markdown intake on a synthetic loopback host');
  }finally{await browser?.close();server.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
