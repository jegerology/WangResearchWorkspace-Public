import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const source=readFileSync(new URL('../assets/literature.js',import.meta.url),'utf8');
const start=source.indexOf('function readerPanelWidths(');
const end=source.indexOf('\n(()=>{',start);
const f=vm.runInNewContext(source.slice(start,end)+'\nreaderPanelWidths');
test('independent left and right collapse',()=>{
  assert.equal(f(1200,260,300,false,true).left,0);
  assert.equal(f(1200,260,300,true,false).right,0);
  assert.equal(f(1200,260,300,true,true).left,260);
});
test('width clamp preserves center budget and minimum panel sizes',()=>{
  const r=f(1100,600,600,true,true);
  assert.equal(r.stacked,false);
  assert.ok(r.left>=180&&r.right>=180);
  assert.ok(r.left+r.right+24+400<=1100);
  assert.equal(f(2000,999,999,true,true).left,600);
});
test('stack on insufficient width rather than hiding content',()=>{
  assert.equal(f(650,260,300,true,true).stacked,true);
  assert.equal(f(650,260,300,false,false).stacked,false);
});
