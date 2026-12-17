import {
  $, api, ask, blackText, blackUncalibrated, busy, DEF, esc, fmtDur, notify, updBlack, setDEF,
} from '../core.js';
import {dtAttach, dtVal, formData} from '../datetime.js';
import {poll} from '../monitor/status.js';
import {fillDisks, nightBase, selDisk, updActions} from '../availability.js';
import {FP_KEYS, fpValues} from './presets.js';
import {demoFolder, demoRecentlyUsed, effPix, GB_PER_H, updPix} from './kind.js';
import {checkOpts, checkOptsSoon, optErr, optRows, updMode} from './options.js';

// ---------------- defaults / start ----------------
function fillPfs(sel, files, current) {
  sel.innerHTML = files.map(p => `<option value="${esc(p)}" ${p === current ? 'selected' : ''}>${esc(p)}</option>`).join('');
}
export async function loadDefaults() {
  const r = await api('/api/defaults');
  if (r.error) { setTimeout(loadDefaults, 5000); return; }
  setDEF(r);
  fillDisks();
  $('#f_night').innerHTML = [...new Set([...DEF.nights, DEF.night])].map(x => `<option ${x === DEF.night ? 'selected' : ''}>${x}</option>`).join('');
  if (!$('#f_until').value) $('#f_until').value = DEF.until;
  if (!$('#f_camopts').value) $('#f_camopts').value = DEF.cam_opts;
  if (!$('#f_fmdtopts').value) $('#f_fmdtopts').value = DEF.fmdt_opts;
  if (!$('#f_shift').value) $('#f_shift').value = DEF.fmdt_shift;
  if (!$('#f_pix').dataset.init) { $('#f_pix').value = DEF.pixel_format || 'Mono12p'; $('#f_pix').dataset.init = '1'; }
  if (!$('#f_cmp').dataset.init) {   // the codecs this acquisition program was built with; the last choice is kept
    const have = DEF.compress_codecs || ['none'], c = $('#f_cmp');
    for (const o of c.options) { o.disabled = !have.includes(o.value); if (o.disabled) o.textContent += ' — not built in the acquisition program'; }
    const last = localStorage.getItem('compress'); c.value = last && have.includes(last) ? last : 'none'; c.dataset.init = '1';
    c.addEventListener('change', () => { localStorage.setItem('compress', c.value); updPix(); });
  }
  updPix();
  if (!$('#f_black').value) $('#f_black').value = DEF.fmdt_black;
  if (!$('#f_fmdtextra').value) $('#f_fmdtextra').value = DEF.fmdt_extra || '';
  checkOptsSoon();
  $('#rnVars').innerHTML = (DEF.run_night_vars || []).map(v => `<tr><td class="mono">${esc(v.name)}</td><td class="mono">${esc(v.value)}</td></tr>`).join('');
  updDest();
  if (!$('#c_opts').value) $('#c_opts').value = DEF.cam_opts;
  fillPfs($('#f_pfs'), DEF.pfs_files, $('#f_pfs').value || DEF.cam_pfs);
  fillPfs($('#c_pfs'), ['', ...DEF.pfs_files], $('#c_pfs').value || DEF.cam_pfs);
  updBlack();
  $('#c_pfs').options[0].textContent = '(none)';
  updMode();
  $('#pfsDir').textContent = DEF.pfs_dir; $('#tmuxCmd').textContent = DEF.tmux;
  updUntil();
}
export function untilErr() {   // why the stop time cannot be used ('' when it can)
  const v = dtVal($('#f_until'));
  if (!v || $('#f_demo').checked) return '';
  if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$/.test(v) || isNaN(Date.parse(v + 'Z'))) return 'the stop time must be YYYY-mm-ddTHH:MM:SS (UTC)';
  if (Date.parse(v + 'Z') <= Date.now()) return 'the stop time is in the past';
  return '';
}
export function updUntil() {
  const v = dtVal($('#f_until')), err = untilErr(), t = Date.parse(v + 'Z');
  $('#f_until').classList.toggle('bad', !!err);
  $('#untilInfo').innerHTML = err ? `<span class="lvl error">${esc(err)}</span>` : v && !isNaN(t) ? `→ ${fmtDur((t - Date.now()) / 1000)} from now`
    : $('#f_demo').checked ? '' : ($('#startForm').elements.duration_min.value ? '' : 'no stop time and no duration: the night runs until you stop it');
  updActions();
}
  
