import {formData} from './datetime.js';
import {roleDenied, setClose} from './roles.js';
import {MIX, mixPlayB} from './sounds.js';
import {selDisk, updActions} from './availability.js';
import {CLK} from './header.js';
import {placePop} from './replay/overlays.js';
import {effPix, updPix} from './start/kind.js';

export const $ = s => document.querySelector(s);
export const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
export let ST = null, DEF = null, PHASE = null, DEMOI = null;
export function setST(v) { return ST = v; }   // an imported name cannot be assigned
export function setDEF(v) { return DEF = v; }   // an imported name cannot be assigned
export function setPHASE(v) { return PHASE = v; }   // an imported name cannot be assigned
export function setDEMOI(v) { return DEMOI = v; }   // an imported name cannot be assigned
export const OV = {hide: false};   // replay: overlays hidden for a moment (key h)
export const NET = {down: false};

// ---------------- notifications, confirmation dialog, disabled buttons ----------------
// One notification center (🔔 in the header) for everything:
//  - alerts = conditions that last (computed by the server at each status, + "no answer from the dashboard" computed
//    here): listed in "Active now" while they last; the bell shows how many, red if one is an error, orange if
//    warnings only; a NEW one flashes the bell and shows a few seconds at the top right (+ optional alarm sound);
//  - messages = results of actions: a few seconds at the top right.
// Everything goes in the history (alerts when they appear and when they are resolved).
const NTF = {hist: [], unread: 0, seen: null, cur: [], flashT: 0};
const NTF_IC = {info: 'ℹ', ok: '✔', warn: '⚠', error: '⛔'};
function ntfTime(t) { return new Date(t + (CLK.ok ? CLK.off : 0)).toISOString().slice(11, 19); }
function ntfLog(level, msg) {
  NTF.hist.unshift({t: Date.now(), level, msg}); if (NTF.hist.length > 150) NTF.hist.length = 150;
  if ($('#ntfPop').hidden) NTF.unread++;
  ntfRender();
}
function ntfRender() {
  const A = NTF.cur, ne = A.filter(x => x.level === 'error').length, b = $('#ntfBtn'), n = $('#ntfN');
  const cnt = A.length || NTF.unread;
  n.hidden = !cnt; n.textContent = cnt > 99 ? '99+' : cnt;
  n.className = A.length ? (ne ? 'error' : 'warn') : 'unread';
  b.classList.toggle('err', ne > 0); b.classList.toggle('wrn', !ne && A.length > 0);
  b.title = (A.length ? `${ne ? ne + ' error(s)' : ''}${ne && A.length > ne ? ', ' : ''}${A.length > ne ? (A.length - ne) + ' warning(s)' : ''} now` : 'No alert')
    + (NTF.unread ? ` · ${NTF.unread} unread message(s)` : '') + ' — click: notification center';
  if ($('#ntfPop').hidden) return;
  $('#ntfActive').innerHTML = A.length ? A.map(x => `<div class="alert ${x.level}">${NTF_IC[x.level] || ''} ${esc(x.msg)}</div>`).join('')
    : '<div class="muted">✔ nothing to report</div>';
  $('#ntfList').innerHTML = NTF.hist.length ? NTF.hist.map(x => `<div class="ni ${x.level}"><span class="tm">${ntfTime(x.t)}</span><span>${NTF_IC[x.level] || ''} ${esc(x.msg)}</span></div>`).join('')
    : '<div class="muted">nothing yet</div>';
}
export function ntfOpen(open) {
  $('#ntfPop').hidden = !open; $('#ntfBtn').classList.toggle('primary', open);
  if (open) { NTF.unread = 0; $('#toasts').replaceChildren(); }   // they are all in the center
  if (open && MIX.srv && MIX.srv.errors_active && MIX.srv.errors_active.length) api('/api/sounds/ack', {}, {quiet: true}).then(r => { if (MIX.srv && !r.error) MIX.srv.acked = r.acked; });   // quiet: an observer only reads the notifications
  ntfRender();
  if (open) placePop($('#ntfPop'), $('#ntfBtn'));
}
function alarm() { mixPlayB('error'); }   // the error sound of the mixer (this browser)
const ntfGroup = k => String(k).split('|')[0];   // "disk-left|1-false": a new step of the same condition
export function renderAlerts() {
  const A = (NET.down ? [{level: 'error', key: 'net', msg: `No answer from the dashboard on meteor since ${ntfTime(NET.since)} UTC (Wi-Fi? service stopped?). A running night is NOT affected. What is shown is from before. Retrying…`}] : [])
    .concat(((ST && ST.alerts) || []).map(x => NET.down ? {...x, msg: x.msg + ' (before the connection was lost)'} : x));
  const cur = new Map(A.map(x => [x.key || x.msg, x])), fresh = new Set();
  if (NTF.seen) {
    for (const [k, x] of cur) if (!NTF.seen.has(k)) { fresh.add(k); ntfLog(x.level, x.msg); toast(x.level, x.msg); }
    const groups = new Set([...cur.keys()].map(ntfGroup));
    if (!NET.down) for (const [k, x] of NTF.seen) if (!cur.has(k) && !groups.has(ntfGroup(k))) ntfLog('ok', 'Resolved: ' + x.msg.replace(/ \(before the connection was lost\)$/, ''));
  }
  if (!NET.down || !NTF.seen) NTF.seen = cur;
  else { for (const [k, x] of cur) NTF.seen.set(k, x); }   // keep the old ones: no "resolved" while we cannot know
  NTF.cur = A;
  ntfRender();
  if (fresh.size) {
    const b = $('#ntfBtn'); b.classList.remove('flash'); void b.offsetWidth; b.classList.add('flash');
    clearTimeout(NTF.flashT); NTF.flashT = setTimeout(() => b.classList.remove('flash'), 4000);
    const lv = [...fresh].map(k => k.startsWith('end-soon') ? 'reminder' : ({error: 'error', warn: 'warning'})[cur.get(k).level]);
    const row = ['error', 'warning', 'reminder'].find(r => lv.includes(r));   // one sound: the most serious
    if (row) mixPlayB(row);
  }
}
function toast(level, msg, ms) {   // a few seconds at the top right, under the header
  const box = $('#toasts'), key = level + '|' + msg;
  box.style.top = Math.max(8, Math.round($('header').getBoundingClientRect().bottom + 8)) + 'px';
  const old = [...box.children].find(t => t.dataset.key === key);
  if (old) old.remove();   // the same message again: one toast, restarted
  const t = document.createElement('div');
  t.className = 'toast ' + level; t.dataset.key = key;
  t.textContent = (NTF_IC[level] ? NTF_IC[level] + ' ' : '') + msg;
  t.title = 'click to close (it stays in 🔔)'; t.onclick = () => t.remove();
  box.prepend(t);   // the newest on top
  while (box.children.length > 6) box.lastChild.remove();
  setTimeout(() => t.remove(), ms || {info: 5000, ok: 5000, warn: 10000, error: 20000}[level] || 6000);
  return t;   // a "…in progress" message is removed by its caller when the result comes
}
export function notify(level, msg, ms) {   // level: info | ok | warn | error
  // an observer was just refused: the dialog of roleDenied says it once, not each caller with its own raw error
  if (level === 'error' && Date.now() - ROLE.deniedAt < 3000 && String(msg).includes(DENIED_MSG)) return document.createElement('div');
  ntfLog(level, msg);
  return toast(level, msg, ms);
}
export function ask({title, html, yes = 'OK', no = 'Cancel', danger = false}) {   // -> Promise<boolean>
  return new Promise(res => {
    $('#askTitle').textContent = title; $('#askBody').innerHTML = html || '';
    const y = $('#askYes'), n = $('#askNo');
    y.textContent = yes; n.textContent = no || ''; n.hidden = !no;   // no: '' -> a box to read, one button
    y.className = 'btn ' + (danger ? 'danger' : 'primary');
    const done = v => { $('#askModal').hidden = true; ASK = null; res(v); };
    ASK = done; y.onclick = () => done(true); n.onclick = () => done(false);
    $('#askModal').hidden = false; (danger ? n : y).focus();
  });
}
export let ASK = null;
// A button whose action is not possible now is disabled, and says why (tooltip + optional text next to it)
export function setDis(sel, reason) {
  const el = typeof sel === 'string' ? $(sel) : sel; if (!el) return;
  if (el.dataset.t0 === undefined) el.dataset.t0 = el.title || '';
  el.disabled = !!reason;
  el.title = reason ? 'Not available: ' + reason : el.dataset.t0;
}
export async function busy(btn, fn) {   // one request at a time per button
  if (btn.classList.contains('busy')) return;
  btn.classList.add('busy');
  try { return await fn(); } finally { btn.classList.remove('busy'); }
}

