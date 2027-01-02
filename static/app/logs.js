import {$, api, esc, fmtDur, placePop} from './base/core.js';
import {std} from './base/level.js';
import {every} from './base/refresh.js';
import {MON} from './monitor/status.js';
import {logHtml, parseLog} from './logfmt.js';

// ---------------- logs ----------------
// Which log is shown, LOG.sel: {unit: the line of the table it was opened from, what: its name, log: a kind of logs.log_view
// ('unit': the journal of the service), runner, camera}. Advanced: a line of the table of the services, or one of the
// programs under it. Standard, where the table is not shown: one of the three logs of the list (EASY), none being chosen
const EASY_UNIT = 'meteorlink-campaign.service';
const EASY = {console: {log: 'console', what: 'the night'}, acq: {log: 'acq', what: 'the camera'}, unit: {log: 'unit', unit: EASY_UNIT, what: 'the dashboard'}};
const target = () => LOG.sel || (std() ? EASY[$('#logWhich').value] : null);
export async function loadLog() {
  const asked = LOG.asked = (LOG.asked || 0) + 1;
  if (!target()) {
    const ok = UNITS.all.length || await loadUnits();
    if (asked !== LOG.asked || !ok) return;   // (another log was chosen, or the mode changed, meanwhile; no answer: asked again at the next refresh)
    LOG.sel = firstLog();
  }
  const s = target();
  logHead(s);
  if (!s) { $('#logSummaryBox').hidden = true; $('#logPath').textContent = 'no log yet: no service and no night on this machine'; LOG.lines = []; drawLog(''); $('#logState').textContent = ''; $('#logRunL').style.display = 'none'; return; }
  const which = s.log, runner = s.runner || (s.unit ? '' : MON.rid);   // (Standard: the camera shown in Monitor)
  const run = $('#logRun').selectedIndex > 0 ? $('#logRun').value : '';   // first entry = always the newest run
  const r = await api(`/api/log?which=${which}&n=${std() ? 2000 : $('#logN').value}&run=${encodeURIComponent(run)}` + (which === 'unit' ? `&unit=${encodeURIComponent(s.unit)}` : '') +
    (which !== 'unit' && which !== 'preview' && runner ? `&runner=${encodeURIComponent(runner)}` : '') + (which === 'preview' && s.camera ? `&camera=${encodeURIComponent(s.camera)}` : ''));
  if (asked !== LOG.asked || r.offline) return;   // (another log was chosen since; no answer: what is shown stays)
  $('#logRunL').style.display = which.startsWith('fmdt') ? '' : 'none';
  if (which.startsWith('fmdt')) {   // FMDT runs of the night, newest selected by default
    const keep = r.run || run;
    $('#logRun').innerHTML = (r.runs || []).slice().reverse().map(x => `<option ${x === keep ? 'selected' : ''}>${esc(x)}</option>`).join('');
  }
  $('#logPath').toggleAttribute('data-changed', !!r.error);   // (Standard: only when it says why there is nothing)
  $('#logPath').textContent = (r.path || '') + (r.error ? (r.path ? ' · ' : '') + r.error : '') || '(no file)';
  $('#logState').innerHTML = which === 'unit' ? `<b class="mono">${esc(s.unit)}</b>` + (r.active ? ` · ${esc(r.active)}` : '') : !which.startsWith('fmdt') || r.error ? '' : (r.running ? '<span class="lvl ok">● FMDT is running</span>' : 'this FMDT run is over') + (r.stdout_pending && which === 'fmdt' ? ' · no stdout yet' : '');
  $('#logSummaryBox').hidden = !(which === 'acq' && r.summary);   // the night of this log is over: what its driver counted
  if (which === 'acq' && r.summary && $('#logSummary').textContent !== r.summary.text) $('#logSummary').textContent = r.summary.text;
  LOG.lines = r.lines || [];
  drawLog(`${which}|${s.unit}|${r.run || run}|${runner}|${s.camera}`);
}
// The log laid out (logfmt.js): a line per entry, with its time, its program and its message; or its text as it is, for a
// text of another form (the console of FMDT) and for who wants it so (Raw text). key: which log this is
function drawLog(key) {
  const pre = $('#logOut'), list = $('#logList'), other = key != null && key !== LOG.key;
  if (key != null) LOG.key = key;
  if (other) LOG.prog = '';
  const E = parseLog(LOG.lines), nice = !!E && (std() || !$('#logRaw').checked);
  $('#logRawL').hidden = !E; $('#logFindL').hidden = $('#logBadL').hidden = !nice;
  const sig = JSON.stringify([nice, LOG.lines, $('#logFind').value, $('#logBad').checked, LOG.prog]);
  if (sig === LOG.sig && !other) return;   // the same: a text being selected, an entry open stay as they are
  const box = nice ? list : pre, was = box.hidden ? null : box.scrollTop + box.clientHeight >= box.scrollHeight - 20;
  const sel = getSelection();
  if (!other && nice && key != null && sel && !sel.isCollapsed && list.contains(sel.anchorNode)) return;   // (drawn once the selection is let go)
  LOG.sig = sig;
  pre.hidden = nice; list.hidden = !nice;
  if (nice) {
    const got = logHtml(E, {text: $('#logFind').value, bad: $('#logBad').checked, prog: LOG.prog, open: LOG.open});
    list.innerHTML = got.html || `<p class="note">${E.length ? 'No line is like what is asked' : '—'}</p>`;
    $('#logBadN').textContent = got.bad ? `(${got.bad})` : '';
  } else pre.textContent = LOG.lines.join('\n') || '—';
  if (other || was !== false) box.scrollTop = box.scrollHeight;
}