export function updDest() {
  if (!DEF) return;
  const out = $('#f_out').value.trim() || `${nightBase()}/${$('#f_night').value}`;
  const night = $('#f_out').value.trim() ? out.split('/').filter(Boolean).pop() : $('#f_night').value;
  $('#destInfo').innerHTML = `Writes raw segments, logs and FMDT tracks to <b>${esc(out)}</b>, meteor clips to <b>${esc(out)}/meteors/</b>,` +
    ` FMDT per-frame logs to <b>${esc((DEF.logs_base || '').replace('<night>', night))}</b> (internal disk).`;
}

const pfRows = checks => '<tr><th>check</th><th></th><th>detail</th></tr>' + checks.map(c =>
  `<tr><td>${esc(c.name)}</td><td class="lvl ${c.level}">${c.level === 'ok' ? '✔' : c.level === 'warn' ? '⚠' : '✖'}</td><td class="mono">${esc(c.detail)}</td></tr>`).join('');
async function runPreflight() {   // checks for the raw format and the duration set in Start; null if they could not run
  const fd = formData($('#startForm'));
  const t = Date.parse((fd.until || '') + 'Z');
  const hours = fd.demo ? ((parseFloat(fd.duration_min) || 5) / 60).toFixed(2)   // a demo night lasts its duration, not until the stop time
    : !isNaN(t) ? Math.max(0, (t - Date.now()) / 3.6e6).toFixed(2) : '';
  const dk = (fd.out && !fd.demo ? '' : fd.disk) || '';   // a demo night goes to the chosen disk too
  const r = await api(`/api/preflight?pixfmt=${encodeURIComponent(effPix())}&hours=${hours}` + (dk ? '&disk=' + encodeURIComponent(dk) : '') + (!fd.demo && fd.night ? '&night=' + encodeURIComponent(fd.night) : ''));
  if (r.error) { notify('error', 'Pre-flight checks could not run: ' + r.error); return null; }
  return r.checks || [];
}
export async function preflight() {   // Pre-flight tab
  $('#pf').innerHTML = '<tr><td class="muted">checking… (reading the GPS takes a few seconds)</td></tr>';
  const checks = await runPreflight();
  $('#pf').innerHTML = checks ? pfRows(checks) : '<tr><td class="lvl error">the checks could not run</td></tr>';
  $('#pfTime').textContent = 'checked at ' + new Date().toISOString().slice(11, 19) + 'Z';
  const c = await api('/api/clock'); $('#chrony').textContent = c.error ? '—' : (c.tracking || '') + '\n\n' + (c.sources || '');
}

