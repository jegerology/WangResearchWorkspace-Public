// Optional browser regression. All fixtures are generated in a temporary local workspace.
'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const {spawn,execFileSync}=require('node:child_process');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const {createHash}=require('node:crypto');
const os=require('node:os');
const path=require('node:path');

const fixture=String.raw`
import hashlib,io,json,struct,sys,zipfile,zlib
from pathlib import Path
root=Path(sys.argv[1])
def chunk(t,b): return struct.pack('>I',len(b))+t+b+struct.pack('>I',zlib.crc32(t+b))
def pixel(rgb,height=1):
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',1,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+rgb)*height))+chunk(b'IEND',b'')
src=io.BytesIO()
with zipfile.ZipFile(src,'w') as z:
    z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Synthetic lesson</w:t></w:r></w:p></w:body></w:document>')
body='# 合成正文\n\n![实验示意](images/a.png)\n\n<img src="https://invalid.example/raw.png">\n'
files={'source.docx':src.getvalue(),'lesson.md':body.encode(),'images/a.png':pixel(b'\xf0\x00\x00'),'images/unreferenced.png':pixel(b'\x00\xf0\x00')}
for name,damaged in [('lesson.zip',False),('mismatch.zip',True)]:
    h={k:hashlib.sha256(v).hexdigest() for k,v in files.items()}
    if damaged:h['lesson.md']='0'*64
    with zipfile.ZipFile(root/name,'w',zipfile.ZIP_DEFLATED) as z:
        for k,v in files.items():z.writestr(k,v)
        z.writestr('manifest.json',json.dumps({'type':'wj-learning-staging-bundle','native_wj_backup':False,'title':'合成资料包','category':'合成分类','source_sha256':h['source.docx'],'files':h}))
partial={'source.docx':src.getvalue(),'too-large.txt':b'a'*8192,
         'lesson.md':b'![test](images/tall.png)',
         'images/tall.png':pixel(b'\x00\x00\xf0',17000)}
h={k:hashlib.sha256(v).hexdigest() for k,v in partial.items()}
with zipfile.ZipFile(root/'partial.zip','w',zipfile.ZIP_DEFLATED) as z:
    for k,v in partial.items():z.writestr(k,v)
    z.writestr('manifest.json',json.dumps({'type':'wj-learning-staging-bundle','native_wj_backup':False,'title':'合成恢复资料包','category':'合成分类','source_sha256':h['source.docx'],'files':h}))

`;

