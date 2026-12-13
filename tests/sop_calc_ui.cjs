const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs/promises'),os=require('node:os'),path=require('node:path');
const {spawn}=require('node:child_process');
(async()=>{
  const root=await fs.mkdtemp(path.join(os.tmpdir(),'wj6-ui-'));let browser,p;
  const fixture='独立合成正文。\n\n保留第二段，不是实验方案。';
  try{
    p=spawn(process.env.PYTHON||'python',['app.py','--no-browser','--data-dir',path.join(root,'workspace')],{
      cwd:path.resolve(__dirname,'..'),env:{...process.env,LOCALAPPDATA:path.join(root,'config')}
    });
    const launch=await new Promise((resolve,reject)=>{
      let buf='';const timer=setTimeout(()=>reject(Error('app startup timeout')),15000);
      p.stdout.on('data',chunk=>{buf+=chunk;const m=buf.match(/http:\/\/127\.0\.0\.1:\d+\/_launch\/[\w-]+/);if(m){clearTimeout(timer);resolve(m[0]);}});
      p.once('exit',code=>{clearTimeout(timer);reject(Error('app exited '+code));});p.stderr.pipe(process.stderr);
    });
    const origin=new URL(launch).origin;
    browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH});
    const page=await browser.newPage({viewport:{width:1300,height:1000}});
    page.setDefaultTimeout(10000);
    const errors=[],external=[];page.on('pageerror',e=>errors.push(String(e)));
    await page.route('**/*',r=>r.request().url().startsWith(origin+'/')?r.continue():(external.push(r.request().url()),r.abort()));
    await page.goto(launch);
    const api=(url,body)=>page.evaluate(async([url,body])=>{
      const r=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
      if(!r.ok)throw Error(await r.text());
      return r.json();
    },[url,body]);
    const state=()=>api('/api/recovery'), rev=async()=>(await state()).rev;
    const save=async(kind,values,id='')=>(await api('/api/recovery',{action:'save',rev:await rev(),id,kind,values})).tables[kind].at(-1).id;
    const unauth=await fetch(origin+'/api/sop-calc',{method:'POST',headers:{Origin:origin,'Content-Type':'application/json'},body:'{}'});
    assert.equal(unauth.status,403);
    await save('projects',{name:'合成配液项目'});
    const sop=await save('methodEdits',{title:'合成配液 SOP',version:'1.0',text:fixture});
    await save('methodEdits',{title:'合成配液 SOP',version:'2.0',text:'后来新增的实验概述'},sop);
    const button=name=>page.getByRole('button',{name,exact:true});
    const label=name=>page.locator('#workspace').getByLabel(name,{exact:true});
    const text=name=>page.getByText(name,{exact:true});
    await page.goto(origin+'/legacy#soplib');
    await button('合成配液 SOP').click();
    await text('计算器与历史版本').click();
    await label('SOP 版本').selectOption({label:'合成配液 SOP · 1.0 · 历史序号 1'});
    await label('确认此版本使用已登记的理想稀释 1.0.0').check();
    await button('绑定选定版本').click();
    await text('已保存该 SOP 版本的公式绑定').waitFor();
    await button('实验记录').click();
    await text('从指定 SOP 历史版本创建实验').click();
    await label('选择标准 SOP').selectOption({label:'合成配液 SOP'});
    await label('锁定 SOP 版本').selectOption({label:'合成配液 SOP · 1.0 · 历史序号 1'});
    await label('活动项目').selectOption({label:'合成配液项目'});
    await label('实验标题').fill('合成实验');
    await label('实验日期').fill('2026-12-11');
    await label('确认复制完整 SOP 正文与配置，标准 SOP 保持原样').check();
    await button('创建带计算器的实验').click();
    const open=()=>text('已绑定的实验内计算器').click();
    await open();
    assert.equal(await label('储液浓度').inputValue(),'');
    for(const [name,val,unit] of [['储液浓度','1.0','mol/L'],['目标浓度','100','mmol/L'],['目标终体积','50000','µL']]){
      await label(name).fill(val);await label(name+'单位').selectOption(unit);
    }
    const preview=()=>button('试算并预览回填').click();
    const commit=async()=>{
      await button('确认应用预览').click();await page.getByRole('status').getByText(/已更新实际方法/).waitFor();
    };
    await preview();await text('回填位置：实际方法 / 配液计算').waitFor();
    assert.equal((await state()).tables.records[0].method,fixture);
    await label('修订理由').fill('私有合成审计 48219');await commit();
    const row=(await state()).tables.records[0];
    assert.match(row.method,/储液体积：5 mL/);
    const exp=await api('/api/recovery',{action:'export_preview',rev:await rev(),selection:[{kind:'records',id:row.id,fields:['method']}]});
    assert.match(exp.html,/储液体积：5 mL/);assert.doesNotMatch(exp.html,/48219|formula_version/);
    await button('编辑').click();
    await label('方法').fill(row.method.replace('储液体积：5','储液体积：人工值'));
    await button('保存').click();
    await open();await label('目标终体积').fill('25000');await preview();await label('修订理由').fill('显式重算');
    await button('确认应用预览').click();
    await page.getByRole('status').getByText(/请填写理由并单独确认人工改动/).waitFor();
    await label('人工改动冲突：已核查前后差异，确认覆盖该计算段').check();await commit();
    await page.goto(origin+'/legacy?entry='+encodeURIComponent(row.id)+'#eln');
    await open();await button('预览撤销末次应用').click();
    await label('撤销理由').fill('撤销合成重算');await button('确认撤销').click();
    await page.getByRole('status').getByText(/已撤销/).waitFor();
    assert.match((await state()).tables.records[0].method,/人工值/);
    const s=await api('/api/sop-calc',{action:'status',id:row.id,rev:await rev()});
    assert.equal(s.events.length,3);assert.deepEqual(errors,[]);assert.deepEqual(external,[]);
    console.log('WJ-006 Chromium: historical SOP, explicit arithmetic, manual conflict, undo, reload, selected export, no external requests');
  }finally{
    if(browser)await browser.close();
    if(p&&p.exitCode===null){const stopped=new Promise(res=>p.once('exit',res));p.kill();await stopped;}
    await fs.rm(root,{recursive:true,force:true});
  }
})().catch(e=>{console.error(e);process.exitCode=1});
