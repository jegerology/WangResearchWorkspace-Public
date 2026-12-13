// Starts a disposable real Store and authenticated WJ HTTP by default.
// External loopback targets are not accepted.
'use strict';
const assert=require('node:assert/strict');
const {chromium}=require('playwright-core');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawn}=require('node:child_process'),{once}=require('node:events');
const {startOwn}=require('./synthetic_browser_host.cjs');

function smallPdf(){
  // A real three-page PDF with an odd final page; contains no private data.
  const objects=['<< /Type /Catalog /Pages 2 0 R >>','<< /Type /Pages /Count 3 /Kids [3 0 R 4 0 R 5 0 R] >>'];
  for(let page=0;page<3;page++)objects.push('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 500] /Resources << /Font << /F1 6 0 R >> >> /Contents '+(page+7)+' 0 R >>');
  objects.push('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>');
  for(let page=1;page<=3;page++){
    const stream='BT /F1 14 Tf 30 450 Td (Synthetic layout page '+page+') Tj ET\n';
    objects.push('<< /Length '+Buffer.byteLength(stream)+' >>\nstream\n'+stream+'endstream');
  }
  let text='%PDF-1.4\n';const offsets=[];
  for(const object of objects){offsets.push(Buffer.byteLength(text));text+=offsets.length+' 0 obj\n'+object+'\nendobj\n';}
  const xref=Buffer.byteLength(text);
  text+='xref\n0 '+(offsets.length+1)+'\n0000000000 65535 f \n'+offsets.map(n=>String(n).padStart(10,'0')+' 00000 n \n').join('');
  return Buffer.from(text+'trailer\n<< /Size '+(offsets.length+1)+' /Root 1 0 R >>\nstartxref\n'+xref+'\n%%EOF\n');
}

