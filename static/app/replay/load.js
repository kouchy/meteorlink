import {$, api, busy, fmtDur, notify, ST} from '../core.js';
import {formData} from '../datetime.js';
import {poll} from '../monitor/status.js';
import {updActions} from '../availability.js';
import {sleep} from '../start/form.js';
import {R, rFps} from './source.js';
import {GT, gtBar, gtKey, gtLoad, rActions, rNightTxt} from './groundtruth.js';
import {rList, rWantOthers} from './list.js';
import {rDrawImage, rDrawTimeline} from './draw.js';
import {rFetch, rFitCanvas} from './overlays.js';
import {FP, fpValues} from '../start/presets.js';
import {markDemoUse} from '../start/kind.js';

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
    c.getContext('2d').drawImage(b, 0, 0);
    $('#r_srcbar').textContent = 'Source: ' + (meta.source_label || meta.source); $('#r_srcbar').style.display = '';
    $('#r_srcbar').className = 'srcbar ' + (meta.source === 'preview-camera' ? 'camera' : meta.source === 'night' ? 'night' : 'demo');
    $('#r_info').textContent = `${meta.segment} #${meta.frame_in_segment} · ${meta.w}x${meta.h} ${meta.fmt} · 1/${meta.scale} · levels ${meta.black}-${meta.white}` +
      ` · p50 ${meta.p50} p99 ${meta.p99} max ${meta.max} · at 0 ${meta.zero_pct}% · saturated ${meta.saturated_pct}% · ${Math.round(performance.now() - t0)} ms`;
  } catch (e) { $('#r_info').textContent = 'error: ' + e; }
}
// The loading bar of a night being opened: shown only if the answer takes more than 0.4 s (the first opening since the
// dashboard started reads the times of every frame); the server tells how far it is. Returns the function that ends it.
function rLoadBar(folder) {
  const el = $('#r_load'), fill = el.querySelector('i'), txt = el.querySelector('span');
  let on = true, busy = false;
  const show = setTimeout(() => { if (on) { fill.style.width = '0'; el.classList.add('wait'); txt.textContent = 'Opening the night…'; el.style.display = ''; } }, 400);
  const poll = setInterval(async () => {
    if (busy) return; busy = true;
    const p = await fetch('/api/replay/progress?folder=' + encodeURIComponent(folder)).then(r => r.json()).catch(() => null);
    busy = false;
    if (!on || !p || p.frac == null) return;
    el.classList.remove('wait'); fill.style.width = Math.round(p.frac * 100) + '%';
    txt.textContent = `Opening the night: ${Math.round(p.frac * 100)} % · ${p.what}`;
  }, 200);
  return () => { on = false; clearTimeout(show); clearInterval(poll); el.style.display = 'none'; el.classList.remove('wait'); };
}
export async function rLoadInfo(reset) {
  if (!R.src) return;
  let I;
  if (R.src.kind === 'demo') {
    const dq = FP ? '?' + new URLSearchParams(fpValues('d')) : '';
    I = await api('/api/demo/info' + dq);
    I.bands = I.videos.map(v => [v.start, v.frames, v.utc]); I.live = false;
  } else {
    // stars & noise are loaded when the image / timeline shows them ("other objects") OR when the list asks for them
    const all = rWantOthers();
    const bar = reset ? rLoadBar(R.src.folder) : null;   // opening a night: several seconds the first time
    try { I = await api(`/api/replay/info?folder=${encodeURIComponent(R.src.folder)}&all=${all ? 1 : 0}`); }
    finally { if (bar) bar(); }
    if (!I.error) I.allLoaded = all;
  }
  if (I.error) { $('#r_info').textContent = 'error: ' + I.error; if (reset && !I.offline) notify('error', 'This mission cannot be opened: ' + I.error); return; }
  const grew = R.info && I.total > R.info.total;
  R.info = I;
  // the list is rebuilt from the server (every 5 s during a night): the FMDT track being selected is a NEW object now,
  // find it again by its name (launch, run, track id), else it would look unselected after a few seconds
  if (GT.trk && !reset) {
    const k = gtKey(GT.trk), L = R.src.kind === 'demo' ? I.tracks || [] : I.detected || [];
    GT.trk = L.find(t => gtKey(t) === k && Math.abs(t.gbeg - GT.trk.gbeg) < 300) || GT.trk;
  }
  if (reset) {
    R.v0 = 0; R.v1 = Math.max(1, I.total); R.follow = !!I.live; R.g = I.live ? I.total - 1 : 0;
  } else if (R.v1 >= (grew ? R.info.total : I.total) - 1 || R.follow) {
    R.v1 = Math.max(R.v1, I.total);   // keep the newest frames in view
  }
  $('#r_live').style.display = I.live ? '' : 'none';
  $('#r_periodL').style.display = I.live ? '' : 'none';
  $('#r_live').className = 'btn ' + (R.follow ? 'danger' : '');
  $('#r_demoPanel').style.display = R.src.kind === 'demo' ? '' : 'none';
  if (R.src.kind === 'demo') { rDemoPanel(I); markDemoUse(); } else if (I.demo) markDemoUse();
  const kind = R.src.kind === 'demo' ? 'demo videos (offline): the original recordings, not a night'
    : `${I.live ? 'RUNNING ' : ''}${I.demo ? 'demo night' : 'night'} ${I.name} · ${I.w}x${I.h} ${I.fmt} · ${I.total} frames (${fmtDur(I.total / rFps())})`;
  $('#r_srcbar').textContent = 'Source: ' + kind;
  $('#r_srcbar').className = 'srcbar ' + (R.src.kind === 'demo' || I.demo ? 'demo' : 'night');
  // a night, real or demo: everything is in the Mission list (kept up to date for the running night); the bar stays
  // for the demo videos (and the camera preview), which no list describes
  $('#r_srcbar').style.display = R.src.kind === 'night' ? 'none' : '';
  if (R.src.kind === 'night' && R.sources) {
    const n = R.sources.nights.find(x => x.folder === R.src.folder), o = $('#r_src').selectedOptions[0];
    if (n && o) o.textContent = (n.running ? `● ${I.live ? 'RUNNING ' : ''}${I.demo ? 'DEMO night' : 'Night'} ` : (I.demo ? 'Demo night ' : 'Night ')) + rNightTxt(n, I.total);
  }
  rList();
  if (R.follow) R.g = I.total - 1;
  rDrawTimeline();
  if (reset || !R.img) rFetch(R.follow ? -1 : R.g); else rDrawImage();   // new tracks drawn on the image shown
  gtBar(); gtLoad(); rActions();
}
function rDemoPanel(I) {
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
