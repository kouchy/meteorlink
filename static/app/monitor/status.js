import {ageing} from './ageing.js';
import {$, ageOf, api, ask, busy, CLK, esc, fmtDur, notify, num, PHASE, placePop, renderAlerts, setPHASE, setST, ST} from '../base/core.js';
import {renderSchedules} from '../schedule.js';
import {refreshS} from '../base/refresh.js';
import {PAL, tok, US} from '../base/theme.js';
import {updActions} from '../availability.js';
import {tickClock, tzLabel} from '../header.js';
import {rPreviewInfo} from '../preview.js';
import {roleSet} from '../roles.js';
import {sndCheck} from '../sounds.js';
import {renderEnd, renderLive} from './end.js';
import {meteorsShow} from './meteors.js';
import {rLoadSources, rSrcValue} from '../replay/groundtruth.js';
import {R} from '../replay/source.js';
import {updPix} from '../start/kind.js';

// ---------------- status ----------------
// the level of a tile is also a pictogram: under the red light the colours of ok / warning / error look the same
const lvlIcon = lvl => ({ok: '<ui-icon name="check" size="sm"></ui-icon>', warn: '<ui-icon name="triangle-alert" size="sm"></ui-icon>',
  error: '<ui-icon name="octagon-alert" size="sm"></ui-icon>'})[lvl] || '';
// how long ago, in a few words, as the server says it (timesource.span): 45 s, 12 min, 5 h, 3 days
const agoTxt = s => (s = Math.abs(s || 0), s < 90 ? `${Math.floor(s)} s` : s < 5400 ? `${Math.floor(s / 60)} min` : s < 172800 ? `${Math.floor(s / 3600)} h` : `${Math.floor(s / 86400)} days`);
function tile(k, v, s, lvl, adv) {   // adv: not in the Standard mode, unless it warns (base/level.js)
  return `<div class="tile ${lvl || ''}"${adv ? ` data-adv${lvl === 'warn' || lvl === 'error' ? ' data-changed' : ''}` : ''}><div class="k">${esc(k)}${lvlIcon(lvl)}</div><div class="v">${v}</div><div class="s">${s || ''}</div></div>`;
}
// the bubble of the tile Power: what each USB device of a Raspberry Pi may ask (the tile is drawn again at every status)
function usbPop(open) {
  const pop = $('#usbPop'), btn = $('#usbBtn'), Y = (ST && ST.sys) || {}, u = Y.power && Y.power.usb;
  pop.hidden = !(open && btn && u);
  if (btn) btn.setAttribute('aria-expanded', String(!pop.hidden));
  if (pop.hidden) return;
  const over = u.asked_ma > u.given_ma, row = (k, v, c) => `<tr class="${c || ''}"><td>${k}</td><td class="mono">${v} mA</td></tr>`;
  pop.innerHTML = '<b>What the USB devices may ask</b><table class="usbtab">' +
    [...u.devices].sort((a, b) => b[1] - a[1]).map(d => row(esc(d[0]), d[1])).join('') +
    row('Together', u.asked_ma, 'sum' + (over ? ' over' : '')) + row('The ports give', u.given_ma) + '</table>' +
    '<span class="muted">Not a measure: the most each device says it can ask. It often takes less.</span>' +
    (over ? '<span>If they all ask it at once, a disk or a camera may drop out. Plug one of them into a hub that has its own power supply: what is behind it is not counted.</span>' : '');
  placePop(pop, btn);
}
function spark(canvas, pts, key, color, opts = {}) {
  const dpr = window.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight;
  if (w < 8 || h < 8) return false;   // not laid out (hidden tab): nothing to draw on
  canvas.width = w * dpr; canvas.height = h * dpr;
  const c = canvas.getContext('2d'); c.scale(dpr, dpr); c.clearRect(0, 0, w, h);
  const vals = pts.map(p => p[key]).filter(v => v != null);
  if (vals.length < 2) { c.fillStyle = PAL.chAxis; c.font = US(12) + 'px sans-serif'; c.fillText('no data yet', 8, h / 2); return; }
  let lo = opts.min ?? Math.min(...vals), hi = opts.max ?? Math.max(...vals);
  if (hi - lo < (opts.minSpan || 1e-9)) { const m = (hi + lo) / 2; lo = m - (opts.minSpan || 1) / 2; hi = m + (opts.minSpan || 1) / 2; }
  if (opts.min != null && lo < opts.min) { hi += opts.min - lo; lo = opts.min; }   // a value that cannot be negative: the axis does not go below its floor
  const t0 = pts[0].t, t1 = pts[pts.length - 1].t || t0 + 1;
  c.strokeStyle = color; c.lineWidth = 1.5; c.beginPath();
  pts.forEach((p, i) => {
    if (p[key] == null) return;
    const x = (p.t - t0) / Math.max(1, t1 - t0) * (w - 2) + 1, y = h - 3 - (p[key] - lo) / (hi - lo) * (h - 6);
    i ? c.lineTo(x, y) : c.moveTo(x, y);
  });
  c.stroke();
  c.fillStyle = PAL.chAxis; c.font = US(10) + 'px sans-serif';
  c.fillText(num(hi, opts.d ?? 1), 2, US(10)); c.fillText(num(lo, opts.d ?? 1), 2, h - 2);
}
const CHARTS = [
  ['grab_fps', 'Camera fps', '--ch-1', {minSpan: 2}],
  ['disk_fps', 'Disk write fps', '--ch-2', {minSpan: 2}],
  ['dropped', 'FMDT dropped / 10 s', '--ch-3', {min: 0, minSpan: 1, d: 0}],
  ['pool_used', 'RAM pool used %', '--ch-4', {min: 0, minSpan: 5}],
  ['gaps', 'Camera gaps / 10 s', '--ch-6', {min: 0, minSpan: 1, d: 0}],
  ['black', 'Sky background (FMDT black, raw)', '--ch-7', {min: 0, minSpan: 4, d: 0}],
  ['noise', 'Background noise (robust std, raw)', '--ch-8', {min: 0, minSpan: 1, d: 1}],
  ['cpu', 'CPU used % (all cores)', '--ch-9', {min: 0, max: 100, d: 0}, 'sys'],
  ['ram', 'RAM used GB', '--ch-10', {min: 0, minSpan: 1, d: 1}, 'sys'],
  ['power', 'Power W (last hour)', '--ch-5', {minSpan: 1, d: 1, ifAny: true}, 'power'],   // ifAny: no chart without a sensor
];

