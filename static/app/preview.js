import {$, api, busy, esc, notify, sleep, ST} from './base/core.js';
import {pvOf, updActions} from './availability.js';
import {poll} from './monitor/status.js';
import {rFitCanvas} from './replay/overlays.js';
import {R} from './replay/source.js';
import {camOf, setValues} from './start/drivers.js';

// What the Camera / Replay tab shows of the campaign itself, on top of the recorded nights that replay/ displays:
// the camera preview: a preview per camera, several at once; the image is the one of the camera chosen in the Camera
// panel (c_cam), the buttons above it show each camera previewed now.
// ---- camera preview source: the camera itself when no night runs (nothing kept, so no timeline)
export function rPreviewInfo() {
  R.info = {total: 0, live: false, bands: [], detected: [], expected: [], preview: true};
  $('#r_live').style.display = 'none';
  $('#r_periodL').style.display = '';
  $('#r_list').innerHTML = ''; $('#r_listNote').textContent = '';
  const L = ((ST && ST.preview) || {}).list || [], key = $('#c_cam').value, cur = pvOf(key);
  const html = L.map(x => `<button type="button" data-cam="${esc(x.camera)}" aria-pressed="${x.camera === key}" title="${esc(x.label + (x.remaining_s != null ? ' · stops in ' + Math.round(x.remaining_s / 60) + ' min' : ''))}">◉ ${esc(x.camera_name || x.label)}</button>`).join('');
  if ($('#prevCams').dataset.html !== html) { $('#prevCams').innerHTML = html; $('#prevCams').dataset.html = html; }
  $('#prevCams').hidden = !L.length;
  $('#prevStopAll').hidden = L.length < 2;
  updActions();   // Start preview: updActions says why it cannot start
  if (!cur) {
    $('#r_srcbar').textContent = 'Source: camera preview · ' + (L.length ? `this camera is not previewed (${L.length} other${L.length > 1 ? 's are' : ' is'}: the buttons above)` : 'stopped') + ' · ▶ Start preview opens it with the settings of the Camera panel';
    $('#r_srcbar').className = 'srcbar'; $('#r_srcbar').style.display = '';
    $('#r_info').textContent = '';
  }
}
export async function rFetchPreview() {
  const key = $('#c_cam').value;
  if (!pvOf(key)) return;   // this camera is not previewed (rPreviewInfo says so)
  const q = new URLSearchParams({camera: key, scale: $('#r_scale').value, gain: $('#r_gain').value, stretch: $('#r_stretch').value, auto: $('#r_auto').checked ? '1' : '0', _: Date.now()});
  const t0 = performance.now();
  try {
    const r = await fetch('/api/frame.png?' + q).catch(() => null);
    if (!r) { $('#r_info').textContent = 'no answer from the dashboard'; return; }
    if (!r.ok) { $('#r_info').textContent = 'waiting for a frame: ' + ((await r.json().catch(() => ({}))).error || r.status); return; }
    const meta = JSON.parse(r.headers.get('X-Frame-Meta') || '{}');
    if (!R.src || R.src.kind !== 'preview' || $('#c_cam').value !== key) return;   // another camera chosen meanwhile
    R.img = await createImageBitmap(await r.blob()); R.meta = meta;
    const c = $('#r_img'), b = R.img;
    if (c.width !== b.width || c.height !== b.height) { c.width = b.width; c.height = b.height; rFitCanvas(); }
    const x = c.getContext('2d'); x.setTransform(1, 0, 0, 1, 0, 0); x.drawImage(b, 0, 0);   // (a night may have left its scale: draw.js)
    $('#r_srcbar').textContent = 'Source: ' + (meta.source_label || meta.source); $('#r_srcbar').style.display = '';
    $('#r_srcbar').className = 'srcbar ' + (meta.source === 'preview-camera' ? 'camera' : meta.source === 'night' ? 'night' : 'demo');   // simulated: demo colours
    $('#r_info').textContent = `${meta.segment} #${meta.frame_in_segment} · ${meta.w}x${meta.h} ${meta.fmt} · 1/${meta.scale} · levels ${meta.black}-${meta.white}` +
      ` · p50 ${meta.p50} p99 ${meta.p99} max ${meta.max} · at 0 ${meta.zero_pct}% · saturated ${meta.saturated_pct}% · ${Math.round(performance.now() - t0)} ms`;
  } catch (e) { $('#r_info').textContent = 'error: ' + e; }
}
// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#prevStart').onclick = () => busy($('#prevStart'), async () => {
    const key = $('#c_cam').value, t = notify('info', 'Opening the camera…', 60000);
    const r = await api('/api/preview/start', {camera: key, settings: setValues($('#c_set')), minutes: parseFloat($('#p_min').value)}); t.remove();
    if (r.error) notify('error', 'Preview not started: ' + r.error);
    else notify('ok', `Preview of ${(camOf(key) || {}).name || key} running: it stops by itself after ${$('#p_min').value} min`);
    await poll(); rPreviewInfo();
  });
  const stop = (btn, camera) => busy(btn, async () => {
    const r = await api('/api/preview/stop', camera ? {camera} : {});
    if (r.error) notify('error', 'Preview not stopped: ' + r.error);
    else notify('info', camera ? `Preview of ${(camOf(camera) || {}).name || camera} stopped, camera released` : 'Every preview stopped, cameras released');
    await sleep(800); await poll(); rPreviewInfo();
  });
  $('#prevStop').onclick = () => stop($('#prevStop'), $('#c_cam').value);
  $('#prevStopAll').onclick = () => stop($('#prevStopAll'), null);
  $('#prevCams').addEventListener('click', e => {   // show a camera previewed: it becomes the camera of the panel
    const b = e.target.closest('button[data-cam]');
    if (!b || b.dataset.cam === $('#c_cam').value) return;
    if (![...$('#c_cam').options].some(o => o.value === b.dataset.cam)) return notify('warn', 'This camera is not seen by its driver now');
    $('#c_cam').value = b.dataset.cam;
    $('#c_cam').dispatchEvent(new Event('change'));
  });
  $('#c_cam').addEventListener('change', () => { if (R.src && R.src.kind === 'preview') { rPreviewInfo(); rFetchPreview(); } });
}
