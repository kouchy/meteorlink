import {$, api, ask, busy, DEF, esc, fmtDur, notify, setDEF} from '../base/core.js';
import {dtAttach, dtVal, formData} from '../base/datetime.js';
import {levelMark, std} from '../base/level.js';
import {store} from '../base/theme.js';
import {camBusy, fillFolders, nightBase, outPath, tabFolder, updActions} from '../availability.js';
import {tzLabel} from '../header.js';
import {poll} from '../monitor/status.js';
import {blackCalibrate, blackText, blackUncalibrated, cmpMeasure, updBlack, updCmp} from './camera.js';
import {ageFields, ageOn, ageWords} from './ageing.js';
import {codecKeepsAll, codecOn, codecRaw, codecText} from './codec.js';
import {campreFill, camFill, camOf, camScan, driverOf, hasSetting, setCams, setEffective, setFields, setSetting, setValues} from './drivers.js';
import {durMin, durTyped, effPix, fillCodecs, rateNow, untilNow, untilSet, untilUtc, untilVal, updPix} from './kind.js';
import {setKeep, updMode} from './options.js';
import {fpGet, presetFill} from './presets.js';
import {SCHED, nightText, periodText, schedBody, schedEvery, scheduleAll, scheduleOf} from '../schedule.js';
import {TABS, applyTab, camPicked, initTabs, readDom, refreshTab, renderTabs, saveCur} from './tabs.js';

