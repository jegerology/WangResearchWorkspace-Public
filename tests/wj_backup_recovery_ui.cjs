'use strict';
// Real authenticated Store/HTTP, using only disposable synthetic workspaces.
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawn}=require('node:child_process'),{once}=require('node:events');
const {chromium}=require('playwright-core');
const scratch=fs.mkdtempSync(path.join(os.tmpdir(),'wj-recovery-status-ui-'));
const root=path.join(scratch,'workspace');
const launcher=`
import sys
from pathlib import Path
from app import Store, WorkspaceServer, WorkspaceLock
from wj_import_stages import mark_stage
root=Path(sys.argv[1]).resolve()
with WorkspaceLock(root):
    store=Store(root)
    store.daily_backup()
    stage=root/'.wj-original-test0123'
    stage.mkdir()
    mark_stage(stage,store.workspace['id'])
    (stage/'payload.part').write_bytes(b'partial original')
    (root/'.wj-original-unknown0').mkdir()
with WorkspaceLock(root) as guard:
    store=Store(root)
    store.startup_recovery=guard.recovery
    store.backup_status.attempt(store,'startup',skip_existing=True)
    server=WorkspaceServer(0,store)
    print(server.launch_url,flush=True)
    server.serve_forever()
`;
async function run(){
 let child,browser;let stderr='';
 try{
  child=spawn(process.env.PYTHON||'python',['-u','-c',launcher,root],{cwd:path.resolve(__dirname,'..'),stdio:['ignore','pipe','pipe']});
  child.stderr.on('data',x=>stderr+=x);
  const launch=await new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>reject(Error('backend launch timed out: '+stderr)),12000);
   let output='';
   child.once('error',e=>{clearTimeout(timer);reject(e);});
   child.once('exit',code=>{clearTimeout(timer);reject(Error('backend stopped: '+code+' '+stderr));});
   child.stdout.on('data',d=>{output+=d;if(output.includes('\n')){clearTimeout(timer);resolve(output.split('\n')[0]);}});
  });
  browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:['--no-sandbox']});
  const page=await browser.newPage({viewport:{width:1440,height:960}});page.setDefaultTimeout(10000);
  const reject=await page.request.get(new URL('/api/backup-status',launch).href);
  assert.equal(reject.status(),403,'backup status must require an authenticated session');
  await page.goto(launch);
  await page.getByRole('button',{name:'查看数据保护'}).click();
  const state=page.locator('#wjBackupState'),startup=page.locator('#wjStartupState');
  await state.getByText('今日已有备份，本次未重新校验。',{exact:true}).waitFor();
  await startup.getByText(/隔离 1 个暂存项.*另有 1 个/).waitFor();
  const quarantined=fs.readdirSync(path.join(root,'logs','abandoned-imports'));
  assert.equal(quarantined.length,1);
  assert.equal(fs.readFileSync(path.join(root,'logs','abandoned-imports',quarantined[0],'payload.part'),'utf8'),'partial original');
  assert.ok(fs.existsSync(path.join(root,'.wj-original-unknown0')));
  const backupDir=path.join(root,'backups'), keep=path.join(scratch,'previous-backups');
  const previous=fs.readdirSync(backupDir);
  assert.equal(previous.length,1);
  fs.renameSync(backupDir,keep);fs.writeFileSync(backupDir,'synthetic blocked directory');
  await page.locator('#backupNow').click();
  await state.getByText(/本次备份失败.*未确认生成新恢复点/).waitFor();
  assert.deepEqual(fs.readdirSync(keep),previous);
  fs.unlinkSync(backupDir);fs.renameSync(keep,backupDir);
  await page.locator('#backupNow').click();
  await state.getByText(/已创建并校验新恢复点/).waitFor();
  assert.ok(fs.existsSync(path.join(backupDir,previous[0])));
  assert.equal(fs.readdirSync(backupDir).length,2);
  await page.getByRole('link',{name:/恢复到新目录/}).click();
  await page.getByText('从完整工作区 ZIP 恢复',{exact:true}).waitFor();
  const before=new Set(fs.readdirSync(scratch));
  const originalZip=path.join(backupDir,previous[0]);
  const zipBytes=fs.readFileSync(originalZip);
  const homepage=page.url();
  await page.getByText('打开旧版 V12 工作区',{exact:true}).waitFor();
  await page.getByLabel('选择完整工作区 ZIP').setInputFiles({
    name:'synthetic-damaged.zip',mimeType:'application/zip',buffer:Buffer.from('not a ZIP'),
  });
  page.once('dialog',d=>d.accept());
  await page.getByRole('button',{name:'校验并恢复到新目录',exact:true}).click();
  await page.getByRole('status').filter({hasText:'恢复失败'}).getByText(/保留 ZIP.*请勿/).waitFor();
  assert.equal(await page.getByText(/已恢复至：/).count(),0);
  assert.deepEqual(new Set(fs.readdirSync(scratch)),before);
  assert.equal(page.url(),homepage);
  assert.deepEqual(fs.readFileSync(originalZip),zipBytes);
  const json=page.getByLabel('选择旧版 JSON');
  const preview=page.getByRole('button',{name:'预览导入'});
  const apply=page.getByRole('button',{name:'确认替换并保留导入前备份'});
  const legacyUrl=new URL('/api/recovery',homepage);
  const startState=await (await page.request.get(legacyUrl.href)).json();
  await json.setInputFiles({name:'broken.json',mimeType:'application/json',buffer:Buffer.from('{')});
  await preview.click();
  await page.getByRole('status').filter({hasText:'预览未完成：JSON 无效'}).getByText(/保留旧版 JSON/).waitFor();
  assert.equal(await apply.count(),0);
  const source={schema:7,records:[{id:'never-published',title:'Should stay out',date:'2026-12-03'}]};
  await json.setInputFiles({name:'synthetic-v7.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(source))});
  await preview.click();
  await apply.waitFor();
  // Real write conflict: another authenticated view changed the legacy revision after preview.
  const edit=await page.request.post(legacyUrl.href,{
    data:{rev:startState.rev,action:'save',kind:'records',id:'',values:{title:'Concurrent edit',date:'2026-12-03'},linked_sops:[]},
    headers:{Origin:legacyUrl.origin},
  });
  assert.equal(edit.status(),200);
  page.once('dialog',d=>d.accept());
  await apply.click();
  await page.getByRole('status').filter({hasText:'导入未完成'}).getByText(/保留旧版 JSON/).waitFor();
  assert.equal(await apply.count(),0);
  assert.equal(await page.getByText(/导入完成/).count(),0);
  const currentState=await (await page.request.get(legacyUrl.href)).json();
  assert.equal(currentState.rev,startState.rev+1);
  assert.ok(!JSON.stringify(currentState).includes('never-published'));
  assert.deepEqual(fs.readFileSync(originalZip),zipBytes);
  await page.getByLabel('选择完整工作区 ZIP').setInputFiles(originalZip);
  page.once('dialog',d=>d.accept());
  await page.getByRole('button',{name:'校验并恢复到新目录',exact:true}).click();
  await page.getByText(/已恢复至：.*当前工作区未改动/).waitFor();
  const newDirs=fs.readdirSync(scratch).filter(x=>!before.has(x));
  assert.equal(newDirs.length,1);
  assert.ok(fs.existsSync(path.join(scratch,newDirs[0],'database','workspace.db')));
  assert.ok(fs.existsSync(path.join(root,'database','workspace.db')));
  assert.ok(fs.existsSync(path.join(root,'.wj-original-unknown0')));
  console.log('Real browser backup/recovery passed: authenticated state, unverified old ZIP, owned quarantine, unrecognized preserved, failed backup and retry, verified new ZIP, rejected corrupt ZIP, legacy JSON validation/conflict, restore in fresh directory');
 }finally{
  await browser?.close();
  if(child&&child.exitCode===null&&child.signalCode===null){const done=once(child,'exit');child.kill();await done;}
  fs.rmSync(scratch,{recursive:true,force:true});
 }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
