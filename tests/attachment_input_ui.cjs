// Run independently with node tests/attachment_input_ui.cjs and Playwright.
const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium} = require('playwright');

async function run(browser) {
  const page = await browser.newPage({viewport: {width: 340, height: 600}});
  const failures = [];
  page.on('pageerror', e => failures.push(e.message));
  await page.route(/^https?:/, route => {
    failures.push(route.request().url());
    return route.abort();
  });
  await page.setContent('<main></main><textarea></textarea>');
  const asset = ext => path.join(__dirname, '../assets/wj-attachment-input.' + ext);
  await page.addScriptTag({path: asset('js')});
  await page.addStyleTag({path: asset('css')});
  const png = await page.evaluate(() => {
    window.created = [];
    window.revoked = [];
    for (const [key, log] of [['createObjectURL', created], ['revokeObjectURL', revoked]]) {
      const original = URL[key].bind(URL);
      URL[key] = arg => {
        const result = original(arg);
        log.push(result || arg);
        return result;
      };
    }
    const host = document.querySelector('main');
    host.addEventListener('wj-attachments-change', e => window.names = e.detail.map(f => f.name));
    window.control = WJAttachmentInput.mount(host, {revision:1, max_file_bytes:0});
    window.decodes = 0;
    const decode = HTMLImageElement.prototype.decode;
    HTMLImageElement.prototype.decode = function () {
      decodes++;
      if (window.pause) return new Promise(resolve => window.resume = resolve);
      return decode.call(this);
    };
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 2;
    window.send = (type, mime, name, target = document.querySelector('section')) => {
      const data = new DataTransfer();
      if (mime) {
        const bytes = atob(canvas.toDataURL(mime).split(',')[1]);
        data.items.add(new File([Uint8Array.from(bytes, c => c.charCodeAt(0))], name, {type:mime}));
      }
      const options = {bubbles:true, cancelable:true, clipboardData:data, dataTransfer:data};
      return target.dispatchEvent(type === 'paste' ?
        new ClipboardEvent(type, options) : new DragEvent(type, options));
    };
    return canvas.toDataURL().split(',')[1];
  });
  const wait = n => page.waitForFunction(n =>
    names.length === n && !document.querySelector('ul').textContent.includes('正在检查'),
    n, {timeout: 5000});
  const choose = page.getByRole('button', {name:'选择附件'});
  // Arm Chromium file chooser interception before focusing and sending Enter.
  const picker = page.waitForEvent('filechooser');
  await choose.focus();
  await choose.press('Enter');
  const name = '<img src=x onerror=alert(1)>.png';
  const file = {name, mimeType:'image/png', buffer:Buffer.from(png, 'base64')};
  await (await picker).setFiles(file);
  await wait(1);
  assert.equal(await page.locator('bdi').textContent(), name);
  assert.equal(await page.locator('img').count(), 1);
  assert.equal(await page.locator('input').inputValue(), '');
  assert.deepEqual(await page.evaluate(() => [
    send('paste', null),
    send('paste', 'image/png', 'ignored', document.querySelector('textarea')),
    send('drop', 'image/jpeg', 'drop'),
    send('paste', 'image/webp', 'paste'),
    send('paste', 'image/png', 'four'),
    send('drop', 'image/png', 'five')
  ]), [true,true,false,false,false,false]);
  await wait(5);
  assert.deepEqual(await page.evaluate(() => names), [name,'drop','paste','four','five']);
  const alert = page.getByRole('alert');
  assert.equal(await page.locator('img').count(), 5);
  assert.equal(await page.evaluate(() => document.body.scrollWidth <= innerWidth), true);
  await page.locator('li button').first().press('Space');
  await wait(4);
  assert.equal(await page.evaluate(() => document.activeElement.getAttribute('aria-label')), '移除 drop');
  assert.equal(await page.evaluate(() => revoked.length), 1);
  await page.evaluate(() => control.clear());
  assert.equal(await choose.evaluate(button => document.activeElement === button), true);
  const input = page.locator('input');
  // A new host limit affects subsequent originals only. Cancellation keeps prior drafts.
  await input.setInputFiles(file);
  await wait(1);
  await page.evaluate(() => control.setArchivePolicy({revision:2, max_file_bytes:3}));
  await input.setInputFiles([
    {...file, name:'large.png'}, {...file, name:'empty', buffer:Buffer.alloc(0)},
    {name:'chart.unknown', mimeType:'application/octet-stream', buffer:Buffer.from('123')}
  ]);
  await input.setInputFiles([]);
  await wait(2);
  assert.deepEqual(await page.evaluate(() => names), [name, 'chart.unknown']);
  assert.match(await alert.textContent(), /large.png.*超过.*empty.*为空/);
  assert.match(await page.locator('li').last().textContent(), /未解析/);
  await page.evaluate(() => {
    control.clear();
    control.setArchivePolicy({revision:3, max_file_bytes:0});
    const data = new DataTransfer();
    data.items.add(new File([new Uint8Array(16 * 1024 * 1024 + 1)], 'large.png', {type:'image/png'}));
    document.querySelector('section').dispatchEvent(new DragEvent('drop', {dataTransfer:data}));
  });
  await wait(1);
  assert.match(await page.locator('li').textContent(), /仅保留原件.*上限/);
  await page.evaluate(() => control.clear());
  const fullBudget = Buffer.from(file.buffer);
  fullBudget.writeUInt32BE(4000, 16);
  fullBudget.writeUInt32BE(3000, 20);
  await input.setInputFiles([file, {...file, buffer:fullBudget}]);
  await wait(2);
  assert.match(await page.locator('li').last().textContent(), /合计预览像素超限/);
  await page.evaluate(() => control.clear());
  const oversized = Buffer.from(file.buffer);
  oversized.writeUInt32BE(0xffffffff, 16);
  await input.setInputFiles([
    {...file, name:'unsafe.svg', mimeType:'image/svg+xml'}, {...file, buffer:Buffer.from('<svg/>')},
    {...file, buffer:file.buffer.subarray(0, 10)}, {...file, buffer:oversized}
  ]);
  await wait(4);
  assert.equal(await page.locator('li').filter({hasText:'仅保留原件'}).count(), 4);
  assert.equal(await page.evaluate(() => created.length), 7);
  assert.equal(await page.evaluate(() => decodes), 7);
  // Recognizable metadata but a broken payload. Release the URL, keep the original.
  const damaged = Buffer.from(file.buffer);
  damaged[29] ^= 1; // IHDR CRC
  await input.setInputFiles({...file, buffer:damaged});
  await wait(5);
  assert.match(await page.locator('li').last().textContent(), /仅保留原件.*解码/);
  assert.equal(await page.evaluate(() => revoked.length), 8);
  await page.evaluate(() => control.clear());

  await page.evaluate(() => {
    send('drop', 'image/png', 'cancel');
    document.querySelector('li button').click();
    window.pause = true;
    send('drop', 'image/png', 'waiting');
  });
  await page.waitForFunction(() => window.resume, null, {timeout:5000});
  await page.evaluate(() => {
    document.querySelector('li button').click();
    window.pause = false;
    send('paste', 'image/png', 'replacement');
  });
  await wait(1);
  await page.evaluate(() => window.resume());
  assert.deepEqual(await page.evaluate(() => names), ['replacement']);
  assert.equal(await page.locator('img').count(), 1);
  await page.evaluate(() => {
    send('drop', 'image/png', 'pending');
    control.destroy();
    control.destroy();
  });
  assert.equal(await page.locator('section').count(), 0);
  assert.equal(await page.evaluate(() => control.files().length), 0);
  assert.deepEqual(await page.evaluate(() => revoked.sort()), await page.evaluate(() => created.sort()));
  assert.deepEqual(failures, []);
  console.log('Chromium', browser.version(), 'attachment input passed');
}

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || undefined});
  try { await run(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
