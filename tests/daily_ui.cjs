
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict');
const {spawn,execFileSync}=require('node:child_process');
const fs=require('node:fs/promises'), path=require('node:path'), os=require('node:os');
(async()=>{
 const temp=await fs.mkdtemp(path.join(os.tmpdir(),'wj-p04-test-'));
 const ws=path.join(temp,'live');
 let p,browser,page;
 async function boot(where=ws){
   p=spawn(process.env.PYTHON||'python',['app.py','--no-browser','--data-dir',where],{
     cwd:path.resolve(__dirname,'..'),env:{...process.env,LOCALAPPDATA:path.join(temp,'config'),PYTHONDONTWRITEBYTECODE:'1'}});
   const launch=await new Promise((resolve,reject)=>{
     let output='';const timer=setTimeout(()=>reject(Error('test app did not start')),15000);
     p.stdout.on('data',b=>{output+=b;const m=output.match(/http:\/\/127\.0\.0\.1:\d+\/_launch\/[\w-]+/);if(m){clearTimeout(timer);resolve(m[0]);}});
     p.once('exit',code=>{clearTimeout(timer);reject(Error('test app exited code '+code))});
     p.stderr.pipe(process.stderr);
   });
   if(page)await page.close();
   page=await browser.newPage({acceptDownloads:true,viewport:{width:1280,height:900}});page.setDefaultTimeout(12000);
   const base=new URL(launch).origin;
   await page.route('**/*',r=>r.request().url().startsWith(base+'/')?r.continue():r.abort());
   await page.addInitScript(()=>window.print=()=>document.body.setAttribute('data-test-print-dialog','called'));
   const resp=await page.goto(launch);
   assert.equal(resp.status(),200);
   return base;
 }
 async function stop(force){
   if(!p||p.exitCode!==null||p.signalCode!==null)return;
   await new Promise(resolve=>{p.once('exit',resolve);p.kill(force?'SIGKILL':'SIGTERM')});
 }
 async function api(url,b){
   return page.evaluate(async([u,v])=>{
      const r=await fetch(u,v?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(v)}:{});const x=await r.json();
      if(!r.ok)throw Error(r.status+' '+x.error);return x;
   },[url,b]);
 }
 try {
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH});
  let base=await boot();
  await page.goto(base+'/legacy#eln');
  await page.getByRole('button',{name:'新建',exact:true}).click();
  const name=()=>page.getByLabel('标题',{exact:true}), method=()=>page.getByLabel('方法',{exact:true});
  await name().fill('Synth abrupt-exit recovery');
  await method().fill('PRINT_METHOD_SELECTED_257');
  await page.getByLabel('结果',{exact:true}).fill('RESULT_PRIVATE_NOT_SELECTED_981');
  await page.getByText('其他记录字段').click();
  await page.getByLabel('原始资料关联',{exact:true}).fill('INTERNAL_RAW_UNSELECTED_104');
  await page.getByText(/草稿已保存在本机/).waitFor();
  const before=await api('/api/recovery');
  assert.deepEqual(before.tables.records,[]);assert.equal(before.rev,0);
  // Kill the actual Python application, not just a page refresh.
  await stop(true);
  base=await boot();await page.goto(base+'/legacy#eln');
  await page.getByRole('button',{name:/继续草稿/}).click();
  await page.getByRole('button',{name:'恢复草稿',exact:true}).click();
  assert.equal(await name().inputValue(),'Synth abrupt-exit recovery');
  assert.equal(await method().inputValue(),'PRINT_METHOD_SELECTED_257');
  assert.equal(await page.getByLabel('结果',{exact:true}).inputValue(),'RESULT_PRIVATE_NOT_SELECTED_981');
  await page.getByRole('button',{name:'保存',exact:true}).click();
  await page.getByRole('heading',{name:'Synth abrupt-exit recovery'}).waitFor();
  const rec=(await api('/api/recovery')).tables.records[0];
  assert.equal(rec.history.length,0);
  assert.equal((await api('/api/daily/drafts?kind=records')).items.length,0);
  await page.getByText('选择字段导出 / 打印',{exact:true}).click();
  const printPanel=page.locator('.record-output');
  await printPanel.getByRole('checkbox',{name:'方法',exact:true}).check();
  await printPanel.getByRole('button',{name:'预览所选字段'}).click();
  await printPanel.getByText('PRINT_METHOD_SELECTED_257',{exact:true}).waitFor();
  await page.getByRole('checkbox',{name:'结果',exact:true}).check();
  assert.equal(await printPanel.getByRole('button',{name:'保存 TXT'}).count(),0);
  await page.getByRole('checkbox',{name:'结果',exact:true}).uncheck();
  await printPanel.getByRole('button',{name:'预览所选字段'}).click();
  await printPanel.getByText('PRINT_METHOD_SELECTED_257',{exact:true}).waitFor();
  page.once('dialog',d=>d.accept());
  const download=page.waitForEvent('download');
  await printPanel.getByRole('button',{name:'保存 TXT'}).click();
  const txt=await fs.readFile(await (await download).path(),'utf8');
  const verify=text=>{
   assert(text.includes('PRINT_METHOD_SELECTED_257'));assert(text.includes('Synth abrupt-exit recovery'));
   for(const x of ['RESULT_PRIVATE_NOT_SELECTED_981','INTERNAL_RAW_UNSELECTED_104',rec.id])assert(!text.includes(x),x);
  };
  verify(txt);
  page.once('dialog',d=>d.accept());
  await printPanel.getByRole('button',{name:'打印 / 另存 PDF'}).click();
  await page.locator('body[data-test-print-dialog="called"]').waitFor();
  await page.emulateMedia({media:'print'});
  assert.equal(await page.locator('#workspace').isVisible(),false);
  assert.equal(await page.locator('#dailyPrintSheet').isVisible(),true);
  verify(await page.locator('#dailyPrintSheet').innerText());
  const pdf=path.join(temp,'actual-Chromium.pdf');await page.pdf({path:pdf,displayHeaderFooter:false});
  assert((await fs.stat(pdf)).size>1000);
  if(process.env.PDFTOTEXT)verify(execFileSync(process.env.PDFTOTEXT,[pdf,'-'],{encoding:'utf8'}));
  await page.evaluate(()=>window.dispatchEvent(new Event('afterprint')));
  await page.emulateMedia({media:'screen'});
  assert.equal(await page.locator('#dailyPrintSheet').count(),0);
  await page.getByRole('button',{name:'备份与迁移'}).click();
  const zip=await page.evaluate(async()=>[...new Uint8Array(await(await fetch('/api/backup')).arrayBuffer())]);
  const fsPick=page.getByLabel('选择完整工作区 ZIP',{exact:true});
  await fsPick.setInputFiles({name:'bad.zip',mimeType:'application/zip',buffer:Buffer.from('not a backup')});
  page.once('dialog',d=>d.accept());
  await page.getByRole('button',{name:'校验并恢复到新目录'}).click();
  await page.getByText(/恢复失败：/).waitFor();
  assert.equal((await fs.readdir(temp)).filter(x=>x.startsWith('WJ_restored_')).length,0);
  await fsPick.setInputFiles({name:'valid.zip',mimeType:'application/zip',buffer:Buffer.from(zip)});
  page.once('dialog',d=>d.accept());
  await page.getByRole('button',{name:'校验并恢复到新目录'}).click();
  await page.getByText(/当前工作区未改动；重开程序/).waitFor();
  assert.equal((await api('/api/info')).dir,ws);
  assert.deepEqual((await api('/api/recovery')).tables.records,[rec]);
  const [fresh]= (await fs.readdir(temp)).filter(x=>x.startsWith('WJ_restored_'));
  const old=path.join(temp,fresh);
  await stop(false);
  await boot(old);
  assert.deepEqual((await api('/api/recovery')).tables.records,[rec]);
  assert.equal((await api('/api/info')).dir,old);
  console.log('P0-4 Chromium: process-kill/reopen, formal draft atomicity, selected TXT and PDF print projection, bad ZIP rejection, fresh GUI restore; synthetic only.');
 } finally {
  await stop(false);
  if(browser)await browser.close();
  await fs.rm(temp,{recursive:true,force:true});
 }
})().catch(e=>{console.error(e);process.exitCode=1});