export const sleep = ms => new Promise(r => setTimeout(r, ms));

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#f_until').oninput = $('#f_until').onchange = updUntil;
  dtAttach($('#f_until'));
  $('#startForm').elements.duration_min.oninput = () => { updUntil(); updMode(); };
  $('#f_out').oninput = updDest;
  $('#f_night').onchange = () => {
    const n = parseInt($('#f_night').value, 10);
    if (n) $('#f_until').value = `2026-12-${String(n + 1).padStart(2, '0')}T05:45:00`; updUntil(); updDest();
  };
  $('#pfBtn').onclick = () => busy($('#pfBtn'), preflight);
  $('#mountBtn').onclick = () => busy($('#mountBtn'), async () => {
    const t = notify('info', 'Mounting the disks…', 60000);
    const r = await api('/api/mount', {}); t.remove();
    if (r.error) notify('error', 'Disks: ' + r.error); else notify('ok', 'Disks: ' + (r.output || 'mounted'));
    await poll(); preflight();
  });
  $('#startBtn').onclick = () => busy($('#startBtn'), async () => {
    const fd = formData($('#startForm'));
    $('#startMsg').textContent = 'running the pre-flight checks…';
    const checks = await runPreflight();
    $('#startMsg').textContent = '';
    if (!checks) return;
    const opti = await checkOpts();
    if (opti.some(i => i.level === 'error')) { notify('error', 'The night cannot start: ' + optErr(), 15000); return; }
    const bad = checks.filter(c => c.level === 'error' && !((fd.emulator || fd.demo) && /Camera USB/.test(c.name)));
    const warn = checks.filter(c => c.level === 'warn');
    const real = !fd.demo && !fd.emulator, pix = effPix();
    const row = (k, v) => `<tr><td>${k}</td><td class="mono">${esc(v)}</td></tr>`;
    const html = `<div class="srcbar ${real ? 'camera' : 'demo'}">${fd.demo ? 'DEMO NIGHT · recorded videos through the camera emulator · the real camera is NOT used'
      : fd.emulator ? 'TEST NIGHT · camera emulator test pattern · the real camera is NOT used' : `⚠ REAL NIGHT · the REAL CAMERA records onto ${esc((selDisk() || {}).name || 'the chosen disk')}`}</div>` +
      (real && demoRecentlyUsed() ? '<p class="lvl warn">You were using the demo a moment ago: this starts the REAL camera, not the demo videos. For a demo, cancel and tick "Demo night".</p>' : '') +
      (bad.length ? `<p class="lvl error">${bad.length} pre-flight check${bad.length > 1 ? 's' : ''} FAILED:</p><table>${pfRows(bad)}</table>` : '') +
      (warn.length ? `<p class="lvl warn">${warn.length} warning${warn.length > 1 ? 's' : ''}:</p><table>${pfRows(warn)}</table>` : '') +
      (!bad.length && !warn.length ? '<p class="lvl ok">✔ All pre-flight checks passed.</p>' : '') +
      (real && blackUncalibrated(fd) ? `<p class="lvl warn">Black level: ${esc(blackUncalibrated(fd))}. A level too low cuts the dark half of the sky noise for the whole night: cancel and click <b>Calibrate</b> (Camera, about 30 s, in the dark).</p>` : '') +
      (opti.length ? `<p class="lvl warn">${opti.length} warning${opti.length > 1 ? 's' : ''} on the options typed by hand:</p>${optRows(opti)}` : '') +
      '<table>' + row('Folder', fd.demo ? (fd.out || demoFolder() + '  (named after the UTC start time)') : (fd.out || nightBase() + '/' + fd.night)) +
      row('Stops', fd.demo ? (fd.duration_min || 5) + ' min after the start (demo)' : fd.until ? fd.until + ' UTC (in ' + fmtDur((Date.parse(fd.until + 'Z') - Date.now()) / 1000) + ')' : fd.duration_min ? 'after ' + fd.duration_min + ' min' : 'only when you stop it') +
      row('Compression', fd.compress && fd.compress !== 'none' ? `${fd.compress}, lossless (seg_*.binz)` : 'none (seg_*.bin)') +
      row('Raw format', `${pix === 'Mono8' ? '8-bit (Mono8)' : pix === 'Mono12p' ? '12-bit (Mono12p)' : pix} · about ${GB_PER_H[pix] || '?'} GB/h`) +
      (fd.demo || fd.emulator ? '' : row('Black level', blackText(fd.cam_pfs, fd.black_level))) +
      row('Camera', fd.demo ? `demo videos (${DEF.demo_format || '?'}) played by the camera emulator at 25 fps` : fd.cam_opts + (fd.emulator ? '  (EMULATOR)' : '')) +
      row('FMDT', `${FP_KEYS.map(k => $('#s_' + k).value).join(' / ')} (${$('#s_preset').selectedOptions[0].textContent}) · shift ${fd.fmdt_shift || 'auto'} · black ${fd.fmdt_black || 'auto'}`) + '</table>';
    if (!await ask({title: bad.length ? 'Start anyway?' : 'Start the night?', html, danger: bad.length > 0,
                    yes: bad.length ? 'Start despite the failed checks' : $('#startBtn').textContent.trim(), no: 'Cancel'})) return;
    if (!fd.until) delete fd.until;
    fd.fmdt_preset = $('#s_preset').value; fd.fmdt_params = fpValues('s');
    $('#startMsg').textContent = 'starting…';
    const r = await api('/api/start', fd);
    $('#startMsg').textContent = '';
    if (r.error) { notify('error', 'The night did not start: ' + r.error, 30000); await poll(); return; }
    notify('ok', 'Night started → ' + r.out);
    await poll();
    document.querySelector('nav button[data-tab=mon]').click();
  });
  // ---------------- camera config ----------------
  $('#camBtn').onclick = () => busy($('#camBtn'), async () => {
    const fd = formData($('#camForm'));
    $('#camOut').textContent = 'configuring the camera…';
    const r = await api('/api/configure', fd);
    $('#camOut').textContent = r.error ? 'ERROR: ' + r.error : `$ ${r.cmd}\n\n${r.output}\n${r.ok ? (r.saved ? 'saved: ' + r.saved : 'OK') : 'FAILED (rc ' + r.rc + ')'}`;
    if (r.error || !r.ok) notify('error', 'Camera not configured: ' + (r.error || 'basler_meteor_night failed (rc ' + r.rc + '), see the output'));
    else notify('ok', 'Camera configured' + (r.saved ? ', saved as ' + r.saved : ''));
    if (r.saved) loadDefaults();
  });
}
