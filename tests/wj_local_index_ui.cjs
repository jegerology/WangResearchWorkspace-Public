'use strict';
// Real local Store and authenticated browser; no caller-supplied data.
const assert=require('node:assert/strict');
const {chromium}=require('playwright-core');
const {startOwn}=require('./synthetic_browser_host.cjs');
(async()=>{
 const host=await startOwn();let browser;
 try{
  const base=new URL(host.url).origin;
  browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:['--no-sandbox']});
  const page=await browser.newPage({viewport:{width:1440,height:960}});
  page.setDefaultTimeout(15000);
  const errors=[],outbound=[];
  page.on('pageerror',e=>errors.push(String(e)));
  await page.route('**/*',route=>{
    if(route.request().url().startsWith(base+'/'))return route.continue();
    outbound.push(route.request().url());return route.abort();
  });
  await page.goto(host.url);
  await page.locator('#wjPanels').waitFor();
  const seed=async(name,raw)=>page.evaluate(async([name,raw])=>{
    const r=await fetch('/api/upload?name='+encodeURIComponent(name),{
      method:'POST',headers:{'Content-Type':'application/octet-stream'},body:Uint8Array.from(raw)});
    if(!r.ok)throw Error('Synthetic original admission failed');return r.json();
  },[name,Array.from(raw)]);
  const file=await seed('fixture.json',Buffer.from('{"marker":"synthetic searchable clock"}'));
  await seed('unreadable.json',Buffer.from([255,254]));
  await page.locator('#workspaceNav [data-view=settings]').click();
  const coverage=page.locator('#wjIndexCoverage');
  await coverage.getByText(/原件 2.*有提取文字 0.*待处理 2.*仅原件 0/).waitFor();
  page.once('dialog',d=>d.dismiss());
  await page.locator('#wjIndexResume').click();
  assert.equal((await (await page.request.get(base+'/api/local-index')).json()).pending,2);
  page.once('dialog',d=>d.accept());
  await page.locator('#wjIndexResume').click();
  await coverage.getByText(/原件 2.*有提取文字 1.*待处理 0.*仅原件 1/).waitFor();
  await page.locator('#wjIndexResult').getByText(/新增提取 1 项/).waitFor();
  const hits=await (await page.request.get(base+'/api/files?q=searchable%20clock')).json();
  assert.ok(hits.some(x=>x.id===file.id));
  const original=await page.request.get(base+'/api/file/'+file.id+'?download=1');
  assert.equal((await original.body()).toString(),'{"marker":"synthetic searchable clock"}');
  await page.reload();
  await page.locator('#workspaceNav [data-view=settings]').click();
  await coverage.getByText(/待处理 0.*仅原件 1/).waitFor();
  assert.equal(await page.locator('#wjIndexResume').isDisabled(),true);
  page.once('dialog',d=>d.accept());
  await page.locator('#wjIndexRetry').click();
  await page.locator('#wjIndexResult').getByText(/新增提取 0 项/).waitFor();
  assert.deepEqual(errors,[]);assert.deepEqual(outbound,[]);
  console.log('PASS real Chromium: consent, local index, original, retrieval, persisted state and retry');
 }finally{try{await browser?.close();}finally{await host.clean();}}
})().catch(e=>{console.error(e);process.exitCode=1;});
