import {$, api, ask, esc, notify, num, ST} from '../base/core.js';
import {selFolder} from '../availability.js';
import {camOf, hasSetting, setEffective, setSetting, setValues, driverOf} from './drivers.js';
import {updPix} from './kind.js';
import {setTabValue} from './tabs.js';

// Compression estimate: measured by the server on the frames being acquired; says what a disk would hold with it.
// A measure is the one of a camera: kept by camera, shown only in the tab of that camera.
const CMPS = {};   // camera key -> {ratio: {codec: ratio}, text, warn, busy}: what Measure the compression said of it
const CMP_NONE = 'what the compression would gain on this camera, measured on its frames';
export const cmpRatio = (key, codec) => ((CMPS[key] || {}).ratio || {})[codec] || null;
export function updCmp() {   // the measure of the camera of the tab shown
  const c = CMPS[$('#f_cam').value] || {};
  $('#cmpInfo').textContent = c.text || CMP_NONE;
  $('#cmpInfo').classList.toggle('warnc', !!c.warn);
  $('#cmpBtn').disabled = !!c.busy;
}
// On the camera of the tab: its night when it records, else its preview when it runs, else a short preview opened for
// the measure with the settings of the tab (after a question: it opens the camera, and other cameras may record)
const estimate = async key => (await fetch('/api/compress/estimate?camera=' + encodeURIComponent(key))).json();
// A preview of this camera with these settings, for a measure: `look` is called every second until it gives {done: ...} (its
// result) or 25 s passed ({last: why not yet}). null: not opened. more: what the question says of the measure. open: it runs already
export async function withPreview(key, values, cam, say, look, more, open) {
  if (!open) {
    const others = ((ST && ST.cameras) || []).filter(b => b.night && b.night.running && b.night.camera_key !== key).map(b => b.name || b.runner);
    const prevs = (((ST && ST.preview) || {}).list || []).filter(x => x.camera !== key).map(x => x.camera_name || x.label);
    if (!cam.simulated || others.length || prevs.length) {
      if (!await ask({title: 'Open the camera for the measure?', yes: 'Open it and measure', no: 'Cancel',
        html: `Nothing runs on <b>${esc(cam.name || cam.model || key)}</b>${cam.simulated ? ' (simulated)' : ', the REAL CAMERA'}: a preview of about 20 s with the <b>settings of this tab</b> gives the frames of the measure (in RAM, nothing kept), then stops. ${more || ''}` +
          (others.length ? `<p class="lvl warn">${others.length > 1 ? others.length + ' cameras record' : 'A camera records'} now (${esc(others.join(', '))}): the preview (USB, memory) and the measure (one processor core for a few seconds) may slow ${others.length > 1 ? 'them' : 'it'} down.</p>` : '') +
          (prevs.length ? `<p class="note">Other previews run (${esc(prevs.join(', '))}): they go on.</p>` : '')})) return null;
    }
    say('opening the camera…');
    const r = await api('/api/preview/start', {camera: key, settings: values, minutes: 0.5}, {quiet: true});
    if (r.error) throw new Error('the camera did not open: ' + r.error);
  }
  try {
    let last = '';
    for (let i = 0; i < 25; i++) {   // a few frames after the opening of the camera
      await new Promise(res => setTimeout(res, 1000));
      say(`measuring on the preview… (${i + 1} s)`);
      const j = await look(i);
      if (j.done) return j.done;
      last = j.last || last;
    }
    throw new Error('no frame from the camera (' + last + ')');
  } finally { if (!open) await api('/api/preview/stop', {camera: key}, {quiet: true}); }
}
export async function cmpMeasure() {
  const k = $('#f_cam').value, cam = camOf(k) || {}, values = setValues($('#f_set'));
  if (!k || (CMPS[k] || {}).busy) return;
  const c = CMPS[k] = CMPS[k] || {}, before = {text: c.text, warn: c.warn};
  const say = (text, warn) => { c.text = text; c.warn = !!warn; updCmp(); };   // drawn when the tab of this camera is the one shown
  c.busy = true; say('measuring…');
  try {
    let r = await estimate(k), opened = false;
    if (r.idle) {
      let m = null;   // (the last measure: a few frames are better than one)
      r = await withPreview(k, values, cam, say, async i => { const j = await estimate(k); if (!j.error) m = j; return m && (m.frames >= 3 || i > 10) ? {done: m} : {last: j.error}; });
      opened = true;
    }
    if (!r) { say(before.text || 'not measured', before.warn); return; }   // cancelled: what was measured before stays
    if (r.error) { say(r.error, true); return; }
    const d = selFolder(), rate = (r.frame_bytes * r.fps * 3600) / 1e9;
    c.ratio = {};
    for (const n of ['zstd', 'lz4']) if (r.codecs[n] && r.codecs[n].available) c.ratio[n] = r.codecs[n].ratio;
    const one = (name, x) => !x.available ? `${name}: ${x.why}` :
      `${name} ÷${num(x.ratio, 2)} → ${num(rate / x.ratio)} GB/h` + (d && d.free_gb != null ? `, ${d.name} holds ≈ ${num(Math.max(0, d.free_gb - (v => isNaN(v) || v < 0 ? 20 : v)(parseFloat($('#f_minfree').value))) / (rate / x.ratio), 1)} h` : '') +
      ` (${x.comp_mbps} MB/s here for ${num(r.need_mbps)} needed${x.comp_mbps < r.need_mbps ? ': TOO SLOW' : ''})`;
    const from = /night/.test(r.source) ? 'of its night' : opened ? 'of a preview with the settings of this tab' : 'of its running preview (its own settings)';
    say(`on ${r.frames} frame${r.frames > 1 ? 's' : ''} ${from} (${r.pixel_format}, ${num(rate)} GB/h raw): ` +
      one('lossless zstd', r.codecs.zstd) + ' · ' + one('fast lz4', r.codecs.lz4) +
      (r.zero_pct >= 1 ? ` · ${num(r.zero_pct)} % of the pixels at 0: a clipped sky compresses better than a correct one` : '') +
      (r.real ? '' : ' · not the real camera'));
    updPix();
  } catch (e) { say('error: ' + (e.message || e), true); }
  finally { c.busy = false; updCmp(); }
}

