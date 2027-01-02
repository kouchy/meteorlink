import {$, api, DEF, esc, num} from '../base/core.js';
import {levelMark} from '../base/level.js';
import {updActions} from '../availability.js';
import {cmpRatio, withPreview} from './camera.js';
import {camOf, pixOf, rateOf, setValues, shapeOf} from './drivers.js';
import {camNow, updPix} from './kind.js';
import {keepMeteors, updMode} from './options.js';
import {TABS, readDom, saveCur} from './tabs.js';

// ---------------- Codec: raw files, or a checked video in their place (campaign/codec.py asks the same again) ----------------
// The choice of each camera (each tab). It is not kept from one visit to the next, nor after a start: a page opened again
// never drops the low bits of a night by itself.
// Three lists (codec, bits, quality) make one name, that of a quality the server offers (DEF.codec.qualities): the hidden
// list #f_codec holds it, and is what the rest of the page and the start read.
const Q = () => ((DEF || {}).codec || {}).qualities || {};
const nameOf = q => { const x = Q()[q]; return x ? `${x.codec}, ${x.bits} bits, ${x.lossless ? 'lossless' : 'high quality'}` : q; };
const find = (codec, bits, lossless) => Object.keys(Q()).find(k => { const x = Q()[k]; return x.codec === codec && x.bits === bits && x.lossless === lossless; });
const speedsFor = q => (Q()[q] || {}).speeds || [];
export const codecText = t => !t.codec || t.codec === 'raw' ? 'raw files, as recorded'
  : `${nameOf(t.codec)}${speedsFor(t.codec).length > 1 ? `, ${t.codec_speed || (DEF.codec || {}).speed}` : ''}: the raw files are REMOVED`;
export const codecKeepsAll = t => { const x = Q()[t.codec]; return !!x && x.lossless && x.bits === bitsOf(pixOf(t.camera, t.settings || {})); };   // (every bit of the camera is in its videos)
const bitsOf = pix => +(/\d+/.exec(pix || '') || [0])[0];
export const codecOn = t => !!t.codec && t.codec !== 'raw';
const RUN = {};   // {camera, text, warn}: the measure this page runs

