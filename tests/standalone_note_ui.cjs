// Authenticated true workspace routes. Only intentional policy outages and optional asset loss are injected.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {once} = require('node:events');

async function main() {
  const source = path.resolve(__dirname, '..');
  assert(!await fs.lstat(path.join(source, 'Library')).catch(e => {
    if (e.code !== 'ENOENT') throw e;
  }), 'use a clean checkout without Library');
  const home = await fs.mkdtemp(path.join(os.tmpdir(), 'wj-note-'));
  const failures = [];
  let app, browser, page, origin;
  async function stop() {
    if (page) await page.close();
    if (app && app.exitCode === null && app.signalCode === null) {
      const exited = once(app, 'exit');
      app.kill('SIGKILL');
      await exited;
    }
  }
  async function boot() {
    app = spawn(process.env.PYTHON || 'python', ['app.py', '--no-browser', '--data-dir', path.join(home, '合成 笔记')], {
      cwd: source, env: {...process.env, LOCALAPPDATA:home, APPDATA:home, HOME:home, USERPROFILE:home}
    });
    app.stderr.pipe(process.stderr);
    const launch = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(Error('app startup timeout')), 15000);
      let buffer = '';
      app.stdout.on('data', bytes => {
        buffer += bytes;
        const match = buffer.match(/http:\/\/127\.0\.0\.1:\d+\/_launch\/[\w-]+/);
        if (match) { clearTimeout(timer); resolve(match[0]); }
      });
      app.once('exit', () => { clearTimeout(timer); reject(Error('app stopped')); });
    });
    origin = new URL(launch).origin;
    page = await browser.newPage();
    page.setDefaultTimeout(8000);
    page.on('pageerror', e => failures.push(e.message));
    page.on('dialog', dialog => dialog.accept());
    await page.route('**/*', route => {
      if (route.request().url().startsWith(origin + '/')) return route.continue();
      failures.push('attempted non-loopback request');
      return route.abort();
    });
    for (const ext of ['css', 'js']) {
      const res = await page.request.get(origin + '/wj-attachment-input.' + ext);
      assert.equal(res.status(), 403);
    }
    assert.equal((await page.goto(launch)).status(), 200);
    for (const ext of ['css', 'js']) {
      const name = 'wj-attachment-input.' + ext;
      const res = await page.request.get(origin + '/' + name);
      assert.equal(res.status(), 200);
      assert.deepEqual(await res.body(), await fs.readFile(path.join(source, 'assets', name)));
    }
  }
  async function read(url) {
    const response = await page.request.get(origin + url);
    assert.equal(response.status(), 200, url);
    return response.json();
  }
  const text = {name:'原件.txt', mimeType:'text/plain', buffer:Buffer.from('data')};
  const component = () => page.locator('#editForm .wj-attachment-input');
  async function picker() {
    await component().locator('input:not(:disabled)').waitFor({state:'attached'});
    assert.equal(await component().getByRole('button', {name:'选择附件'}).isEnabled(), true);
    return component().locator('input');
  }
  const draft = () => page.locator('#editForm');
  const field = name => draft().locator('[name=' + name + ']');
  try {
    browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
    await boot();
    await page.locator('#newNote').click();
    await field('title').fill('附件恢复测试');
    await field('body').fill('保存后中断');
    await (await picker()).setInputFiles(text);
    await component().getByText('原件.txt').waitFor();
    assert.equal((await read('/api/files')).length, 0);
    await page.locator('#noteImport').click();
    await page.getByText('原件登记及草稿引用已确认，尚未发布笔记').waitFor();
    const [file] = await read('/api/files');
    const [record] = (await read('/api/note-drafts')).items;
    const url = '/api/note-drafts?entry=' + record.entry;
    const before = (await read(url)).draft;
    assert.deepEqual(before.values.attachments, [file.id]);
    assert.equal((await read('/api/notes')).length, 0);
    await stop();
    await boot();
    assert.deepEqual((await read(url)).draft, before);
    await page.locator('#wjDrafts').click();
    await page.getByRole('button', {name:'恢复编辑'}).click();
    assert.equal(await field('body').inputValue(), '保存后中断');
    assert.equal(await field('attachments').inputValue(), file.id);
    await field('body').fill('恢复后发布');
    await draft().getByRole('button', {name:'保存新版本'}).click();
    await draft().waitFor({state:'hidden'});
    await page.reload();
    const note = await read('/api/note?id=' + record.entry);
    assert.equal(note.body, '恢复后发布');
    assert.deepEqual(note.attachments, [file.id]);
    assert.equal((await read(url)).draft, null);
    const downloaded = await page.request.get(origin + '/api/file/' + file.id);
    assert.deepEqual(await downloaded.body(), text.buffer);
    assert.deepEqual(failures, []);
    console.log('PASS authenticated JS/CSS and original, draft recovery across SIGKILL, finalize, reload and exact bytes');

    // The host must load the active workspace limit before presenting the attachment control.
    const result = await page.evaluate(async () => {
      const res = await fetch('/api/archive-policy', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({expected_revision:0,max_file_bytes:3})});
      return res.json();
    });
    assert.equal(result.max_file_bytes, 3);
    await page.reload();
    await page.locator('#newNote').click();
    await (await picker()).setInputFiles({...text, name:'over.txt'});
    const summary = await component().innerText();
    console.log('Persisted max_file_bytes=3; selected 4 bytes:', summary);
    assert.equal((await read('/api/files')).length, 1);
    assert.deepEqual(failures, []);
    assert.equal(await component().locator('li').count(), 0, 'Host must enforce persisted archive policy before staging');
    assert.match(summary, /超过当前原件容量设置/);
    await draft().getByRole('button', {name:'保留草稿并关闭'}).click();
    await draft().waitFor({state:'hidden'});

    // The integrated host must fail closed before mounting either intake path.
    // Drop/paste can bypass a hidden picker, so drive events into the disabled host
    // and verify that nothing reaches the real original catalog.
    const priorCatalog = await read('/api/files');
    await page.route('**/api/archive-policy', route => route.abort(), {times:1});
    await page.locator('#newNote').click();
    const host = draft().locator('[data-wj-local-attachments]');
    const nativePicker = draft().locator('#noteUpload');
    const register = draft().locator('#noteImport');
    await host.getByRole('status').filter({hasText:'未取得有效的原件策略'}).waitFor();
    assert.equal(await component().count(), 0, 'do not mount on an unverified policy');
    assert.equal(await nativePicker.isDisabled(), true);
    assert.equal(await register.isDisabled(), true);
    const intake = host.locator('fieldset');
    assert.equal(await intake.evaluate(element => element.disabled), true);
    await intake.evaluate(el => {
      const transfer = new DataTransfer();
      transfer.items.add(new File(['a'], 'blocked.txt'));
      el.dispatchEvent(new DragEvent('drop', {bubbles:true,dataTransfer:transfer}));
      el.dispatchEvent(new ClipboardEvent('paste', {bubbles:true,clipboardData:transfer}));
    });
    assert.equal(await component().count(), 0);
    assert.deepEqual(await read('/api/files'), priorCatalog);
    await host.getByRole('button', {name:'刷新原件策略'}).click();
    await picker();
    assert.equal(await nativePicker.isEnabled(), true);
    assert.equal(await register.isEnabled(), true);
    assert.equal((await read('/api/archive-policy')).max_file_bytes, 3);
    assert.equal(await component().locator('li').count(), 0, 'blocked drop and paste must not replay on retry');
    await (await picker()).setInputFiles({...text, buffer:Buffer.from('123')});
    assert.equal(await component().locator('li').count(), 1);
    assert.equal((await read('/api/files')).length, 1);
    assert.deepEqual(failures, []);
    // A component already mounted on a prior policy must not stage a new
    // paste/drop when refreshing that policy later fails. Keep old selections.
    await page.route('**/api/archive-policy', route => route.abort(), {times:1});
    await host.getByRole('button', {name:'刷新原件策略'}).click();
    await host.getByRole('status').filter({hasText:'未取得有效的原件策略'}).waitFor();
    assert.equal(await nativePicker.isDisabled(), true);
    assert.equal(await register.isDisabled(), true);
    assert.equal(await intake.evaluate(element => element.inert), true);
    await component().evaluate(el => {
      const files = new DataTransfer();
      files.items.add(new File(['x'], 'must-not-stage.txt'));
      el.dispatchEvent(new DragEvent('drop', {bubbles:true,dataTransfer:files}));
      el.dispatchEvent(new ClipboardEvent('paste', {bubbles:true,clipboardData:files}));
    });
    assert.equal(await component().locator('li').count(), 1, 'old selection remains; stale policy cannot add more');
    assert.deepEqual(await read('/api/files'), priorCatalog);
    await host.getByRole('button', {name:'刷新原件策略'}).click();
    await draft().locator('#noteUpload:enabled').waitFor({state:'attached'});
    assert.equal(await component().locator('li').count(), 1);
    console.log('PASS live host policy, exact boundary, disabled after lost response and retry');

    // Fail the optional UI script only, not the real archive-policy, file or
    // draft APIs. The fallback keeps enforcing policy and registration consent.
    await draft().getByRole('button', {name:'保留草稿并关闭'}).click();
    await draft().waitFor({state:'hidden'});
    await page.route('**/wj-attachment-input.js', route => route.fulfill({status:404}));
    await page.reload();
    for (let attempt = 0; attempt < 2; attempt++) {
      await page.locator('#newNote').click();
      await host.getByRole('status').filter({hasText:'拖拽和粘贴组件载入失败'}).waitFor();
      await draft().locator('#noteUpload:enabled').waitFor({state:'attached'});
      assert.equal(await component().count(), 0);
      if (!attempt) {
        await draft().getByRole('button', {name:'保留草稿并关闭'}).click();
        await draft().waitFor({state:'hidden'});
      }
    }
    await host.getByRole('button', {name:'刷新原件策略'}).click();
    await draft().locator('#noteUpload:enabled').waitFor({state:'attached'});
    await host.getByRole('status').filter({hasText:'拖拽和粘贴组件载入失败'}).waitFor();
    await nativePicker.setInputFiles({...text, name:'fallback-over.txt'});
    await register.click();
    await draft().getByText('已登记 0 项；未完成：超过当前单件原件上限：fallback-over.txt',{exact:true}).waitFor();
    assert.deepEqual(await read('/api/files'), priorCatalog);
    await nativePicker.setInputFiles({...text, name:'fallback-exact.txt', buffer:Buffer.from('123')});
    assert.deepEqual(await read('/api/files'), priorCatalog, 'file selection alone cannot register an original');
    await register.click();
    await page.getByText('原件登记及草稿引用已确认，尚未发布笔记').waitFor();
    const afterFallback = await read('/api/files');
    assert.equal(afterFallback.length, priorCatalog.length+1);
    const newFile = afterFallback.find(row => row.name==='fallback-exact.txt');
    assert.ok(newFile);
    const fallbackBytes = await page.request.get(origin + '/api/file/' + newFile.id);
    assert.deepEqual(await fallbackBytes.body(), Buffer.from('123'));
    assert.deepEqual(failures, []);
    console.log('PASS unavailable optional component across editors; real fallback enforces policy and explicit registration');

  } finally {
    await stop();
    await browser?.close();
    await fs.rm(home, {recursive:true, force:true});
  }
}
main().catch(e => { console.error(e); process.exitCode = 1; });