// The title of the log: the line of the table it comes from, and its program. A night says in which of its two logs it is
// read: that of its night runner (the last night, and the works after it), or the journal of its service (every night,
// with what kept one from starting)
function logHead(s) {
  const u = s && s.unit ? UNITS.all.find(x => x.unit === s.unit) : null, both = !!(u && u.log && u.journal && (s.log === u.log || s.log === 'unit'));
  $('#logTitle').textContent = !s ? 'Log' : [u ? u.what : s.top, s.sub || !(u || s.top) ? s.what : ''].filter(Boolean).join(' › ');
  $('#logTitle').hidden = !LOG.sel && std();   // (Standard: its list says it)
  $('#logScope').hidden = !both;
  if (both) $('#logScope').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String((b.dataset.scope === 'all') === (s.log === 'unit'))));
}
// What a click on a line opens: the log it says, else its journal; null for a line that has none
const openOf = u => u.log ? {unit: u.unit, top: u.what, what: u.what, log: u.log, runner: u.runner} : u.journal ? {unit: u.unit, top: u.what, what: u.what, log: 'unit'} : null;
// The log shown until one is chosen: the last night (that of the camera of Monitor), else the dashboard, else what there is
function firstLog() {
  const L = UNITS.all.filter(openOf), N = L.filter(u => u.last && u.log);
  const u = N.find(x => x.runner === MON.rid) || N[0] || L.find(x => x.unit === EASY_UNIT) || L[0];
  return u ? openOf(u) : null;
}
function showLog(s) {   // chosen by hand: shown, and brought on the screen when it is under it (a phone, a long table)
  LOG.sel = s;
  if (std()) $('#logWhich').selectedIndex = -1;   // (none of its three: any of them can be chosen again)
  if (s.log === 'fmdt') $('#logRun').innerHTML = '';   // (another night: its newest run)
  loadLog(); drawUnits();
  if ($('#logTitle').getBoundingClientRect().top > innerHeight * .7) $('#logTitle').scrollIntoView({block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
}
// From Monitor: the log of the camera shown there (its driver), in this tab
// The tab opens at once, on the log of this runner and of no other; its line of the table is marked as soon as the table,
// read again, has it (the table is only kept up to date while Logs is shown: a camera started since is not in it)
// which: 'acq', the camera driver; 'fmdt', the console of FMDT (its newest run)
export async function nightLog(which) {
  const rid = MON.rid || '-';   // ('-': how the table and the server name the runner of before, which has no id)
  const name = which === 'fmdt' ? 'FMDT' : 'camera driver';
  const line = () => {
    for (const u of UNITS.all.filter(x => x.runner === rid)) {
      const p = subsOf(u).find(x => x.log === which && !x.camera);
      if (p) return {unit: u.unit, top: u.what, what: p.what.replace(/ \(run \d+\)$/, ''), sub: true, log: which, runner: rid};
    }
    return null;
  };
  // Standard: the camera is one of the three logs of its list; FMDT is not, and is shown as a log chosen by hand
  const adv = !std(), mine = adv ? line() || {what: name, log: which, runner: rid} : which === 'acq' ? null : {what: name, log: which, runner: rid};
  LOG.sel = mine;
  if (!adv) { if (mine) $('#logWhich').selectedIndex = -1; else $('#logWhich').value = 'acq'; }
  if (which === 'fmdt') $('#logRun').innerHTML = '';   // (its newest run)
  const tab = document.querySelector('nav button[data-tab=logs]');
  tab.click();   // (it loads the log chosen, and the table)
  tab.focus({preventScroll: true});   // (the button clicked is no longer shown)
  ($('#logTitle').hidden ? $('#logWhich') : $('#logTitle')).scrollIntoView({block: 'center'});
  if (adv && !mine.unit && await loadUnits() && LOG.sel === mine) { const s = line(); if (s) { LOG.sel = s; drawUnits(); } }
}
export function logLevel() {   // Standard or Advanced: each starts again from its own choice
  LOG.sel = null;
  if ($('#logWhich').selectedIndex < 0) $('#logWhich').selectedIndex = 0;
  if ($('#tab-logs').classList.contains('active')) loadLog().then(drawUnits);
}
let LOG_BUSY = false;
const LOG = {sel: null, key: null, sig: '', lines: [], open: new Set(), prog: ''};   // sel: the log chosen (target); open: the entries whose lines are shown
const live = () => (std() || $('#logAuto').checked) && $('#tab-logs').classList.contains('active');
const fmdtShown = () => (target() || {}).log === 'fmdt';

// The units of systemd the campaign relies on: the dashboard, the night runner of each camera, the clock, the network
const fmtMem = b => b == null ? '—' : b >= 1073741824 ? (b / 1073741824).toFixed(2) + ' GB' : Math.round(b / 1048576) + ' MB';
const fmtCpu = p => p == null ? '—' : (p < 10 ? p.toFixed(1) : Math.round(p)) + ' %';
// The table of the services. The states shown and the column it is sorted by are choices of this browser, kept.
const stateOf = u => `${u.active} (${u.sub})`;
const RANK = {active: 0, inactive: 2, failed: 3};   // the order of the states (those on their way, 1): boxes, and the sort by state
const stateKey = s => (RANK[s.split(' ')[0]] ?? 1) + (s.endsWith('(running)') ? ' 0 ' : ' 1 ') + s;   // running first
const COLS = [   // v: what a column is sorted by (null: last, both ways); desc: the largest first at the first click
  {k: 'what', name: 'service', v: u => (u.what || '').toLowerCase() || null},
  {k: 'state', name: 'state', v: u => stateKey(stateOf(u))},
  {k: 'since', name: 'since', n: 1, v: u => u.since ? -u.since : null},
  {k: 'cpu', name: 'CPU', n: 1, desc: 1, v: u => u.cpu, title: 'Of one core, since the refresh before: 100 % is a core kept busy. Every process of the service counts: for a night, its driver, FMDT and the encoders'},
  {k: 'mem', name: 'memory', n: 1, desc: 1, v: u => u.mem, title: 'The memory of the processes of the service, every one of them; the files the system keeps in memory are not counted'},
  {k: 'boot', name: 'started at boot', v: u => u.enabled || null},
  {k: 'unit', name: 'unit', v: u => u.unit},
];
const UNITS = {all: [], hide: new Set(), sort: '', dir: 1, boxes: null, order: null, fold: {}};   // order: the services as last drawn; fold: {unit: its programs are shown or not}, as chosen
// The lines under a service: the programs of a night (the runner, the camera driver, FMDT, the keeper, the GPS log) while
// it runs, and the logs they wrote, kept after its end; the previews, under the dashboard. Shown or not by the triangle
// before its name: until it is clicked, those of the last night and of the previews are
const subsOf = u => [...(u.procs || []), ...(u.logs || []).filter(l => l.log === 'preview' || !(u.procs || []).some(p => p.log === l.log))];
const unfolded = u => UNITS.fold[u.unit] ?? !!(u.last || (u.logs || []).some(l => l.log === 'preview'));
const foldBtn = u => !subsOf(u).length ? '' :
  `<button type="button" class="fold" data-fold="${esc(u.unit)}" aria-expanded="${unfolded(u)}" title="Show / hide the programs, one by one" aria-label="The programs of ${esc(u.what || u.unit)}"></button>`;
const isSel = (u, l) => { const s = target(); return !!s && s.unit === u.unit && (l ? s.log === l.log && s.log !== u.log && (s.camera || '') === (l.camera || '') : s.log === 'unit' || s.log === u.log); };
const procRows = u => !unfolded(u) ? '' : subsOf(u).map((p, i) =>
  `<tr class="procrow${p.log ? ' unitrow' : ''}${p.log && isSel(u, p) ? ' sel' : ''}"${p.log ? ` tabindex="0" data-unit="${esc(u.unit)}" data-sub="${i}" data-key="${esc(p.pid || p.log + (p.camera || ''))}"` : ''} title="${p.pid ? `A program of this line: process ${p.pid}. ` : ''}${p.log ? p.log === u.log ? 'Click: the log of the night, where it writes' : 'Click: its log' : 'It writes no log'}">` +
  `<td>${esc(p.what)}</td>${p.pid ? '<td class="lvl ok">running</td>' : '<td></td>'}` +
  `<td class="n">${p.since ? fmtDur(Math.max(0, Date.now() / 1000 - p.since)) : ''}</td><td class="n">${p.pid ? fmtCpu(p.cpu) : ''}</td><td class="n">${p.pid ? fmtMem(p.mem) : ''}</td><td></td>` +
  `<td class="mono">${p.pid ? 'pid ' + p.pid : ''}</td></tr>`).join('');
const cmp = (a, b) => typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b), undefined, {numeric: true});