function whyNot(key, values) {   // why this camera cannot be encoded ('' when it can, as far as the page knows)
  const c = (DEF || {}).codec;
  if (!c) return 'this server encodes nothing';
  if (c.why) return c.why;
  const pix = pixOf(key, values);
  return pix !== '?' && !c.formats.includes(pix) ? `the pixel format ${pix} cannot be encoded in gray` : '';
}
export function notThis(q, pix) {   // why this quality cannot be chosen here ('' when it can)
  const x = Q()[q], has = bitsOf(pix);
  return !x ? 'not offered' : x.why || (x.bits > 8 && has && x.bits > has ? `the camera gives ${has} bits` : '');
}
// What was measured of this camera, for frames like those it is set to give: {speed: {fps, kb}} ({} when none)
function speedsOf(key, values, quality) {
  const k = (((DEF || {}).codec || {}).known || {})[key], s = shapeOf(key, values);
  if (!k || !s || ['fmt', 'w', 'h'].some(x => s[x] && k[x] !== s[x])) return {};
  return (k.speeds || {})[quality] || {};
}
const fpsOf = (key, values) => (shapeOf(key, values) || {}).fps || ((((DEF || {}).codec || {}).known || {})[key] || {}).fps || null;
const margin = () => (DEF.codec || {}).margin || 2;   // beside the camera and the detection, the encoder does 1/margin of what was measured alone
const pace = (m, fps) => m.fps < fps ? 'slow' : m.fps < margin() * fps ? 'tight' : 'ok';
// GB/h that stay on the disk of a full recording: the videos of what is encoded, the raw files of what is not yet, made
// smaller by their compression when it was measured (ratio). null: not measured
export function codecRate(t, ratio) {
  if (!codecOn(t) || keepMeteors()) return null;
  const m = speedsOf(t.camera, t.settings || {}, t.codec)[t.codec_speed], fps = fpsOf(t.camera, t.settings || {}), raw = rateOf(t.camera, t.settings || {});
  if (!m || !fps || !raw) return null;
  const done = Math.min(1, m.fps / (margin() * fps));
  return raw * (1 - done) / (ratio || 1) + done * m.kb * 1e3 * fps * 3600 / 1e9;
}
const fill = (sel, L, v) => {   // [value, text, why not]: written again only when it changes (a list that is open stays so)
  const html = L.map(([k, text, why]) => `<option value="${k}"${why ? ` disabled title="${esc(why)}"` : ''}>${text}${why ? ` (${esc(why)})` : ''}</option>`).join('');
  if (sel.dataset.html !== html) { sel.innerHTML = html; sel.dataset.html = html; }
  sel.value = v;
};
function fillSpeeds(q, want) {
  const L = speedsFor(q).length ? speedsFor(q) : ((DEF || {}).codec || {}).speeds || [], was = want || $('#f_codecSpeed').value;
  $('#f_codecSpeed').innerHTML = L.map(s => `<option value="${s}">${s}</option>`).join('');
  $('#f_codecSpeed').value = L.includes(was) ? was : L.includes(((DEF || {}).codec || {}).speed) ? DEF.codec.speed : L[0] || '';
}
export function fillCodec(t) {   // the lists, from what the tab holds
  $('#f_codec').innerHTML = ['raw', ...Object.keys(Q())].map(k => `<option value="${k}">${k}</option>`).join('');
  $('#f_codec').value = t && Q()[t.codec] ? t.codec : 'raw';
  fillSpeeds($('#f_codec').value, t && t.codec_speed);
}
// The three lists from the name held; what cannot be chosen is greyed, with why. p: how their ids begin (the Download block of the
// Viewer and the old events of Start have the same three, without Raw); not: why a quality cannot be chosen there
export function drawCodec(q, pix, why, p = 'f_codec', not = notThis) {
  const x = Q()[q], all = Object.values(Q()), names = [...new Set(all.map(y => y.codec))];
  const none = L => { const bad = L.map(k => not(k, pix)); return bad.length && bad.every(Boolean) ? bad[0] : ''; };
  const keys = f => Object.keys(Q()).filter(k => f(Q()[k]));
  fill($(`#${p}Name`), [...(p === 'f_codec' ? [['raw', 'Raw (as recorded)']] : []), ...names.map(n => [n, n, why ? 'not for this camera' : none(keys(y => y.codec === n))])], x ? x.codec : 'raw');
  if (p === 'f_codec') ['#f_codecBitsL', '#f_codecLossL'].forEach(s => { $(s).hidden = !x; });
  if (!x) return;
  fill($(`#${p}Bits`), [...new Set(all.map(y => y.bits))].sort((a, b) => a - b).map(b => { const L = keys(y => y.codec === x.codec && y.bits === b); return [b, b, L.length ? none(L) : `not with ${x.codec}`]; }), x.bits);
  fill($(`#${p}Loss`), [[1, 'Lossless'], [0, 'High quality']].map(([v, text]) => {
    const k = find(x.codec, x.bits, !!v);
    return [v, text, k ? not(k, pix) : x.codec === 'FFV1' ? 'FFV1 has none' : 'not offered'];
  }), x.lossless ? 1 : 0);
}
// A list was changed: the name it makes with the two others, or the nearest one that exists and can be chosen
export function codecPicked(what, was, pix, p = 'f_codec', not = notThis) {
  const name = $(`#${p}Name`).value;
  // (from Raw: 8 bits without loss, whatever these lists held before: nobody sees them then)
  const bits = was === 'raw' ? 8 : +$(`#${p}Bits`).value || 8, loss = was === 'raw' || $(`#${p}Loss`).value !== '0';
  const L = Object.keys(Q()).filter(k => Q()[k].codec === name && !not(k, pix));
  const far = k => { const x = Q()[k]; return (x.bits === bits ? 0 : (what === 'bits' ? 40 : 10) + Math.abs(x.bits - bits)) + (x.lossless === loss ? 0 : what === 'loss' ? 40 : 20); };
  return name === 'raw' ? 'raw' : L.sort((a, b) => far(a) - far(b))[0] || 'raw';
}
export const codecOffered = q => Q()[q] || null;
function picked(what) {
  const was = $('#f_codec').value, q = codecPicked(what, was, pixOf(camNow(), setValues($('#f_set'))));
  $('#f_codec').value = q;
  if (q !== was) fillSpeeds(q, speedsFor(was).length === 1 ? DEF.codec.speed : '');   // (a speed nobody chose is not kept)
}
export function updCodec() {
  if (!DEF) return;
  const key = camNow(), values = setValues($('#f_set')), why = whyNot(key, values), sel = $('#f_codec'), meteors = keepMeteors(), pix = pixOf(key, values);
  if (sel.value !== 'raw' && (why || notThis(sel.value, pix))) sel.value = 'raw';
  drawCodec(sel.value, pix, why);
  const q = sel.value || 'raw', on = q !== 'raw', speeds = on ? speedsOf(key, values, q) : {}, fps = fpsOf(key, values);
  const x = Q()[q], all = on && codecKeepsAll({camera: key, settings: values, codec: q});
  $('#codecRow').hidden = !on; $('#f_codecSpeedL').hidden = !on || speedsFor(q).length < 2;
  $('#f_codecNote').innerHTML = why ? `<span class="muted">Raw only: ${esc(why)}</span>` : !on ? 'the files of the camera stay as they are'
    : `<span class="lvl warn">${all ? 'The raw file' : `${x.bits} bits, no way back: the raw file`} of each ${meteors ? 'event' : 'segment'} is REMOVED once its video was compared with it, image by image.</span> ` +
      (all ? 'Every bit of the camera comes back exactly.' : x.lossless ? `The ${x.bits} high bits of every pixel come back exactly.` : 'A few gray levels of difference at most, and smaller files.') +
      (x.lossless && x.bits === 12 ? ' On the night skies measured, such a video was LARGER than the raw files compressed with zstd: its use is to be read by other programs.' : '');
  [...$('#f_codecSpeed').options].forEach(o => { const m = speeds[o.value]; o.textContent = o.value + (m ? ` · ${num(m.fps)} frames/s` : ''); });
  if (!on) return;
  $('#codecBtn').disabled = !!RUN.camera;
  const info = $('#codecInfo');
  if (RUN.camera === key) { info.textContent = RUN.text; info.classList.toggle('warnc', !!RUN.warn); return; }
  info.classList.remove('warnc');
  const m = speeds[$('#f_codecSpeed').value], done = Object.entries(speeds), k = (DEF.codec.known || {})[key] || {};
  const list = done.length ? `<br>Measured on ${esc(k.w)}×${esc(k.h)} images: ${done.map(([s, x]) => `<span class="nw">${esc(s)}: ${num(x.fps)} frames/s, ${num(x.kb)} kB a frame</span>`).join(' · ')}` : '';
  const raw = rateOf(key, values), ratio = $('#f_cmp').value !== 'none' ? cmpRatio(key, $('#f_cmp').value) || 1 : 1;
  const big = m && fps && raw && m.kb * 1e3 * fps * 3600 / 1e9 > raw / ratio ? ' <span class="lvl warn">Larger than the raw files.</span>' : '';
  const err = RUN.last === key + q ? `<span class="lvl error">${esc(RUN.error)}</span> ` : '';
  if (meteors) info.innerHTML = err + 'The events are encoded one after the other, once written: any speed will do. A slower one makes smaller files.' + big + list;
  else if (!m || !fps) info.innerHTML = err + `<span class="lvl warn">Not measured for this camera as it is set.</span> A machine that is too slow loses nothing while the disk has room: the raw files wait there and are encoded after the night.` + list;
  else {
    const p = pace(m, fps), holds = done.filter(([, x]) => pace(x, fps) === 'ok').map(([s]) => s), quick = done.filter(([, x]) => x.fps > 1.1 * m.fps).map(([s]) => s);
    info.innerHTML = err + (p !== 'ok' ? `<span class="lvl warn">${p === 'slow' ? 'Too slow here' : 'It will fall behind'}: ${num(m.fps)} frames/s, the camera gives ${num(fps)}.</span> ` +
        `During a night, with the camera and the detection beside it, the encoder does about half of that. Nothing is lost while the disk has room: the raw files wait there, and each hour of night needs about ${num(60 * (fps / m.fps - 1 / margin()))} min more after it.` +
        (holds.length ? ` Fast enough: ${esc(holds.join(', '))}.` : quick.length ? ` Less late: ${esc(quick.join(', '))}.` : '')
      : `<span class="lvl ok">Fast enough: ${num(m.fps)} frames/s, the camera gives ${num(fps)}.</span>`) + big + list;
  }
}
export function codecRaw() {   // back to the raw files, in every tab: chosen again for each start
  TABS.list.forEach(t => { t.codec = 'raw'; });
  $('#f_codec').value = 'raw';
  fillSpeeds('raw'); updCodec(); levelMark($('#codecSel'));
}
export const codecAny = () => (TABS.list.length ? TABS.list.map((t, i) => i === TABS.cur ? readDom() : t) : [readDom()]).some(codecOn);

