import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const js=readFileSync(new URL('../assets/app.js',import.meta.url),'utf8');
const snippet=js.slice(js.indexOf('function noteAttachmentElement'),js.indexOf('async function exportNoteWord'));
function element(tag){return {tag,children:[],listeners:{},isConnected:true,append(...xs){this.children.push(...xs);},
  setAttribute(k,v){this[k]=v;},addEventListener(k,fn){this.listeners[k]=fn;}};}
function setup(response){
  const calls=[];
  const source=vm.runInNewContext(snippet+'\ninlineNotePdf',{
    document:{createElement:element},enc:encodeURIComponent,api:async path=>{calls.push(path);return response;}
  });
  return {source,calls};
}
test('preview uses local renderer and note page; pager and reader links stay in sync',async()=>{
  const {source,calls}=setup({article:{id:'L-demo',pages:3}}), panel=element('details');
  await source(panel,{id:'f',name:'Sample.pdf'},2,'/api/file/f');
  assert.deepEqual(calls,['/api/lit/source-for-file?file_id=f']);
  const [status,orig,controls,img]=panel.children,[prev,next,reader]=controls.children;
  assert.equal(orig.href,'/api/file/f?download=1');
  assert.equal(img.src,'/api/lit/page-image?id=L-demo&page=2&width=1000');
  next.onclick(); assert.equal(next.disabled,true); assert.equal(reader.href,'/literature?id=L-demo&page=3');
  prev.onclick(); prev.onclick(); assert.equal(prev.disabled,true);
  img.listeners.error(); assert.equal(img.hidden,true); assert.match(status.textContent,/下载原件/);
});
test('unregistered files retain direct download and do not generate a page image',async()=>{
  const {source}=setup({article:null}), panel=element('details');
  await source(panel,{id:'f',name:'Sample.pdf'},2,'/api/file/f');
  assert.deepEqual(panel.children.map(x=>x.tag),['p','a','a']);
  assert.match(panel.children[0].textContent,/无需再次上传/);
});
