import {$, api, DEF, esc, num} from '../base/core.js';
import {levelMark} from '../base/level.js';
import {updActions} from '../availability.js';
import {withPreview} from './camera.js';
import {camOf, pixOf, rateOf, setValues, shapeOf} from './drivers.js';
import {camNow, updPix} from './kind.js';
import {keepMeteors, updMode} from './options.js';
import {TABS, readDom, saveCur} from './tabs.js';

// ---------------- Codec: raw files, or a checked 8-bit video in their place (campaign/codec.py asks the same again) ----------------
// The choice of each camera (each tab). It is not kept from one visit to the next, nor after a start: a page opened again
// never drops the low bits of a night by itself.
const NAMES = {raw: 'Raw (as recorded)', lossless: '8-bit lossless (H.264)', high: '8-bit high quality (H.264)'};
export const codecText = t => !t.codec || t.codec === 'raw' ? 'raw files, as recorded' : `${NAMES[t.codec]}, ${t.codec_speed || (DEF.codec || {}).speed}: the raw files are REMOVED`;
export const codecOn = t => !!t.codec && t.codec !== 'raw';
const RUN = {};   // {camera, text, warn}: the measure this page runs

function whyNot(key, values) {   // why this camera cannot be encoded ('' when it can, as far as the page knows)
  const c = (DEF || {}).codec;
  if (!c) return 'this server encodes nothing';
  if (c.why) return c.why;
  const pix = pixOf(key, values);
  return pix !== '?' && !c.formats.includes(pix) ? `the pixel format ${pix} cannot be encoded in 8-bit gray` : '';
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
export function fillCodec(t) {   // the two lists, from what the tab holds
  $('#f_codec').innerHTML = Object.entries(NAMES).map(([k, v]) => `<option value="${k}">${v}</option>`).join('');
  $('#f_codec').value = t && NAMES[t.codec] ? t.codec : 'raw';
  const c = (DEF || {}).codec || {}, L = c.speeds || [];
  $('#f_codecSpeed').innerHTML = L.map(s => `<option value="${s}">${s}</option>`).join('');
  $('#f_codecSpeed').value = t && L.includes(t.codec_speed) ? t.codec_speed : c.speed || '';
}
export function updCodec() {
  if (!DEF) return;
  const key = camNow(), values = setValues($('#f_set')), why = whyNot(key, values), sel = $('#f_codec'), meteors = keepMeteors();
  [...sel.options].forEach(o => { o.disabled = o.value !== 'raw' && !!why; });
  if (why && sel.value !== 'raw') sel.value = 'raw';
  const q = sel.value || 'raw', on = q !== 'raw', speeds = on ? speedsOf(key, values, q) : {}, fps = fpsOf(key, values);
  $('#f_codecSpeedL').hidden = $('#codecRow').hidden = !on;
  $('#f_codecNote').innerHTML = why ? `<span class="muted">Raw only: ${esc(why)}</span>` : !on ? 'the files of the camera stay as they are'
    : `<span class="lvl warn">8 bits, no way back: the raw file of each ${meteors ? 'event' : 'segment'} is REMOVED once its video was compared with it, image by image.</span> ` +
      (q === 'lossless' ? 'The 8 high bits of every pixel come back exactly.' : 'A few gray levels of difference at most, and much smaller files.');
  [...$('#f_codecSpeed').options].forEach(o => { const m = speeds[o.value]; o.textContent = o.value + (m ? ` · ${num(m.fps)} frames/s` : ''); });
  if (!on) return;
  $('#codecBtn').disabled = !!RUN.camera;
  const info = $('#codecInfo');
  if (RUN.camera === key) { info.textContent = RUN.text; info.classList.toggle('warnc', !!RUN.warn); return; }
  info.classList.remove('warnc');
  const m = speeds[$('#f_codecSpeed').value], done = Object.entries(speeds), k = (DEF.codec.known || {})[key] || {};
  const list = done.length ? `<br>Measured on ${esc(k.w)}×${esc(k.h)} images: ${done.map(([s, x]) => `<span class="nw">${esc(s)}: ${num(x.fps)} frames/s, ${num(x.kb)} kB a frame</span>`).join(' · ')}` : '';
  const err = RUN.last === key + q ? `<span class="lvl error">${esc(RUN.error)}</span> ` : '';
  if (meteors) info.innerHTML = err + 'The events are encoded one after the other, once written: any speed will do. A slower one makes smaller files.' + list;
  else if (!m || !fps) info.innerHTML = err + `<span class="lvl warn">Not measured for this camera as it is set.</span> A machine that is too slow loses nothing while the disk has room: the raw files wait there and are encoded after the night.` + list;
  else {
    const p = pace(m, fps), holds = done.filter(([, x]) => pace(x, fps) === 'ok').map(([s]) => s), quick = done.filter(([, x]) => x.fps > 1.1 * m.fps).map(([s]) => s);
    info.innerHTML = err + (p !== 'ok' ? `<span class="lvl warn">${p === 'slow' ? 'Too slow here' : 'It will fall behind'}: ${num(m.fps)} frames/s, the camera gives ${num(fps)}.</span> ` +
        `During a night, with the camera and the detection beside it, the encoder does about half of that. Nothing is lost while the disk has room: the raw files wait there, and each hour of night needs about ${num(60 * (fps / m.fps - 1 / margin()))} min more after it.` +
        (holds.length ? ` Fast enough: ${esc(holds.join(', '))}.` : quick.length ? ` Less late: ${esc(quick.join(', '))}.` : '')
      : `<span class="lvl ok">Fast enough: ${num(m.fps)} frames/s, the camera gives ${num(fps)}.</span>`) + list;
  }
}
export function codecRaw() {   // back to the raw files, in every tab: chosen again for each start
  TABS.list.forEach(t => { t.codec = 'raw'; });
  $('#f_codec').value = 'raw';
  updCodec(); levelMark($('#codecSel'));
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
      'The encoder is then measured on them for about half a minute, with every core of the processor.', r.wait);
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
  ['#f_codec', '#f_codecSpeed'].forEach(s => $(s).addEventListener('change', () => { saveCur(); updPix(); updMode(); updActions(); levelMark($('#codecSel')); }));
  $('#codecBtn').onclick = codecMeasure;
}
