'use strict';
// Run from the WJ root: CHROMIUM_PATH=/path/to/chromium node tests/wj151_history_browser.cjs
const assert=require('node:assert/strict'),fs=require('node:fs/promises'),os=require('node:os'),path=require('node:path');
const {once}=require('node:events'),{spawn}=require('node:child_process');
const {chromium}=require('playwright-core');
const python=process.env.PYTHON||'python';
const seed=`
from app import Store
from pathlib import Path
from datetime import date,timedelta
import sys
s=Store(Path(sys.argv[1]))
s.save_note({'title':'Synthetic historical original','body':'verified before poison filenames'})
original=s.daily_backup()
d=s.dir/'backups'
for offset in range(35):
 day=(date.today()-timedelta(days=offset)).isoformat()
 for suffix in ('235959_999999_aaaaaaaaaaaa','235959_999999_bbbbbbbbbbbb'):
  (d/('WJ_'+day+'_'+suffix+'.zip')).write_bytes(b'unverified fixture')
print(original.name,flush=True)
`;
function boot(args,isolated){
 const child=spawn(python,args,{env:{...process.env,LOCALAPPDATA:isolated},stdio:['ignore','pipe','pipe']});
 const out=new Promise((resolve,reject)=>{
  let stdout='',stderr='';
  const timer=setTimeout(()=>{child.kill();reject(Error('application startup timeout: '+stderr))},15000);
  child.stdout.on('data',chunk=>{stdout+=chunk; if(stdout.includes('\n')){clearTimeout(timer);resolve(stdout.split('\n')[0]);}});
  child.stderr.on('data',chunk=>{stderr+=chunk;});
  child.once('error',e=>{clearTimeout(timer);reject(e);});
  child.once('exit',code=>{clearTimeout(timer);reject(Error('process exited before emitting a line: '+code+' '+stderr));});
 });
 return {child,out};
}
(async()=>{
 const root=await fs.mkdtemp(path.join(os.tmpdir(),'wj151-合成历史备份-'));
 const workspace=path.join(root,'原工作区'),isolated=path.join(root,'设置');
 const directory=path.join(workspace,'backups');
 let browser,app;
 try{
  const proc=boot(['-c',seed,workspace],isolated);
  const stopped=once(proc.child,'exit');
  const original=await proc.out;
  assert.equal((await stopped)[0],0);
  const before=new Map();
  for(const f of await fs.readdir(directory))before.set(f,await fs.readFile(path.join(directory,f)));
  assert.equal(before.size,71);
  app=boot(['app.py','--no-browser','--data-dir',workspace],isolated);
  const launch=(await app.out).match(/http:\/\/127\.0\.0\.1:\d+\/_launch\/[\w-]+/)[0];
  browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:['--no-sandbox']});
  const page=await browser.newPage();
  page.setDefaultTimeout(10000);
  const origin=new URL(launch).origin;
  await page.route('**/*',r=>r.request().url().startsWith(origin+'/')?r.continue():r.abort());
  await page.goto(launch);
  await page.locator('[data-wj-settings=storage]').click();
  await page.getByRole('button',{name:'原件大小与备份'}).click();
  await page.locator('#wjBackupState').getByText('今日已有备份，本次未重新校验。',{exact:true}).waitFor();
  await page.locator('#backupNow').click();
  await page.locator('#wjBackupState').getByText(/已创建并校验新恢复点/).waitFor();
  assert.equal((await fs.readdir(directory)).length,before.size+1);
  for(const [name,expected] of before)assert.deepEqual(await fs.readFile(path.join(directory,name)),expected);
  await page.getByRole('link',{name:/恢复到新目录/}).click();
  await page.getByLabel('选择完整工作区 ZIP').setInputFiles(path.join(directory,original));
  page.once('dialog',d=>d.accept());
  await page.getByRole('button',{name:'校验并恢复到新目录',exact:true}).click();
  await page.getByText(/已恢复至：.*当前工作区未改动/).waitFor();
  const [restored]=(await fs.readdir(root)).filter(n=>n.startsWith('WJ_restored_'));
  assert.ok(restored);
  // Read via the real restored application Store; no reference data is mocked.
  const check=boot(['-c',"from app import Store; import sys; print(Store(sys.argv[1]).list_notes()[0]['title'],flush=True)",path.join(root,restored)],isolated);
  const observed=once(check.child,'exit');
  assert.equal(await check.out,'Synthetic historical original');
  assert.equal((await observed)[0],0);
  for(const [name,expected] of before)assert.deepEqual(await fs.readFile(path.join(directory,name)),expected);
  console.log('PASS authentic Chromium/Store: all 71 historical ZIPs unchanged; new verified ZIP added; old valid snapshot restored to a fresh directory.');
 }finally{
  await browser?.close();
  if(app&&app.child.exitCode===null&&app.child.signalCode===null){const stopped=once(app.child,'exit');app.child.kill();await stopped;}
  await fs.rm(root,{recursive:true,force:true});
 }
})().catch(e=>{console.error(e);process.exitCode=1});
