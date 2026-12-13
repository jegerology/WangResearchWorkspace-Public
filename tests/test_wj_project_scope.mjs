import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const app = readFileSync(new URL('../assets/app.js',import.meta.url),'utf8');
const recovery = readFileSync(new URL('../assets/recovery.js',import.meta.url),'utf8');
const range=(source,from,to)=>source.slice(source.indexOf(from),source.indexOf(to,source.indexOf(from)));
const projects=[{id:'p+1',name:'Assay A'},{id:'p2',name:'Assay B'},
  {id:'p3',name:'Archived',_wj_deleted:true}];

test('workspace links keep entry and carry the selected project only to project-aware editors',()=>{
  const f=vm.runInNewContext(range(app,'function projectDeskLink','function recordLink')+'\nprojectDeskLink',
    {URL,location:{origin:'http://127.0.0.1:8'}});
  assert.equal(f('/legacy?entry=x#eln','p+1'),'/legacy?entry=x&project=p%2B1#eln');
  assert.equal(f('/legacy?project=p%2B1#soplib','p2'),'/legacy?project=p2#soplib');
  assert.equal(f('/legacy?project=p2#labcalendar',''),'/legacy#labcalendar');
  assert.equal(f('/legacy#settings','p2'),'/legacy#settings');
  assert.equal(f('https://example.test/legacy#eln','p2'),'https://example.test/legacy#eln');
});

test('project default applies to new editors only and rejects stale or archived scopes',()=>{
  const ctx={URLSearchParams,location:{search:'?project=p%2B1'},data:{tables:{projects}},
    dateToday:()=> '2027-02-03'};
  const f=vm.runInNewContext(range(recovery,'function active(k)','function projectContextNote')+'\neditorDefault',ctx);
  for(const k of ['samples','tasks','records','researchPlans'])
    assert.equal(f(k,'project',null),'p+1');
  assert.equal(f('records','project',{project:'p2'}),'p2');
  assert.equal(f('records','project',{}),'');
  assert.equal(f('records','project',{project:''}),'');
  for(const search of ['','?project=p3','?project=missing','?project='+'z'.repeat(251)]){
    ctx.location.search=search;
    assert.equal(f('records','project',null),'');
  }
  assert.equal(f('researchPlans','end',null),'2027-02-03');
});

test('opening a saved direct link keeps project scope and navigates to the saved record',async()=>{
  const urls=[]; const readingState={records:{}}; let renders=0;
  const ctx={URLSearchParams,view:'records',readingState,render:()=>renders++,
    location:{search:'?entry=r1&project=p%2B1',pathname:'/legacy',hash:'#eln'},
    api:async()=>({rev:5,tables:{records:[{id:'r1',project:'p2'}]}}),
    history:{replaceState:(_,__,url)=>urls.push(url)},message:()=>{}};
  await vm.runInNewContext(range(recovery,'async function load(){','function adopt(')+'\nload()',ctx);
  assert.equal(readingState.records.id,'r1');
  assert.equal(readingState.records.mode,'read');
  assert.deepEqual(urls,['/legacy?project=p%2B1#eln']);
  assert.equal(renders,1);
});
