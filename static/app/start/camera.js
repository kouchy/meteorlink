import {$, api, ask, DEF, notify, num} from '../base/core.js';
import {formData} from '../base/datetime.js';
import {selFolder} from '../availability.js';
import {effPix, updPix} from './kind.js';

// Black level of the camera: one value for the Start form and the camera settings of Camera / Replay, kept in
// localStorage black_level (empty = the value of the .pfs). The note says what the camera will get.
export function blackText(pfs, v) {
  const inPfs = DEF && DEF.pfs_black ? DEF.pfs_black[pfs] : null, eff = v !== '' && v != null ? Number(v) : inPfs;
  return (v !== '' && v != null ? `${Number(v)} (set here)` : inPfs != null ? `${inPfs} (from the .pfs)` : 'as the camera has it') +
    (eff === 0 ? ' · at 0 the dark half of the sky noise is cut' : '');
}
// Compression estimate: measured by the server on the frames being acquired; says what a disk would hold with it.
export const CMP = {};   // codec -> ratio measured last on the camera (Measure the compression)
export async function cmpMeasure() {
  const info = $('#cmpInfo'), btn = $('#cmpBtn');
  btn.disabled = true; info.textContent = 'measuring…'; info.classList.remove('warnc');
  try {
    const r = await (await fetch('/api/compress/estimate')).json();
    if (r.error) { info.textContent = r.error; info.classList.add('warnc'); return; }
    const d = selFolder(), rate = (r.frame_bytes * r.fps * 3600) / 1e9;
    for (const k of ['zstd', 'lz4']) if (r.codecs[k] && r.codecs[k].available) CMP[k] = r.codecs[k].ratio;
    const one = (name, c) => !c.available ? `${name}: ${c.why}` :
      `${name} ÷${num(c.ratio, 2)} → ${num(rate / c.ratio)} GB/h` + (d && d.free_gb != null ? `, ${d.name} holds ≈ ${num(Math.max(0, d.free_gb - 20) / (rate / c.ratio), 1)} h` : '') +
      ` (${c.comp_mbps} MB/s here for ${num(r.need_mbps)} needed${c.comp_mbps < r.need_mbps ? ': TOO SLOW' : ''})`;
    info.textContent = `on ${r.frames} frame${r.frames > 1 ? 's' : ''} of the ${r.source.replace('preview-', 'preview of the ').replace('-', ' ')} (${r.pixel_format}, ${num(rate)} GB/h raw): ` +
      one('lossless zstd', r.codecs.zstd) + ' · ' + one('fast lz4', r.codecs.lz4) +
      (r.zero_pct >= 1 ? ` · ${num(r.zero_pct)} % of the pixels at 0: a clipped sky compresses better than a correct one` : '') +
      (r.real ? '' : ' · not the real camera');
    updPix();
  } catch (e) { info.textContent = 'error: ' + e; info.classList.add('warnc'); }
  finally { btn.disabled = false; }
}
// Black level calibration: a preview with a high level shows where the darkest pixels sit (the noise is not cut),
// the level that brings them just above 0 is then checked by a second preview. Driven by the page, step by step.
// Why the black level of this form is not a calibrated one ('' when it is): the last calibration is remembered with
// the .pfs and the camera options it was made with (gain and exposure change the noise, so the level).
export function blackUncalibrated(fd) {
  let c = null; try { c = JSON.parse(localStorage.getItem('black_cal') || 'null'); } catch (e) {}
  if (!c) return 'the black level was not calibrated from this browser';
  if (c.pfs !== fd.cam_pfs || c.opts !== (fd.cam_opts || '').trim()) return 'the .pfs or the camera options changed since the calibration of the black level';
  if (String(fd.black_level) !== String(c.level)) return `the black level is not the calibrated one (${c.level})`;
  return '';
}
export async function blackCalibrate() {
  const fd = formData($('#startForm')), btn = $('#blkCal'), info = $('#blackInfo');
  if (fd.demo || fd.emulator) return notify('warn', 'Black level: nothing to calibrate on the camera emulator.');
  if (!fd.cam_pfs) return notify('warn', 'Black level: choose a camera .pfs file first, the level is written in a copy of it.');
  if (!await ask({title: 'Calibrate the black level?', html: 'Two camera previews of a few seconds, with the <b>.pfs and the camera options of this form</b> (gain and exposure change the noise). ' +
      '<b>In the dark only</b>: at night under the sky, or with the cap on. About 30 s, nothing is recorded.', yes: 'Calibrate'})) return;
  const W = ms => new Promise(r => setTimeout(r, ms)), say = t => { info.textContent = t; info.classList.remove('warnc'); };
  const measure = async level => {   // one preview with this level -> where its pixels sit
    let r;
    for (let i = 0; i < 12; i++) {   // the previous preview may still be closing
      r = await api('/api/preview/start', {cam_opts: fd.cam_opts, cam_pfs: fd.cam_pfs, black_level: String(level), minutes: 0.5, pixel_format: effPix()}, {quiet: true});
      if (!r.error || !/busy/.test(r.error)) break;
      await W(1000);
    }
    if (r.error) throw new Error(r.error);
    try {
      let m = null, last = '';
      for (let i = 0; i < 25 && !m; i++) {
        await W(1000);
        const j = await (await fetch('/api/black/measure')).json();
        if (j.error) { last = j.error; continue; }
        if (j.frame >= 5 || i > 8) m = j;   // a few frames after the opening of the camera
      }
      if (!m) throw new Error('no frame from the camera (' + last + ')');
      return m;
    } finally { await api('/api/preview/stop', {}, {quiet: true}); await W(1500); }
  };
  btn.disabled = true;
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
    localStorage.setItem('black_cal', JSON.stringify({level, pfs: fd.cam_pfs, opts: fd.cam_opts.trim(), t: Date.now()}));
    const f = $('#f_blk'); f.value = String(level); f.dispatchEvent(new Event('input', {bubbles: true}));
    notify(v.zero_pct <= 0.001 ? 'ok' : 'warn', `Black level calibrated: ${level} (pixels at 0: ${num(v.zero_pct, 3)} %, darkest pixels around ${v.low}, median ${v.median}). It is in the form: used by the next start and preview.`, 20000);
  } catch (e) { updBlack(); notify('error', 'Black level calibration: ' + (e.message || e), 20000); }
  finally { btn.disabled = false; }
}
export function updBlack() {
  for (const [inp, pfs, note] of [['#f_blk', '#f_pfs', '#blackInfo'], ['#c_black', '#c_pfs', '#cBlackInfo']]) {
    const i = $(inp), inPfs = DEF && DEF.pfs_black ? DEF.pfs_black[$(pfs).value] : null;
    if (!i.dataset.init) { i.value = localStorage.getItem('black_level') || ''; i.dataset.init = '1'; }
    i.placeholder = inPfs != null ? String(inPfs) : '';
    i.readOnly = !$(pfs).value; i.dataset.nopfs = i.readOnly ? '1' : '';   // written in a copy of the .pfs: without a file there is nowhere to write it
    if (i.readOnly) { $(note).textContent = 'needs a .pfs file: the level is written in a copy of it'; $(note).classList.remove('warnc'); continue; }
    const eff = i.value !== '' ? Number(i.value) : inPfs;
    $(note).textContent = i.value !== '' ? `instead of ${inPfs != null ? inPfs : '?'} in the .pfs` : inPfs != null ? `in the .pfs: ${inPfs}` : '';
    $(note).classList.toggle('warnc', eff === 0); if (eff === 0) $(note).textContent += ' · clips the sky: see Pixels at 0 in Monitor';
  }
}
