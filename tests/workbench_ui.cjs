
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs/promises'),path=require('node:path'),os=require('node:os');
const {spawn}=require('node:child_process');
(async()=>{
 const root=await fs.mkdtemp(path.join(os.tmpdir(),'wj-shell-smoke-'));
 const evidence=process.env.WJ_SCREENSHOTS;
 if(evidence)await fs.mkdir(evidence,{recursive:true});
 const started=performance.now();
 const p=spawn(process.env.PYTHON||'python',['app.py','--no-browser','--data-dir',path.join(root,'workspace')],{cwd:path.resolve(__dirname,'..'),env:{...process.env,LOCALAPPDATA:path.join(root,'config'),PYTHONDONTWRITEBYTECODE:'1'}});
 let browser;
 try {
   const launch=await new Promise((res,rej)=>{
      let buf='';const timeout=setTimeout(()=>rej(Error('local server startup timeout')),15000);
      p.stdout.on('data',x=>{buf+=x;const m=buf.match(/http:\/\/127\.0\.0\.1:\d+\/_launch\/[\w-]+/);if(m){clearTimeout(timeout);res(m[0])}});
      p.once('exit',code=>{clearTimeout(timeout);rej(Error('server exited '+code))});p.stderr.pipe(process.stderr);
   });
   console.log('spawn to loopback launch URL (ms)',Math.round(performance.now()-started));
   const base=new URL(launch).origin;
   browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH});
   const page=await browser.newPage({viewport:{width:1440,height:1100}});page.setDefaultTimeout(10000);
   const faults=[],outbound=[];page.on('pageerror',e=>{faults.push(String(e));console.error(String(e))});
   await page.route('**/*',route=>{const u=route.request().url();if(u.startsWith(base+'/'))return route.continue();outbound.push(u);return route.abort()});
   console.log('Chromium',browser.version());
   const initial=performance.now();
   await page.goto(launch);
   await page.getByLabel('项目视图').waitFor();
   console.log('launch navigation to visible project selector (ms)',Math.round(performance.now()-initial));
   const api=(u,b)=>page.evaluate(async([url,body])=>{
      const r=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
      if(!r.ok)throw Error('seed request failed '+r.status+': '+await r.text());
      return r.json();
   },[u,b]);
   const upload=(name,bytes)=>page.evaluate(async([name,payload])=>{
      const r=await fetch('/api/upload?name='+encodeURIComponent(name),{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:Uint8Array.from(payload)});
      if(!r.ok)throw Error('synthetic original upload failed '+r.status+': '+await r.text());return r.json();
   },[name,Array.from(bytes)]);
   let rev=(await api('/api/recovery')).rev;
   const save=async(kind,values)=>{const r=await api('/api/recovery',{action:'save',rev,kind,id:'',values});rev=r.rev;return r.tables[kind]};
   const date=await page.evaluate(()=>{const d=new Date();return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')});
   const alpha=(await save('projects',{name:'合成项目甲'})).at(-1).id;
   const beta=(await save('projects',{name:'合成项目乙'})).at(-1).id;
   await save('records',{title:'示例｜原始记录完整性复核',date,project:alpha,method:'合成体验记录，不代表实验步骤。'});
   await save('records',{title:'示例｜结果图版归档',date,project:beta,method:'示例数据。'});
   await save('methodEdits',{title:'示例｜结果与原件的归档规范',version:'1.0',text:'此为虚构文档。'});
   await save('tasks',{title:'示例｜检查示例输入',date,project:alpha,start:'09:30',end:'10:10',status:'待办'});
   await save('tasks',{title:'示例｜核对图注与来源',date,project:beta,start:'14:30',end:'15:00',status:'待办'});
   const note=(title,category,body)=>api('/api/note',{title,category,body,id:'',version:0,kind:'专业知识',status:'合成示例',source:'虚构试用数据'});
   await note('示例｜怎样保留示例原始文件','生物信息学','## 阅读说明\n这是一条只为显示界面而建的合成知识记录。');
   await note('示例｜区分示例图和原始图','结构与分子对接','## 证据范围\n不要用这一演示文本作为科研论据。');
   await note('示例｜演示条目的字段规范','分子实验','## 字段示例\n唯一编号、记录来源和备注。');
   const pdf=title=>{
     const stream='BT /F1 16 Tf 60 700 Td ('+title+') Tj ET';
     const objects=['<< /Type /Catalog /Pages 2 0 R >>','<< /Type /Pages /Kids [3 0 R] /Count 1 >>','<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>','<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>','<< /Length '+stream.length+' >>\nstream\n'+stream+'\nendstream'];
     let out='%PDF-1.4\n';const positions=[];
     for(const [i,obj] of objects.entries()){positions.push(out.length);out+=(i+1)+' 0 obj\n'+obj+'\nendobj\n'}
     const offset=out.length;
     out+='xref\n0 6\n0000000000 65535 f \n'+positions.map(n=>String(n).padStart(10,'0')+' 00000 n \n').join('')+'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n'+offset+'\n%%EOF\n';
     return Buffer.from(out,'ascii');
   };
   await upload('示例文献_文件核验.pdf',pdf('Synthetic file verification note'));
   await upload('示例文献_方法与数据边界.pdf',pdf('Synthetic file and verification boundaries'));
   // Generate original pixels inside the browser; never read a caller's image.
   const imageBytes=await page.evaluate(()=>{
     const canvas=document.createElement('canvas');canvas.width=12;canvas.height=8;
     const ctx=canvas.getContext('2d');ctx.fillStyle='#345678';ctx.fillRect(0,0,12,8);
     ctx.fillStyle='#abcdef';ctx.fillRect(2,2,4,3);
     return Array.from(atob(canvas.toDataURL('image/png').split(',')[1]),x=>x.charCodeAt(0));
   });
   await upload('示意图_资料核验流程.png',imageBytes);
   await page.goto(base);
   const scope=page.getByLabel('项目视图'),recent=page.getByRole('region',{name:'最近工作'}),today=page.getByRole('region',{name:'今日安排'});
   await page.getByText('示例｜检查示例输入',{exact:true}).waitFor();
   await scope.selectOption(alpha);
   await page.locator('#scopeStatus').filter({hasText:'显示该项目'}).waitFor();
   await recent.getByText('示例｜原始记录完整性复核').waitFor();
   assert.equal(await recent.getByText('示例｜结果图版归档').count(),0);
   assert.equal(await today.getByText('示例｜核对图注与来源').count(),0);
   await page.reload();
   await today.getByText('示例｜检查示例输入').waitFor();
   assert.equal(await scope.inputValue(),alpha);
   await scope.selectOption('');
   if(evidence)await page.screenshot({path:path.join(evidence,'WJ_16_工作台.png'),fullPage:true});
   const nav=page.getByRole('navigation',{name:'工作区模块'});
   const left=page.getByRole('separator',{name:'调整导航宽度'});
   const right=page.getByRole('separator',{name:'调整工具栏宽度'});
   for(const split of [left,right]){
     const width=Number(await split.getAttribute('aria-valuenow'));
     await split.press(split===left?'ArrowRight':'ArrowLeft');
     assert.equal(Number(await split.getAttribute('aria-valuenow')),width+12);
     await split.press('Enter');
     assert.equal(Number(await split.getAttribute('aria-valuenow')),width);
   }
   const opened=performance.now();
   await nav.getByRole('button',{name:'专业知识'}).click();
   await page.getByText('示例｜区分示例图和原始图').waitFor();
   console.log('knowledge click to visible note (ms)',Math.round(performance.now()-opened));
   if(evidence)await page.screenshot({path:path.join(evidence,'WJ_16_知识库.png'),fullPage:true});
   await page.getByRole('button',{name:'生物信息学',exact:true}).click();
   await page.getByText('示例｜区分示例图和原始图').waitFor({state:'hidden'});
   await page.getByText('示例｜怎样保留示例原始文件').click();
   await page.getByText('阅读说明',{exact:true}).waitFor();
   await page.getByRole('button',{name:'返回列表'}).click();
   assert.equal(await page.getByRole('combobox',{name:'研究领域'}).inputValue(),'生物信息学');
   await nav.getByRole('button',{name:'文献与解读'}).click();
   await page.getByRole('heading',{name:'文献目录'}).waitFor();
   assert.equal(new URL(page.url()).pathname,'/literature');
   await page.getByRole('link',{name:'← 返回工作台'}).click();
   await page.getByRole('heading',{name:'我的工作台',exact:true}).waitFor();
   await nav.getByRole('button',{name:'图示与资料'}).click();
   await page.getByRole('heading',{name:'图示与资料'}).waitFor();
   {
     const img=page.locator('.resource-card img');
     await img.waitFor();await page.waitForFunction(()=>document.querySelector('.resource-card img')?.naturalWidth>0);
     if(evidence)await page.screenshot({path:path.join(evidence,'WJ_16_图示资料.png'),fullPage:true});
   }
   await page.setViewportSize({width:390,height:844});
   await page.waitForFunction(()=>document.querySelector('#wjPanels')?.dataset.wjNarrow==='true');
   const menu=page.getByRole('button',{name:'导航',exact:true});
   if(await menu.getAttribute('aria-expanded')==='true')await menu.click();
   await menu.click();assert.equal(await menu.getAttribute('aria-expanded'),'true');
   await page.keyboard.press('Escape');
   const afterEscape=await menu.getAttribute('aria-expanded');
   if(afterEscape==='false')await menu.click();
   await nav.getByRole('button',{name:'工作台'}).click();
   await page.getByRole('heading',{name:'我的工作台',exact:true}).waitFor();
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
   if(evidence)await page.screenshot({path:path.join(evidence,'WJ_16_窄屏工作台.png'),fullPage:true});
   assert.deepEqual(faults,[]);assert.deepEqual(outbound,[]);
   assert.equal(afterEscape,'false','Escape should collapse narrow-screen navigation');
   console.log('Synthetic Chromium: integrated workbench, projects/today, knowledge, literature, media and mobile navigation passed; no outbound requests.');
 } finally {
  if(browser)await browser.close();
  if(p.exitCode===null)await new Promise(r=>{p.once('exit',r);p.kill()});
  await fs.rm(root,{recursive:true,force:true});
 }
})().catch(e=>{console.error(e);process.exitCode=1});
