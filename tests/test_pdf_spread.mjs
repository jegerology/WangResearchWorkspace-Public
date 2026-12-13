import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const s=readFileSync(new URL('../assets/literature.js',import.meta.url),'utf8');
const f=vm.runInNewContext(s.slice(s.indexOf('function pdfSpreadPages('),s.indexOf('let pdfViewMode='))+'\npdfSpreadPages');
const pages=(...x)=>Array.from(f(...x));
test('single, double, adaptive and final physical page',()=>{
  assert.deepEqual(pages(1,5,'single',1200),[1]);
  assert.deepEqual(pages(1,5,'double',400),[1,2]);
  assert.deepEqual(pages(3,5,'auto',819),[3]);
  assert.deepEqual(pages(3,5,'auto',820),[3,4]);
  assert.deepEqual(pages(5,5,'double',1200),[5]);
});
