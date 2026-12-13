'use strict';
// Real WJ + workbench-layout API with disposable workspace.
// Test starts its own disposable workspaces, fresh sessions and two local origins.
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawn,execFileSync}=require('node:child_process'),{once}=require('node:events');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'..'),temp=fs.mkdtempSync(path.join(os.tmpdir(),'wj-layout-e2e-'));
const source=path.join(temp,'source'),restored=path.join(temp,'restored'),zip=path.join(temp,'workspace.zip');
const python=process.env.PYTHON||'python',host="from app import Store,WorkspaceServer; import sys; server=WorkspaceServer(0,Store(sys.argv[1])); print(server.launch_url,flush=True); server.serve_forever()";
const launchers=new Set();
async function start(workspace){
  const child=spawn(python,['-u','-c',host,workspace],{cwd:root,stdio:['ignore','pipe','pipe']});
  launchers.add(child);child.once('exit',()=>launchers.delete(child));
  let stderr='',stdout='';
  child.stderr.on('data',buf=>{stderr+=buf;});
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(Error('WJ failed to start: '+stderr)),12000);
    child.on('error',err=>{clearTimeout(timer);reject(err);});
    child.on('exit',code=>{clearTimeout(timer);reject(Error('WJ exited: '+code+' '+stderr));});
    child.stdout.on('data',buf=>{stdout+=buf;if(stdout.includes('\n')){clearTimeout(timer);resolve({child,url:new URL(stdout.trim())});}});
  });
}
async function stop(child){
  if(child.exitCode!==null||child.signalCode!==null)return;
  const done=once(child,'exit');child.kill();await done;
}
async function layout(browser,host){
  const page=await browser.newPage({viewport:{width:1550,height:920}});
  page.setDefaultTimeout(10000);
  await page.goto(host.url.href);
  await page.locator('#wjPanels[data-wj-layout=ready]').waitFor();
  return page;
}
const grip=p=>p.locator('[data-wj-split=left]');
const popup=p=>p.locator('.wj-layout-state');
const button=(p,n)=>p.getByRole('button',{name:n,exact:true});
const width=p=>grip(p).getAttribute('aria-valuenow').then(Number);
const get=(p,scope='desk')=>p.evaluate(async scope=>{
  const r=await fetch('/api/workbench-layout?scope='+scope);
  if(!r.ok)throw Error('layout endpoint returned '+r.status);
  return r.json();
},scope);
const narrow=(p,b)=>p.waitForFunction(b=>document.getElementById('wjPanels')?.dataset.wjNarrow===String(b),b);
(async()=>{
  let browser;
  try{
    const one=await start(source);
    browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:['--no-sandbox']});
    const first=await layout(browser,one);
    assert.deepEqual(await get(first),{revision:0,values:null});
    await first.evaluate(()=>localStorage.setItem('wj.layout.v2.desk',JSON.stringify({left:true,right:false,leftWidth:276,rightWidth:222})));
    await first.reload();
    await popup(first).getByText('当前浏览器布局尚未保存到工作区',{exact:true}).waitFor();
    assert.equal(await width(first),276);
    assert.deepEqual(await get(first),{revision:0,values:null},'a validated existing local setup must not upload during GET');
    await button(first,'保存此布局').click();
    await popup(first).getByText('工作区布局已保存',{exact:true}).waitFor();
    assert.deepEqual(await get(first),{revision:1,values:{left:true,right:false,leftWidth:276,rightWidth:222}});
    assert.deepEqual(await get(first,'research'),{revision:0,values:null});
    assert.deepEqual(await get(first,'home'),{revision:0,values:null});
    const home=p=>p.locator('[data-home-layout-state]');
    const manage=p=>p.getByText('管理首页视图',{exact:true});
    await manage(first).click();
    await home(first).getByText(/尚无工作空间布局/).waitFor();
    await first.locator('.wj-home-tabs').getByRole('button',{name:'科研',exact:true}).click();
    assert.deepEqual(await get(first,'home'),{revision:0,values:null});
    first.once('dialog',d=>d.dismiss());
    await button(first,'保存当前布局到工作空间').click();
    assert.deepEqual(await get(first,'home'),{revision:0,values:null});
    first.once('dialog',d=>d.accept());
    await button(first,'保存当前布局到工作空间').click();
    await home(first).getByText('工作空间布局已保存。',{exact:true}).waitFor();
    assert.equal((await get(first,'home')).values.active,'research');

    const second=await layout(browser,one);
    await popup(second).getByText('工作区布局已读取',{exact:true}).waitFor();
    assert.equal(await width(second),276);
    await manage(second).click();
    await home(second).getByText('工作空间布局已读取。',{exact:true}).waitFor();
    await first.locator('.wj-home-tabs').getByRole('button',{name:'个人',exact:true}).click();
    await first.waitForFunction(async()=>((await (await fetch('/api/workbench-layout?scope=home')).json()).revision===2));
    await second.locator('.wj-home-tabs').getByRole('button',{name:'日程',exact:true}).click();
    await home(second).getByText(/另一窗口改过布局/).waitFor();
    assert.equal((await get(second,'home')).values.active,'personal');
    assert.equal(await second.locator('.wj-home-tabs [aria-pressed=true]').textContent(),'日程');
    second.once('dialog',d=>d.accept());
    await button(second,'读取工作空间布局').click();
    await home(second).getByText('工作空间布局已读取。',{exact:true}).waitFor();
    assert.equal(await second.locator('.wj-home-tabs [aria-pressed=true]').textContent(),'个人');

    await grip(first).focus();await first.keyboard.press('ArrowRight');
    await first.waitForFunction(async()=>((await (await fetch('/api/workbench-layout?scope=desk')).json()).revision===2));
    await grip(second).focus();await second.keyboard.press('ArrowLeft');
    await popup(second).getByText('另一个窗口已更新布局；当前界面未被覆盖',{exact:true}).waitFor();
    assert.equal(await width(second),264);
    assert.equal((await get(second)).values.leftWidth,288);
    second.once('dialog',d=>d.dismiss());
    await button(second,'保存此布局').click();
    await popup(second).getByText('当前布局尚未保存到工作区',{exact:true}).waitFor();
    assert.equal((await get(second)).values.leftWidth,288);
    second.once('dialog',d=>d.accept());
    await button(second,'保存此布局').click();
    await popup(second).getByText('工作区布局已保存',{exact:true}).waitFor();
    assert.equal((await get(second)).values.leftWidth,264);

    const before=await get(second);
    await button(second,'专注模式').click();
    await second.setViewportSize({width:390,height:900});await narrow(second,true);
    await second.locator('#toggleNav').click();await second.keyboard.press('Escape');
    assert.deepEqual(await get(second),before,'focus and mobile visibility must not persist');
    const res=await second.request.get(new URL('/api/backup',one.url).href);
    assert.equal(res.status(),200);
    fs.writeFileSync(zip,await res.body());
    const two=await start(source);
    assert.notEqual(one.url.port,two.url.port);
    await stop(one.child);
    const after=await layout(browser,two);
    await popup(after).getByText('工作区布局已读取',{exact:true}).waitFor();
    assert.deepEqual(await get(after),before);
    await after.waitForFunction(()=>document.querySelector('.wj-home-tabs [aria-pressed=true]')?.textContent==='个人');
    assert.equal(await width(after),264,'a fresh browser origin must read the layout from WJ');
    assert.equal(await after.locator('#toggleNav').getAttribute('aria-expanded'),'true','narrow collapse/focus does not affect restored layout');
    execFileSync(python,['-c','from app import workspace_restore;import sys;workspace_restore(sys.argv[1],sys.argv[2])',zip,restored],{cwd:root});
    await stop(two.child);
    const restore=await start(restored);
    const fromZip=await layout(browser,restore);
    await popup(fromZip).getByText('工作区布局已读取',{exact:true}).waitFor();
    assert.deepEqual(await get(fromZip),before);
    await fromZip.waitForFunction(()=>document.querySelector('.wj-home-tabs [aria-pressed=true]')?.textContent==='个人');
    assert.equal(await width(fromZip),264);
    console.log('PASS real Store/HTTP/Chromium: explicit migration, scope isolation, cross-window token conflict and confirmation, focus/mobility non-persistent, new process+port, verified ZIP restored into separate workspace');
  }finally{
    if(browser)await browser.close();
    await Promise.all([...launchers].map(stop));
    fs.rmSync(temp,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