// ---- black level of the camera: the black_level setting of its driver (Basler: -1 = the one of the .pfs) ----
// A preview with a high level shows where the darkest pixels sit (the noise is not cut), the level that brings them
// just above 0 is then checked by a second preview. The last calibration is remembered with the camera and its
// other settings (gain and exposure change the noise, so the level): one calibration per camera, in this browser.
const BLK = {};   // camera key -> what its calibration says while it runs
function cals() {   // camera key -> {level, sig, t}
  const read = k => { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch (e) { return null; } };
  const all = read('black_cals');
  if (all && typeof all === 'object') return all;
  const one = read('black_cal');   // kept before there was one per camera: the one of the camera its signature names
  try { return one && one.sig !== undefined ? {[JSON.parse(one.sig)[0]]: one} : {}; } catch (e) { return {}; }
}
const calSig = (key, values) => JSON.stringify([key, Object.entries(setEffective(key, values)).filter(([k]) => k !== 'black_level').sort()]);
export function blackUncalibrated(key, values) {   // why the black level of this camera is not a calibrated one ('' when it is)
  if (!hasSetting(key, 'black_level') || (camOf(key) || {}).simulated) return '';
  const c = cals()[key];
  if (!c || c.sig === undefined) return 'the black level of this camera was not calibrated from this browser';
  if (c.sig !== calSig(key, values)) return 'the settings of the camera changed since the calibration of its black level';
  if (String(setEffective(key, values).black_level) !== String(c.level)) return `the black level is not the calibrated one (${c.level})`;
  return '';
}
export function blackText(key, values) {
  const v = setEffective(key, values).black_level;
  return v == null ? '' : Number(v) < 0 ? 'the one of the camera file (.pfs)' : String(v) + (Number(v) === 0 ? ' · at 0 the dark half of the sky noise is cut' : '');
}
export async function blackCalibrate() {
  const key = $('#f_cam').value, values = setValues($('#f_set')), cam = camOf(key) || {}, drv = (driverOf(key) || {}).name;
  if (key in BLK) return;
  if (!hasSetting(key, 'black_level')) return notify('warn', 'Black level: the driver of this camera has no black level setting.');
  if (cam.simulated) return notify('warn', 'Black level: nothing to calibrate on a simulated camera.');
  if (!await ask({title: 'Calibrate the black level?', html: 'Two camera previews of a few seconds, with the <b>settings of this form</b> (gain and exposure change the noise). ' +
      '<b>In the dark only</b>: at night under the sky, or with the cap on. About 30 s, nothing is recorded.', yes: 'Calibrate'})) return;
  const W = ms => new Promise(r => setTimeout(r, ms)), say = t => { BLK[key] = t; updBlack(); };   // drawn when the tab of this camera is the one shown
  const measure = async level => {   // one preview with this level -> where its pixels sit
    let r;
    for (let i = 0; i < 12; i++) {   // the previous preview may still be closing
      r = await api('/api/preview/start', {camera: key, settings: {...values, black_level: String(level)}, minutes: 0.5}, {quiet: true});
      if (!r.error || !/busy|running|does not stop/.test(r.error)) break;
      await W(1000);
    }
    if (r.error) throw new Error(r.error);
    try {
      let m = null, last = '';
      for (let i = 0; i < 25 && !m; i++) {
        await W(1000);
        const j = await (await fetch('/api/black/measure?camera=' + encodeURIComponent(key))).json();
        if (j.error) { last = j.error; continue; }
        if (j.frame >= 5 || i > 8) m = j;   // a few frames after the opening of the camera
      }
      if (!m) throw new Error('no frame from the camera (' + last + ')');
      return m;
    } finally { await api('/api/preview/stop', {camera: key}, {quiet: true}); await W(1500); }   // its preview only
  };
  try {
    let probe = 128, m;
    for (;;) {
      say(`calibrating: preview with a level of ${probe}…`);
      m = await measure(probe);
      if (m.low > 0 || probe >= 1024) break;
      probe *= 4;   // still cut at 0 with this level: a much noisier setting
    }
    if (m.low <= 0) throw new Error(`the dark pixels are still at 0 with a level of ${probe}`);
    const spread = m.median - m.low;
    if (m.median > probe + 3 * Math.max(spread, 4)) throw new Error(`the scene is not dark (median ${m.median} for a level of ${probe}): calibrate at night or with the cap on`);
    const up = x => Math.min(4095, Math.max(0, Math.ceil(x / 4) * 4));
    let level = up(probe - m.low + Math.max(8, 0.75 * spread)), v;
    for (let i = 0; ; i++) {
      say(`calibrating: checking a level of ${level}…`);
      v = await measure(level);
      if (v.zero_pct <= 0.001 || i >= 2) break;
      level = up(level + Math.max(4, spread / 2));
    }
    setSetting(drv, 'black_level', String(level), key);   // the fields of this camera (the tab shown may be another one now)
    setTabValue(key, 'black_level', String(level));
    localStorage.setItem('black_cals', JSON.stringify({...cals(), [key]: {level, sig: calSig(key, values), t: Date.now()}}));
    notify(v.zero_pct <= 0.001 ? 'ok' : 'warn', `Black level of ${cam.name || cam.model || key} calibrated: ${level} (pixels at 0: ${num(v.zero_pct, 3)} %, darkest pixels around ${v.low}, median ${v.median}). It is in the settings of the camera: used by the next start and preview.`, 20000);
  } catch (e) { notify('error', `Black level calibration of ${cam.name || cam.model || key}: ` + (e.message || e), 20000); }
  finally { delete BLK[key]; updBlack(); }
}
export function updBlack() {   // the calibration button: only for a driver with a black level, on a real camera
  const key = $('#f_cam').value, on = hasSetting(key, 'black_level') && !(camOf(key) || {}).simulated;
  $('#blkRow').hidden = !on;
  if (!on) return;
  $('#blkCal').disabled = key in BLK;
  if (key in BLK) { $('#blackInfo').textContent = BLK[key]; $('#blackInfo').classList.remove('warnc'); return; }
  const values = setValues($('#f_set')), why = blackUncalibrated(key, values);
  $('#blackInfo').textContent = 'black level: ' + blackText(key, values) + (why ? ' · ' + why : ' · calibrated');
  $('#blkRow').toggleAttribute('data-changed', !!why);   // (Standard: shown as long as it is not calibrated)
  $('#blackInfo').classList.toggle('warnc', Number(setEffective(key, values).black_level) === 0);
}