// ---------------- defaults / start ----------------
export async function loadDefaults() {
  const r = await api('/api/defaults');
  if (r.error) { setTimeout(loadDefaults, 5000); return; }
  setDEF(r);
  setCams(r.cameras, r.drivers, {});
  fillFolders();
  $('#f_night').innerHTML = [...new Set([...DEF.nights, DEF.night])].map(x => `<option ${x === DEF.night ? 'selected' : ''}>${x}</option>`).join('');
  if (!$('#f_until').value) untilSet(DEF.until);
  if (!$('#f_cam').dataset.init && DEF.last) {   // the first time: the options of the last night
    if (DEF.last.restart_after_reboot != null) $('#f_reboot').checked = !!DEF.last.restart_after_reboot;
    if (DEF.last.time_log != null) $('#f_timelog').checked = DEF.last.time_log !== false;
    for (const [sel, k] of [['#f_seg', 'segment_s'], ['#f_minfree', 'min_free_gb'], ['#f_ram', 'ram_mb']])   // those of the last night
      if (localStorage.getItem('rec:' + k) == null && DEF.last[k] != null) $(sel).value = DEF.last[k];
    if (localStorage.getItem('rec:disk_full') == null && DEF.last.disk_full === 'stop') $('#f_diskFull').value = 'stop';
    if (localStorage.getItem('campaign') == null && DEF.last.campaign) $('#f_campaign').value = DEF.last.campaign;
  }
  camsChanged(!$('#f_cam').dataset.init && DEF.last && !store('camera') ? DEF.last.camera : null);
  $('#f_cam').dataset.init = '1';
  initTabs();
  $('#tmuxCmd').textContent = DEF.systemd ? `systemctl --user status 'meteorlink-night@*' · journalctl --user -u 'meteorlink-night@*' -f` : `their logs: ${DEF.state_dir}/nights/<camera>/runner_console.log`;
  updUntil();
}
export function camsChanged(want) {   // the camera lists of Start and of the Viewer, after a new look at the drivers
  camFill($('#f_cam'), want || $('#f_cam').value);
  camFill($('#c_cam'), $('#c_cam').value || $('#f_cam').value);
  refreshTab();
  cCamChanged();
}
function cCamChanged() {   // the camera of the Viewer: its driver's settings, its name, saving its file when it has one
  setFields($('#c_set'), $('#c_cam').value, updActions);
  campreFill($('#c_campre'), $('#c_cam').value, $('#c_set'));
  const d = driverOf($('#c_cam').value), c = camOf($('#c_cam').value);
  $('#c_saveRow').style.display = d && d.save_file ? '' : 'none';
  $('#c_nameRow').style.display = c ? '' : 'none';
  if (c) nameFill($('#c_name'), $('#c_nameInfo'), c);
}
function nameFill(input, info, c) {   // the name field of a camera: its own name typed, else what it is called now in grey
  input.value = c.name_from === 'user' ? c.name : '';
  input.placeholder = c.name_from === 'user' ? (c.driver_name || '') : (c.name || '');
  info.textContent = (c.name_from === 'user' ? (c.driver_name ? `its own name: ${c.driver_name}. ` : '')
    : c.name_from === 'driver' ? 'its own name (from its driver). ' : 'a name made of its model and serial number. ')
    + 'The folder of its recordings in a night: <night>/<name>/';
}
async function cSaveName(key = $('#c_cam').value, name = $('#c_name').value.trim()) {   // the name of a camera, for this machine
  const r = await api('/api/camera/name', {key, name});
  if (r.error) return notify('error', 'Name not saved: ' + r.error, 12000);
  notify('ok', name ? `Camera named “${name}”` : 'Camera name removed');
  if (await camScan(false)) camsChanged();
}
export function camChanged() {   // another camera in Start: its driver's settings, codecs, presets
  const key = $('#f_cam').value, d = driverOf(key), c = camOf(key);
  if (key) store('camera', key);
  setFields($('#f_set'), key, () => { updPix(); updBlack(); updMode(); });
  campreFill($('#f_campre'), key, $('#f_set'));
  $('#f_nameRow').style.display = c ? '' : 'none';
  if (c) nameFill($('#f_name'), $('#f_nameInfo'), c);
  $('#f_camDesc').innerHTML = !c ? '' : esc(d ? d.description : '') + (c.simulated ? ' <span class="lvl warn">SIMULATED: not an observation.</span>' : '') +
    (c.port ? ` · ${esc(c.port)}` : '') + (c.note ? ` · ${esc(c.note)}` : '');
  fillCodecs(); presetFill(key); updPix(); updBlack(); updCmp(); updMode();
  levelMark($('#tab-start'));
}
export function untilErr() {   // why the stop time, or the duration typed in its place, cannot be used ('' when it can)
  if (durTyped()) return durMin() ? '' : 'the duration must be a positive number of minutes';
  const v = untilVal();
  if (!v) return '';
  if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$/.test(v) || isNaN(Date.parse(v + 'Z'))) return 'the stop time must be YYYY-mm-ddTHH:MM:SS';
  if (Date.parse(v + 'Z') <= Date.now()) return 'the stop time is in the past';
  return '';
}
// When the night stops, in UTC and in the local time of this computer
const hm = (t, utc) => { const d = new Date(t), p = n => String(n).padStart(2, '0'); return utc ? `${p(d.getUTCHours())}:${p(d.getUTCMinutes())}` : `${p(d.getHours())}:${p(d.getMinutes())}`; };
const stopAt = t => `<b>${hm(t, true)} UTC</b> · <b>${hm(t)} ${esc(tzLabel(t))}</b>`;
function untilDraw() {
  const err = untilErr(), v = untilVal(), t = Date.parse(v + 'Z'), dur = durMin();
  $('#untilInfo').innerHTML = err ? `<span class="lvl error">${esc(err)}</span>`
    : dur ? `→ ${fmtDur(dur * 60)} after the start: started now, the night stops at ${stopAt(Date.now() + dur * 60000)}`
    : v && !isNaN(t) ? `→ ${stopAt(t)}, ${fmtDur((t - Date.now()) / 1000)} from now`
    : 'no stop time and no duration: the night runs until you stop it';
}
export function updUntil() {
  const dur = durTyped(), u = $('#f_until'), btn = u.closest('.dtwrap') && u.closest('.dtwrap').querySelector('.dtbtn');
  u.disabled = !!dur;   // a duration typed: the stop time is not used
  if (dur) u.dataset.unused = '1'; else delete u.dataset.unused;
  if (btn) btn.disabled = !!dur;
  $('#f_untilTz').disabled = !!dur;
  u.classList.toggle('bad', !dur && !!untilErr());
  $('#startForm').elements.duration_min.classList.toggle('bad', !!dur && !!untilErr());
  untilDraw();
  updActions();
}

const pfRows = checks => '<tr><th>check</th><th></th><th>detail</th></tr>' + checks.map(c =>
  `<tr><td>${esc(c.name)}</td><td class="lvl ${c.level}">${c.level === 'ok' ? '✔' : c.level === 'warn' ? '⚠' : '✖'}</td><td class="mono">${esc(c.detail)}</td></tr>`).join('');
