import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';

const src=readFileSync(new URL('../assets/recovery.js',import.meta.url),'utf8');
const start=src.indexOf('  function changed(){',src.indexOf('async function setupDraft('));
const end=src.indexOf('  browserDraft.flush=',start);
assert.ok(start>=0&&end>start);
const changedSource=src.slice(start,end);
function fixture(){
  let clock=0,deadline=null,sends=0,ctx;
  ctx=vm.createContext({
    enabled:true,version:0,formDirty:false,browserDraft:{synced:true},feedback:{textContent:''},
    timer:null,firstDirtyAt:null,performance:{now:()=>clock},
    clearTimeout:()=>{deadline=null;},setTimeout:(fn,delay)=>{deadline=clock+delay;return 1;},
    send:()=>{sends++;ctx.firstDirtyAt=null;return Promise.resolve();}
  });
  const changed=vm.runInContext(changedSource+'\nchanged',ctx);
  return {ctx,change:t=>{clock=t;changed();return deadline;},sends:()=>sends};
}
test('continuous typing cannot push the dispatch deadline past first dirty + 1000ms',()=>{
  const f=fixture();
  assert.equal(f.change(0),350);
  for(let t=100;t<=1000;t+=100)assert.ok(f.change(t)<=1000);
  assert.equal(f.change(1000),1000);
  assert.equal(f.ctx.browserDraft.synced,false);
});
test('disabled draft does not schedule',()=>{
  const f=fixture();f.ctx.enabled=false;
  assert.equal(f.change(100),null);
  assert.equal(f.ctx.version,0);
});