// The measure: real frames of the preview of this camera, encoded and compared at each speed by the server. Never during a night
async function codecMeasure() {
  const key = camNow(), quality = $('#f_codec').value, values = setValues($('#f_set')), W = ms => new Promise(r => setTimeout(r, ms));
  if (!key || quality === 'raw' || RUN.camera) return;
  const say = (text, warn) => { RUN.text = text; RUN.warn = !!warn; updCodec(); };
  const take = () => api('/api/codec/measure', {camera: key, quality}, {quiet: true});
  RUN.camera = key; RUN.last = ''; say('measuring…');
  try {
    let r = await take();
    if (r.idle || r.wait) r = await withPreview(key, values, camOf(key) || {}, say, async () => { const x = await take(); return x.wait || x.idle ? {last: x.error} : {done: x}; },
      `The encoder is then measured on them for ${(Q()[quality] || {}).codec === 'H.265' ? 'a few minutes' : 'about half a minute'}, with every core of the processor.`, r.wait);
    if (!r) return;   // cancelled
    if (r.error) throw new Error(r.error);
    for (;;) {
      await W(1000);
      const s = await api('/api/codec/measure', undefined, {quiet: true});
      if (s.error && !('busy' in s)) throw new Error(s.error);
      if (s.known) DEF.codec.known = s.known;
      if (!s.busy) { if (s.error) throw new Error(s.error); break; }
      say(`encoding and comparing real frames${s.step ? `: ${s.step}` : ''}…`);
    }
  } catch (e) { RUN.last = key + quality; RUN.error = 'Not measured: ' + (e.message || e); }
  finally { RUN.camera = null; updCodec(); updPix(); }
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  [['#f_codecName', 'name'], ['#f_codecBits', 'bits'], ['#f_codecLoss', 'loss'], ['#f_codecSpeed', '']].forEach(([s, what]) => $(s).addEventListener('change', () => { if (what) picked(what); saveCur(); updPix(); updMode(); updActions(); levelMark($('#codecSel')); }));
  $('#codecBtn').onclick = codecMeasure;
}
