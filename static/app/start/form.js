import {$, api, ask, busy, DEF, esc, fmtDur, notify, setDEF} from '../base/core.js';
import {dtAttach, dtVal, formData} from '../base/datetime.js';
import {store} from '../base/theme.js';
import {camBusy, fillFolders, nightBase, selFolder, updActions} from '../availability.js';
import {poll} from '../monitor/status.js';
import {blackCalibrate, blackText, blackUncalibrated, cmpMeasure, updBlack} from './camera.js';
import {CAMS, camFill, camLabel, camOf, camScan, driverOf, hasSetting, setCams, setEffective, setFields, setSetting, setValues} from './drivers.js';
import {effPix, fillCodecs, rateNow, updPix} from './kind.js';
import {updMode} from './options.js';
import {fpGet, presetFill} from './presets.js';

// ---------------- defaults / start ----------------
export async function loadDefaults() {
  const r = await api('/api/defaults');
  if (r.error) { setTimeout(loadDefaults, 5000); return; }
  setDEF(r);
  setCams(r.cameras, r.drivers, {});
  fillFolders();
  $('#f_night').innerHTML = [...new Set([...DEF.nights, DEF.night])].map(x => `<option ${x === DEF.night ? 'selected' : ''}>${x}</option>`).join('');
  if (!$('#f_until').value) $('#f_until').value = DEF.until;
  if (!$('#f_cam').dataset.init && DEF.last) {   // the first time: the options of the last night
    if (DEF.last.restart_after_reboot != null) $('#f_reboot').checked = !!DEF.last.restart_after_reboot;
    if (DEF.last.gps_log != null) $('#f_gps').checked = DEF.last.gps_log !== false;
    for (const [sel, k] of [['#f_seg', 'segment_s'], ['#f_minfree', 'min_free_gb'], ['#f_ram', 'ram_mb']])   // those of the last night
      if (localStorage.getItem('rec:' + k) == null && DEF.last[k] != null) $(sel).value = DEF.last[k];
  }
  camsChanged(!$('#f_cam').dataset.init && DEF.last && !store('camera') ? DEF.last.camera : null);
  $('#f_cam').dataset.init = '1';
  $('#tmuxCmd').textContent = DEF.systemd ? `systemctl --user status 'meteorlink-night@*' · journalctl --user -u 'meteorlink-night@*' -f` : `their logs: ${DEF.state_dir}/nights/<camera>/runner_console.log`;
  updDest();
  updUntil();
}
export function camsChanged(want) {   // the camera lists of Start and of Camera / Replay, after a new look at the drivers
  camFill($('#f_cam'), want || $('#f_cam').value);
  camFill($('#c_cam'), $('#c_cam').value || $('#f_cam').value);
  camChanged();
  cCamChanged();
}
function cCamChanged() {   // the camera of Camera / Replay: its driver's settings, its name, saving its file when it has one
  setFields($('#c_set'), $('#c_cam').value, updActions);
  const d = driverOf($('#c_cam').value), c = camOf($('#c_cam').value);
  $('#c_saveRow').style.display = d && d.save_file ? '' : 'none';
  $('#c_nameRow').style.display = c ? '' : 'none';
  if (c) {
    $('#c_name').value = c.name_from === 'user' ? c.name : '';
    $('#c_name').placeholder = c.name_from === 'user' ? (c.driver_name || '') : (c.name || '');
    $('#c_nameInfo').textContent = (c.name_from === 'user' ? (c.driver_name ? `its own name: ${c.driver_name}. ` : '')
      : c.name_from === 'driver' ? 'its own name (from its driver). ' : 'a name made of its model and serial number. ')
      + 'The folder of its recordings in a night: <night>/<name>/';
  }
}
async function cSaveName() {   // the name of the camera of Camera / Replay, for this machine
  const key = $('#c_cam').value, name = $('#c_name').value.trim();
  const r = await api('/api/camera/name', {key, name});
  if (r.error) return notify('error', 'Name not saved: ' + r.error, 12000);
  notify('ok', name ? `Camera named “${name}”` : 'Camera name removed');
  if (await camScan(false)) camsChanged();
}
export function camChanged() {   // another camera in Start: its driver's settings, codecs, presets
  const key = $('#f_cam').value, d = driverOf(key), c = camOf(key);
  fillMore(); updDest();
  if (key) store('camera', key);
  setFields($('#f_set'), key, () => { updPix(); updBlack(); updMode(); });
  $('#f_camDesc').innerHTML = !c ? '' : esc(d ? d.description : '') + (c.simulated ? ' <span class="lvl warn">SIMULATED: not an observation.</span>' : '') +
    (c.port ? ` · ${esc(c.port)}` : '') + (c.note ? ` · ${esc(c.note)}` : '');
  fillCodecs(); presetFill(key); updPix(); updBlack(); updMode();
}
export function untilErr() {   // why the stop time cannot be used ('' when it can)
  const v = dtVal($('#f_until'));
  if (!v) return '';
  if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$/.test(v) || isNaN(Date.parse(v + 'Z'))) return 'the stop time must be YYYY-mm-ddTHH:MM:SS (UTC)';
  if (Date.parse(v + 'Z') <= Date.now()) return 'the stop time is in the past';
  return '';
}
export function updUntil() {
  const v = dtVal($('#f_until')), err = untilErr(), t = Date.parse(v + 'Z');
  $('#f_until').classList.toggle('bad', !!err);
  $('#untilInfo').innerHTML = err ? `<span class="lvl error">${esc(err)}</span>` : v && !isNaN(t) ? `→ ${fmtDur((t - Date.now()) / 1000)} from now`
    : ($('#startForm').elements.duration_min.value ? '' : 'no stop time and no duration: the night runs until you stop it');
  updActions();
}

