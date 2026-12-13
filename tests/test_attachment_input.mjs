import test from 'node:test';
import assert from 'node:assert/strict';
import input from '../assets/wj-attachment-input.js';

const file = (type, bytes) => new File([bytes], 'synthetic', {type});
// Structural probes only. Deliberately no compressed image payload.
const byte = (...fields) => Buffer.from(fields);
const ascii = text => Buffer.from(text, 'ascii');
const be16 = value => {const b=Buffer.alloc(2); b.writeUInt16BE(value); return b;};
const be32 = value => {const b=Buffer.alloc(4); b.writeUInt32BE(value); return b;};
const le32 = value => {const b=Buffer.alloc(4); b.writeUInt32LE(value); return b;};
const join = (...parts) => Buffer.concat(parts);
const ihdr = join(be32(1),be32(1),byte(8,6,0,0,0));
const png = join(byte(137),ascii('PNG'),byte(13,10,26,10),
  be32(ihdr.length),ascii('IHDR'),ihdr,be32(0x1f15c489),
  be32(0),ascii('IDAT'),be32(0),ascii('IEND'),be32(0xae426082));
const riff = size => join(ascii('RIFF'),le32(size),ascii('WEBP'));

test('archive admission follows host policy and rejects unsafe rounding', () => {
  const size = 513 * 1024 * 1024;
  assert.throws(() => input.admit(size, input.archiveLimit({revision:0, max_file_bytes:size - 1})), /超过/);
  for (const value of [size, 0]) input.admit(size, input.archiveLimit({max_file_bytes:value}));
  for (const value of [null, -1, '0', undefined, 0.1, false, 2 ** 53]) {
    assert.throws(() => input.archiveLimit({max_file_bytes:value}), /无效/);
    assert.throws(() => input.admit(value, 0), /无效/);
  }
  assert.throws(() => input.admit(0, 0), /为空/);
});

test('preview reads bounded metadata only after MIME and byte gates', async () => {
  const limit = 16 * 1024 * 1024;
  const probe = {type:'image/png', size:limit, slice(start, end) {
    if (start === -12) return new Blob([png.subarray(-12)]);
    assert.deepEqual([start,end], [0,256 * 1024]);
    return new Blob([png]);
  }};
  assert.equal(await input.previewPixels(probe), 1);
  await assert.rejects(input.previewPixels({type:'image/png', size:limit + 1}), /上限/);
  for (const type of ['', 'image/svg+xml', 'image/gif', 'application/pdf', 'text/html']) {
    await assert.rejects(input.previewPixels({type, size:1}), /未解析/);
  }
});

test('preflight handles static dimensions and rejects animation, truncation and large frames', async () => {
  const jpeg = join(be16(0xffd8),be16(0xffe0),be16(4),be16(0),be16(0xffc2),be16(11),byte(8),be16(40),be16(30),byte(1,1,17,0),be16(0xffd9));
  const webp = join(riff(18),ascii('VP8L'),le32(5),byte(47),le32(0),byte(0));
  for (const [mime, bytes, count] of [
    ['image/png', png, 1], ['image/jpeg', jpeg, 1200], ['image/webp', webp, 1]
  ]) {
    assert.equal(await input.previewPixels(file(mime, bytes)), count);
    await assert.rejects(input.previewPixels(file(mime, '<svg/>')));
    await assert.rejects(input.previewPixels(file(mime, bytes.subarray(0, 10))));
  }
  await assert.rejects(input.previewPixels(file('image/png', png.subarray(0, 41))), /结尾/);
  const sized = Buffer.from(png);
  sized.writeUInt32BE(4000, 16);
  sized.writeUInt32BE(3000, 20);
  assert.equal(await input.previewPixels(file('image/png', sized)), 12000000);
  sized.writeUInt32BE(3001, 20);
  await assert.rejects(input.previewPixels(file('image/png', sized)), /预算/);
  sized.write('acTL', 37);
  await assert.rejects(input.previewPixels(file('image/png', sized)), /静态/);
  jpeg.writeUInt16BE(65535, 13);
  await assert.rejects(input.previewPixels(file('image/jpeg', jpeg)), /预算/);
  webp.writeUInt32LE(0xfffffff, 21);
  await assert.rejects(input.previewPixels(file('image/webp', webp)), /预算/);
  const extended = join(riff(32),ascii('VP8X'),le32(10),byte(2),Buffer.alloc(9));
  const vp8l = webp.subarray(12);
  await assert.rejects(input.previewPixels(file('image/webp', Buffer.concat([extended, vp8l]))), /静态/);
  extended[20] = 0;
  await assert.rejects(input.previewPixels(file('image/webp', Buffer.concat([extended, vp8l]))), /静态/);
});
