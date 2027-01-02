import {up} from './hooks.js';

export const $ = s => document.querySelector(s);
export const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
export let ST = null, DEF = null, PHASE = null;
export function setST(v) { return ST = v; }   // an imported name cannot be assigned
export function setDEF(v) { return DEF = v; }   // an imported name cannot be assigned
export function setPHASE(v) { return PHASE = v; }   // an imported name cannot be assigned
export const OV = {hide: false};   // replay: overlays hidden for a moment (key h)
export const NET = {down: false, server: 'the dashboard'};   // server: what the messages call the server (the Catalog: 'the site')

// ---------------- notifications, confirmation dialog, disabled buttons ----------------
// One notification center (🔔 in the header) for everything:
//  - alerts = conditions that last (computed by the server at each status, + "no answer from the dashboard" computed
//    here): listed in "Active now" while they last; the bell shows how many, red if one is an error, orange if
//    warnings only; a NEW one flashes the bell and shows a few seconds at the top right (+ optional alarm sound);
//  - messages = results of actions: a few seconds at the top right.
// Everything goes in the history (alerts when they appear and when they are resolved). While the center is open
// nothing shows at the top right: what comes is read in the center, lit for a moment (base.css, ntfFresh). The lists
// are written again at every status: a line that is still lit is given its age, so that the light goes on fading
// instead of starting again.
export const ntfIsOpen = () => !!$('#ntfPop') && !$('#ntfPop').hidden;
const NTF_FRESH_MS = 6000;   // (the time of the animation in base.css)
const ntfLit = t => {   // ends a class="…": lit, with its age (a clock set back in between: not lit, rather than lit again and again)
  const age = t ? Date.now() - t : -1;
  return age >= 0 && age < NTF_FRESH_MS ? ` fresh" style="animation-delay:-${age}ms` : '';
};
const NTF = {hist: [], unread: 0, seen: null, cur: [], flashT: 0, copied: null, lit: new Map(), litT: 0};   // lit: alert -> when it came, the center open
const NTF_IC = {info: 'ℹ', ok: '✔', warn: '⚠', error: '⛔'};
function ntfTime(t) { return new Date(t + (CLK.ok ? CLK.off : 0)).toISOString().slice(11, 19); }
export function ntfLog(level, msg) {
  const x = {t: Date.now(), level, msg};
  NTF.hist.unshift(x); if (NTF.hist.length > 150) NTF.hist.length = 150;
  if (!ntfIsOpen()) NTF.unread++;
  else {   // read in the center: lit while it is new, and brought in view (the history may be read further down)
    x.lit = x.t;
    clearTimeout(NTF.litT); NTF.litT = setTimeout(ntfRender, NTF_FRESH_MS + 100);   // (written again once the light is over)
  }
  ntfRender();
  if (x.lit) $('#ntfList').scrollTop = 0;
}
function ntfRender() {
  const A = NTF.cur, ne = A.filter(x => x.level === 'error').length, b = $('#ntfBtn'), n = $('#ntfN');
  if (!b) return;   // a page without the notification center (MeteorLink Catalog): the toasts only
  const cnt = A.length || NTF.unread;
  n.hidden = !cnt; n.textContent = cnt > 99 ? '99+' : cnt;
  n.className = A.length ? (ne ? 'error' : 'warn') : 'unread';
  b.classList.toggle('err', ne > 0); b.classList.toggle('wrn', !ne && A.length > 0);
  b.title = (A.length ? `${ne ? ne + ' error(s)' : ''}${ne && A.length > ne ? ', ' : ''}${A.length > ne ? (A.length - ne) + ' warning(s)' : ''} now` : 'No alert')
    + (NTF.unread ? ` · ${NTF.unread} unread message(s)` : '') + ' — click: notification center';
  if ($('#ntfPop').hidden) return;
  $('#ntfActive').innerHTML = A.length ? A.map((x, i) => `<div class="alert ${x.level} ntfa${ntfLit(NTF.lit.get(x.key || x.msg))}"><span>${NTF_IC[x.level] || ''} ${esc(x.msg)}</span>${ntfCopyBtn('a' + i, x.msg)}</div>`).join('')
    : '<div class="muted">✔ nothing to report</div>';
  $('#ntfList').innerHTML = NTF.hist.length ? NTF.hist.map((x, i) => `<div class="ni ${x.level}${ntfLit(x.lit)}"><span class="tm">${ntfTime(x.t)}</span><span>${NTF_IC[x.level] || ''} ${esc(x.msg)}</span>${ntfCopyBtn('h' + i, x.msg)}</div>`).join('')
    : '<div class="muted">nothing yet</div>';
}
// One message copied to the clipboard (its text alone, to paste in a report or a search). The lists are written again
// at every status: what was just copied is remembered by its text (NTF.copied), so that its button keeps saying so.
function ntfCopyBtn(id, msg) {
  const c = NTF.copied && NTF.copied.msg === msg ? NTF.copied : null;
  return `<button class="ntfcp${c ? ' done' : ''}" type="button" data-ntf="${id}" title="${c ? (c.ok ? 'Copied' : 'Cannot copy here: select the text') : 'Copy this message'}" aria-label="Copy this message">` +
    `<ui-icon name="${c ? (c.ok ? 'check' : 'x') : 'copy'}" size="sm"></ui-icon></button>`;
}
// A text put in the clipboard: true when it is there. near: an element the text may be selected in (a dialog, a
// panel that closes on a click outside it).
export async function copyText(text, near) {
  try { await navigator.clipboard.writeText(text); return true; } catch (e) {   // not over plain http (the dashboard on the local network): the old way
    const t = document.createElement('textarea');
    t.value = text; t.setAttribute('readonly', ''); t.style.position = 'fixed'; t.style.opacity = '0';
    (near || document.body).appendChild(t); t.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (e2) { /* refused: said by the caller */ }
    t.remove();
    return ok;
  }
}
// A command to run by hand, in its frame (before / after: what to read around it), and under it one button per
// command to copy: the one that only checks (check: the same step of the installer with --check, it changes nothing),
// and the command shown. A click on a [data-cmdcopy] of the page copies it (init), whatever the table that shows it.
const cmdBtn = (cmd, label, title) => `<button class="btn sm cmdcp" type="button" data-cmdcopy="${esc(cmd)}" data-t="${esc(title)}" title="${esc(title)}"><ui-icon name="copy" size="sm"></ui-icon>${label}</button>`;
export function cmdBox(cmd, {before, after, check} = {}) {
  if (!cmd) return '';
  return (before ? `<span class="cmdnote">${esc(before)}</span>` : '') +
    `<code class="cmd" title="Click to select the whole command">${esc(cmd)}</code>` + (after ? `<span class="cmdnote">${esc(after)}</span>` : '') +
    '<span class="cmdbtns">' + (check ? cmdBtn(check, 'Copy the check (changes nothing)', 'Copies the command that only looks at this setting and prints its state: ' + check) : '') +
    cmdBtn(cmd, check ? 'Copy the install command' : 'Copy the command', check ? 'Copies the command shown above, which puts this setting in place: it says what it will do and asks before each change' : 'Copies the command shown above') + '</span>';
}
async function cmdCopy(b) {
  const ok = await copyText(b.dataset.cmdcopy, b.parentNode), ic = b.querySelector('ui-icon');
  if (!b.isConnected) return;   // its table was written again meanwhile
  ic.setAttribute('name', ok ? 'check' : 'x'); b.title = ok ? 'Copied' : 'Cannot copy here: select the command';
  setTimeout(() => { ic.setAttribute('name', 'copy'); b.title = b.dataset.t; }, 1500);
}
async function ntfCopy(id) {
  const x = (id[0] === 'a' ? NTF.cur : NTF.hist)[+id.slice(1)]; if (!x) return;
  const ok = await copyText(x.msg, $('#ntfPop'));
  const c = NTF.copied = {msg: x.msg, ok};
  ntfRender(); setTimeout(() => { if (NTF.copied === c) { NTF.copied = null; ntfRender(); } }, 1500);
}
export function ntfOpen(open) {
  $('#ntfPop').hidden = !open; $('#ntfBtn').classList.toggle('primary', open);
  if (open) { NTF.unread = 0; $('#toasts').replaceChildren(); $('#ntfList').scrollTop = 0; }   // they are all in the center, the newest first
  if (open) up.mixAckErrors();   // the error sounds of the server stop
  ntfRender();
  if (open) placePop($('#ntfPop'), $('#ntfBtn'));
}
function alarm() { up.mixPlayB('error'); }   // the error sound of the mixer (this browser)
const ntfGroup = k => { k = String(k); return k.split('|')[0] + (k.includes('|') && k.includes('@') ? '@' + k.split('@').pop() : ''); };   // "disk-left|1-false@east": a new step of the same condition, of the same camera
export function renderAlerts() {
  const A = (NET.down ? [{level: 'error', key: 'net', msg: `No answer from the dashboard on the machine since ${ntfTime(NET.since)} UTC (Wi-Fi? service stopped?). A running night is NOT affected. What is shown is from before. Retrying…`}] : [])
    .concat(((ST && ST.alerts) || []).map(x => NET.down ? {...x, msg: x.msg + ' (before the connection was lost)'} : x));
  const cur = new Map(A.map(x => [x.key || x.msg, x])), fresh = new Set();
  if (NTF.seen) {
    for (const [k, x] of cur) if (!NTF.seen.has(k)) { fresh.add(k); if (ntfIsOpen()) NTF.lit.set(k, Date.now()); ntfLog(x.level, x.msg); toast(x.level, x.msg); }
    for (const [k, t] of NTF.lit) if (Date.now() - t >= NTF_FRESH_MS) NTF.lit.delete(k);
    const groups = new Set([...cur.keys()].map(ntfGroup));
    if (!NET.down) for (const [k, x] of NTF.seen) if (!cur.has(k) && !groups.has(ntfGroup(k))) ntfLog('ok', 'Resolved: ' + x.msg.replace(/ \(before the connection was lost\)$/, ''));
  }
  if (!NET.down || !NTF.seen) NTF.seen = cur;
  else { for (const [k, x] of cur) NTF.seen.set(k, x); }   // keep the old ones: no "resolved" while we cannot know
  NTF.cur = A;
  ntfRender();
  if (fresh.size && ntfIsOpen()) $('#ntfActive .fresh')?.scrollIntoView({block: 'nearest'});
  if (fresh.size) {
    const b = $('#ntfBtn');
    if (b) { b.classList.remove('flash'); void b.offsetWidth; b.classList.add('flash'); clearTimeout(NTF.flashT); NTF.flashT = setTimeout(() => b.classList.remove('flash'), 4000); }
    const lv = [...fresh].map(k => k.startsWith('end-soon') ? 'reminder' : ({error: 'error', warn: 'warning'})[cur.get(k).level]);
    const row = ['error', 'warning', 'reminder'].find(r => lv.includes(r));   // one sound: the most serious
    if (row) up.mixPlayB(row);
  }
}
function toast(level, msg, ms) {   // a few seconds at the top right, under the header
  if (ntfIsOpen()) return document.createElement('div');   // the center is open: the message is read there, not over it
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
    if (ASK) ASK(false);   // a question that another one replaces is answered no: its caller must not wait for ever
    $('#askTitle').textContent = title; $('#askBody').innerHTML = html || '';
    const y = $('#askYes'), n = $('#askNo');
    y.textContent = yes; y.disabled = false; n.textContent = no || ''; n.hidden = !no;   // a box may have disabled it   // no: '' -> a box to read, one button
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
  NET.down = down; if ($('#net')) $('#net').hidden = !down;
  if (down) NET.since = Date.now();
  renderAlerts();   // the "no answer" alert (an error under the header), "Resolved" in 🔔 when it is back
  up.updActions();
}
// Roles (operator / observer): the state of this browser, from the presence of /api/status. See "roles" below.
export const ROLE = {p: null, asking: false, deniedAt: 0, mine: 0};   // mine: when this page last changed its own role (login, logout, password)
const DENIED_MSG = 'reserved to the operators';
export async function api(path, body, opt) {   // never throws: {error} when the dashboard cannot be reached or refuses. opt.quiet: no dialog when an observer is refused; opt.timeout (ms): no answer after it is "offline"
  const req = body === undefined ? {headers: up.headers()} : {method: 'POST', headers: {'Content-Type': 'application/json', ...up.headers()}, body: JSON.stringify(body)};
  let r, timer = null;
  if (opt && opt.timeout) { const ac = new AbortController(); req.signal = ac.signal; timer = setTimeout(() => ac.abort(), opt.timeout); }   // a link that drops everything never answers nor fails
  try { r = await fetch(path, req); } catch (e) { clearTimeout(timer); setNet(true); return {error: 'no answer from ' + NET.server, offline: true}; }
  setNet(false);
  let j = null;   // (the time allowed covers the body too: a link that drops after the headers must not hold the caller for ever)
  try { j = await r.json(); } catch (e) { j = {error: e && e.name === 'AbortError' ? 'the answer of ' + NET.server + ' did not come whole' : 'bad response ' + r.status}; } finally { clearTimeout(timer); }
  if (j === null || typeof j !== 'object') j = {error: 'bad response ' + r.status};
  if (!r.ok && !j.error) j.error = 'HTTP ' + r.status;
  if (r.status === 403 && j.need === 'operator') { j.error = DENIED_MSG; j.denied = true; up.roleDenied(opt && opt.quiet); }   // one message for the whole page
  return j;
}
export function fmtDur(s) {
  if (s == null || isNaN(s)) return '—';
  const neg = s < 0; s = Math.abs(Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  return (neg ? '-' : '') + (h ? h + 'h' + String(m).padStart(2, '0') : m + 'm' + String(x).padStart(2, '0') + 's');
}
// What becomes of the events of a night later, when it asked for it at its start (campaign/ageing.py, in the status): {rule: "after 30
// days", state: "12 of 40 events compressed", n: what the status says of this folder}. null when nothing is asked, or not known yet.
// The counts are those of the last look at the nights: once a turn began after it, the state says of when it is.
export function ageOf(folder, st = ST) {
  const n = ((st && st.ageing && st.ageing.nights) || []).find(x => x.folder === folder);
  if (!n) return null;
  const one = r => [r.days != null ? `after ${Number(r.days)} day${r.days === 1 ? '' : 's'}` : '', r.free_gb != null ? `under ${Number(r.free_gb)} GB free` : ''].filter(Boolean).join(' or ');
  const all = n.videos + n.raw, A = st.ageing, old = A.work && A.work.since > (A.t || 0) && A.t ? ` at ${new Date(A.t * 1000).toISOString().slice(11, 16)} UTC` : '';
  return {n, rule: 'events compressed ' + [...new Set(n.rules.map(one))].join('; '), state: n.left ? 'left alone' : !all ? 'no event yet' : !n.raw ? `all ${all} compressed` : `${n.videos} of ${all} compressed${old}`};
}
export const num = (v, d = 0) => v == null || isNaN(v) ? '—' : Number(v).toFixed(d);
// ---------------- header clock: the machine's time (GPS-disciplined), ticking every second, UTC and local time ----------------
// the offset between the machine and this computer is taken from each status (every 5 s): the clock shown is the machine's,
// even if this computer's own clock is off
export const CLK = {off: 0, ok: false};
// a bubble always entirely on the screen: placed under its button, pushed left / up to fit, scrolls inside if too high
export function placePop(pop, btn, left) {   // left: against the left edge of the screen (keeps the image visible)
  if (pop.hidden) return;
  // visible area WITHOUT the scrollbar (innerWidth counts it: the right edge of the bubble went under it)
  const M = 8, b = btn.getBoundingClientRect(), VW = document.documentElement.clientWidth, VH = document.documentElement.clientHeight;
  Object.assign(pop.style, {position: 'fixed', right: 'auto', left: '0px', top: '0px', maxHeight: '', overflowY: ''});
  const w = pop.offsetWidth, top = b.bottom + 6, room = VH - top - M;
  pop.style.left = (left ? M : Math.max(M, Math.min(b.left, VW - w - M))) + 'px';
  if (pop.offsetHeight > room && b.top - 6 - M > room) {   // more room above the button: open upwards
    const up = Math.min(pop.offsetHeight, b.top - 6 - M);
    pop.style.top = (b.top - 6 - up) + 'px'; pop.style.maxHeight = up + 'px'; pop.style.overflowY = 'auto';
  } else {
    pop.style.top = top + 'px';
    if (pop.offsetHeight > room) { pop.style.maxHeight = Math.max(120, room) + 'px'; pop.style.overflowY = 'auto'; }
  }
}
export const sleep = ms => new Promise(r => setTimeout(r, ms));
export let CUR_TAB = 'mon';   // the tab shown
export function setCUR_TAB(v) { return CUR_TAB = v; }   // an imported name cannot be assigned

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
// the toasts and the dialog of every page that uses this module: one copy, made here
const CHROME = `<div id="toasts"></div>
<div id="askModal" class="modal" hidden>
  <div class="modalBox" style="width:min(820px, 94vw); padding:14px">
    <h2 id="askTitle" style="margin:0; color:var(--text)"></h2>
    <div id="askBody" style="overflow:auto"></div>
    <div class="row" style="justify-content:flex-end; margin:0"><button class="btn" id="askNo">Cancel</button><button class="btn primary" id="askYes">OK</button></div>
  </div>
</div>`;
let INITED = false;   // once: a page may ask for it from two places (MeteorLink Catalog: the viewer, the admin page)
export function init() {
  if (INITED) return;
  INITED = true;
  if (!$('#askModal')) document.querySelector('main').insertAdjacentHTML('afterend', CHROME);
  if ($('#ntfBtn')) {   // the notification center of the header (MeteorLink Campaign)
    $('#ntfBtn').onclick = e => { e.stopPropagation(); up.setClose(); ntfOpen($('#ntfPop').hidden); };
    $('#ntfClear').onclick = e => { e.stopPropagation(); NTF.hist = []; ntfRender(); };
    $('#ntfPop').addEventListener('click', e => { const b = e.target.closest('[data-ntf]'); if (b) ntfCopy(b.dataset.ntf); });
    // (the path of the click, not where its target is now: a click on a copy button writes the lists again before
    // this is asked, over plain http, and the button clicked is then no longer in the page). On the way down, before
    // the handler of what was clicked: the message a button outside the center says at once is then shown at the top
    // right, the center already closed; else it would be read nowhere
    document.addEventListener('click', e => { if (!$('#ntfPop').hidden && !e.composedPath().includes($('#ntfW'))) ntfOpen(false); }, true);
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#ntfPop').hidden) ntfOpen(false); });
  }
  window.addEventListener('keydown', e => {   // while the dialog is open no other key handler of the page runs
    if (!ASK) return;
    if (e.key === 'Escape') { e.preventDefault(); ASK(false); }
    if (e.key !== 'Tab' && e.key !== 'Enter' && e.key !== ' ') e.stopImmediatePropagation();
  }, true);
  document.addEventListener('click', e => { const b = e.target.closest && e.target.closest('[data-cmdcopy]'); if (b) cmdCopy(b); });
  window.addEventListener('unhandledrejection', e => notify('error', 'Unexpected error in the page: ' + (e.reason && e.reason.message || e.reason)));
}
