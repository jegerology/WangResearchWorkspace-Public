// Uses only a synthetic Ollama responder and a generated sample PDF.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {spawn,execFileSync}=require('node:child_process');
const assert=require('node:assert/strict'), os=require('node:os'), path=require('node:path'), fs=require('node:fs/promises');
const source=path.resolve(__dirname,'..');
function outputReady(proc,pattern){
 return new Promise((resolve,reject)=>{
  let buf='';const t=setTimeout(()=>reject(Error('startup timed out')),15000);
  proc.stdout.on('data',chunk=>{buf+=chunk;const m=buf.match(pattern);if(m){clearTimeout(t);resolve(m[0])}});
  proc.once('exit',code=>{clearTimeout(t);reject(Error('fixture exited '+code))});
  proc.stderr.on('data',x=>process.stderr.write(x));
 });
}
async function stop(p){
 if(!p||p.exitCode!==null||p.signalCode!==null)return;
 p.kill();await new Promise(r=>p.once('close',r));
}
(async()=>{
 const data=await fs.mkdtemp(path.join(os.tmpdir(),'wj-local-model-'));
 const file=path.join(data,'Synthetic AI Reader.pdf');
 execFileSync('python',[path.join(__dirname,'lit_fixture.py'),file]);
 const env={...process.env,LOCALAPPDATA:path.join(data,'config'),PYTHONPATH:source,PYTHONDONTWRITEBYTECODE:'1'};
 const stub=spawn('python',['tests/lit_ai_stub.py'],{cwd:source,env});
 let reader,browser;
 try{
   await outputReady(stub,/Synthetic Ollama test stub ready/);
   reader=spawn('python',['app.py','--no-browser','--data-dir',path.join(data,'文档 合成')],{cwd:source,env});
   const launch=await outputReady(reader,/http:\/\/127\.0\.0\.1:\d+\/_launch\/[\w-]+/);
   const base=new URL(launch).origin;
   browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,headless:true,timeout:18000});
   const ctx=await browser.newContext({viewport:{width:1540,height:1140},deviceScaleFactor:1});
   const page=await ctx.newPage();page.setDefaultTimeout(10000);
   const errors=[],blocked=[];
   page.on('pageerror',e=>errors.push(String(e)));
   await page.route('**/*',r=>{if(r.request().url().startsWith(base+'/'))return r.continue();blocked.push(r.request().url());return r.abort()});
   assert.equal((await page.goto(launch)).status(),200);
   await page.goto(base+'/literature');
   await page.getByText('本机阅读模型（可选）',{exact:true}).click();
   await page.getByText('已关闭，不连接模型；离线查词仍可用。',{exact:true}).waitFor();
   await page.getByRole('button',{name:'验证并启用'}).click();
   await page.getByRole('status').filter({hasText:'请先明确确认本机'}).waitFor();
   await page.getByLabel('我已在本机启动 Ollama 并关闭云功能').check();
   await page.getByRole('button',{name:'验证并启用'}).click();
   await page.getByRole('status').filter({hasText:'尚未发送任何选区'}).waitFor();
   await page.getByText('添加本地 PDF',{exact:true}).click();
   await page.getByLabel('从电脑选择 PDF').setInputFiles(file);
   await page.getByRole('button',{name:'导入并打开'}).click();
   const s='active site and a negative control';
   const select=async()=>page.locator('#pageText').evaluate((pre,phrase)=>{
     const w=window.getSelection(),start=pre.firstChild.textContent.indexOf(phrase);
     if(start<0)throw Error('fixture selection missing');
     const r=document.createRange();r.setStart(pre.firstChild,start);r.setEnd(pre.firstChild,start+phrase.length);
     w.removeAllRanges();w.addRange(r);pre.dispatchEvent(new MouseEvent('mouseup',{bubbles:true}));
   },s);
   const digest=page.getByLabel('读书摘要',{exact:true});
   await digest.fill('Synthetic existing reading note');
   await page.getByRole('button',{name:'保存摘要与资料'}).click();
   await page.getByRole('status').filter({hasText:'读书摘要与资料已保存'}).waitFor();
   await select();
   await page.getByRole('button',{name:'英译中（本机）',exact:true}).click();
   await page.getByRole('status').filter({hasText:'请先勾选本次选区许可'}).waitFor();
   await page.getByLabel('仅把上方选区交给本机模型处理').check();
   await page.getByRole('button',{name:'英译中（本机）',exact:true}).click();
   const draft=page.getByLabel('未保存的本机草稿',{exact:true});
   assert.equal(await draft.inputValue(),'合成桩回复，不是真模型推理。');
   await page.getByText(/PDF 第 1 页.*未保存/).waitFor();
   await page.getByRole('status').filter({hasText:'本机草稿已显示'}).waitFor();
   assert.equal(await digest.inputValue(),'Synthetic existing reading note');
   assert((await page.locator('#pageText').innerText()).includes(s));
   if(process.env.LIT_AI_SCREENSHOT_DIR){
     await fs.mkdir(process.env.LIT_AI_SCREENSHOT_DIR,{recursive:true});
     await page.screenshot({path:path.join(process.env.LIT_AI_SCREENSHOT_DIR,'Wang-Local-LLM-Stub-Synthetic.png'),fullPage:true,animations:'disabled'});
   }
   await page.reload();
   assert.equal(await digest.inputValue(),'Synthetic existing reading note');
   await select();
   assert.equal(await draft.count(),0);
   await page.getByText('本机阅读模型（可选）',{exact:true}).click();
   await page.getByLabel('选择本机指定模型').selectOption('qwen3:4b-instruct-2507-q4_K_M');
   await page.getByLabel('我已在本机启动 Ollama 并关闭云功能').check();
   await page.getByRole('button',{name:'验证并启用'}).click();
   await page.getByRole('status').filter({hasText:'尚未发送任何选区'}).waitFor();
   await page.getByLabel('仅把上方选区交给本机模型处理').check();
   await page.getByRole('button',{name:'解释选区（本机）',exact:true}).click();
   assert.equal(await draft.inputValue(),'合成桩回复，不是真模型推理。');
   await page.getByText(/待核对 · qwen3:4b-instruct-2507-q4_K_M.*未保存/).waitFor();
   await page.getByText('本机阅读模型（可选）',{exact:true}).click();
   await page.getByRole('button',{name:'关闭本机模型'}).click();
   await page.getByRole('status').filter({hasText:'本机模型已关闭'}).waitFor();
   assert.equal(await page.getByRole('button',{name:'英译中（本机）',exact:true}).count(),0);
   await page.getByRole('button',{name:'离线查词',exact:true}).click();
   await page.getByText('活性位点',{exact:true}).waitFor();
   assert.equal(await digest.inputValue(),'Synthetic existing reading note');
   assert.deepEqual(errors,[]);assert.deepEqual(blocked,[]);
   console.log('Synthetic Chromium + loopback stub, not model quality: opt-in/decline, translate/explain, stable selection, unsaved draft, two replaceable pinned model selections, existing note unchanged, disable and glossary fallback; no non-loopback requests.');
 }finally{
   if(browser)await browser.close();
   await stop(reader);await stop(stub);await fs.rm(data,{recursive:true,force:true});
 }
})().catch(e=>{console.error(e);process.exitCode=1});