function drawUnits() {
  const all = UNITS.all, col = COLS.find(c => c.k === UNITS.sort);
  const shown = all.filter(u => u.last || !UNITS.hide.has(stateOf(u)));   // (the last night always: its logs are chosen there)
  // Sorted by a number that changes (CPU, memory), the lines would change places at each refresh: under the pointer
  // they stay where they are, so that a click opens the journal of the service aimed at
  const held = col && UNITS.order && $('#logUnits tbody').matches(':hover') ? new Map(UNITS.order.map((u, i) => [u, i])) : null;
  if (held) shown.sort((x, y) => (held.get(x.unit) ?? 1e9) - (held.get(y.unit) ?? 1e9));
  else if (col) shown.sort((x, y) => { const a = col.v(x), b = col.v(y); return a == null ? (b == null ? 0 : 1) : b == null ? -1 : UNITS.dir * cmp(a, b); });
  UNITS.order = shown.map(u => u.unit);
  const bad = all.filter(u => u.level === 'error').length, on = all.filter(u => u.active === 'active').length;
  $('#logUnitsBox').toggleAttribute('data-changed', bad > 0);   // (Standard: a service that failed is not hidden)
  $('#logUnitsNote').innerHTML = `· ${on} active` + (bad ? ` · <span class="lvl error">${bad} failed</span>` : '') + (shown.length < all.length ? ` · ${all.length - shown.length} not shown` : '');
  // A box per state the services are in. Built again only when the states change (a box keeps the focus); a state
  // unticked stays so when no service is in it any more, and when one comes back
  const n = new Map(), lvl = new Map();
  all.forEach(u => { const s = stateOf(u); n.set(s, (n.get(s) || 0) + 1); if (!lvl.has(s)) lvl.set(s, u.level); });
  const states = [...n.keys()].sort((a, b) => cmp(stateKey(a), stateKey(b)));
  const box = $('#logUnitsShow'), sig = states.map(s => s + '/' + lvl.get(s)).join('|');
  if (sig !== UNITS.boxes) {
    const at = document.activeElement && box.contains(document.activeElement) ? document.activeElement.dataset.state : null;
    box.innerHTML = '<b>Services listed</b>' + states.map(s =>
      `<label class="cb" title="Show the services in this state"><input type="checkbox" data-state="${esc(s)}"><span class="lvl ${lvl.get(s) || ''}">${esc(s)}</span> <span class="note" data-n></span></label>`).join('');
    UNITS.boxes = sig;
    if (at != null) [...box.querySelectorAll('input')].find(i => i.dataset.state === at)?.focus();
  }
  box.querySelectorAll('input').forEach(i => { i.checked = !UNITS.hide.has(i.dataset.state); i.parentNode.querySelector('[data-n]').textContent = n.get(i.dataset.state); });
  const sv = UNITS.sort ? UNITS.sort + ':' + UNITS.dir : '';
  if ($('#logUnitsSort').value !== sv) $('#logUnitsSort').value = sv;
  $('#logUnits thead').querySelectorAll('th').forEach(th => {
    const mine = col && th.dataset.col === col.k, want = mine ? (UNITS.dir > 0 ? 'ascending' : 'descending') : null;
    if (th.getAttribute('aria-sort') !== want) { want ? th.setAttribute('aria-sort', want) : th.removeAttribute('aria-sort'); }   // (the arrow: monitor.css)
  });
  const at = document.activeElement, focus = at && $('#logUnits tbody').contains(at) ? {...at.dataset} : null;   // (the table is drawn again: what had the focus keeps it)
  const say = u => u.log === 'console' ? u.journal ? 'Click: the log of its last night' : 'Click: the log of its night' : u.log ? 'Click: its log' : u.journal ? 'Click: the journal of this service' : /^meteorlink-(keep|encode|pack|keepleft)-/.test(u.unit) ? 'A work of the end of a night: what it says is in the log of its night' : 'Its journal is not shown here: read it on the machine (journalctl)';
  $('#logUnits tbody').innerHTML = shown.map(u =>
    `<tr class="${openOf(u) ? 'unitrow' : ''}${openOf(u) && isSel(u) ? ' sel' : ''}"${openOf(u) ? ` tabindex="0" data-unit="${esc(u.unit)}"` : ''} title="${u.systemd === false && !openOf(u) ? 'It was not started by systemd: it has no journal' : say(u)}"><td>${foldBtn(u)}${esc(u.what || '')}</td><td class="lvl ${u.level}">${esc(stateOf(u))}${u.result && u.result !== 'success' ? ' · ' + esc(u.result) : ''}${u.restarts ? ` · restarted ${u.restarts}×` : ''}</td>` +
    `<td class="n">${u.since ? fmtDur(Date.now() / 1000 - u.since) : '—'}</td><td class="n">${fmtCpu(u.cpu)}</td><td class="n">${fmtMem(u.mem)}</td><td>${esc(u.enabled || '—')}</td>` +
    (u.systemd === false ? '<td class="note">not a service</td></tr>' : `<td class="mono" title="journalctl ${u.user ? '--user ' : ''}-u '${esc(u.unit)}'">${esc(u.unit)}</td></tr>`) + procRows(u)).join('') ||
    `<tr><td colspan="${COLS.length}" class="note">${all.length ? 'No service is in a state ticked in Show' : 'No service'}</td></tr>`;
  if (focus) [...$('#logUnits tbody').querySelectorAll('[data-fold], [data-unit]')].find(x => ['fold', 'unit', 'key'].every(k => x.dataset[k] === focus[k]))?.focus({preventScroll: true});
  logHead(target());
}