(async()=>{
  const host=await startOwn();
  let browser;
  try{
    const address=new URL(host.url);
    assert.equal(address.protocol,'http:');
    assert.ok(['127.0.0.1','localhost','[::1]'].includes(address.hostname),'test must use a loopback workspace');
    browser=await chromium.launch({
      ...(process.env.CHROMIUM_PATH&&{executablePath:process.env.CHROMIUM_PATH}),
      args:['--no-sandbox'],
    });
    const page=await browser.newPage({viewport:{width:1550,height:900}});
    await page.goto(address.href);
    const shell=page.locator('#wjPanels');
    await shell.waitFor();
    await page.waitForFunction(()=>document.getElementById('wjPanels')?.dataset.wjLayout==='ready');
    const nav=page.locator('#toggleNav'), grip=page.locator('[data-wj-split=left]');
    const leftWidth=()=>grip.getAttribute('aria-valuenow').then(Number);
    const width=await leftWidth();
    let box=await grip.boundingBox();assert.ok(box);
    await page.mouse.move(box.x+box.width/2,box.y+30);
    await page.mouse.down();await page.mouse.move(box.x+box.width/2+46,box.y+30,{steps:6});await page.mouse.up();
    assert.ok(await leftWidth()>=width+40,'drag must change usable left width');
    const dragged=await leftWidth();
    await page.reload();
    await page.waitForFunction(w=>Number(document.querySelector('[data-wj-split=left]')?.getAttribute('aria-valuenow'))===w,dragged);
    await grip.dblclick();assert.equal(await leftWidth(),238,'splitter double-click resets width');
    await grip.focus();await page.keyboard.press('ArrowRight');assert.equal(await leftWidth(),250,'keyboard resize');
    const focus=page.getByRole('button',{name:'专注模式'});
    await focus.click();assert.equal(await nav.getAttribute('aria-expanded'),'false');
    await focus.click();assert.equal(await nav.getAttribute('aria-expanded'),'true');
    const display=page.getByRole('button',{name:'显示与阅读设置'});
    await display.click();
    const pref=page.locator('#wjUiPrefs');
    await pref.getByLabel('全局字体').selectOption('serif');
    await pref.getByLabel('全局字号').selectOption('extra_large');
    await pref.getByLabel('界面缩放（%）数值').fill('125');
    await pref.getByRole('button',{name:'保存',exact:true}).click();
    await page.waitForFunction(()=>document.documentElement.dataset.wjZoom==='125');
    assert.equal(await page.locator('html').getAttribute('data-wj-font-family'),'serif');
    assert.equal(await page.locator('html').getAttribute('data-wj-text-size'),'extra_large');
    await page.reload();
    await page.waitForFunction(()=>document.documentElement.dataset.wjZoom==='125');
    assert.equal(await page.locator('html').getAttribute('data-wj-font-family'),'serif');
    assert.equal(Math.round(await page.locator('body').evaluate(n=>Number(getComputedStyle(n).zoom)*100)),125);
    await page.setViewportSize({width:390,height:844});
    await page.waitForFunction(()=>document.getElementById('wjPanels').dataset.wjNarrow==='true');
    assert.equal(await nav.getAttribute('aria-expanded'),'false','desktop nav does not obscure initial narrow view');
    await nav.click();
    await page.locator('#workspaceNav [data-view=knowledge]').click();
    assert.equal(await nav.getAttribute('aria-expanded'),'false','choosing a narrow nav entry dismisses the panel');
    await page.waitForFunction(()=>document.getElementById('bread').textContent.includes('专业知识'));
    const headerFit=await page.locator('.header-actions').evaluate(n=>n.scrollWidth<=n.clientWidth+1);
    assert.equal(headerFit,true,'header buttons wrap rather than overflow with zoom and large text');
    await page.setViewportSize({width:1550,height:900});
    await page.waitForFunction(()=>document.getElementById('wjPanels').dataset.wjNarrow==='false');
    assert.equal(await nav.getAttribute('aria-expanded'),'true','narrow navigation must not overwrite the desktop panel state');
    await display.click();
    await pref.getByRole('button',{name:'恢复默认值'}).click();
    await pref.getByRole('button',{name:'保存',exact:true}).click();
    await page.waitForFunction(()=>document.documentElement.dataset.wjZoom==='100');
    await page.setViewportSize({width:390,height:844});
    await page.waitForFunction(()=>document.getElementById('wjPanels').dataset.wjNarrow==='true');
    if(await nav.getAttribute('aria-expanded')==='false')await nav.click();
    await page.keyboard.press('Escape');
    assert.equal(await nav.getAttribute('aria-expanded'),'false','narrow Escape must collapse navigation');
    assert.equal(await page.evaluate(()=>document.activeElement.id),'toggleNav','focus returns to nav toggle');
    await page.locator('#newNote').click();
    const body=page.locator('#editForm textarea[name=body]');
    await body.fill('Synthetic draft survives window resize');
    await body.evaluate(n=>{window.wjTestEditor=n;n.focus();n.setSelectionRange(5,8);});
    for(const width of [780,1200,1550,390]){
      await page.setViewportSize({width,height:900});
      await page.waitForFunction(narrow=>document.getElementById('wjPanels').dataset.wjNarrow===String(narrow),width<1020);
      assert.deepEqual(await body.evaluate(n=>[window.wjTestEditor===n,n.selectionStart,n.selectionEnd,n.value]),
        [true,5,8,'Synthetic draft survives window resize']);
    }
    await page.setViewportSize({width:1550,height:900});
    await page.goto(new URL('/literature',address).href);
    await page.getByText('添加本地 PDF',{exact:true}).click();
    await page.locator('#library input[type=file]').setInputFiles({name:'synthetic-layout.pdf',mimeType:'application/pdf',buffer:smallPdf()});
    await page.locator('#library').getByRole('button',{name:'导入并打开'}).click();
    await page.getByRole('combobox',{name:'PDF 阅读模式'}).selectOption('double');
    await page.waitForFunction(()=>Array.from(document.querySelectorAll('.pdf-spread img')).length===2&&Array.from(document.querySelectorAll('.pdf-spread img')).every(n=>n.complete&&n.naturalWidth>0));
    const images=page.locator('.pdf-spread img');
    const imageWidth=()=>images.first().evaluate(n=>n.getBoundingClientRect().width);
    const initial=await imageWidth();
    await images.first().evaluate(n=>window.wjTestPdf=n);
    const zoom=page.locator('input[type=range][aria-label="PDF 页面缩放"]');
    await zoom.evaluate(n=>{n.value='200';n.dispatchEvent(new Event('input',{bubbles:true}));});
    const doubled=await imageWidth();
    assert.ok(doubled>initial*1.95,'200% must expand the actual displayed page');
    assert.equal(await images.first().evaluate(n=>window.wjTestPdf===n),true,'zoom must preserve PDF page nodes');
    assert.ok(await page.locator('.pdf-spread').evaluate(n=>n.scrollWidth>n.clientWidth),'wide scaled content must scroll');
    await page.getByRole('button',{name:'适合宽度'}).click();
    assert.ok(Math.abs(await imageWidth()-initial)<2,'fit to width restores display width');
    assert.equal(await page.locator('.pdf-spread').evaluate(n=>n.scrollWidth-n.clientWidth),0);
    const fitted=await imageWidth();
    await zoom.evaluate(n=>{n.value='50';n.dispatchEvent(new Event('input',{bubbles:true}));});
    assert.ok(Math.abs(await imageWidth()-initial*.5)<2,'50% must shrink the actual page tracks');
    await page.getByRole('button',{name:'适合宽度'}).click();
    console.log('PDF double spread page widths (CSS px): 100% '+initial+', 200% '+doubled+', fit '+fitted);
    await page.getByRole('button',{name:'下一组'}).click();
    await page.waitForFunction(()=>document.querySelectorAll('.pdf-spread img').length===1&&document.querySelector('.pdf-spread img')?.alt==='PDF 原版第 3 页');
    console.log('PASS real WJ: display preferences, pointer/keyboard layout, focus/Escape, editor DOM/caret, PDF zoom/fit/odd page');
  }finally{await browser?.close();await host?.clean();}
})().catch(error=>{console.error(error);process.exitCode=1;});