// The charts of the Monitor tab, from a status. Drawn only while the tab is shown: a canvas of a hidden tab has no
// size, and what is drawn on it is stretched over the whole chart once the tab comes back; so they are drawn again
// when the tab is entered, and until their first drawing a chart shows a discreet loading line.
export function drawCharts(s) {
  if (!s || !$('#tab-mon').classList.contains('active')) return;
  const n = s.night || {}, a = s.acq || {};
  const H = a.history || [];
  const SH = (s.sys && s.sys.history) || [];
  const PH = s.sys && s.sys.power_hour, PW = PH ? PH.watts.map((v, i) => ({t: PH.t0 + i * PH.step, power: v})) : [];   // the means of 15 s of the last hour
  CHARTS.forEach(c => {
    const data = c[4] === 'sys' ? SH : c[4] === 'power' ? PW : H;
    const o = c[4] === 'sys' && c[0] === 'ram' && s.sys ? Object.assign({}, c[3], {max: s.sys.ram_total_gb}) : c[3];
    const box = $('#cc_' + c[0]).closest('.chart'), has = data.filter(p => p[c[0]] != null).length > 1;
    box.style.display = has || (n.running && !c[3].ifAny) ? '' : 'none';   // idle: only the charts that have something to show
    if (box.style.display === 'none') return;
    if (spark($('#cc_' + c[0]), data, c[0], tok(c[2]), o) !== false) box.classList.remove('loading'); const last = data[data.length - 1];
    $('#cv_' + c[0]).textContent = last ? num(last[c[0]], c[3].d ?? 1) : '';
  });

  $('#chartsH').style.display = [...document.querySelectorAll('#charts .chart')].some(c => c.style.display !== 'none') ? '' : 'none';
}
// ---------------- the camera Monitor shows: one block of the status per camera (its night runner) ----------------
export const MON = {rid: null, raw: null, phases: {}};   // rid: the runner shown ('' the runner of before)
// The encoder of a night kept in videos (campaign/codec.py, info): what it does, what waits, how late, the room it saved
const size = b => b >= 1e12 ? num(b / 1e12, 2) + ' TB' : b >= 1e9 ? num(b / 1e9, b < 1e10 ? 1 : 0) + ' GB' : num(b / 1e6) + ' MB';
function encTile(e) {
  const c = e.codec || {}, full = e.mode === 'full', what = full ? 'segment' : 'event', p = e.phase, n = (k, w) => `${k} ${w}${k === 1 ? '' : 's'}`;
  const word = {off: 'off', error: 'error', starting: 'starting…', encoding: 'encoding', idle: e.waiting ? 'trying again' : 'up to date', blocked: 'waiting', silent: 'no news', finishing: 'finishing', done: 'done', left: 'stopped'}[p] || p;
  const slow = full && e.rate && e.fps && e.rate < e.fps, saved = e.raw_bytes != null && e.bytes != null ? e.raw_bytes - e.bytes : 0;
  return tile('Encoder', p === 'encoding' && full && e.rate ? `${num(e.rate)} fps` : word, [
    c.quality ? `<span title="Codec: each raw file is replaced by a video, compared with it image by image">${esc(e.title || c.quality)}${c.speed && c.speed !== 'standard' ? `, ${esc(c.speed)}` : ''}</span>` : '',
    slow ? `<span title="It is slower than the camera: nothing is lost, what waits is encoded after the night">the camera gives ${num(e.fps)}</span>` : '',
    e.waiting ? `${n(e.waiting, what)} ${p === 'left' ? 'still raw' : e.waiting === 1 ? 'waits' : 'wait'}${e.waiting_bytes ? ` (${size(e.waiting_bytes)})` : ''}` : '',
    e.waiting && e.late_s != null && p !== 'finishing' ? `<span title="Since when the oldest closed segment waits. Up to the length of a segment or two is as it should be">${fmtDur(e.late_s)} behind</span>` : '',
    e.files ? `${num(e.files)} encoded` : '',
    saved > 0 ? `<span title="Raw files: ${size(e.raw_bytes)}; their videos: ${size(e.bytes)}">${size(saved)} saved</span>` : '',
    e.failed ? `<span title="${esc(e.failure || '')}">${n(e.failed, 'file')} not encoded</span>` : '',
    p === 'silent' && e.age_s != null ? `no news for ${fmtDur(e.age_s)}` : '',
    esc(e.why || e.lack || ''), e.starts > 1 ? `started ${e.starts} times` : ''].filter(Boolean).join(' · '),
  ['off', 'error', 'blocked', 'silent', 'left'].includes(p) || (e.late && p !== 'finishing') || e.failed ? 'warn' : ['encoding', 'idle', 'starting', 'finishing'].includes(p) ? 'ok' : '', true);
}
// The nights that kept the meteors only and did not reach their end: what is left of their buffer, and the button
// that has the keeper remove it (drawn again only when it changed: a button being pressed is not replaced).
let KL = '';
function keepLeft(L) {
  const sig = JSON.stringify(L);
  $('#keepLeft').hidden = !L.length;
  if (sig === KL) return;
  KL = sig;
  $('#keepLeftRows').innerHTML = L.map((x, i) => `<tr><td class="mono" style="overflow-wrap:anywhere">${esc(x.out)}</td>
    <td>${x.segments} segment${x.segments === 1 ? '' : 's'} with images</td>
    <td>${x.busy ? '<span class="muted">the keeper works…</span>' : x.read_only ? `<span class="muted" title="${esc(x.read_only)}">read only</span>`
      : `<button class="btn" type="button" data-op data-kl="${i}">${x.why ? 'Try again' : 'Remove what is left'}</button>`}${x.why && !x.busy ? `<div class="note">not done: ${esc(x.why)}</div>` : ''}</td></tr>`).join('');
  $('#keepLeftRows').querySelectorAll('[data-kl]').forEach(b => { b.onclick = () => busy(b, async () => {
    const x = L[+b.dataset.kl];
    if (!await ask({title: 'Remove what is left of the buffer?', yes: 'Remove', danger: true,
      html: `<span class="mono">${esc(x.out)}</span><br>The keeper writes the last events of this night, then <b>removes the images</b> of the segments that hold nothing to keep (${x.segments} segment${x.segments === 1 ? '' : 's'} still hold images). The meteors with their margin and the labels are kept, so some segments may stay. What FMDT did not look at gets a second look first: images no second look can read are removed too. This cannot be undone.`})) return;
    const r = await api('/api/keeper/drain', {out: x.out});
    if (r.error) notify('error', 'Not removed: ' + r.error); else notify('ok', 'The keeper works: this line goes when it is done');
    KL = ''; setTimeout(poll, 2000);
  }); });
}
const BLOCK = ['night', 'acq', 'fmdt', 'meteors', 'summary', 'paths', 'console_tail', 'disk', 'black', 'phase', 'camera_usb', 'keeper', 'encoder'];
export const camRid = b => (b && b.runner) || '';
export function pickCamera(raw) {   // the status with the block of the camera shown at the top (what every tab reads)
  const cams = raw.cameras || [];
  const o = Object.assign({}, raw, {phase_all: raw.phase, cameras: cams});
  if (!cams.length) return o;
  let b = cams.find(c => camRid(c) === MON.rid);
  if (!b) { b = cams[0]; MON.rid = camRid(b); }
  BLOCK.forEach(k => { o[k] = b[k]; });
  o.cam = b;
  return o;
}
export const recordingCams = s => ((s && s.cameras) || []).filter(b => b.night && b.night.running);
function camTabs(s) {
  const cams = s.cameras || [];
  $('#monCamsBox').hidden = cams.length < 2;
  if (cams.length < 2) return;
  const lbl = b => b.name || (b.night && b.night.camera) || camRid(b) || 'camera';
  $('#monCams').innerHTML = cams.map(b => `<button type="button" data-rid="${esc(camRid(b))}" aria-pressed="${camRid(b) === MON.rid}" title="${esc((b.night && b.night.out) || '')}">` +
    `<span class="dot ${esc(b.phase)}"></span>${esc(lbl(b))}</button>`).join('');
  const r = recordingCams(s).length;
  $('#monCamsNote').textContent = r ? `${r} of ${cams.length} recording` : 'the cameras of the last night';
}
function camPhases(s) {   // what changed since the last refresh, camera by camera
  const many = (s.cameras || []).length > 1, now = {};
  (s.cameras || []).forEach(b => {
    const k = camRid(b), was = MON.phases[k], n = b.night || {}, who = many && b.name ? `Camera ${b.name}: ` : '';
    now[k] = b.phase;
    if (was === undefined || was === b.phase) return;
    if (b.phase === 'running') notify('ok', who + 'the night is running' + (n.out ? ': ' + n.out : ''));
    else if (b.phase === 'stopping') notify('warn', who + 'the night is stopping (clean shutdown, up to a minute)…');
    else if (was === 'running' || was === 'stopping') notify('info', who + 'the night is over: the acquisition stopped. Its final summary is in Logs.', 15000);
  });
  MON.phases = now;
}
function sourcesFollow(s) {   // a night started or ended: the Source list of the Viewer says it too (the source and the frame shown stay)
  const now = recordingCams(s).map(b => b.night.out).sort().join('\n'), was = MON.recording;
  MON.recording = now;
  // on another tab nothing to do: the list is read again when the Viewer opens; from a preview, see render()
  if (was !== undefined && was !== now && R.src && R.src.kind === 'night' && $('#tab-replay').classList.contains('active')) rLoadSources(rSrcValue());
}

