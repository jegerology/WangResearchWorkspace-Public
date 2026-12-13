import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const source=readFileSync(new URL('../assets/app.js',import.meta.url),'utf8');
const start=source.indexOf('function archiveBytes'), icons=source.indexOf('const wjDeskCards'), desk=source.indexOf('function mountWJDeskTabs'), img=source.indexOf('function wjRelativeImages'), intake=source.indexOf('function wjKnowledgeIntake');
const {archiveBytes,wjNoteWriter,wjNewNoteID,wjDeskViews,wjRelativeImages}=vm.runInNewContext(source.slice(start,icons)+source.slice(icons,desk)+source.slice(img,intake)+'\n({archiveBytes,wjNoteWriter,wjNewNoteID,wjDeskViews,wjRelativeImages})',{setTimeout,clearTimeout,crypto:globalThis.crypto});
const jsonify=x=>JSON.parse(JSON.stringify(x));
const wait=()=>new Promise(r=>setImmediate(r));
test('archive policy preserves exact units and does not interpret zero as a custom limit',()=>{
  assert.equal(archiveBytes('512','MiB'),536870912);
  assert.equal(archiveBytes('2','GiB'),2147483648);
  assert.equal(archiveBytes('9007199254740991','bytes'),Number.MAX_SAFE_INTEGER);
  for(const x of ['0','-1','1e3','1.5','9007199254740992'])assert.throws(()=>archiveBytes(x,'bytes'));
  assert.throws(()=>archiveBytes('9000000000000','GiB'));
  assert.throws(()=>archiveBytes('5','garbage'));
});
test('archive settings use authoritative GET after POST and send revision',()=>{
  const area=source.slice(source.indexOf('function mountArchivePolicy'),source.indexOf('function wjNoteWriter'));
  assert.match(area,/expected_revision:current\.revision/);
  assert.match(area,/err\.status===409/);
  assert.match(area,/current=null;await reload\(\)/);
});
test('three new notes receive different reserved IDs',()=>{
  const ids=new Set(Array.from({length:3},wjNewNoteID));
  assert.equal(ids.size,3);
  for(const id of ids)assert.match(id,/^U-[0-9a-f]{32}$/);
});
test('draft requests serialize, coalesce updates and finalize only the last acknowledged token',async()=>{
  const calls=[], release=[];
  const w=wjNoteWriter({entry:'U-a',base:0,request:r=>{
    calls.push(r);if(r.action==='finalize')return Promise.resolve({id:r.entry});
    return new Promise(resolve=>release.push(resolve));
  },report:()=>{},delay:10000,maximum:10000});
  try{
    w.stage({body:'A',attachments:['F-1']});
    const p=w.flush();w.stage({body:'AB',attachments:['F-1']});w.stage({body:'ABC',attachments:['F-1','F-2']});
    const final=w.finalize();
    assert.equal(calls.length,1);assert.throws(()=>w.stage({body:'should not be accepted'}));
    release.shift()({token:'ack1'});await wait();
    assert.equal(calls.length,2);assert.equal(calls[1].token,'ack1');
    assert.deepEqual(jsonify(calls[1].values),{body:'ABC',attachments:['F-1','F-2']});
    release.shift()({token:'ack2'});await p;await final;
    assert.equal(calls[2].action,'finalize');assert.equal(calls[2].token,'ack2');
    assert.equal(w.needsProtection(),false);
  }finally{w.dispose();}
});
test('conflict keeps unacknowledged edits and refuses implicit retry',async()=>{
  let calls=0;const events=[];
  const w=wjNoteWriter({entry:'existing',base:2,token:'first',request:async()=>{calls++;throw Object.assign(new Error('stale'),{status:409});},report:s=>events.push(s)});
  try{
    w.stage({body:'must not disappear'});await assert.rejects(w.flush(),/stale/);
    assert.equal(w.conflict(),true);assert.equal(w.needsProtection(),true);
    await assert.rejects(w.retry(),/stale/);await assert.rejects(w.finalize(),/stale/);
    assert.equal(calls,1);assert.ok(events.includes('conflict'));
  }finally{w.dispose();}
});
test('transient write error retries the newest snapshot without changing the prior token',async()=>{
  const requests=[];const w=wjNoteWriter({entry:'x',base:1,token:'prior',request:async r=>{requests.push(r);if(requests.length===1)throw Error('offline');return {token:'next'};},report:()=>{}});
  try{w.stage({body:'one'});await assert.rejects(w.flush(),/offline/);w.stage({body:'two'});await w.retry();
    assert.equal(requests[1].token,'prior');assert.equal(requests[1].values.body,'two');assert.equal(w.needsProtection(),false);
  }finally{w.dispose();}
});
test('continuous updates respect a maximum debounce interval',async()=>{
  let complete;const written=new Promise(r=>complete=r);
  const w=wjNoteWriter({entry:'x',base:0,request:async()=>{complete();return {token:'ack'};},report:()=>{},delay:80,maximum:24});
  const interval=setInterval(()=>w.stage({body:'typing'}),5);
  const guard=setTimeout(()=>complete('timeout'),500);
  try{w.stage({body:'start'});assert.notEqual(await written,'timeout');}
  finally{clearTimeout(guard);clearInterval(interval);w.dispose();}
});
test('home view config only stores known cards, retains defaults and always has a visible tab',()=>{
  const data=wjDeskViews([{id:'all',title:'My home',cards:['today','today','not-real'],hidden:true},{id:'research',title:'R',cards:[],hidden:true},{id:'schedule',title:'S',cards:[],hidden:true},{id:'personal',title:'P',cards:[],hidden:true}]);
  assert.deepEqual(jsonify(data[0].cards),['today']);assert.equal(data.filter(x=>!x.hidden).length,1);
  assert.equal(wjDeskViews([{id:'__proto__',title:'bad',cards:[]}]).length,4);
});
test('Markdown image intake only lists safe relative paths, never resolves or downloads them',()=>{
  const md='![a](images/a.png) ![b](./img/b.webp) ![dup](images/a.png) ![ext](https://example.org/x.png) ![up](%2e%2e/secrets.jpg) ![abs](/a.png) ![win](C:/users/a.png)';
  assert.deepEqual(jsonify(wjRelativeImages(md)),['images/a.png','img/b.webp']);
});