export function setNet(down) {
  if (down === NET.down) return;
  NET.down = down; $('#net').hidden = !down;
  if (down) NET.since = Date.now();
  renderAlerts();   // the "no answer" alert (an error under the header), "Resolved" in 🔔 when it is back
  updActions();
}
// Roles (operator / observer): the state of this browser, from the presence of /api/status. See "roles" below.
export const ROLE = {p: null, asking: false, deniedAt: 0, mine: 0};   // mine: when this page last changed its own role (login, logout, password)
const DENIED_MSG = 'reserved to the operators';
export async function api(path, body, opt) {   // never throws: {error} when the dashboard cannot be reached or refuses. opt.quiet: no dialog when an observer is refused
  const req = body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
  let r;
  try { r = await fetch(path, req); } catch (e) { setNet(true); return {error: 'no answer from the dashboard', offline: true}; }
  setNet(false);
  let j = null; try { j = await r.json(); } catch (e) { j = {error: 'bad response ' + r.status}; }
  if (j === null || typeof j !== 'object') j = {error: 'bad response ' + r.status};
  if (!r.ok && !j.error) j.error = 'HTTP ' + r.status;
  if (r.status === 403 && j.need === 'operator') { j.error = DENIED_MSG; j.denied = true; roleDenied(opt && opt.quiet); }   // one message for the whole page
  return j;
}
export function fmtDur(s) {
  if (s == null || isNaN(s)) return '—';
  const neg = s < 0; s = Math.abs(Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  return (neg ? '-' : '') + (h ? h + 'h' + String(m).padStart(2, '0') : m + 'm' + String(x).padStart(2, '0') + 's');
}
export const num = (v, d = 0) => v == null || isNaN(v) ? '—' : Number(v).toFixed(d);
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
    const d = selDisk(), rate = (r.frame_bytes * r.fps * 3600) / 1e9;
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

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#ntfBtn').onclick = e => { e.stopPropagation(); setClose(); ntfOpen($('#ntfPop').hidden); };
  $('#ntfClear').onclick = e => { e.stopPropagation(); NTF.hist = []; ntfRender(); };
  document.addEventListener('click', e => { if (!$('#ntfPop').hidden && !e.target.closest('#ntfW')) ntfOpen(false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#ntfPop').hidden) ntfOpen(false); });
  window.addEventListener('keydown', e => {   // while the dialog is open no other key handler of the page runs
    if (!ASK) return;
    if (e.key === 'Escape') { e.preventDefault(); ASK(false); }
    if (e.key !== 'Tab' && e.key !== 'Enter' && e.key !== ' ') e.stopImmediatePropagation();
  }, true);
  window.addEventListener('unhandledrejection', e => notify('error', 'Unexpected error in the page: ' + (e.reason && e.reason.message || e.reason)));
}