async function runPreflight(tab = readDom()) {   // checks for a camera, its settings and the duration set in Start; null if they could not run
  const fd = formData($('#startForm'));
  const nx = schedEvery() ? ((SCHED.preview || {}).nights || [])[0] : null;   // every night: checked for the first night of the schedule
  if (nx) { fd.until = new Date(nx.end * 1000).toISOString().slice(0, 19); fd.night = nx.date; fd.out = ''; }
  else if (schedEvery()) { fd.out = ''; }
  const t = Date.parse((fd.until || '') + 'Z');
  const hours = nx ? (Math.max(0, nx.end - Math.max(Date.now() / 1000, nx.start)) / 3600).toFixed(2)   // the length of that night, not the time to its end
    : !isNaN(t) ? Math.max(0, (t - Date.now()) / 3.6e6).toFixed(2) : fd.duration_min ? (parseFloat(fd.duration_min) / 60).toFixed(2) : '';
  const q = new URLSearchParams({camera: tab.camera || '', settings: JSON.stringify(tab.settings || {}), hours});
  const base = (tab.base || tabFolder(tab) || {}).path;
  if (base) q.set('folder', base);   // the folder of the nights of this camera (a custom output folder is a name inside it)
  if (!fd.out && fd.night) q.set('night', fd.night);
  if (fd.out) q.set('out', fd.out);
  if (fd.min_free_gb) q.set('keep_gb', fd.min_free_gb);
  if (schedEvery()) q.set('schedule', '1');
  if (codecOn(tab)) { q.set('codec', tab.codec); q.set('codec_speed', tab.codec_speed || ''); q.set('segment_s', tab.segment_s || ''); }
  if (fd.keep === 'meteors') {   // Keep = Meteors only: its conditions are a check, and the room is the one of its buffer
    for (const k of ['keep', 'keep_margin_s', 'keep_buffer_min']) q.set(k, fd[k] || '');
    q.set('segment_s', tab.segment_s || ''); q.set('fmdt_preset', tab.fmdt_preset || '');
    if (tab.fmdt_off || DEF.fmdt_built === false) q.set('fmdt_off', '1');
  }
  Object.entries(ageFields(tab)).forEach(([k, v]) => q.set(k, v));   // what becomes of its events later: a check
  const r = await api('/api/preflight?' + q);
  if (r.error) { notify('error', 'Pre-flight checks could not run: ' + r.error); return null; }
  return r.checks || [];
}
// What the confirmation says of one camera, its tab in the form (rateNow, effPix read the form)
function camBlock(x, fd, checks, many) {
  const key = x.camera, cam = camOf(key) || {}, d = driverOf(key) || {}, values = x.settings || {}, real = !cam.simulated;
  const pre = fpGet(x.fmdt_preset), rate = rateNow(), eff = setEffective(key, values);
  const bad = checks.filter(c => c.level === 'error'), warn = checks.filter(c => c.level === 'warn');
  const row = (k, v) => `<tr><td>${k}</td><td class="mono">${esc(v)}</td></tr>`;
  const fmdt = x.fmdt_off || d.fmdt === false || DEF.fmdt_built === false ? 'OFF: no detection during the night' : pre ? `${pre.label || pre.name}${std() ? '' : ` (${pre.name})`}` : 'no preset chosen';
  // Standard: what is not at its default is named, that of the cameras of the other tabs too
  const more = [...Object.entries(values).filter(([k, v]) => String(((d.settings || []).find(s => s.name === k) || {}).default) !== String(v)).map(([k, v]) => `${k}=${v}`), x.compress && x.compress !== $('#f_cmp').dataset.def ? `compression ${x.compress}` : '',
    codecOn(x) ? `codec: ${codecText(x)}` : '',
    x.segment_s && String(x.segment_s) !== '120' ? `segments of ${x.segment_s} s` : '', x.ram_mb ? `RAM pool ${x.ram_mb} MB` : ''].filter(Boolean);
  const changed = more.length ? row('Settings', more.join(' · ')) : '';
  const html = (many ? `<h4 class="camhead">${real ? '⚠ REAL CAMERA' : 'SIMULATED'} · ${esc(cam.name || cam.model || key)}</h4>` : '') +
    (bad.length ? `<p class="lvl error">${bad.length} check${bad.length > 1 ? 's' : ''} of this camera FAILED:</p><table class="pft">${pfRows(bad)}</table>` : '') +
    (warn.length ? `<p class="lvl warn">${warn.length} warning${warn.length > 1 ? 's' : ''} for this camera:</p><table class="pft">${pfRows(warn)}</table>` : '') +
    (real && blackUncalibrated(key, values) ? `<p class="lvl warn">Black level: ${esc(blackUncalibrated(key, values))}. A level too low cuts the dark half of the sky noise for the whole night: cancel and click <b>Calibrate the black level</b> (about 30 s, in the dark).</p>` : '') +
    (std() ? '<table>' + row('Camera', `${cam.name || cam.model || cam.id || '?'}${cam.simulated ? ' · SIMULATED' : ''}`) + row('Detection', fmdt) + changed + '</table>' :
    '<table>' + row('Folder', fd.out ? outPath(fd.out, nightBase()) : `${nightBase()}/${fd.night}/${cam.name || '<camera>'}`) +
    row('Camera', `${cam.model || cam.id || '?'}${cam.serial ? ' SN ' + cam.serial : ''} · ${d.label || cam.driver}${cam.simulated ? ' · SIMULATED' : ''}`) +
    row('Settings', Object.entries(eff).map(([k, v]) => `${k}=${v}`).join(' · ') || '(none)') +
    row('Raw data', `${effPix()} · ${rate ? 'about ' + Math.round(rate) + ' GB/h' : 'rate not given by the driver'}`) +
    row('Compression', x.compress && x.compress !== 'none' ? `${x.compress}, lossless (seg_*.binz)` : 'none (seg_*.bin)') +
    row('Codec', codecText(x)) +
    row('Segments', `${x.segment_s || 120} s each · RAM pool ${x.ram_mb ? x.ram_mb + ' MB' : d.ram_mb ? d.ram_mb + ' MB (driver)' : 'of the driver'}`) +
    (hasSetting(key, 'black_level') && real ? row('Black level', blackText(key, values)) : '') +
    row('FMDT', fmdt) + '</table>');
  return {real, html};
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
  dtAttach($('#f_until'), untilNow); $('#f_until')._dtUtc = untilUtc;
  $('#f_untilTz').options[1].textContent = tzLabel(Date.now());
  if (store('until_tz') === 'local') $('#f_untilTz').value = 'local';
  let tz = $('#f_untilTz').value;
  $('#f_untilTz').onchange = () => {   // the same instant, written in the other time zone
    const to = $('#f_untilTz').value; $('#f_untilTz').value = tz; const utc = untilUtc(); $('#f_untilTz').value = tz = to;
    if (utc) untilSet(utc);
    store('until_tz', to); updUntil(); updMode(); updPix();
  };
  $('#startForm').elements.duration_min.oninput = () => { updUntil(); updPix(); updMode(); };
  setInterval(() => { if ($('#tab-start').classList.contains('active')) untilDraw(); }, 20000);   // the times it gives move with the clock
  $('#f_out').oninput = () => { updActions(); };
  $('#f_night').onchange = () => {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec($('#f_night').value);   // the night: the date of its evening
    if (m) untilSet(new Date(Date.UTC(+m[1], +m[2] - 1, +m[3] + 1)).toISOString().slice(0, 10) + 'T05:45:00');   // the morning after
    updUntil(); updMode();
  };
  $('#f_cam').addEventListener('change', camPicked);
  $('#f_cmp').addEventListener('change', () => { localStorage.setItem('compress', $('#f_cmp').value); updPix(); });
  for (const [sel, k] of [['#f_seg', 'segment_s'], ['#f_minfree', 'min_free_gb'], ['#f_ram', 'ram_mb']]) {   // kept from one night to the next
    $(sel).value = localStorage.getItem('rec:' + k) || '';
    $(sel).addEventListener('input', () => { localStorage.setItem('rec:' + k, $(sel).value.trim()); updPix(); updActions(); });
  }
  $('#f_diskFull').value = localStorage.getItem('rec:disk_full') === 'stop' ? 'stop' : 'pause';
  $('#f_diskFull').addEventListener('change', () => { localStorage.setItem('rec:disk_full', $('#f_diskFull').value); updActions(); });
  $('#f_campaign').value = localStorage.getItem('campaign') || '';   // kept from one start to the next, like the options above
  $('#f_campaign').addEventListener('input', () => localStorage.setItem('campaign', $('#f_campaign').value.trim()));
  $('#f_camScan').onclick = () => busy($('#f_camScan'), async () => { if (await camScan(true)) { camsChanged(); notify('info', 'Cameras listed again'); } });
  $('#c_cam').addEventListener('change', () => { cCamChanged(); updActions(); });
  $('#camName').onclick = () => busy($('#camName'), () => cSaveName());
  $('#f_nameSave').onclick = () => busy($('#f_nameSave'), async () => { await cSaveName($('#f_cam').value, $('#f_name').value.trim()); renderTabs(); updMode(); });
  $('#f_name').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); $('#f_nameSave').click(); } });
  $('#c_name').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); $('#camName').click(); } });
  $('#cmpBtn').onclick = cmpMeasure;
  $('#blkCal').onclick = blackCalibrate;
  $('#pfBtn').onclick = () => busy($('#pfBtn'), preflight);
  $('#startBtn').onclick = () => busy($('#startBtn'), async () => {
    saveCur();
    TABS.busy = true;   // no other tab until the start is done (the checks take seconds)
    try { await startAll(); } finally { TABS.busy = false; renderTabs(); }
  });
  async function startAll() {
    const fd = formData($('#startForm')), tabs = TABS.list.map(x => ({...x, base: tabFolder(x)})), cur = TABS.cur, many = tabs.length > 1;
    const pv0 = SCHED.preview;   // (going through the tabs below asks for the preview of each camera)
    if (schedEvery()) { fd.out = ''; fd.night = '<evening>'; }   // every night: each night in the folder of its evening
    const all = [];
    for (const [i, x] of tabs.entries()) {   // one after the other (they read the GPS)
      $('#startMsg').textContent = `running the pre-flight checks${many ? ` (${i + 1}/${tabs.length})` : ''}…`;
      const c = await runPreflight(x);
      if (!c) { $('#startMsg').textContent = ''; return; }
      all.push(c);
    }
    $('#startMsg').textContent = '';
    // a check said the same way for every camera (the disk, the GPS, the clock) is said once
    const sig = c => [c.name, c.level, c.detail].join('\u0000');
    const cs = new Set(all[0].filter(c => all.every(L => L.some(y => sig(y) === sig(c)))).map(sig));
    const common = all[0].filter(c => cs.has(sig(c))), own = all.map(L => many ? L.filter(c => !cs.has(sig(c))) : []);
    const blocks = [];   // the rows of each camera, read with its tab in the form
    try {
      for (const [i, x] of tabs.entries()) { TABS.cur = i; applyTab(x); blocks.push(camBlock(x, fd, own[i], many)); }
    } finally { TABS.cur = cur; applyTab(TABS.list[cur]); renderTabs(); }
    const nBad = all.flat().filter(c => c.level === 'error').length, real = blocks.filter(b => b.real).length;
    const bad = common.filter(c => c.level === 'error'), warn = common.filter(c => c.level === 'warn');
    const row = (k, v) => `<tr><td>${k}</td><td class="mono">${esc(v)}</td></tr>`;
    const adds = [...new Set(all.flat().filter(c => c.appends).map(c => c.appends))];   // folders that already hold a recording
    const cut = tabs.filter(x => codecOn(x) && !codecKeepsAll(x)), eight = tabs.filter(codecOn).map(x => (camOf(x.camera) || {}).name || x.camera);
    const where = [...new Set(tabs.map(x => (x.base || {}).name).filter(Boolean))];   // the folders of the nights written (each camera its own)
    const html = `<div class="srcbar ${real ? 'camera' : 'demo'}">${real ? `⚠ REAL NIGHT · ${real > 1 ? real + ' REAL CAMERAS record' : 'the REAL CAMERA records'} into ${esc(where.join(' and ') || 'the chosen folder')}`
      : `SIMULATED NIGHT · no real camera`}</div>` +
      (fd.keep === 'meteors' ? `<p class="lvl warn"><b>METEORS ONLY: the images that hold no meteor are REMOVED during the night</b>, once they are ${esc(fd.keep_buffer_min || 60)} min old, ` +
        `and cannot be brought back. Each meteor FMDT finds stays with ${esc(fd.keep_margin_s || 2)} s before and after; a meteor FMDT misses is lost. For a night to keep whole, cancel and choose <b>Full recording</b>.</p>` : '') +
      (ageOn() ? `<p class="lvl warn"><b>OLD EVENTS: ${esc(ageWords().when)}, the raw file of each event is REMOVED</b>, a video in its place (${esc(ageWords().codec)}), compared with it before. ${ageWords().loss ? esc(ageWords().loss[0].toUpperCase() + ageWords().loss.slice(1)) + '.' : 'Every bit of the camera stays.'} It cannot be brought back.${ageWords().some ? ` For ${esc(ageWords().who.join(', '))}: the other cameras write videos already.` : ''} To keep the raw files, cancel and untick <b>Compress the old events</b>.</p>` : '') +
      (eight.length ? `<p class="lvl warn"><b>${cut.length ? 'FEWER BITS, NO WAY BACK' : 'VIDEOS IN THE PLACE OF THE RAW FILES'}${eight.length < tabs.length ? ` for ${esc(eight.join(', '))}` : ''}: the raw file of each ${fd.keep === 'meteors' ? 'event' : 'segment'} is REMOVED</b> once its video was compared with it. ` +
        (cut.length ? 'The low bits of the pixels cannot be brought back. ' : 'Every bit of the camera stays. ') + 'To keep the raw files, cancel and choose the codec <b>Raw</b>.</p>' : '') +
      (adds.length ? `<p class="lvl warn"><b>${adds.length > 1 ? 'These folders exist already' : 'This folder exists already'} and ${adds.length > 1 ? 'hold' : 'holds'} a recording:</b> ${adds.map(a => `<span class="mono">${esc(a)}</span>`).join(', ')}. ` +
        `The new acquisition is added to it: nothing is erased, the Viewer shows both one after the other, as one night. For a night of its own, cancel and give another name.</p>` : '') +
      (bad.length ? `<p class="lvl error">${bad.length} pre-flight check${bad.length > 1 ? 's' : ''} FAILED${many ? ' (every camera)' : ''}:</p><table class="pft">${pfRows(bad)}</table>` : '') +
      (warn.length ? `<p class="lvl warn">${warn.length} warning${warn.length > 1 ? 's' : ''}${many ? ' (every camera)' : ''}:</p><table class="pft">${pfRows(warn)}</table>` : '') +
      (!nBad && !all.flat().some(c => c.level === 'warn') ? '<p class="lvl ok">✔ All pre-flight checks passed.</p>' : '') +
      '<table>' + (many && !std() ? row('Cameras', `${tabs.length}, each in its folder ${fd.out ? '' : where.length > 1 ? `<its folder of the nights>/${fd.night}/<its name>` : `${nightBase()}/${fd.night}/<its name>`} with its own night runner`) : '') +
      row('Stops', fd.until ? fd.until + ' UTC · ' + hm(Date.parse(fd.until + 'Z')) + ' ' + tzLabel(Date.parse(fd.until + 'Z')) + ' (in ' + fmtDur((Date.parse(fd.until + 'Z') - Date.now()) / 1000) + ')' : fd.duration_min ? 'after ' + fd.duration_min + ' min' : 'only when you stop it') +
      (fd.campaign ? row('Campaign', fd.campaign + (fd.out && !schedEvery() ? ' (kept in the plan only: a custom output folder has no night.json)' : '')) : '') +
      (std() ? (fd.min_free_gb ? row('Keep free', fd.min_free_gb + ' GB') : '') + (fd.disk_full === 'stop' ? row('Disk full', `the night stops after ${fd.keep === 'meteors' ? 10 + Number(fd.keep_buffer_min || 60) : 10} min without room`) : '') + (fd.out ? row('Folder', fd.out) : '') : row('Keep free', `${fd.min_free_gb || 20} GB on the disk of the night (each camera stops writing its segments below)`) +
      row('Disk full', fd.disk_full === 'stop' ? `the night stops after ${fd.keep === 'meteors' ? 10 + Number(fd.keep_buffer_min || 60) : 10} min without room` : 'the recording waits for room, the detection goes on') +
      row('Keep', fd.keep === 'meteors' ? `METEORS ONLY · margin ${fd.keep_margin_s || 2} s · buffer ${fd.keep_buffer_min || 60} min` : 'the full recording') +
      row('After a reboot', fd.restart_after_reboot ? 'the night starts again by itself' : 'the night stops (an error, not restarted)')) + '</table>' +
      blocks.map(b => b.html).join('');
    if (schedEvery()) return scheduleConfirm(tabs, fd, html, nBad, many, pv0);
    if (!await ask({title: nBad ? 'Start anyway?' : adds.length ? 'Add to a folder that exists already?' : many ? `Start ${tabs.length} cameras?` : 'Start the night?', html, danger: nBad > 0,
                    yes: nBad ? 'Start despite the failed checks' : adds.length ? 'Add to the existing recording' : $('#startBtn').textContent.trim(), no: 'Cancel'})) return;
    if (!fd.until) delete fd.until;
    fd.settings = tabs[cur].settings || {};
    if (!many) Object.assign(fd, ageFields(tabs[cur]));
    if (many) fd.cameras = tabs.map(x => ({camera: x.camera, ...ageFields(x), settings: x.settings || {}, compress: x.compress, codec: x.codec, codec_speed: x.codec_speed, segment_s: x.segment_s,
                                          ram_mb: x.ram_mb, fmdt_preset: x.fmdt_preset, fmdt_off: !!x.fmdt_off || DEF.fmdt_built === false, ...(x.base && x.base.path ? {folder: x.base.path} : {})}));
    $('#startMsg').textContent = many ? `starting ${tabs.length} cameras…` : 'starting…';
    const r = await api('/api/start', fd);
    $('#startMsg').textContent = '';
    if (r.results) {   // several cameras: each says its result
      r.results.forEach(x => x.code === 200
        ? notify('ok', `Camera ${x.camera_name || x.camera} started → ${x.out}` + (x.fmdt ? '' : ' · without detection: ' + (x.fmdt_why_off || 'FMDT off')))
        : notify('error', `Camera ${(camOf(x.camera) || {}).name || x.camera} did not start: ${x.error}`, 30000));
      if (r.started) { setKeep('full'); codecRaw(); updMode(); }   // Meteors only and the codec are chosen again at each start
      await poll();
      if (r.started) document.querySelector('nav button[data-tab=mon]').click();
      return;
    }
    if (r.error) { notify('error', 'The night did not start: ' + r.error, 30000); await poll(); return; }
    notify('ok', 'Night started → ' + r.out + (r.fmdt ? '' : ' · without detection: ' + (r.fmdt_why_off || 'FMDT off')));
    setKeep('full'); codecRaw(); updMode();
    await poll();
    document.querySelector('nav button[data-tab=mon]').click();
  }
  async function scheduleConfirm(tabs, fd, html, nBad, many, pv) {   // every night: a schedule per camera; pv: the nights computed when Start was clicked
    const p = pv || {}, nx = (p.nights || [])[0], v = {...schedBody()};
    v.margin_s = (v.margin_min || 0) * 60;
    const again = tabs.filter(x => scheduleOf(x.camera)).map(x => (camOf(x.camera) || {}).name || x.camera);
    const top = `<p><b>${many ? `Each of the ${tabs.length} cameras records` : 'The camera records'} a night every evening by itself</b>, from dusk to dawn: ${periodText(v)}.<br>` +
      (nx ? `${!nx.now ? 'First night' : camBusy($('#f_cam').value) ? 'The night going on, already being recorded' : 'The night going on starts at once'}: ${nightText(nx)}. ` : '') +
      `The checks below are those of this first night; each evening they are made again.<br>The nights go on when this page is closed, when the dashboard stops and after a restart of the machine. ` +
      `To end them: <b>Stop</b> in the header, or Monitor, Scheduled nights.</p>` +
      (again.length ? `<p class="lvl warn">${esc(again.join(', '))}: ${again.length > 1 ? 'these cameras have' : 'this camera has'} a schedule already. The new one replaces it: a night that records now goes on, the new choices are for the next night.</p>` : '');
    if (!await ask({title: nBad ? 'Schedule anyway?' : many ? `Schedule ${tabs.length} cameras?` : 'Schedule the nights?', html: top + html.replace(/<tr><td>Stops<\/td>.*?<\/tr>/, '').replace(/<tr><td>After a reboot<\/td>.*?<\/tr>/, ''),
                    danger: nBad > 0, yes: nBad ? 'Schedule despite the failed checks' : $('#startBtn').textContent.trim(), no: 'Cancel'})) return;
    $('#startMsg').textContent = 'making the schedule…';
    const res = await scheduleAll(tabs, fd);
    $('#startMsg').textContent = '';
    let ok = 0;
    res.forEach(({camera, r}) => {
      const name = r.camera_name || (camOf(camera) || {}).name || camera;
      if (r.error) notify('error', `Camera ${name}: not scheduled: ${r.error}`, 30000);
      else { ok++; notify('ok', `Camera ${name} scheduled: next night ${r.next ? r.next.date + ', ' + String(r.next.start).slice(11, 16) + ' → ' + String(r.next.end).slice(11, 16) + ' UTC' : 'to come'}`); }
    });
    if (ok) { setKeep('full'); codecRaw(); updMode(); }
    await poll();
    if (ok) document.querySelector('nav button[data-tab=mon]').click();
  }
  // ---------------- camera config (the Viewer) ----------------
  $('#camBtn').onclick = () => busy($('#camBtn'), async () => {
    $('#camOut').textContent = 'configuring the camera…';
    const r = await api('/api/configure', {camera: $('#c_cam').value, settings: setValues($('#c_set'))});
    $('#camOut').textContent = r.error ? 'ERROR: ' + r.error : `$ ${r.cmd}\n\n${r.output}\n${r.ok ? 'OK' : 'FAILED'}`;
    $('#camOut').toggleAttribute('data-changed', !!r.error || !r.ok);   // (Standard: the output of what failed is not hidden)
    if (r.error || !r.ok) notify('error', 'Camera not configured: ' + (r.error || 'the driver refused, see the output'));
    else notify('ok', 'Camera configured');
  });
  $('#camReset').onclick = () => busy($('#camReset'), async () => {   // the fields of the camera back to their defaults, then applied
    const key = $('#c_cam').value, d = driverOf(key);
    if (!d) return;
    (d.settings || []).filter(s => s.applies === 'camera' && !(d.files || {})[s.name]).forEach(s => setSetting(d.name, s.name, '', key));
    $('#camOut').textContent = d.reset ? 'putting the controls of the camera back to their defaults…' : 'configuring the camera with the defaults…';
    const r = await api('/api/configure', {camera: key, settings: setValues($('#c_set')), reset: !!d.reset});
    $('#camOut').textContent = r.error ? 'ERROR: ' + r.error : `$ ${r.cmd}\n\n${r.output}\n${r.ok ? 'OK' : 'FAILED'}`;
    $('#camOut').toggleAttribute('data-changed', !!r.error || !r.ok);   // (Standard: the output of what failed is not hidden)
    if (r.error || !r.ok) notify('error', 'Camera not reset: ' + (r.error || 'the driver refused, see the output'));
    else notify('ok', d.reset ? 'Camera controls back to their defaults' : 'Camera configured with the defaults');
  });
  $('#camSave').onclick = () => busy($('#camSave'), async () => {   // configure, then its file (a .pfs) saved
    const key = $('#c_cam').value, d = driverOf(key), name = $('#c_saveName').value.trim();
    if (!d || !name) { notify('error', 'Type a name for the file'); return; }
    $('#camOut').textContent = 'configuring the camera, then saving its configuration…';
    const r = await api('/api/configure', {camera: key, settings: setValues($('#c_set')), save_name: name});
    $('#camOut').textContent = r.error ? 'ERROR: ' + r.error : `$ ${r.cmd}\n\n${r.output}\n${r.ok ? 'OK, saved: ' + r.saved : 'FAILED'}`;
    if (r.error || !r.ok) { notify('error', 'Not saved: ' + (r.error || 'the driver refused, see the output')); return; }
    if (r.files) d.files = r.files;
    setSetting(d.name, r.save_setting, r.saved, key);   // the file saved becomes the one used, in Start too (this camera)
    refreshTab(); cCamChanged();
    notify('ok', 'Camera configuration saved: ' + r.saved);
  });
}
