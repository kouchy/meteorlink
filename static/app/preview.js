import {$, api, busy, esc, notify, placePop, sleep, ST} from './base/core.js';
import {camBusy, PV_STOPPING, pvOf, updActions} from './availability.js';
import {poll} from './monitor/status.js';
import {pack, packName, rBitmap, rFitCanvas, rNew, rPaint} from './replay/overlays.js';
import {dockAdd} from './replay/panels.js';
import {R} from './replay/source.js';
import {camOf, setValues} from './start/drivers.js';

// What the Viewer tab shows of the campaign itself, on top of the recorded nights that replay/ displays:
// the camera preview: a preview per camera, several at once; the image is the one of the camera chosen in the Camera
// panel (c_cam), the buttons above it show each camera previewed now.
// ---- camera preview source: the camera itself when no night runs (nothing kept, so no timeline)
export function rPreviewInfo() {
  R.info = {total: 0, live: false, bands: [], detected: [], expected: [], preview: true, fps: R.info && R.info.preview ? R.info.fps : undefined};   // (fps: said by each image)
  $('#r_live').style.display = 'none';
  $('#r_periodL').style.display = '';
  $('#r_list').innerHTML = ''; $('#r_listNote').textContent = '';
  const L = ((ST && ST.preview) || {}).list || [], key = $('#c_cam').value, cur = pvOf(key);
  camMenu();
  $('#prevStopAll').hidden = L.length < 2;
  updActions();   // Start preview: updActions says why it cannot start
  $('#r_srcbar').style.display = 'none';   // the button of the camera says which one is shown, real or simulated
  if (!cur) { $('#r_info').textContent = ''; $('#r_info').removeAttribute('data-changed'); }
}
// The menu Camera ▾ of the toolbar: the cameras of the Camera panel, what each does now (a preview, a night), real or
// simulated; a click shows it (no banner over the image in a preview: the button names the camera shown)
const camName = key => { const c = camOf(key) || {}; return c.name || c.model || key; };
function camMenu() {
  const key = $('#c_cam').value, on = new Set((((ST && ST.preview) || {}).list || []).map(x => x.camera));
  const rows = [...$('#c_cam').options].filter(o => o.value).map(o => {
    const c = camOf(o.value) || {}, night = camBusy(o.value);
    const st = night ? `<span class="lvl err">● recording a night</span>` : on.has(o.value) ? `<span class="lvl ok">● preview</span>` : '<span class="muted">idle</span>';
    return `<button type="button" class="camrow${o.value === key ? ' on' : ''}" data-key="${esc(o.value)}"><b>${esc(camName(o.value))}</b>` +
      `<span class="muted">${esc(c.simulated ? 'simulated' : [c.model, c.serial].filter(Boolean).join(' ') || 'real')}</span>${st}</button>`;
  }).join('') || '<p class="note">no camera: the drivers see none</p>';
  if ($('#r_camList').dataset.html !== rows) { $('#r_camList').innerHTML = rows; $('#r_camList').dataset.html = rows; }
  const n = camBusy(key) ? ' ●' : on.has(key) ? ' ●' : '';
  $('#r_camBtn').innerHTML = `Camera: ${esc(key ? camName(key) : 'none')}${n} ▾`;
  $('#r_camBtn').classList.toggle('rec', !!camBusy(key));
}
function camPop(open) { const p = $('#r_camPop'); p.hidden = !open; $('#r_camBtn').classList.toggle('primary', open); if (open) { camMenu(); placePop(p, $('#r_camBtn')); } }
const PVQ = {seq: 0, shown: 0};   // several images may be on their way (the live loop asks ahead): shown in the order asked
export async function rFetchPreview() {
  const key = $('#c_cam').value, seq = ++PVQ.seq;
  if (!pvOf(key)) return;   // this camera is not previewed (rPreviewInfo says so)
  const q = new URLSearchParams({camera: key, scale: $('#r_scale').value, gain: $('#r_gain').value, stretch: $('#r_stretch').value, auto: $('#r_auto').checked ? '1' : '0', _: Date.now()});
  if (pack()) q.set('pack', pack());   // Image ▾ Transfer compress: the compact form, as for a night
  const t0 = performance.now();
  try {
    const r = await fetch('/api/frame.png?' + q).catch(() => null);
    if (!r || !r.ok) $('#r_info').setAttribute('data-changed', '');
    if (!r) { $('#r_info').textContent = 'no answer from the dashboard'; return; }
    if (!r.ok) { $('#r_info').textContent = 'waiting for a frame: ' + ((await r.json().catch(() => ({}))).error || r.status); return; }
    const meta = JSON.parse(r.headers.get('X-Frame-Meta') || '{}'), t1 = performance.now();
    if (!R.src || R.src.kind !== 'preview' || $('#c_cam').value !== key) return;   // another camera chosen meanwhile
    const buf = await r.arrayBuffer(), t2 = performance.now(), tm = {wait: t1 - t0, down: t2 - t1}, img = await rBitmap(buf, meta, tm), t3 = performance.now();
    if (!R.src || R.src.kind !== 'preview' || $('#c_cam').value !== key || seq < PVQ.shown) return;   // (a newer one is already shown)
    PVQ.shown = seq;
    R.img = img; R.meta = meta; rNew(meta); if (meta.fps) R.info.fps = meta.fps;   // the frame rate of this camera: what "native" means
    const c = $('#r_img'), b = R.img;
    if (c.width !== b.width || c.height !== b.height) { c.width = b.width; c.height = b.height; rFitCanvas(); }
    const x = c.getContext('2d'); x.setTransform(1, 0, 0, 1, 0, 0); rPaint(x, b, b.width, b.height);   // (a night may have left its scale: draw.js)
    $('#r_info').removeAttribute('data-changed');   // (Standard, base/level.js: hidden only while it says which frame is shown)
    $('#r_info').textContent = `${meta.segment} #${meta.frame_in_segment} · ${meta.w}x${meta.h} ${meta.fmt} · 1/${meta.scale} · levels ${meta.black}-${meta.white}` +
      ` · p50 ${meta.p50} p99 ${meta.p99} max ${meta.max} · at 0 ${meta.zero_pct}% · saturated ${meta.saturated_pct}% · ${buf.byteLength < 10000 ? (buf.byteLength / 1000).toFixed(1) : Math.round(buf.byteLength / 1000)} kB ${packName(meta)} · ${Math.round(performance.now() - t0)} ms`;
    R.tm = {...tm, draw: performance.now() - t3, kb: buf.byteLength / 1000, srv: meta.srv, pack: packName(meta)};   // where the time went (the bubble of the refresh)
  } catch (e) { $('#r_info').setAttribute('data-changed', ''); $('#r_info').textContent = 'error: ' + e; }
}
// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  // the camera settings: a panel as the ground truth and the list, under the preview or beside it (app/replay/panels.js)
  dockAdd('cs', {bar: '#r_right', home: '#cs_dockB', key: 'cs_dock', w: 420});
  $('#prevStart').onclick = () => busy($('#prevStart'), async () => {
    const key = $('#c_cam').value, t = notify('info', 'Opening the camera…', 60000);
    const r = await api('/api/preview/start', {camera: key, settings: setValues($('#c_set')), minutes: parseFloat($('#p_min').value)}); t.remove();
    if (r.error) notify('error', 'Preview not started: ' + r.error);
    else notify('ok', `Preview of ${(camOf(key) || {}).name || key} running: it stops by itself after ${$('#p_min').value} min`);
    await poll(); rPreviewInfo();
  });
  const stop = (btn, camera) => busy(btn, async () => {   // Stop and Restart greyed until the preview has ended
    if (camera) PV_STOPPING.keys.add(camera); else PV_STOPPING.all = true;
    updActions();
    try {
      const r = await api('/api/preview/stop', camera ? {camera} : {});
      if (r.error) notify('error', 'Preview not stopped: ' + r.error);
      else notify('info', camera ? `Preview of ${(camOf(camera) || {}).name || camera} stopped, camera released` : 'Every preview stopped, cameras released');
      await sleep(800); await poll(); rPreviewInfo();
    } finally {
      if (camera) PV_STOPPING.keys.delete(camera); else PV_STOPPING.all = false;
      updActions();
    }
  });
  $('#prevStop').onclick = () => stop($('#prevStop'), $('#c_cam').value);
  $('#prevStopAll').onclick = () => stop($('#prevStopAll'), null);
  $('#r_camBtn').onclick = e => { e.stopPropagation(); camPop($('#r_camPop').hidden); };
  $('#r_camList').addEventListener('click', e => {   // the camera of the menu is the camera of the panel
    const b = e.target.closest('.camrow'); if (!b) return;
    camPop(false);
    if (b.dataset.key === $('#c_cam').value) return;
    $('#c_cam').value = b.dataset.key;
    $('#c_cam').dispatchEvent(new Event('change'));
  });
  document.addEventListener('click', e => { if (!$('#r_camPop').hidden && !e.target.closest('#r_camPop') && !e.target.closest('#r_camBtn')) camPop(false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#r_camPop').hidden) { e.stopPropagation(); camPop(false); } }, true);
  ['resize', 'scroll'].forEach(ev => window.addEventListener(ev, () => placePop($('#r_camPop'), $('#r_camBtn')), {passive: true}));
  $('#c_cam').addEventListener('change', () => { if (R.src && R.src.kind === 'preview') { rPreviewInfo(); rFetchPreview(); } });
}
