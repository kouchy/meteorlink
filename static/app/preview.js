import {$, api, busy, notify, sleep, ST} from './base/core.js';
import {formData} from './base/datetime.js';
import {updActions} from './availability.js';
import {poll} from './monitor/status.js';
import {rLoadInfo} from './replay/load.js';
import {rFitCanvas} from './replay/overlays.js';
import {R} from './replay/source.js';

// What the Camera / Replay tab shows of the campaign itself, on top of the recorded nights that replay/ displays:
// the camera preview (the camera when no night runs) and the panel of the demo videos.
// ---- camera preview source: the camera itself when no night runs (nothing kept, so no timeline)
export function rPreviewInfo() {
  R.info = {total: 0, live: false, bands: [], detected: [], expected: [], preview: true};
  $('#r_live').style.display = 'none'; $('#r_demoPanel').style.display = 'none';
  $('#r_periodL').style.display = '';
  $('#r_list').innerHTML = ''; $('#r_listNote').textContent = '';
  const p = ST && ST.preview || {};
  $('#prevStop').disabled = !p.running; updActions();   // Start preview: updActions says why it cannot start
  if (!p.running) {
    $('#r_srcbar').textContent = 'Source: camera preview · stopped (▶ Start preview opens the camera with the settings of the Camera panel)';
    $('#r_srcbar').className = 'srcbar'; $('#r_srcbar').style.display = '';
  }
}
export async function rFetchPreview() {
  const q = new URLSearchParams({scale: $('#r_scale').value, gain: $('#r_gain').value, stretch: $('#r_stretch').value, auto: $('#r_auto').checked ? '1' : '0', _: Date.now()});
  const t0 = performance.now();
  try {
    const r = await fetch('/api/frame.png?' + q).catch(() => null);
    if (!r) { $('#r_info').textContent = 'no answer from the dashboard'; return; }
    if (!r.ok) { $('#r_info').textContent = 'waiting for a frame: ' + ((await r.json().catch(() => ({}))).error || r.status); return; }
    const meta = JSON.parse(r.headers.get('X-Frame-Meta') || '{}');
    if (!R.src || R.src.kind !== 'preview') return;
    R.img = await createImageBitmap(await r.blob()); R.meta = meta;
    const c = $('#r_img'), b = R.img;
    if (c.width !== b.width || c.height !== b.height) { c.width = b.width; c.height = b.height; rFitCanvas(); }
    const x = c.getContext('2d'); x.setTransform(1, 0, 0, 1, 0, 0); x.drawImage(b, 0, 0);   // (a night may have left its scale: draw.js)
    $('#r_srcbar').textContent = 'Source: ' + (meta.source_label || meta.source); $('#r_srcbar').style.display = '';
    $('#r_srcbar').className = 'srcbar ' + (meta.source === 'preview-camera' ? 'camera' : meta.source === 'night' ? 'night' : 'demo');
    $('#r_info').textContent = `${meta.segment} #${meta.frame_in_segment} · ${meta.w}x${meta.h} ${meta.fmt} · 1/${meta.scale} · levels ${meta.black}-${meta.white}` +
      ` · p50 ${meta.p50} p99 ${meta.p99} max ${meta.max} · at 0 ${meta.zero_pct}% · saturated ${meta.saturated_pct}% · ${Math.round(performance.now() - t0)} ms`;
  } catch (e) { $('#r_info').textContent = 'error: ' + e; }
}
export function rDemoPanel(I) {
  const a = I.analysis || {};
  $('#d_anaMsg').textContent = a.state === 'running' ? `running FMDT… ${a.done}/${a.total} ${a.current || ''}` :
    a.state === 'error' ? 'ERROR: ' + a.error : (I.analyzed ? `${I.analyzed}/${I.analyzable} videos analyzed with these values · ${I.tracks.filter(t => t.type === 'meteor').length} meteors` : 'not analyzed with these values yet: click Analyze');
  $('#d_analyze').textContent = I.analyzed === I.analyzable && I.analyzable ? 'Re-run FMDT analysis' : 'Analyze the videos with FMDT';
  $('#d_cmd').textContent = I.fmdt_cmd + (ST && ST.night && ST.night.running ? '\n⚠ a night is running: the analysis uses CPU cores for ~15 s' : '');
  if (a.state === 'running') setTimeout(() => { if (R.src && R.src.kind === 'demo') rLoadInfo(false); }, 2000);
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#prevStart').onclick = () => busy($('#prevStart'), async () => {
    const fd = formData($('#camForm'));
    const t = notify('info', 'Opening the camera…', 60000);
    const r = await api('/api/preview/start', {cam_opts: fd.cam_opts, cam_pfs: fd.cam_pfs, black_level: fd.black_level, emulator: fd.emulator, minutes: parseFloat($('#p_min').value), pixel_format: $('#f_pix').value}); t.remove();
    if (r.error) notify('error', 'Preview not started: ' + r.error); else notify('ok', `Preview running: it stops by itself after ${$('#p_min').value} min`);
    await poll(); rPreviewInfo();
  });
  $('#c_emu').addEventListener('change', updActions);
  $('#prevStop').onclick = () => busy($('#prevStop'), async () => {
    const r = await api('/api/preview/stop', {});
    if (r.error) notify('error', 'Preview not stopped: ' + r.error); else notify('info', 'Preview stopped, camera released');
    await sleep(800); await poll(); rPreviewInfo();
  });
}