export async function loadUnits() {
  const r = await api('/api/units', undefined, {quiet: true}), box = $('#logUnitsBox');
  if (r.error || !r.units) return false;
  box.style.display = r.systemd || r.units.length ? '' : 'none';
  UNITS.all = r.units;
  drawUnits();
  return true;
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#tiles').addEventListener('click', e => { const b = e.target.closest('[data-nightlog]'); if (b) nightLog(b.dataset.nightlog); });
  $('#logBtn').onclick = () => { getSelection().removeAllRanges(); loadLog(); loadUnits(); };   // (a text being selected holds the drawing back)
  const ub = $('#logUnitsBox');   // the table of the services, above the log: folded or not as it was left
  ub.open = localStorage.getItem('logUnitsOpen') !== '0';
  ub.addEventListener('toggle', () => localStorage.setItem('logUnitsOpen', ub.open ? '1' : '0'));
  try { UNITS.hide = new Set(JSON.parse(localStorage.getItem('logUnitsHide') || '[]')); } catch (e) { UNITS.hide = new Set(); }
  try { UNITS.fold = JSON.parse(localStorage.getItem('logUnitsFold') || '{}') || {}; } catch (e) { UNITS.fold = {}; }
  const [sk, sd] = (localStorage.getItem('logUnitsSort') || '').split(':');
  if (COLS.some(c => c.k === sk)) { UNITS.sort = sk; UNITS.dir = sd === '-1' ? -1 : 1; }
  $('#logUnits thead').innerHTML = '<tr>' + COLS.map(c =>   // the head of a column sorts by it
    `<th${c.n ? ' class="n"' : ''} data-col="${c.k}"${c.title ? ` title="${c.title}"` : ''}><button type="button">${c.name}<span class="dir" aria-hidden="true"></span></button></th>`).join('') + '</tr>';
  $('#logUnits thead').addEventListener('click', e => {   // one way, the other way, then the order of the list again
    const th = e.target.closest('th[data-col]'); if (!th) return;
    const c = COLS.find(x => x.k === th.dataset.col), first = c.desc ? -1 : 1;
    if (UNITS.sort !== c.k) { UNITS.sort = c.k; UNITS.dir = first; }
    else if (UNITS.dir === first) UNITS.dir = -first;
    else UNITS.sort = '';
    localStorage.setItem('logUnitsSort', UNITS.sort ? UNITS.sort + ':' + UNITS.dir : '');
    UNITS.order = null;
    drawUnits();
  });
  // On a phone the table is cards and has no head to click (phone.css): a list of the columns instead, both ways,
  // the way of the first click first
  $('#logUnitsSort').innerHTML = '<option value="">the order of the list</option>' + COLS.map(c =>
    (c.desc ? [-1, 1] : [1, -1]).map(d => `<option value="${c.k}:${d}">${c.name} ${d > 0 ? '▲' : '▼'}</option>`).join('')).join('');
  $('#logUnitsSort').onchange = e => {
    const [k, d] = e.target.value.split(':');
    UNITS.sort = COLS.some(c => c.k === k) ? k : ''; UNITS.dir = d === '-1' ? -1 : 1;
    localStorage.setItem('logUnitsSort', UNITS.sort ? UNITS.sort + ':' + UNITS.dir : '');
    UNITS.order = null;
    drawUnits();
  };
  // the states shown: a bubble under "Show", as the ones of the Viewer (closed by a click elsewhere, or Esc)
  const showPop = open => { const p = $('#logUnitsShow'), b = $('#logUnitsShowBtn'); p.hidden = !open; b.classList.toggle('primary', open); if (open) placePop(p, b); };
  $('#logUnitsShowBtn').onclick = e => { e.stopPropagation(); showPop($('#logUnitsShow').hidden); };
  document.addEventListener('click', e => { if (!$('#logUnitsShow').hidden && !e.target.closest('#logUnitsShowW')) showPop(false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#logUnitsShow').hidden) showPop(false); });
  ['resize', 'scroll'].forEach(ev => window.addEventListener(ev, () => placePop($('#logUnitsShow'), $('#logUnitsShowBtn')), {passive: true}));   // (it follows its button)
  $('#logUnitsShow').addEventListener('change', e => {   // a state ticked or not: its services shown or not
    const s = e.target.dataset.state; if (s == null) return;
    e.target.checked ? UNITS.hide.delete(s) : UNITS.hide.add(s);
    localStorage.setItem('logUnitsHide', JSON.stringify([...UNITS.hide]));
    drawUnits();
  });
  $('#logWhich').onchange = () => { LOG.sel = null; loadLog(); drawUnits(); };
  $('#logScope').addEventListener('click', e => {   // a night: its last one, or the journal of every one
    const b = e.target.closest('[data-scope]'), u = b && LOG.sel && UNITS.all.find(x => x.unit === LOG.sel.unit);
    if (u) { LOG.sel = b.dataset.scope === 'all' ? {...openOf(u), log: 'unit'} : openOf(u); loadLog(); }
  });
  $('#logRaw').checked = localStorage.getItem('logRaw') === '1';
  $('#logRaw').onchange = e => { localStorage.setItem('logRaw', e.target.checked ? '1' : '0'); drawLog(); };
  $('#logFind').oninput = $('#logBad').onchange = () => drawLog();
  $('#logList').addEventListener('click', e => {   // the name of a program: its lines alone; again: all of them
    const b = e.target.closest('[data-prog]'); if (!b) return;
    LOG.prog = LOG.prog === b.dataset.prog ? '' : b.dataset.prog; drawLog();
  });
  $('#logList').addEventListener('toggle', e => { const k = e.target.dataset && e.target.dataset.key; if (k != null) e.target.open ? LOG.open.add(k) : LOG.open.delete(k); }, true);
  const pick = e => {   // a line of the table: its log
    const f = e.target.closest('[data-fold]');
    if (f) {   // the triangle: the programs of this line, and not its log
      const u = UNITS.all.find(x => x.unit === f.dataset.fold); if (!u) return;
      UNITS.fold[u.unit] = !unfolded(u);
      localStorage.setItem('logUnitsFold', JSON.stringify(UNITS.fold));
      drawUnits();
      return;
    }
    const tr = e.target.closest('tr[data-unit]'), u = tr && UNITS.all.find(x => x.unit === tr.dataset.unit); if (!u) return;
    const p = tr.dataset.sub != null ? subsOf(u)[tr.dataset.sub] : null;
    if (p && p.log !== u.log) showLog({unit: u.unit, top: u.what, what: p.what.replace(/ \(run \d+\)$/, ''), sub: true, log: p.log, runner: u.runner, camera: p.camera});
    else if (openOf(u)) showLog(openOf(u));
  };
  $('#logUnits').addEventListener('click', pick);
  $('#logUnits').addEventListener('keydown', e => { if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('tr[data-unit]')) { e.preventDefault(); pick(e); } });
  $('#logRun').onchange = loadLog;
  const again = async () => { if (LOG_BUSY) return; LOG_BUSY = true; try { await loadLog(); } finally { LOG_BUSY = false; } };
  setInterval(() => { if (live() && fmdtShown()) again(); }, 1000);   // FMDT: its progress line moves at each frame
  every(async () => { if (live()) { if (!fmdtShown()) await again(); await loadUnits(); } }, 1);
}