// Start at the same time: the other cameras that do not record, ticked here (each with the settings of its last night)
export function fillMore() {
  const key = $('#f_cam').value, was = new Set(moreKeys());
  const L = CAMS.list.filter(c => c.key && c.key !== key && !c.problem && !camBusy(c.key));
  $('#f_moreRow').hidden = !L.length || !!$('#f_out').value.trim();   // a folder of its own: one camera
  $('#f_more').innerHTML = L.map(c => `<label class="cb" title="${esc(camLabel(c))}"><input type="checkbox" value="${esc(c.key)}" ${was.has(c.key) ? 'checked' : ''}> ${esc(c.name || c.model || c.id)}${c.simulated ? ' <span class="muted">(simulated)</span>' : ''}</label>`).join(' ');
}
export const moreKeys = () => $('#f_moreRow') && !$('#f_moreRow').hidden ? [...document.querySelectorAll('#f_more input:checked')].map(x => x.value) : [];

export function updDest() {
  if (!DEF) return;
  const cn = (camOf($('#f_cam').value) || {}).name || '<camera>';
  const out = $('#f_out').value.trim() || `${nightBase()}/${$('#f_night').value}/${cn}`;
  $('#destInfo').innerHTML = `Writes the raw segments to <b>${esc(out)}/recording</b>, the logs to <b>${esc(out)}/acquisition</b>, the FMDT runs and meteor clips to <b>${esc(out)}/fmdt</b>,` +
    ` the FMDT per-frame logs to <b>${esc(DEF.logs_base || '')}</b> (internal disk).`;
}

const pfRows = checks => '<tr><th>check</th><th></th><th>detail</th></tr>' + checks.map(c =>
  `<tr><td>${esc(c.name)}</td><td class="lvl ${c.level}">${c.level === 'ok' ? '✔' : c.level === 'warn' ? '⚠' : '✖'}</td><td class="mono">${esc(c.detail)}</td></tr>`).join('');
