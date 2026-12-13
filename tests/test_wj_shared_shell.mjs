import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const data=f=>readFileSync(new URL('../assets/'+f,import.meta.url),'utf8');
const js=data('ui-preferences.js'), block=js.slice(js.indexOf('function wjShellGeometry'));
const calc=vm.runInNewContext(block.slice(0,block.indexOf('(() => {'))+'\n({wjShellGeometry,wjSettingsEntries,wjSettingsMatches})');
test('narrow stack and stable wide center under assorted width, zoom and dock preferences',()=>{
  for(const window of [390, 820, 1100, 1366, 1920, 2560])
    for(const scale of [.5,.8,1,1.25,1.5,2])
      for(const left of [160,238,420]) for(const right of [160,240,420])
        for(const l of [false,true]) for(const r of [false,true]){
          const width=window/scale,g=calc.wjShellGeometry(width,left,right,l,r);
          if(g.narrow){assert.equal(g.left+g.right,0);continue;}
          assert.ok(width-g.left-g.right-20>=510);
          assert.equal(g.left>0,l);assert.equal(g.right>0,r);
          for(const w of [g.left,g.right])assert.ok(w===0||(w>=160&&w<=420));
        }
});
test('eight stable settings groups are searchable and unreleased items have no install link',()=>{
  const rows=calc.wjSettingsEntries();
  assert.equal(new Set(rows.map(x=>x[0])).size,8);
  assert.equal(calc.wjSettingsMatches(rows,'  Zotero   只读 ')[0][0],'connections');
  assert.equal(calc.wjSettingsMatches(rows,'字体')[0][4],'display');
  assert.equal(rows.find(x=>x[0]==='components')[4],'');
  assert.equal(calc.wjSettingsMatches(rows,'xxmissing').length,0);
});
function element(attrs={}){
 const b={...attrs,children:[],a:{},dataset:{},style:{setProperty(){}},events:{},hidden:false,
  append(...els){this.children.push(...els);},
  setAttribute(k,v){this.a[k]=String(v);},getAttribute(k){return this.a[k];},
  addEventListener(k,v){this.events[k]=v;},contains(){return false;},focus(){},setPointerCapture(){},
  showModal(){this.open=true;},close(){this.open=false;}};
 return b;
}
test('collapse, focus, key and double-click resize do not replace the editor',()=>{
 const editor={value:'unsaved synthetic text'};
 const l=element({id:'l'}),r=element({id:'r'}),ls=element(),rs=element(),toolbar=element(),body=element();
 const nodes={'[data-wj-panel="left"]':l,'[data-wj-panel="right"]':r,'[data-wj-split="left"]':ls,'[data-wj-split="right"]':rs};
 const root=element({clientWidth:1440,classList:{contains:()=>false},querySelector:s=>nodes[s],getBoundingClientRect:()=>({width:1440})});
 root.editor=editor;
 const doc={body,getElementById:id=>id==='wjPanels'?root:null,querySelector:s=>s==='[data-wj-panel-tools]'?toolbar:null,createElement:()=>element(),addEventListener(){}};
 vm.runInNewContext(block,{document:doc,matchMedia:()=>({matches:false}),ResizeObserver:class{observe(){}},sessionStorage:{getItem:()=>null,setItem(){}},URLSearchParams,location:{search:''}});
 const [left,right,focus]=toolbar.children[0].children;
 left.events.click();assert.equal(l.hidden,true);assert.equal(r.hidden,false);
 left.events.click();ls.onkeydown({key:'ArrowRight',preventDefault(){}});
 assert.equal(ls.getAttribute('aria-valuenow'),'250');
 ls.ondblclick();assert.equal(ls.getAttribute('aria-valuenow'),'238');
 // PointerEvent reports primary identity in Chromium. A secondary touch must not hijack resizing.
 rs.onpointerdown({button:0,isPrimary:false,pointerId:2,clientX:100,preventDefault(){}});
 rs.onpointermove({pointerId:2,clientX:60});rs.onlostpointercapture({pointerId:2});
 assert.equal(rs.getAttribute('aria-valuenow'),'240');
 rs.onpointerdown({button:0,isPrimary:true,pointerId:1,clientX:100,preventDefault(){}});
 rs.onpointermove({pointerId:1,clientX:80});rs.onlostpointercapture({pointerId:1});
 assert.equal(rs.getAttribute('aria-valuenow'),'260');
 focus.events.click();assert.equal(l.hidden,true);assert.equal(r.hidden,true);
 focus.events.click();assert.equal(l.hidden,false);assert.equal(r.hidden,false);
 assert.equal(root.editor,editor);assert.equal(editor.value,'unsaved synthetic text');
 for(const f of ['index.html','recovery.html'])assert.match(data(f),/data-wj-center/);
});
