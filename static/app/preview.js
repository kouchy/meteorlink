import {$, api, busy, esc, notify, sleep, ST} from './base/core.js';
import {PV_STOPPING, pvOf, updActions} from './availability.js';
import {poll} from './monitor/status.js';
import {rFitCanvas} from './replay/overlays.js';
import {dockAdd} from './replay/panels.js';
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
  // the camera list of the bar: the cameras of the Camera panel, ● when previewed now, REAL for a real one (no banner
  // over the image in a preview: this list says which camera is shown)
  const on = new Set(L.map(x => x.camera));
  const html = [...$('#c_cam').options].filter(o => o.value).map(o => {
    const c = camOf(o.value) || {};
    return `<option value="${esc(o.value)}">${on.has(o.value) ? '● ' : ''}${esc(c.name || c.model || o.value)}${c.simulated ? '' : ' · REAL'}</option>`;
  }).join('');
  if ($('#prevCam').dataset.html !== html) { $('#prevCam').innerHTML = html; $('#prevCam').dataset.html = html; }
  if ($('#prevCam').value !== key) $('#prevCam').value = key;
  $('#prevStopAll').hidden = L.length < 2;
  updActions();   // Start preview: updActions says why it cannot start
  $('#r_srcbar').style.display = 'none';   // the button of the camera says which one is shown, real or simulated
  if (!cur) $('#r_info').textContent = '';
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
    $('#r_info').textContent = `${meta.segment} #${meta.frame_in_segment} · ${meta.w}x${meta.h} ${meta.fmt} · 1/${meta.scale} · levels ${meta.black}-${meta.white}` +
      ` · p50 ${meta.p50} p99 ${meta.p99} max ${meta.max} · at 0 ${meta.zero_pct}% · saturated ${meta.saturated_pct}% · ${Math.round(performance.now() - t0)} ms`;
  } catch (e) { $('#r_info').textContent = 'error: ' + e; }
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
  $('#prevCam').addEventListener('change', () => {   // the camera of the bar is the camera of the panel
    if ($('#prevCam').value === $('#c_cam').value) return;
    $('#c_cam').value = $('#prevCam').value;
    $('#c_cam').dispatchEvent(new Event('change'));
  });
  $('#c_cam').addEventListener('change', () => { if (R.src && R.src.kind === 'preview') { rPreviewInfo(); rFetchPreview(); } });
}