export function render(s) {
  setST(s);
  camTabs(s);
  const n = s.night || {}, a = s.acq || {}, L = a.last, d = s.disk || {}, ck = s.clock || {}, g = s.gps || {};
  const f = s.fmdt || {}, m = s.meteors || {};
  const rec = recordingCams(s).length, pa = s.phase_all || s.phase;   // the header: every camera
  const ph = $('#phase'); ph.textContent = pa.toUpperCase() + (rec > 1 ? ` ×${rec}` : ''); ph.className = 'badge b-' + pa;
  ph.title = rec > 1 ? `${rec} cameras record: ` + recordingCams(s).map(b => b.name).join(', ') : '';
  if (s.now_epoch) { CLK.off = s.now_epoch * 1000 - Date.now(); CLK.ok = true; tickClock(); }   // the machine's (GPS) clock
  $('#elapsed').textContent = n.running ? (rec > 1 && n.camera_name ? `| ${n.camera_name} ` : '') + (n.campaign ? `| ${n.campaign} ` : '') + `| elapsed ${fmtDur(n.elapsed_s)} | ` + (n.remaining_s != null && n.end_iso
    ? `ends in ${fmtDur(n.remaining_s)} at ${n.end_iso.slice(11, 16)} UTC · ${new Date(Date.parse(n.end_iso)).toTimeString().slice(0, 5)} ${tzLabel(Date.parse(n.end_iso))}` : 'no end time') : '';
  renderSchedules(s);   // the list of Monitor, the header when nothing records, the Stop button
  renderAlerts();

  // tiles in three groups, always at the same place: what is recorded, what is detected, the machine
  const tA = [], tD = [], tM = [];
  const pf = a.session && a.session.pixel_format;
  // no night running: the last status line is the record of the night that ended, not a live state. The tiles say
  // "stopped", keep its totals, and carry no level (nothing is being checked any more).
  const off = !n.running, was = off && L ? 'last night: ' : '';
  tA.push(tile('Camera', L ? (off ? 'stopped' : num(a.grab_fps, 2) + ' fps') : '—', (L ? `${was}grabbed ${L.grabbed}` : (n.running ? 'starting…' : 'idle')) + (pf && n.running ? ` · ${pf}${pf === 'Mono8' ? ' (8-bit)' : /12/.test(pf) ? ' (12-bit)' : ''}` : ''),
    !n.running ? '' : (a.grab_fps != null && a.grab_fps < 20 ? 'warn' : 'ok')));
  tA.push(tile('Gaps / err / overflow', L ? `${L.gaps} / ${L.err} / ${L.overflow}` : '—',
    L ? (off ? 'last night, in total' : `last 5 min: +${a.gaps_5min} / +${a.err_5min} / +${a.overflow_5min}`) : '',
    L && off ? (L.gaps || L.overflow || L.err ? 'warn' : '') : L ? (a.gaps_5min || a.overflow_5min ? 'error' : (L.gaps || L.overflow || L.err ? 'warn' : 'ok')) : '', true));
  tA.push(tile('Disk write', L ? (off ? 'stopped' : num(L.disk_fps, 1) + ' fps') : '—',
    L ? `${was}written ${L.written}` + (L.raw_paused ? ' · PAUSED, disk full' : L.raw_disabled ? ' · DISABLED' : '') + (d.rate_gb_h && !off ? ` · ${num(d.rate_gb_h)} GB/h` + (d.compress_ratio ? ` (${d.compression} ÷${num(d.compress_ratio, 2)}, ${num(d.rate_raw_gb_h)} raw)` : '') : '') : '',
    L && !off ? (L.raw_disabled || L.raw_paused ? 'error' : 'ok') : '', true));
  // Disk free: one regular table, one line per disk (the disk of the night first, bold and coloured by its level).
  // The internal disk has a line of its own unless it holds a folder of the nights: then it is one of the disks.
  const intLow = d.int_free_gb != null && d.int_free_gb < 10;   // the internal disk holds the FMDT per-frame logs and the dashboard files
  const DL = [...(d.disks || [])].filter(x => x.mounted || x.current).sort((a, b) => (b.current ? 1 : 0) - (a.current ? 1 : 0));
  const noDisk = !DL.length && !d.mount && !(d.folders || []).length;   // a new machine: nowhere to record yet
  const main = DL[0] || {name: noDisk ? 'Nights' : d.name || 'Disk of the nights', mounted: d.mounted, free_gb: d.free_gb, total_gb: d.total_gb, hours_left: d.hours_left, current: true, internal: !noDisk && d.internal, unmeasured: true};
  const INT_T = 'FMDT per-frame logs, console logs, dashboard files', alsoInt = x => x.internal ? `; the internal disk of the machine, which holds also: ${INT_T}` : '';
  // The hours left are shown only at a rate that is measured: while a camera records on the disk. Without a night the
  // tile says what the disk is: its size, and how fast it reads and writes (measured when it is mounted).
  const lines = [main].concat(DL.slice(1)), hrs = lines.some(x => x.mounted && x.hours_left != null);
  const low = !hrs && main.mounted && main.free_gb != null && main.free_gb < 20;   // nothing recording: the room itself
  const dlvl = noDisk ? 'warn' : !main.mounted ? 'error' : (main.hours_left != null && main.hours_left < 1 ? 'error' : (d.enough_until_end === false || intLow || low ? 'warn' : 'ok'));
  // one unit for the column, said in its header: TB as soon as one disk is that large
  const sizeTB = [main].concat(DL, [{total_gb: d.int_total_gb}]).some(x => x.total_gb >= 1000);
  const size = g => g == null ? '—' : sizeTB ? num(g / 1000, 2) : num(g);
  const mbs = v => v == null ? '—' : num(v, v < 10 ? 1 : 0);
  // (a disk whose folders of the nights are all read only is never measured: nothing is written on it)
  const when = x => x.unmeasured ? '' : x.speed && x.speed.when ? `; speeds measured ${String(x.speed.when).slice(0, 16).replace('T', ' ')} UTC on ${num(x.speed.bytes / 1048576)} MB` + (x.speed.read_mbs == null ? ' (the reading cannot be measured on this system)' : '')
    : '; speeds not measured yet (they are when the disk is mounted; Machine > Disks and folders measures them again)';
  // state: why a disk has no numbers, next to its name (the columns of the numbers are too narrow for words)
  const drow = (name, state, x, cls, title) => { const on = x.mounted !== false, sp = (on && x.speed) || {};
    return `<tr class="${cls || ''}" title="${esc(title + (on ? when(x) : ''))}"><td${state ? ' class="st"' : ''}>${esc(name)}${state ? ': ' + esc(state) : ''}</td><td>${on ? num(x.free_gb) : '—'}</td><td>${on ? size(x.total_gb) : ''}</td><td>${on ? mbs(sp.read_mbs) : ''}</td><td>${on ? mbs(sp.write_mbs) : ''}</td>${hrs ? `<td>${on && x.hours_left != null ? num(x.hours_left, 1) : ''}</td>` : ''}</tr>`; };
  const rows = [drow(main.name, main.mounted ? '' : noDisk ? 'no folder chosen' : main.state || 'not mounted', main,
      'lvl ' + dlvl, noDisk ? 'Choose the folder of the nights in Machine > Disks and folders' : `${main.mount ? main.mount + ': ' : ''}disk of the night (raw segments, events, ground truth)${alsoInt(main)}`)]
    .concat(DL.slice(1).map(x => drow(x.name, x.mounted ? '' : x.state || 'not mounted', x,
      !x.mounted ? 'lvl error' : x.internal && intLow ? 'lvl warn' : '', `${x.mount}: another disk with a folder of the nights (Machine > Disks and folders)${alsoInt(x)}`)))
    .concat(main.internal || DL.some(x => x.internal) ? [] : drow('Internal', '', {free_gb: d.int_free_gb, total_gb: d.int_total_gb, speed: d.int_speed}, intLow ? 'lvl warn' : '', `Internal disk of the machine: ${INT_T}`));
  const dnote = [d.enough_until_end === false ? 'full before the end of the night!' : '', intLow ? 'internal disk almost full!' : '', low ? 'less than 20 GB free!' : '', d.meteors_only ? 'meteors only: hours left are an estimate' : '', d.encoded ? '8-bit videos: hours left are an estimate' : ''].filter(Boolean).join(' · ');
  tM.unshift(`<div class="tile wide ${dlvl}"><div class="k">Disk free${lvlIcon(dlvl)}</div><table class="dktab${hrs ? ' hrs' : ''}"><colgroup><col><col class="n"><col class="w"><col class="n"><col class="n">${hrs ? '<col class="h">' : ''}</colgroup>` +
    `<tr><th>disk</th><th title="Free space">free<br>GB</th><th title="Size of the disk">size<br>${sizeTB ? 'TB' : 'GB'}</th><th title="Reading a large file from its start to its end, as the Viewer reads a night">read<br>MB/s</th><th title="Writing a large file from its start to its end, as a night is recorded">write<br>MB/s</th>${hrs ? '<th title="Hours of recording left at the rate measured now">left<br>h</th>' : ''}</tr>${rows.join('')}</table>` +
    (dnote ? `<div class="s lvl warn">${dnote}</div>` : '') + '</div>');
  tA.push(tile('RAM pool free', L && !off ? `${L.pool_free}/${L.pool}` : '—', off && L ? 'released' : '', L && !off ? (L.pool_free < L.pool / 2 ? 'warn' : 'ok') : '', true));
  // pixels at exactly 0 in the latest frame: a black level that clips the sky (measured while a night or a preview runs)
  const bk = s.black;
  tA.push(tile('Pixels at 0', bk ? num(bk.zero_pct, bk.zero_pct < 10 ? 1 : 0) + ' %' : '—',
    !bk ? 'measured while the camera runs' : !bk.real ? 'a simulated camera, not a real one' : bk.clipped ? 'black level clipped: sky noise cut' : 'black level above zero',
    bk && bk.real ? (bk.clipped ? 'warn' : 'ok') : '', true));
  if (s.encoder) tA.push(encTile(s.encoder));
  tD.push(tile('FMDT', f.running && off ? 'running' : L && L.fmdt ? (off ? 'stopped' : L.fmdt) : (f.running ? 'running' : '—'),
    L && L.fmdt ? `${was}sent ${L.sent} · dropped ${L.dropped} · queue ${L.queue}` + (L.black != null ? ` · black ${L.black}${L.black_auto ? ' (auto)' : ''}` : '') + (L.noise != null ? ` · noise ${num(L.noise, 1)}` : '') + (f.runs ? ` · run ${f.runs}` : '') : (f.runs ? `runs ${f.runs}` : ''),
    L && L.fmdt && !off ? (L.fmdt === 'OFF' ? 'error' : (a.dropped_5min ? 'warn' : 'ok')) : ''));
  tD.push(tile('Meteors', m.total != null ? m.this_launch + '' : '—',
    m.total != null ? `this launch · ${m.total} in folder · ${m.last_hour} last hour · ${m.last_10min} last 10 min` : ''));
  // the clock: green when synchronized on the source chosen in Machine (GPS or Internet), yellow on another one or with
  // no single source chosen; the GPS is red without a fix only when the clock is to follow it. Manual time source: the
  // clock is the one set by hand (ck.manual, unless chrony synchronizes it all the same): green while it can be
  // trusted, yellow when it is to be set again, red when it cannot be trusted
  const viaGps = ck.chosen ? ck.chosen === 'gps' : true, chosenTxt = {gps: 'GPS', internet: 'Internet', manual: 'Manual chosen, a source followed'}[ck.chosen];
  const refName = ((ck.reference || '').match(/\(([^)]+)\)/) || [])[1];
  const noChrony = !ck.available && ck.installed === false;   // no chrony on this machine: nothing to check, not a fault
  const hand = ck.manual && ck.by !== 'chrony' ? ck.manual : null, hw = hand && hand.watched;
  if (hand) tM.push(tile('Clock', hand.valid ? 'set by hand' : 'NOT SET',
    hand.valid ? [`manual · set ${agoTxt(hand.age_s)} ago`,
                  hw ? `${num(Math.abs(hw.offset_s), Math.abs(hw.offset_s) < 9.9995 ? 3 : 1)} s ${hw.offset_s > 0 ? 'ahead of' : 'behind'} ${esc(hw.name)}` : '',
                  hand.rtc === false ? 'no hardware clock' : hand.battery === false ? 'no clock battery' : ''].filter(Boolean).join(' · ')
      : `<span title="${esc(hand.why || '')}">manual · set the time (Machine tab, Time)</span>`,
    !hand.valid ? 'error' : hand.old || hand.far || hand.rtc_ok === false ? 'warn' : 'ok'));
  else tM.push(tile('Clock', ck.available ? (ck.leap === 'Normal' ? 'sync' : 'NOT SYNC') : noChrony ? 'not checked' : '?',
    ck.available ? [chosenTxt ? `${chosenTxt}${ck.follows_choice === false ? ' chosen, not followed' : ''}` : 'no single source chosen',
                    `src ${ck.selected_source === 'GPS' ? 'GPS' : refName || ck.selected_source || '—'}`,
                    ck.offset_s != null ? num(ck.offset_s * 1000, 1) + ' ms' : ''].filter(Boolean).join(' · ')
      : noChrony ? 'chrony is not installed' + ({true: ' · the system says it is synchronized', false: ' · the system says it is NOT synchronized'}[ck.system_sync] || '') : 'chronyc does not answer',
    ck.available ? (ck.leap !== 'Normal' ? 'error' : (ck.chosen ? (ck.follows_choice ? 'ok' : 'warn') : (ck.gps_selected ? 'ok' : 'warn'))) : noChrony && ck.system_sync !== false ? '' : 'warn'));
  if (g.here !== false) tM.push(tile('GPS', g.fix || '—', [g.lat != null ? `${num(g.lat, 4)}, ${num(g.lon, 4)}` : '', g.sats_used != null ? `${g.sats_used}/${g.sats_seen} sats` : '',
                                    viaGps ? '' : 'not used by the clock'].filter(Boolean).join(' · '),
    g.mode >= 3 ? 'ok' : !viaGps ? '' : (g.mode === 2 ? 'warn' : 'error'), !viaGps));
  const Y = s.sys || {};
  if (Y.cpu_pct != null) {
    const pc = (g, lbl) => Y[g] && Y[g].cpu_pct_core != null ? `${lbl} ${num(Y[g].cpu_pct_core)}%` : null;
    const V = Y.speed, g1 = k => num(k / 1e6, 1), used = [pc('acq', 'acq'), pc('fmdt', 'FMDT')].filter(Boolean).join(' · ');
    const speed = V && [V.cur_khz && `${g1(V.cur_khz[0]) === g1(V.cur_khz[1]) ? '' : g1(V.cur_khz[0]) + ' to '}${g1(V.cur_khz[1])} GHz`,
      `<span title="Mode of the processor (governor of Linux: ${esc(V.governors.join(', '))}); Machine > Processor changes it">${esc(V.mode === 'other' ? V.governors.join(', ') : V.mode)}${V.mode === 'automatic' ? ` (${esc(V.governors.join(', '))})` : ''}</span>`,
      V.limit_khz < V.max_khz && `limited to ${g1(V.limit_khz)} GHz`].filter(Boolean).join(' · ');
    const top = Y.cpu_max_pct != null && Y.cores > 1 ? `<span title="The busiest of the ${Y.cores} cores: core ${Y.cpu_max_core}. The large number is the mean of all the cores, so one core at 100 % shows there as ${num(100 / Y.cores)} %">busiest core ${num(Y.cpu_max_pct)}%</span>` : '';
    tM.push(tile('CPU', `<span title="Mean of all the cores over the last ${num(Y.cpu_window_s || 10)} s (not the last measure alone)">${num(Y.cpu_pct)} %</span>`,
      [top, speed, used && used + ' (of 1 core)', `${Y.cores} cores · load ${num(Y.load, 1)}`].filter(Boolean).join(' · ') +
      (Y.temp_avg30_c != null ? ` · ${num(Y.temp_avg30_c)} °C` : (Y.temp_c != null ? ` · ${num(Y.temp_c)} °C` : '')) + (Y.iowait_pct > 5 ? ` · iowait ${num(Y.iowait_pct)}%` : ''),
      Y.cpu_pct > 90 || (Y.temp_avg30_c ?? Y.temp_c ?? 0) > 90 ? 'warn' : 'ok', true));
  }
  if (Y.power) {   // the watts measured and what they cover; the USB ports of a Raspberry Pi: what their devices may ask
    const p = Y.power, u = p.usb && p.usb.devices.length ? p.usb : null, over = u && u.asked_ma > u.given_ma;
    const usb = u ? `USB devices may ask <button type="button" id="usbBtn" class="numlink" aria-haspopup="dialog" aria-expanded="false" title="What each device may ask">${u.asked_ma} mA</button>, the ports give ${u.given_ma} mA` : '';
    tM.push(tile('Power', p.watts != null ? num(p.watts, 1) + ' W' : p.source ? '…' : 'Not detected',
      [p.covers ? `<span title="${esc('Measured by: ' + p.source)}">${esc(p.covers)}</span>` : esc(p.note), p.supply_v ? `supply ${num(p.supply_v, 2)} V` : '', usb].filter(Boolean).join(' · '),
      over || p.low_supply ? 'warn' : p.source ? 'ok' : '', true));
  }
  if (Y.ram_total_gb) {
    const rs = (g, lbl) => Y[g] && Y[g].rss_gb != null ? `${lbl} ${num(Y[g].rss_gb, 1)}` : null;
    tM.push(tile('RAM used', `${num(Y.ram_used_gb, 1)} / ${num(Y.ram_total_gb, 0)} GB`,
      [`available ${num(Y.ram_avail_gb, 1)} GB`, rs('acq', 'acq'), rs('fmdt', 'FMDT'), rs('dashboard', 'dashboard'), Y.swap_used_gb > 0.05 ? `swap ${num(Y.swap_used_gb, 1)}` + ((Y.swap_pages_s || 0) > 20 ? ` (active ${num(Y.swap_pages_s)} p/s)` : '') : null,
       Y.shm_gb > 0.2 ? `shm ${num(Y.shm_gb, 1)}` : null].filter(Boolean).join(' · ') + ' GB',
      Y.ram_avail_gb < 1 ? 'error' : (Y.ram_avail_gb < 2 || Y.mem_pressure ? 'warn' : 'ok'), true));
  }
  if (s.preview && s.preview.running) { const n = (s.preview.list || []).length || 1; tM.push(tile('Preview', n > 1 ? `${n} cameras` : 'on', n > 1 ? (s.preview.list || []).map(x => x.camera_name || x.label).join(', ') : `ends in ${fmtDur(s.preview.remaining_s)}`, 'warn')); }
  const K = s.keeper;
  if (K) {   // the keeper: Meteors only (it writes the events of the night and removes the rest), or the witness of a trial key (it removes nothing)
    const r = K.runner || {}, st = K.state || {}, fr = st.frames || {};
    const mine = r.pid != null && st.pid === r.pid, live = mine && st.age_s != null && st.age_s < 120, stuck = mine && !live && n.running;
    const lag = live && st.fps > 0 && fr.pending != null ? fr.pending / st.fps : null;
    // once the night is over its last turn, handed over by the runner, says what it left: shown as long as this night is
    // (the state file is the one of the keeper that ran last: of this launch, else it says nothing of this end)
    const fin = r.pid == null && !n.running && !!st.over && (r.n == null || st.launch === r.n), told = live || fin;
    const off = K.error || K.key_problem || K.why || r.off;
    tD.push(tile('Keeper', K.error ? 'error' : r.pid != null ? (r.mode === 'meteors' ? 'REMOVES' : 'witness') : fin && st.drain && st.mode === 'meteors' && st.ok && !st.why && !st.missing && !st.unread && !st.refused && !st.would_remove ? 'done' : r.off ? 'stopped' : K.mode === 'witness' || K.mode === 'meteors' ? 'waiting' : K.key ? 'trial key' : 'not started',
      [K.n_events != null ? `${K.n_events} event${K.n_events === 1 ? '' : 's'}` : '',
       (live ? st.would_remove != null : fin && st.would_remove > 0) ? `<span title="Segments that can go: in witness mode nothing is removed; with Meteors only, what is left when the night reaches its end is removed by the last turn of the keeper.">would remove ${st.would_remove} of ${st.segments}</span>` : '',
       told && st.removed ? `<span title="Segments whose images were removed: their frames to keep are in the events">removed ${st.removed} of ${st.segments}</span>` : '',
       told && st.refused ? `<span title="Nothing was against removing them, and they were not removed (the labels changed meanwhile, most of the time): they still hold their images">${st.refused} segment${st.refused === 1 ? '' : 's'} not removed</span>` : '',
       told && st.events_wrong ? `${st.events_wrong} event${st.events_wrong === 1 ? '' : 's'} damaged` : '',
       told && st.catching ? `<span title="Images FMDT did not look at (it was stopped, or it failed) are read again from the disk and given to a second FMDT, slowly, beside the one that follows the camera. What it finds is kept as any meteor.">second look of FMDT${st.caught ? ` (${st.caught} done)` : ''}…</span>` : told && st.caught ? `<span title="Images FMDT did not look at were read again from the disk and given to a second FMDT: what it found is kept as any meteor.">${st.caught} second look${st.caught === 1 ? '' : 's'} of FMDT</span>` : '',
       live && st.paused ? `<span title="FMDT is stopped from Monitor: nothing it has not looked at is removed meanwhile, so the buffer grows at the rate of the camera. Once FMDT runs again those images get a second look.">FMDT stopped: the buffer grows</span>` : '',
       told && st.unanalysed ? `<span title="Images that left the buffer without FMDT having looked at them (it was away longer than the buffer holds, or no second look could read them): they are not kept. The journal of the keeper says which.">${st.fps > 0 ? fmtDur(st.unanalysed / st.fps) + ' of' : st.unanalysed} images removed without analysis</span>` : '',
       lag != null ? `<span title="Recorded and not decided yet: FMDT and the margins come first">${num(lag)} s behind</span>` : '',
       told && st.over && st.missing ? `${st.missing} image${st.missing === 1 ? '' : 's'} not written` : '', told && st.over && st.unread ? `${st.unread} segment${st.unread === 1 ? '' : 's'} not read` : '',
       stuck ? `no news for ${num(st.age_s)} s` : '',
       fin && r.last === 'keeps' && K.mode === 'meteors' && !st.drain ? 'the buffer is kept' : '', esc((fin && st.why) || off || (live && st.why) || ''), r.starts > 1 ? `started ${r.starts} times` : ''].filter(Boolean).join(' · '),
      K.error || K.key_problem || stuck || (told && st.refused) || (told && st.events_wrong) || (told && st.unanalysed) || (live && st.paused) || (told && st.over && (st.missing || st.unread)) ? 'warn' : r.pid != null ? 'ok' : '', true));
  }
  $('#keepBox').hidden = !K;
  if (K) {
    const mo = K.by === 'start' && K.mode === 'meteors';
    $('#keepcount').textContent = `(${K.n_events || 0}, ${mo ? 'meteors only' : K.asked ? 'recorded in full' : 'keeper trial'})`;
    $('#keepnote').textContent = mo ? `Meteors only: each meteor is kept with ${num(K.margin_s)} s before and after; the images that hold nothing to keep ARE REMOVED once they are ${num(K.buffer_s / 60)} min old.`
      : K.asked === 'meteors' ? `Meteors only was asked: ${K.why || 'refused'}.`
      : K.asked && K.why ? `${K.why}.`
      : K.key ? `Trial key: camera ${K.key.camera}, nights under ${K.key.folder}. The whole night is recorded; nothing is removed.`
      : K.key_problem ? K.key_problem : 'The trial key is gone: no keeper is started any more.';
    // the last events written, each a line: when, how long, how large, raw or encoded since (Old events), and the Viewer on it
    const E = K.events_info || (K.events || []).map(name => ({name})), folder = s.paths && !s.paths.planned ? s.paths.folder : null;
    const size = b => b >= 1e9 ? num(b / 1e9, 1) + ' GB' : b >= 1e6 ? num(b / 1e6) + ' MB' : num(b / 1e3) + ' kB';
    const html = E.map(e => `<tr title="${esc(e.name)}"><td class="mono">${e.utc != null ? new Date(e.utc * 1000).toISOString().slice(11, 19) : esc(e.name)}</td>` +
      `<td>${e.seconds != null ? num(e.seconds, 1) + ' s' : ''}</td><td>${e.frames != null ? `${e.frames} frame${e.frames === 1 ? '' : 's'}` : ''}</td>` +
      `<td>${e.bytes != null ? size(e.bytes) : ''}</td><td>${e.video == null ? '' : e.video ? 'video' : 'raw'}</td>` +
      `<td>${folder && e.utc != null ? `<button class="btn small" type="button" data-evview="${esc(JSON.stringify({f: folder, t: e.utc}))}" title="Show it in the Viewer">Viewer</button>` : ''}</td></tr>`).join('');
    const box = $('#keventsBox'), n = K.n_events || 0; box.hidden = !E.length;
    $('#keventsSum').textContent = n > E.length ? `The last ${E.length} of ${n} events` : `The ${E.length === 1 ? 'event' : E.length + ' events'}`;
    if ($('#kevents').dataset.html !== html) { $('#kevents').innerHTML = html; $('#kevents').dataset.html = html; }   // (a button being pressed is not replaced)
  }
  keepLeft(s.keep_left || []); ageing(s.ageing);
  // (the messages of the camera and its final summary are in Logs: the title of its tiles leads there, once a night has a log)
  const camLog = n.out ? `<button type="button" class="linkbtn" data-nightlog="acq" title="The log of the camera driver, in the Logs tab: a status every 10 s, its messages${s.summary ? ', its final summary' : ''}">${s.summary ? 'Camera log and final summary' : 'Camera log'}</button>` : '';
  const tg = (name, T, more) => T.length ? `<div class="tgroup"><div class="tgk">${name}${more || ''}</div><div class="grid">${T.join('')}</div></div>` : '';
  const fmdtLog = n.out && f.runs ? '<button type="button" class="linkbtn" data-nightlog="fmdt" title="The console of FMDT, in the Logs tab, as in a terminal: its newest run, the others in the list FMDT run">FMDT log</button>' : '';
  const onLog = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.nightlog : null;
  const onUsb = document.activeElement && document.activeElement.id === 'usbBtn';
  $('#tiles').innerHTML = tg('Acquisition', tA, camLog) + tg('Detection', tD, fmdtLog) + tg('Machine', tM);
  if (onLog && $(`#tiles [data-nightlog=${onLog}]`)) $(`#tiles [data-nightlog=${onLog}]`).focus({preventScroll: true});
  if (onUsb && $('#usbBtn')) $('#usbBtn').focus({preventScroll: true});
  usbPop(!$('#usbPop').hidden);

  drawCharts(s);
  meteorsShow(s);
  renderPaths(s);
  camPhases(s);
  sourcesFollow(s);
  setPHASE(s.phase_all || s.phase);
  updActions();
  if (typeof renderLive === 'function') renderLive(s);
  if (typeof renderEnd === 'function') renderEnd(s);
  if ($('#tab-start').classList.contains('active') && typeof updPix === 'function') updPix();
  if (typeof R !== 'undefined' && R.src && R.src.kind === 'preview' && $('#tab-replay').classList.contains('active')) {
    if (s.night.running && !(s.preview && s.preview.running) && MON.prevWas) rLoadSources();   // the preview stopped for a night that started: its live view replaces it
    else rPreviewInfo();
  }
  MON.prevWas = !!(s.preview && s.preview.running);
}
export async function poll() {
  const raw = await api('/api/status?every=' + refreshS());   // the machine is measured as often as it is asked
  if (raw.error) {
    const s = raw;
    if (!s.offline) notify('error', 'Status not available: ' + s.error);
    CLK.ok = false; $('#utc').textContent = (ST ? 'last update ' + ST.now.slice(11, 19) + 'Z' : 'no data');
    return;
  }
  MON.raw = raw;
  const s = pickCamera(raw);
  try { render(s); } catch (e) { notify('error', 'Cannot show the status: ' + e.message); }
  try { roleSet(s.presence); } catch (e) { /* the roles must never break the status */ }
  $('#demoB').hidden = !s.site_demo;   // the local demo server (dev/mock_server.py): no camera, nothing real
  try { sndCheck(s); } catch (e) { /* the sound must never break the status */ }
}