(async()=>{
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'wj-bundle-ui-'));
  const python=process.env.PYTHON||'python';
  execFileSync(python,['-c',fixture,dir]);
  const app=spawn(python,['app.py','--no-browser','--data-dir',path.join(dir,'workspace')],
    {cwd:path.resolve(__dirname,'..'),env:{...process.env,LOCALAPPDATA:path.join(dir,'config'),XDG_CONFIG_HOME:path.join(dir,'config'),PYTHONDONTWRITEBYTECODE:'1'}});
  let browser;
  try{
    const launch=await new Promise((resolve,reject)=>{
      let out='';const timer=setTimeout(()=>reject(Error('local app launch timed out')),15000);
      app.stdout.on('data',x=>{out+=x;const url=out.match(/http:\/\/127\.0\.0\.1:\d+\/_launch\/[\w-]+/);if(url){clearTimeout(timer);resolve(url[0]);}});
      app.stderr.on('data',x=>process.stderr.write(x));
      app.once('error',e=>{clearTimeout(timer);reject(e);});
      app.once('exit',code=>{clearTimeout(timer);reject(Error('local app exited '+code));});
    });
    const base=new URL(launch).origin;
    browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,headless:true});
    const page=await browser.newPage({viewport:{width:1420,height:1000}});
    page.setDefaultTimeout(10000);
    const unauthorized=[],errors=[];
    page.on('pageerror',e=>errors.push(String(e)));
    await page.route('**/*',route=>{
      if(route.request().url().startsWith(base+'/'))return route.continue();
      unauthorized.push(route.request().url());
      return route.abort();
    });
    assert.equal((await page.goto(launch)).status(),200);
    const get=async segment=>{
      const r=await page.request.get(base+segment);assert(r.ok(),await r.text());return r.json();
    };
    const before=await get('/api/files');
    await page.locator('#workspaceNav [data-view=knowledge]').click();
    const open=()=>page.getByRole('button',{name:'导入图文资料包',exact:true}).click();
    const preview=async name=>{
      await page.getByLabel('资料包',{exact:true}).setInputFiles(path.join(dir,name));
      await page.getByRole('button',{name:'预检资料包',exact:true}).click();
    };
    await open();
    await preview('mismatch.zip');
    await page.getByText(/SHA-256 校验失败/).waitFor();
    assert(await page.locator('#wjBundleCommit').isDisabled());
    assert.deepEqual(await get('/api/files'),before);
    await preview('lesson.zip');
    await page.getByText('预检通过；尚未登记原件。',{exact:true}).waitFor();
    assert.deepEqual(await get('/api/files'),before);
    await Promise.all([page.waitForResponse(r=>r.url()===base+'/api/learning-bundle'&&r.request().headers()['x-wj-learning']==='import'),
      page.locator('#wjBundleCommit').click()]);
    await page.getByRole('heading',{name:'合成资料包',exact:true}).waitFor();
    await page.waitForFunction(()=>{const img=document.querySelector('#wjBundleBody img');return img?.complete&&img.naturalWidth===1;});
    const catalog=await get('/api/files');
    assert.equal(catalog.length,before.length+5,'original ZIP + DOCX + MD + two images, including unreferenced');
    assert.equal(await page.locator('#wjBundleBody img').count(),1);
    await page.getByText('合成分类 / 专业知识', {exact:false}).first().waitFor();
    const noteId=(await get('/api/notes?q='+encodeURIComponent('合成资料包'))).find(x=>x.title==='合成资料包').id;
    const recorded=await get('/api/learning-bundle?id='+noteId);
    assert.deepEqual(Object.keys(recorded.bundle.files).sort(),['bundle.zip','images/a.png','images/unreferenced.png','lesson.md','source.docx']);
    const snapshot=async()=>{
      const [response]=await Promise.all([
        page.waitForResponse(r=>r.url()===base+'/api/note/files'&&r.request().method()==='POST'),
        page.getByRole('button',{name:'生成本地笔记目录',exact:true}).click()
      ]);
      assert(response.ok(),await response.text());
      const record=await response.json();
      assert.equal(record.canonical,false);
      assert.equal(record.review_required,true);
      const target=path.resolve(dir,'workspace',record.note);
      assert(target.startsWith(path.resolve(dir,'workspace','exports','workspace-view')+path.sep));
      const data=await fs.readFile(target);
      const manifest=JSON.parse(await fs.readFile(path.resolve(dir,'workspace',record.manifest),'utf8'));
      for(const [relative,sha] of Object.entries(manifest.files)){
        const member=await fs.readFile(path.resolve(path.dirname(target),relative));
        assert.equal(createHash('sha256').update(member).digest('hex'),sha);
      }
      return {record,target,data,manifest};
    };
    const old=await snapshot();
    assert.equal(old.record.state,'created');
    const imageDigest=recorded.bundle.files['images/a.png'].sha256;
    const pngRelative='attachments/'+imageDigest+'.png';
    const prior=old.data.toString('utf8');
    assert(prior.includes('![实验示意]('+pngRelative+')'));
    assert.equal(old.manifest.files[pngRelative],imageDigest);
    assert.equal((await snapshot()).record.state,'unchanged');
    const note=await get('/api/note?id='+noteId);
    // An ordinary user edit flows through draft machinery and produces a new
    // readable snapshot without changing the prior revision or original.
    await page.getByRole('button',{name:'编辑',exact:true}).click();
    const editor=page.locator('#editForm textarea[name=body]');
    await editor.fill(note.body+'\n用户合成编辑\n');
    page.once('dialog',async dialog=>{assert.match(dialog.message(),/发布为正式知识版本/);await dialog.accept();});
    const [automatic]=await Promise.all([
      page.waitForResponse(r=>r.url()===base+'/api/note/files'&&r.request().method()==='POST'),
      page.getByRole('button',{name:'保存新版本',exact:true}).click()
    ]);
    assert(automatic.ok(),await automatic.text());
    await page.getByText('用户合成编辑',{exact:true}).waitFor();
    const after=await snapshot();
    assert.notEqual(after.target,old.target);
    assert(after.data.toString('utf8').includes('用户合成编辑'));
    assert(after.data.toString('utf8').includes(pngRelative));
    assert.deepEqual(await fs.readFile(old.target),old.data);
    const editable=await get('/api/note?id='+noteId);
    const change=await page.request.post(base+'/api/note',{headers:{Origin:base},data:{...editable,body:editable.body+'\n![外链](https://invalid.example/remote.png)\n',attachments:editable.attachments.filter(id=>id!==recorded.bundle.files['images/a.png'].id)}});
    assert(change.ok(),await change.text());
    await page.getByRole('button',{name:'返回列表',exact:true}).click();
    await open();await preview('lesson.zip');
    await page.getByText('预检通过；尚未登记原件。',{exact:true}).waitFor();
    await page.locator('#wjBundleCommit').click();
    await page.getByText('已打开此前导入的笔记；未覆盖编辑。',{exact:true}).waitFor();
    await page.getByText('用户合成编辑',{exact:true}).waitFor();
    await page.getByText('图片未显示：缺少可用的本地映射。',{exact:true}).first().waitFor();
    assert.equal(await page.locator('#wjBundleBody img').count(),0);
    const detached=await snapshot();
    assert.notEqual(detached.target,after.target);
    assert(!Object.hasOwn(detached.manifest.files,pngRelative));
    assert(!detached.data.toString('utf8').includes(pngRelative));
    assert.deepEqual(await fs.readFile(old.target),old.data);
    assert.deepEqual(await get('/api/files'),catalog);
    const setLimit=async max_file_bytes=>{
      const {revision}=await get('/api/archive-policy');
      const r=await page.request.post(base+'/api/archive-policy',{headers:{Origin:base},data:{expected_revision:revision,max_file_bytes}});
      assert(r.ok(),await r.text());
    };
    // Constrain a manifest-listed original, while its compressed ZIP can be staged.
    assert((await fs.stat(path.join(dir,'partial.zip'))).size<4096);
    await setLimit(4096);
    await page.getByRole('button',{name:'返回列表',exact:true}).click();
    await open();await preview('partial.zip');
    await page.getByText('预检通过；尚未登记原件。',{exact:true}).waitFor();
    await page.locator('#wjBundleCommit').click();
    await page.getByText(/导入未完成。已登记原件不会删除/).waitFor();
    await page.getByRole('link',{name:'bundle.zip',exact:true}).waitFor();
    assert.equal((await get('/api/notes?q='+encodeURIComponent('合成恢复资料包'))).length,0);
    assert.equal((await get('/api/files')).length,catalog.length+1,'partial ZIP is preserved; repeated DOCX reused');
    await setLimit(512*1024*1024);
    const imageRequests=[];
    page.on('request',r=>{if(r.url().startsWith(base+'/api/file/'))imageRequests.push(r);});
    await page.locator('#wjBundleCommit').click();
    await page.getByRole('heading',{name:'合成恢复资料包',exact:true}).waitFor();
    const oversized=page.locator('#wjBundleBody').getByRole('link',{name:'下载原件'});
    await oversized.waitFor();
    const imageURL=(await oversized.getAttribute('href')).split('?')[0];
    const tallRequests=imageRequests.filter(r=>new URL(r.url()).pathname===imageURL);
    assert.equal(tallRequests.length,1,'only a header probe for the oversized dimensions');
    assert.match(tallRequests[0].headers().range,/^bytes=/);
    assert.equal(await page.locator('#wjBundleBody img').count(),0);
    assert.deepEqual(unauthorized,[]);
    assert.deepEqual(errors,[]);
    console.log('WJ learning bundle Chromium + real local Store/HTTP: pass');
  }finally{
    await browser?.close();
    if(app.exitCode===null&&app.signalCode===null){
      const exited=new Promise(resolve=>app.once('exit',resolve));
      app.kill();
      await exited;
    }
    await fs.rm(dir,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
