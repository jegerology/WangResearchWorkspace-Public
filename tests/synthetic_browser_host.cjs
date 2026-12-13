// Test-only disposable server. No external URL or workspace input.
'use strict';
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawn}=require('node:child_process'),{once}=require('node:events');
async function startOwn(){
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'wj-layout-browser-'));
 const home=path.join(root,'home'),workspace=path.join(root,'workspace');fs.mkdirSync(home);
 const env={};for(const [key,value] of Object.entries(process.env))if(['PATH','SYSTEMROOT','WINDIR','SYSTEMDRIVE','COMSPEC','PATHEXT','LANG','LC_ALL','LC_CTYPE'].includes(key.toUpperCase()))env[key]=value;
 Object.assign(env,{HOME:home,USERPROFILE:home,LOCALAPPDATA:home,APPDATA:home,XDG_CONFIG_HOME:home,TEMP:home,TMP:home,TMPDIR:home,PYTHONDONTWRITEBYTECODE:'1',PYTHONNOUSERSITE:'1',PYTHONIOENCODING:'utf-8'});
 const launcher='from app import Store, WorkspaceServer; import sys; s=WorkspaceServer(0,Store(sys.argv[1])); print(s.launch_url,flush=True); s.serve_forever()';
 const child=spawn(process.env.PYTHON||'python',['-u','-c',launcher,workspace],{env,cwd:path.resolve(__dirname,'..'),stdio:['ignore','pipe','pipe']});
 const clean=async()=>{
   if(child.pid&&child.exitCode===null&&child.signalCode===null){const done=once(child,'exit');child.kill();await done;}
   fs.rmSync(root,{recursive:true,force:true});
 };
 let err='',out='';
 child.stderr.on('data',d=>err+=d);
 try{
   const url=await new Promise((resolve,reject)=>{
     const timer=setTimeout(()=>reject(Error('Synthetic real WJ failed to start: '+err)),10000);
     child.once('error',e=>{clearTimeout(timer);reject(e);});
     child.once('exit',code=>{clearTimeout(timer);reject(Error('WJ exited: '+code+' '+err));});
     child.stdout.on('data',part=>{out+=part;if(out.includes('\n')){clearTimeout(timer);resolve(out.split('\n')[0]);}});
   });
   const address=new URL(url);
   if(address.protocol!=='http:'||address.hostname!=='127.0.0.1'||!/^\/_launch\/[A-Za-z0-9_-]+$/.test(address.pathname))throw Error('Unexpected synthetic host address');
   return {url,clean};
 }catch(e){await clean();throw e;}
}

module.exports={startOwn};
