// Local draft. The host may pass a policy, confirms storage and destroys
// the control before unmount. Actual archive admission stays with Store.
(function () {
  'use strict';

  const maxPreviewBytes = 16 * 1024 * 1024;
  const maxPreviewPixels = 12_000_000; // Shared by all live previews in this mount.
  const headerBytes = 256 * 1024;

  function archiveLimit(policy) {
    const value = policy?.max_file_bytes;
    if (!Number.isSafeInteger(value) || value < 0) throw Error('原件容量设置无效');
    return value;
  }

  function admit(size, limit) {
    if (!Number.isSafeInteger(size) || size <= 0) throw Error('文件为空或大小无效');
    if (limit && size > limit) throw Error('超过当前原件容量设置');
  }

  // Only parse enough of a bounded prefix to approve a static raster. An
  // ambiguous, animated or metadata-heavy file can still be kept as an original.
  function dimensions(type, view) {
    const byte = offset => view.getUint8(offset);
    const word = offset => view.getUint16(offset);
    const tag = offset => String.fromCharCode(byte(offset), byte(offset + 1), byte(offset + 2), byte(offset + 3));
    if (type === 'image/png' && tag(0) === '\x89PNG' && tag(4) === '\r\n\x1a\n' &&
        view.getUint32(8) === 13 && tag(12) === 'IHDR') {
      for (let p = 33; p + 8 <= view.byteLength; p += 12 + view.getUint32(p)) {
        const name = tag(p + 4);
        if (name === 'acTL' || name === 'IHDR') return;
        if (name === 'IDAT') return [view.getUint32(16), view.getUint32(20)];
      }
    }
    if (type === 'image/jpeg' && word(0) === 0xffd8) {
      let p = 2;
      while (p < view.byteLength) {
        if (byte(p) !== 0xff) return;
        while (byte(p) === 0xff) p++;
        const marker = byte(p++);
        const size = word(p);
        if (size < 2 || p + size > view.byteLength) return;
        if ([0xc0, 0xc1, 0xc2].includes(marker) && size >= 11) {
          return [word(p + 5), word(p + 3)];
        }
        // Only skip known length-delimited metadata and table segments.
        if (!(marker >= 0xe0 && marker <= 0xef) && ![0xfe, 0xc4, 0xdb, 0xdd].includes(marker)) return;
        p += size;
      }
    }
    if (type === 'image/webp' && tag(0) === 'RIFF' && tag(8) === 'WEBP') {
      let p = 12;
      let canvas;
      if (tag(p) === 'VP8X') {
        if (view.getUint32(16, true) !== 10 || (byte(20) & 2)) return;
        const side = i => 1 + view.getUint16(i, true) + byte(i + 2) * 65536;
        canvas = [side(24), side(27)];
        p = 30;
        while (['ICCP', 'ALPH'].includes(tag(p))) {
          const size = view.getUint32(p + 4, true);
          p += 8 + size + (size % 2);
        }
      }
      let width, height;
      if (tag(p) === 'VP8 ' && tag(p + 10).slice(1) === '\x9d\x01\x2a') {
        width = view.getUint16(p + 14, true) & 0x3fff;
        height = view.getUint16(p + 16, true) & 0x3fff;
      } else if (tag(p) === 'VP8L' && byte(p + 8) === 0x2f) {
        const bits = view.getUint32(p + 9, true);
        width = 1 + (bits & 0x3fff);
        height = 1 + ((bits >>> 14) & 0x3fff);
      } else return;
      if (canvas && (width !== canvas[0] || height !== canvas[1])) return;
      return [width, height];
    }
  }

  async function previewPixels(file) {
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) {
      throw Error('此格式不提供预览，未解析');
    }
    if (file.size > maxPreviewBytes) throw Error('超过单张预览大小上限');
    const prefix = new DataView(await file.slice(0, headerBytes).arrayBuffer());
    const [width, height] = dimensions(file.type, prefix) || [];
    if (!width || !height) throw Error('无法确认静态图片格式或尺寸');
    if (width > 16384 || height > 16384 || width * height > maxPreviewPixels) {
      throw Error('图片尺寸超过预览预算');
    }
    // Browser decoders may report success even for truncated streams.
    const end = file.type === 'image/png' ? '\0\0\0\0IEND\xaeB\x60\x82' : '\xff\xd9';
    if (file.type === 'image/webp') {
      if (prefix.getUint32(4, true) + 8 !== file.size) throw Error('WebP 长度不一致');
    } else {
      const tail = await file.slice(-end.length).arrayBuffer();
      if (String.fromCharCode(...new Uint8Array(tail)) !== end) throw Error('图片结尾不完整');
    }
    return width * height;
  }

  function mount(host, policy) {
    function element(tag, text = '') {
      const node = document.createElement(tag);
      node.textContent = text;
      return node;
    }

    const root = element('section');
    root.className = 'wj-attachment-input';
    root.setAttribute('aria-label', '本地附件');
    const picker = element('input');
    picker.type = 'file';
    picker.multiple = true;
    picker.hidden = true;
    const choose = element('button', '选择附件');
    choose.type = 'button';
    const hint = element('p');
    const retry = element('button', '重试读取容量设置');
    retry.type = 'button';
    retry.hidden = true;
    let limit, pending;
    function cancelLoad() {
      pending?.abort();
      pending = null;
    }
    // The integrated WJ host mounts without an explicit policy. Never apply
    // a guessed limit or send file data while resolving its local settings.
    async function loadPolicy() {
      cancelLoad();
      const request = new AbortController();
      pending = request;
      choose.disabled = picker.disabled = true;
      retry.hidden = true;
      hint.textContent = '正在读取原件容量设置…';
      const timer = setTimeout(() => request.abort(), 10000);
      try {
        if (location.protocol !== 'http:' || location.hostname !== '127.0.0.1') {
          throw Error('需要本地工作区');
        }
        const response = await fetch(location.origin + '/api/archive-policy', {
          mode: 'same-origin', credentials: 'same-origin', redirect: 'error',
          cache: 'no-store', signal: request.signal
        });
        if (!response.ok) throw Error('读取失败');
        const next = await response.json();
        if (pending === request) setArchivePolicy(next);
      } catch {
        if (pending !== request) return;
        pending = null;
        hint.textContent = '无法读取原件容量设置，请重试。';
        retry.hidden = false;
      } finally {
        clearTimeout(timer);
      }
    }
    function setArchivePolicy(next) {
      limit = archiveLimit(next);
      cancelLoad();
      choose.disabled = picker.disabled = false;
      retry.hidden = true;
      const size = limit ? '每个原件最多 ' + limit.toLocaleString() + ' 字节' : '原件无应用层大小限制';
      hint.textContent = '可拖入文件，或在此聚焦后粘贴。' + size +
        '，实际保存受格式和磁盘限制。仅本地预览 PNG、JPEG、WebP，每张 ≤ 16 MiB，合计 ≤ 1200 万像素。';
    }
    retry.onclick = loadPolicy;
    if (policy === undefined) loadPolicy();
    else setArchivePolicy(policy);
    const status = element('span', '待保存 0 个');
    status.setAttribute('role', 'status');
    const errors = element('div');
    errors.setAttribute('role', 'alert');
    const list = element('ul');
    root.append(picker, choose, status, hint, retry, errors, list);
    host.append(root);

    const entries = new Set();
    const files = () => Array.from(entries, item => item.file);
    let usedPixels = 0;
    function update() {
      status.textContent = '待保存 ' + entries.size + ' 个';
      root.dispatchEvent(new CustomEvent('wj-attachments-change', {bubbles: true, detail: files()}));
    }

    function release(item) {
      if (!item.url) return;
      item.image.removeAttribute('src');
      URL.revokeObjectURL(item.url);
      usedPixels -= item.pixels;
      item.url = null;
    }

    function discard(item) {
      if (!entries.delete(item)) return;
      const next = item.row.nextElementSibling || item.row.previousElementSibling;
      const focused = item.row.contains(document.activeElement);
      item.cancel?.();
      item.row.remove();
      release(item);
      if (focused) (next?.querySelector('button') || choose).focus();
    }

    async function preview(item) {
      if (!entries.has(item)) return;
      try {
        const pixels = await previewPixels(item.file);
        if (!entries.has(item)) return;
        if (usedPixels + pixels > maxPreviewPixels) throw Error('合计预览像素超限');
        item.url = URL.createObjectURL(item.file);
        item.pixels = pixels;
        usedPixels += pixels;
        item.image.src = item.url;
        await item.image.decode();
        if (!entries.has(item)) return;
        if (item.image.naturalWidth * item.image.naturalHeight !== pixels) {
          throw Error('图片尺寸不一致');
        }
        item.placeholder.replaceWith(item.image);
        item.note.textContent = '本地预览';
      } catch (error) {
        if (!entries.has(item)) return;
        release(item);
        const reason = error instanceof DOMException || error instanceof RangeError ?
          '无法读取或解码图片' : error.message;
        item.note.textContent = '仅保留原件 · ' + reason;
      }
    }

    // Serialize header reads and decodes. Draft changes never wait for previews.
    let queue = Promise.resolve();
    function add(file) {
      const row = element('li');
      const image = element('img');
      image.alt = '';
      const remove = element('button', '移除');
      remove.type = 'button';
      remove.setAttribute('aria-label', '移除 ' + file.name);
      const placeholder = element('span', '附件');
      const note = element('small', '正在检查预览…');
      const info = element('div');
      info.append(element('bdi', file.name), element('small', file.size.toLocaleString() + ' 字节'), note);
      const item = {file, row, image, placeholder, note};
      entries.add(item);
      remove.onclick = () => {
        discard(item);
        update();
      };
      row.append(placeholder, info, remove);
      list.append(row);
      queue = queue.then(() => {
        if (!entries.has(item)) return;
        const cancelled = new Promise(resolve => { item.cancel = resolve; });
        return Promise.race([preview(item), cancelled]);
      });
    }

    function receive(input) {
      if (limit === undefined) {
        errors.textContent = '未取得原件容量设置，文件未添加。';
        return;
      }
      errors.replaceChildren();
      for (const file of input) {
        try {
          admit(file.size, limit);
        } catch (error) {
          errors.append(element('div', file.name + '：' + error.message + '，未添加'));
          continue;
        }
        add(file);
      }
      update();
    }

    choose.onclick = () => picker.click();
    picker.onchange = () => {
      const selected = Array.from(picker.files);
      picker.value = '';
      if (selected.length) receive(selected);
    };
    root.ondragover = event => event.preventDefault();
    root.ondrop = event => {
      event.preventDefault();
      if (event.dataTransfer.files.length) receive(event.dataTransfer.files);
      else errors.textContent = '请拖入本地文件。';
    };
    root.onpaste = event => {
      const pasted = event.clipboardData?.files;
      if (!pasted?.length) return;
      event.preventDefault();
      receive(pasted);
    };

    function clear() {
      entries.forEach(discard);
      errors.replaceChildren();
      update();
    }
    return {
      files, clear, setArchivePolicy,
      destroy() {
        cancelLoad();
        retry.onclick = null;
        root.onpaste = root.ondrop = root.ondragover = picker.onchange = choose.onclick = null;
        root.remove();
        clear();
      }
    };
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = {admit, archiveLimit, previewPixels};
  else window.WJAttachmentInput = {mount};
})();