// ---------------- Files & folders: what does not depend on the acquisition, then the files of one acquisition ----------------
// The acquisitions: those of the status (one per camera of the night shown: recording, or the last one), then every
// acquisition recorded before (the nights that can be replayed), whose files are asked when it is chosen.
const PATHS = {sel: null, nights: null, asked: 0, past: {}};   // sel: the folder chosen (null: the camera Monitor shows)
async function pathsNights() {   // the acquisitions recorded: asked when the panel is first drawn, again when its list opens
  if (Date.now() - PATHS.asked < 5000) return;
  PATHS.asked = Date.now();
  const r = await api('/api/replay/sources', undefined, {quiet: true});
  if (r && !r.error) { PATHS.nights = r.nights || []; if (MON.raw) renderPaths(pickCamera(MON.raw)); }
}
async function pathsPast(folder) {
  const r = await api('/api/paths?folder=' + encodeURIComponent(folder), undefined, {quiet: true});
  PATHS.past[folder] = r && !r.error ? r : {error: (r && r.error) || 'no answer', write: [], read: []};
  if (MON.raw) renderPaths(pickCamera(MON.raw));
}
function renderPaths(s) {
  const prow = x => `<tr><td>${esc(x.what)}</td><td class="mono">${esc(x.path)}</td><td class="mono muted">${esc(x.info)}</td></tr>`;
  const put = (el, html) => { if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; } };   // redrawn only when it changed (a selection in it is kept)
  put($('#pathsFix'), (s.paths_machine || []).map(prow).join(''));
  if (!PATHS.nights) pathsNights();
  const cams = (s.cameras || []).filter(b => b.paths && !b.paths.planned && b.paths.folder);
  const now = new Set(cams.map(b => b.paths.folder));
  const past = (PATHS.nights || []).filter(x => !now.has(x.folder));
  if (PATHS.sel != null && !now.has(PATHS.sel) && !past.some(x => x.folder === PATHS.sel)) PATHS.sel = null;
  const shown = cams.find(c => camRid(c) === MON.rid) || cams[0] || null;
  const sel = PATHS.sel != null ? PATHS.sel : shown ? shown.paths.folder : '';
  const b = cams.find(c => c.paths.folder === sel) || null, old = b ? null : past.find(x => x.folder === sel) || null;
  const state = c => c.phase === 'running' || c.phase === 'stopping' ? c.phase : c.paths.status || 'not running';
  const day = x => x.start ? new Date(x.start * 1000).toISOString().slice(0, 10) : '';
  const aged = f => { const a = ageOf(f, MON.raw); return a ? `${a.rule} (${a.state})` : ''; };   // (asked at its start: Start, 3 Keep)
  // an acquisition, as its line says it: {v: its folder, kind: run | stop | done | past, cam, sub, meta}
  const items = cams.map(c => ({v: c.paths.folder, kind: state(c) === 'running' ? 'run' : state(c) === 'stopping' ? 'stop' : 'done',
    cam: c.paths.camera || c.name || camRid(c) || 'camera', sub: [c.paths.night ? 'night ' + c.paths.night : '', state(c) === 'running' ? 'recording now' : state(c)].filter(Boolean).join(' · '), meta: aged(c.paths.folder)}))
    .concat(past.map(x => { const night = x.night || x.name;
      return {v: x.folder, kind: 'past', cam: x.camera_folder || x.camera || x.name, sub: ['night ' + night, day(x) && !String(night).includes(day(x)) ? 'recorded ' + day(x) : ''].filter(Boolean).join(' · '),
              meta: [`${x.segments} segment${x.segments === 1 ? '' : 's'}` + (x.removed ? ` (${x.removed} without images, meteors only)` : ''), `${num(x.gb, 1)} GB`, x.disk || '', aged(x.folder)].filter(Boolean).join(' · ')}; }));
  const line = i => `<span class="acqdot ${i.kind}"></span><span class="acqmain"><b>${esc(i.cam)}</b><span class="muted">${esc(i.sub)}</span></span><span class="acqmeta mono muted">${esc(i.meta)}</span>`;
  const cur = items.find(i => i.v === sel) || null;
  put($('#pathsBtn'), (cur ? line(cur) : '<span class="acqdot"></span><span class="acqmain"><b>None yet</b><span class="muted">where the next start would write</span></span><span class="acqmeta"></span>') +
    '<ui-icon name="chevron-down" size="sm"></ui-icon>');
  $('#pathsBtn').disabled = !items.length;
  const group = (label, kinds) => { const L = items.filter(i => kinds.includes(i.kind));
    return L.length ? `<div class="acqgroup">${label}</div>` + L.map(i => `<button type="button" class="fprow acqrow${i.v === sel ? ' on' : ''}" role="option" aria-selected="${i.v === sel}" tabindex="-1" data-v="${esc(i.v)}">${line(i)}</button>`).join('') : ''; };
  put($('#pathsList'), group('Recording now', ['run', 'stop']) + group(cams.some(c => state(c) === 'running') ? 'Not recording' : 'The last night', ['done']) + group('Recorded before', ['past']));
  let P = (b ? b.paths : s.paths) || {};
  if (old) {
    P = PATHS.past[sel];
    if (!P) { P = {write: [], read: [], wait: true}; pathsPast(sel); }
  }
  $('#pathsNote').textContent = P.wait ? 'reading its folder…' : P.error ? 'not read: ' + P.error
    : P.planned ? `nothing started yet: planned for night ${P.night}`
    : old ? 'recorded before: what it read then (its plan, its settings) is kept in config/ of its folder'
    : cams.length > 1 ? `${cams.length} cameras in this night` : '';
  if (P.wait) return;   // its folder is being read: the files of the acquisition shown before stay until then
  // A shorter list must not make the page jump: the box keeps the height the window still needs below it
  const box = $('#pathsBox'), sc = document.scrollingElement, before = box.offsetHeight;
  box.style.minHeight = before + 'px';
  put($('#pathsTbl'), '<tr><th colspan="3">' + (P.planned ? 'Will write' : old ? 'Wrote' : 'Writes') + '</th></tr>' + (P.write || []).map(prow).join('') +
    ((P.read || []).length ? '<tr><th colspan="3">Reads</th></tr>' + P.read.map(prow).join('') : ''));
  const a = (b ? b.acq : old ? null : s.acq) || {};
  $('#paths').textContent = a.camera_settings ? `camera: ${a.camera_settings}` : '';
  const slack = sc.scrollHeight - sc.clientHeight - sc.scrollTop;   // what the page can lose at its end without moving
  const own = $('#paths').getBoundingClientRect().bottom - box.getBoundingClientRect().top;   // the height of what it holds now
  box.style.minHeight = before - own > slack ? Math.ceil(before - Math.max(0, slack)) + 'px' : '';   // (given back as the page is scrolled up)
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  document.addEventListener('click', e => { if (e.target.closest('#usbBtn')) usbPop($('#usbPop').hidden); else if (!e.target.closest('#usbPop')) usbPop(false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#usbPop').hidden) usbPop(false); });
  ['resize', 'scroll'].forEach(ev => window.addEventListener(ev, () => $('#usbBtn') && placePop($('#usbPop'), $('#usbBtn')), {passive: true}));
  // Files & folders: the list of the acquisitions, opened by its button (mouse, or the arrows and Enter)
  const btn = $('#pathsBtn'), list = $('#pathsList'), rows = () => [...list.querySelectorAll('.acqrow')];
  const mark = i => { const R = rows(); R.forEach((r, k) => r.classList.toggle('hi', k === i)); if (R[i]) R[i].scrollIntoView({block: 'nearest'}); };
  const at = () => rows().findIndex(r => r.classList.contains('hi'));
  const open = on => {
    list.hidden = !on; btn.setAttribute('aria-expanded', String(on));
    if (on) { pathsNights(); mark(rows().findIndex(r => r.classList.contains('on'))); }   // the nights recorded, as they are now
  };
  const pick = v => {
    open(false);
    PATHS.sel = v || null;
    if (PATHS.sel) delete PATHS.past[PATHS.sel];   // an acquisition of before: its folder is read again
    if (MON.raw) try { renderPaths(pickCamera(MON.raw)); } catch (x) { notify('error', 'Cannot show the files: ' + x.message); }
  };
  btn.addEventListener('click', () => open(list.hidden));
  btn.addEventListener('keydown', e => {
    const n = rows().length;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (list.hidden) open(true); else if (n) mark((at() + (e.key === 'ArrowDown' ? 1 : n - 1) + (at() < 0 && e.key === 'ArrowUp' ? 1 : 0)) % n); }
    else if (e.key === 'Enter' && !list.hidden && at() >= 0) { e.preventDefault(); pick(rows()[at()].dataset.v); }
    else if (e.key === 'Escape' && !list.hidden) { e.preventDefault(); open(false); }
  });
  list.addEventListener('mousedown', e => e.preventDefault());   // the button keeps the focus
  list.addEventListener('click', e => { const r = e.target.closest('.acqrow'); if (r) pick(r.dataset.v); });
  document.addEventListener('mousedown', e => { if (!list.hidden && !e.target.closest('#pathsPick')) open(false); });
  btn.addEventListener('blur', () => open(false));
  $('#monCams').addEventListener('click', e => {
    const b = e.target.closest('button[data-rid]'); if (!b || !MON.raw) return;
    MON.rid = b.dataset.rid;
    try { render(pickCamera(MON.raw)); } catch (x) { notify('error', 'Cannot show the status: ' + x.message); }
  });
  $('#charts').innerHTML = CHARTS.map(c => `<div class="chart loading"><div class="k"><span>${c[1]}</span><span id="cv_${c[0]}"></span></div><canvas id="cc_${c[0]}"></canvas></div>`).join('');
}