async function runPreflight() {   // checks for the camera, its settings and the duration set in Start; null if they could not run
  const fd = formData($('#startForm'));
  const t = Date.parse((fd.until || '') + 'Z');
  const hours = !isNaN(t) ? Math.max(0, (t - Date.now()) / 3.6e6).toFixed(2) : fd.duration_min ? (parseFloat(fd.duration_min) / 60).toFixed(2) : '';
  const q = new URLSearchParams({camera: fd.camera || '', settings: JSON.stringify(setValues($('#f_set'))), hours});
  if (!fd.out && fd.folder) q.set('folder', fd.folder);
  if (!fd.out && fd.night) q.set('night', fd.night);
  if (fd.min_free_gb) q.set('keep_gb', fd.min_free_gb);
  const r = await api('/api/preflight?' + q);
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

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#f_until').oninput = $('#f_until').onchange = updUntil;
  dtAttach($('#f_until'));
  $('#startForm').elements.duration_min.oninput = () => { updUntil(); updMode(); };
  $('#f_out').oninput = () => { updDest(); fillMore(); };
  $('#f_more').addEventListener('change', updActions);
  $('#f_night').onchange = () => {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec($('#f_night').value);   // the night: the date of its evening
    if (m) $('#f_until').value = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3] + 1)).toISOString().slice(0, 10) + 'T05:45:00';   // the morning after
    updUntil(); updDest(); updMode();
  };
  $('#f_cam').addEventListener('change', camChanged);
  $('#f_cmp').addEventListener('change', () => { localStorage.setItem('compress', $('#f_cmp').value); updPix(); });
  for (const [sel, k] of [['#f_seg', 'segment_s'], ['#f_minfree', 'min_free_gb'], ['#f_ram', 'ram_mb']]) {   // kept from one night to the next
    $(sel).value = localStorage.getItem('rec:' + k) || '';
    $(sel).addEventListener('input', () => { localStorage.setItem('rec:' + k, $(sel).value.trim()); updPix(); updActions(); });
  }
  $('#f_camScan').onclick = () => busy($('#f_camScan'), async () => { if (await camScan(true)) { camsChanged(); notify('info', 'Cameras listed again'); } });
  $('#c_cam').addEventListener('change', () => { cCamChanged(); updActions(); });
  $('#camName').onclick = () => busy($('#camName'), cSaveName);
  $('#c_name').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); $('#camName').click(); } });
  $('#cmpBtn').onclick = cmpMeasure;
  $('#blkCal').onclick = blackCalibrate;
  $('#pfBtn').onclick = () => busy($('#pfBtn'), preflight);
  $('#startBtn').onclick = () => busy($('#startBtn'), async () => {
    const fd = formData($('#startForm')), key = fd.camera, cam = camOf(key) || {}, d = driverOf(key) || {}, values = setValues($('#f_set')), more = moreKeys();
    $('#startMsg').textContent = 'running the pre-flight checks…';
    const checks = await runPreflight();
    $('#startMsg').textContent = '';
    if (!checks) return;
    const bad = checks.filter(c => c.level === 'error'), warn = checks.filter(c => c.level === 'warn');
    const real = !cam.simulated, pre = fpGet(fd.fmdt_preset), rate = rateNow(), eff = setEffective(key, values);
    const row = (k, v) => `<tr><td>${k}</td><td class="mono">${esc(v)}</td></tr>`;
    const html = `<div class="srcbar ${real ? 'camera' : 'demo'}">${real ? `⚠ REAL NIGHT · the REAL CAMERA records into ${esc((selFolder() || {}).name || 'the chosen folder')}`
      : `SIMULATED NIGHT · ${esc(cam.model || cam.id || '')} · no real camera`}</div>` +
      (bad.length ? `<p class="lvl error">${bad.length} pre-flight check${bad.length > 1 ? 's' : ''} FAILED:</p><table>${pfRows(bad)}</table>` : '') +
      (warn.length ? `<p class="lvl warn">${warn.length} warning${warn.length > 1 ? 's' : ''}:</p><table>${pfRows(warn)}</table>` : '') +
      (!bad.length && !warn.length ? '<p class="lvl ok">✔ All pre-flight checks passed.</p>' : '') +
      (real && blackUncalibrated(key, values) ? `<p class="lvl warn">Black level: ${esc(blackUncalibrated(key, values))}. A level too low cuts the dark half of the sky noise for the whole night: cancel and click <b>Calibrate the black level</b> (about 30 s, in the dark).</p>` : '') +
      '<table>' + row('Folder', fd.out || `${nightBase()}/${fd.night}/${cam.name || '<camera>'}`) +
      (more.length ? row('At the same time', more.map(k => (camOf(k) || {}).name || k).join(', ') + ' · each in its folder, with the settings and FMDT preset of its last night') : '') +
      row('Stops', fd.until ? fd.until + ' UTC (in ' + fmtDur((Date.parse(fd.until + 'Z') - Date.now()) / 1000) + ')' : fd.duration_min ? 'after ' + fd.duration_min + ' min' : 'only when you stop it') +
      row('Camera', `${cam.model || cam.id || '?'}${cam.serial ? ' SN ' + cam.serial : ''} · ${d.label || cam.driver}`) +
      row('Settings', Object.entries(eff).map(([k, v]) => `${k}=${v}`).join(' · ') || '(none)') +
      row('Raw data', `${effPix()} · ${rate ? 'about ' + Math.round(rate) + ' GB/h' : 'rate not given by the driver'}`) +
      row('Compression', fd.compress && fd.compress !== 'none' ? `${fd.compress}, lossless (seg_*.binz)` : 'none (seg_*.bin)') +
      row('Segments', `${fd.segment_s || 120} s each · stops writing them below ${fd.min_free_gb || 20} GB free · RAM pool ${fd.ram_mb ? fd.ram_mb + ' MB' : d.ram_mb ? d.ram_mb + ' MB (driver)' : 'of the driver'}`) +
      (hasSetting(key, 'black_level') && real ? row('Black level', blackText(key, values)) : '') +
      row('FMDT', fd.fmdt_off || d.fmdt === false ? 'OFF: no detection during the night' : pre ? `${pre.label || pre.name} (${pre.name})` : 'no preset chosen') +
      row('After a reboot', fd.restart_after_reboot ? 'the night starts again by itself' : 'the night stops (an error, not restarted)') + '</table>';
    if (!await ask({title: bad.length ? 'Start anyway?' : 'Start the night?', html, danger: bad.length > 0,
                    yes: bad.length ? 'Start despite the failed checks' : $('#startBtn').textContent.trim(), no: 'Cancel'})) return;
    if (!fd.until) delete fd.until;
    fd.settings = values;
    if (more.length) fd.cameras = [key].concat(more);
    $('#startMsg').textContent = more.length ? `starting ${more.length + 1} cameras…` : 'starting…';
    const r = await api('/api/start', fd);
    $('#startMsg').textContent = '';
    if (r.results) {   // several cameras: each says its result
      r.results.forEach(x => x.code === 200
        ? notify('ok', `Camera ${x.camera_name || x.camera} started → ${x.out}` + (x.fmdt ? '' : ' · without detection: ' + (x.fmdt_why_off || 'FMDT off')))
        : notify('error', `Camera ${(camOf(x.camera) || {}).name || x.camera} did not start: ${x.error}`, 30000));
      await poll();
      if (r.started) document.querySelector('nav button[data-tab=mon]').click();
      return;
    }
    if (r.error) { notify('error', 'The night did not start: ' + r.error, 30000); await poll(); return; }
    notify('ok', 'Night started → ' + r.out + (r.fmdt ? '' : ' · without detection: ' + (r.fmdt_why_off || 'FMDT off')));
    await poll();
    document.querySelector('nav button[data-tab=mon]').click();
  });
  // ---------------- camera config (Camera / Replay) ----------------
  $('#camBtn').onclick = () => busy($('#camBtn'), async () => {
    $('#camOut').textContent = 'configuring the camera…';
    const r = await api('/api/configure', {camera: $('#c_cam').value, settings: setValues($('#c_set'))});
    $('#camOut').textContent = r.error ? 'ERROR: ' + r.error : `$ ${r.cmd}\n\n${r.output}\n${r.ok ? 'OK' : 'FAILED'}`;
    if (r.error || !r.ok) notify('error', 'Camera not configured: ' + (r.error || 'the driver refused, see the output'));
    else notify('ok', 'Camera configured');
  });
  $('#camSave').onclick = () => busy($('#camSave'), async () => {   // configure, then its file (a .pfs) saved
    const key = $('#c_cam').value, d = driverOf(key), name = $('#c_saveName').value.trim();
    if (!d || !name) { notify('error', 'Type a name for the file'); return; }
    $('#camOut').textContent = 'configuring the camera, then saving its configuration…';
    const r = await api('/api/configure', {camera: key, settings: setValues($('#c_set')), save_name: name});
    $('#camOut').textContent = r.error ? 'ERROR: ' + r.error : `$ ${r.cmd}\n\n${r.output}\n${r.ok ? 'OK, saved: ' + r.saved : 'FAILED'}`;
    if (r.error || !r.ok) { notify('error', 'Not saved: ' + (r.error || 'the driver refused, see the output')); return; }
    if (r.files) d.files = r.files;
    setSetting(d.name, r.save_setting, r.saved);   // the file saved becomes the one used, in Start too
    camChanged(); cCamChanged();
    notify('ok', 'Camera configuration saved: ' + r.saved);
  });
}
