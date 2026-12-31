import {$, api, esc, fmtDur, placePop} from './base/core.js';
import {std} from './base/level.js';
import {every} from './base/refresh.js';
import {pvOf} from './availability.js';
import {MON} from './monitor/status.js';
import {schedules} from './schedule.js';
import {logHtml, parseLog} from './logfmt.js';

// ---------------- logs ----------------
export async function loadLog() {
  const asked = LOG.asked = (LOG.asked || 0) + 1;
  let which = $('#logWhich').value, unit = LOG.unit;
  const run = $('#logRun').selectedIndex > 0 ? $('#logRun').value : '';   // first entry = always the newest run
  if (which === 'schedule') {   // the scheduler of the nights of the camera of Monitor: the journal of its service
    const v = MON.rid ? schedules().find(x => x.runner === MON.rid) : schedules()[0];
    if (!v) { $('#logPath').textContent = 'the camera shown in Monitor has no schedule (Start, Multiple nights)'; LOG.lines = []; drawLog(''); $('#logState').textContent = ''; $('#logRunL').style.display = 'none'; return; }
    if (v.systemd) { which = 'unit'; unit = v.unit; }
    LOG.rid = v.runner;
  }
  if (which === 'unit' && !unit) { $('#logPath').textContent = 'click a service of the table above'; LOG.lines = []; drawLog(''); $('#logState').textContent = ''; $('#logRunL').style.display = 'none'; return; }
  const r = await api(`/api/log?which=${which}&n=${std() ? 2000 : $('#logN').value}&run=${encodeURIComponent(run)}` + (which === 'unit' ? `&unit=${encodeURIComponent(unit)}` : '') +
    (which === 'schedule' ? `&runner=${encodeURIComponent(LOG.rid || '')}` : MON.rid && which !== 'preview' ? `&runner=${encodeURIComponent(MON.rid)}` : '') +   // the camera shown in Monitor
    (which === 'preview' && pvOf($('#c_cam').value) ? `&camera=${encodeURIComponent($('#c_cam').value)}` : ''));   // that of the Viewer
  if (asked !== LOG.asked || r.offline) return;   // (another log was chosen since; no answer: what is shown stays)
  $('#logRunL').style.display = which.startsWith('fmdt') ? '' : 'none';
  if (which.startsWith('fmdt')) {   // FMDT runs of the night, newest selected by default
    const keep = r.run || run;
    $('#logRun').innerHTML = (r.runs || []).slice().reverse().map(x => `<option ${x === keep ? 'selected' : ''}>${esc(x)}</option>`).join('');
  }
  $('#logPath').toggleAttribute('data-changed', !!r.error);   // (Standard: only when it says why there is nothing)
  $('#logPath').textContent = (r.path || '') + (r.error ? (r.path ? ' · ' : '') + r.error : '') || '(no file)';
  $('#logState').innerHTML = which === 'unit' ? `<b class="mono">${esc(unit)}</b>` + (r.active ? ` · ${esc(r.active)}` : '') : !which.startsWith('fmdt') || r.error ? '' : (r.running ? '<span class="lvl ok">● FMDT is running</span>' : 'this FMDT run is over') + (r.stdout_pending && which === 'fmdt' ? ' · no stdout yet' : '');
  LOG.lines = r.lines || [];
  drawLog(`${which}|${unit}|${r.run || run}|${LOG.rid}|${MON.rid}`);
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

// Standard (base/level.js): three logs, each by what it tells, always laid out and followed. Advanced: all of them
const EASY = [['console', 'the night: what was started, what ended'], ['acq', 'the camera: its rates, its messages'], ['unit', 'the dashboard: its own messages']];
const EASY_UNIT = 'meteorlink-campaign.service';
let ALL = null;   // the options of the list, as the page has them
export function logLevel() {
  const w = $('#logWhich'), v = w.value;
  if (!ALL) ALL = [...w.options].map(o => [o.value, o.textContent]);
  if (w.dataset.level === String(std())) return;
  w.dataset.level = String(std());
  w.innerHTML = (std() ? EASY : ALL).map(([k, t]) => `<option value="${k}">${esc(t)}</option>`).join('');
  if (std()) LOG.unit = EASY_UNIT;
  w.value = [...w.options].some(o => o.value === v) ? v : w.options[0].value;
  if ($('#tab-logs').classList.contains('active')) loadLog();
}
let LOG_BUSY = false;
const LOG = {unit: '', rid: '', key: null, sig: '', lines: [], open: new Set(), prog: ''};   // unit: the service whose journal is shown (Log: journal of a systemd service); open: the entries whose lines are shown
const live = () => (std() || $('#logAuto').checked) && $('#tab-logs').classList.contains('active');
const fmdtShown = () => $('#logWhich').value.startsWith('fmdt');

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
const UNITS = {all: [], hide: new Set(), sort: '', dir: 1, boxes: null, order: null, open: new Set()};   // order: the services as last drawn; open: the nights whose programs are shown
// A night that runs says its programs (the runner, the camera driver, FMDT, the keeper, the GPS log): a line each
// under its own, shown or not by the triangle before its name
const foldBtn = u => !(u.procs && u.procs.length) ? '' :
  `<button type="button" class="fold" data-fold="${esc(u.unit)}" aria-expanded="${UNITS.open.has(u.unit)}" title="Show / hide the programs of this night, one by one" aria-label="The programs of this night"></button>`;
const procRows = u => !(u.procs && u.procs.length && UNITS.open.has(u.unit)) ? '' : u.procs.map(p =>
  `<tr class="procrow" title="A program of this night: process ${p.pid}"><td>${esc(p.what)}</td><td class="lvl ok">running</td>` +
  `<td class="n">${p.since ? fmtDur(Math.max(0, Date.now() / 1000 - p.since)) : '—'}</td><td class="n">${fmtCpu(p.cpu)}</td><td class="n">${fmtMem(p.mem)}</td><td></td>` +
  `<td class="mono">pid ${p.pid}</td></tr>`).join('');
const cmp = (a, b) => typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b), undefined, {numeric: true});

function drawUnits() {
  const all = UNITS.all, col = COLS.find(c => c.k === UNITS.sort);
  const shown = all.filter(u => !UNITS.hide.has(stateOf(u)));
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
  const fold = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.fold : null;   // (the table is drawn again: the triangle keeps the focus)
  $('#logUnits tbody').innerHTML = shown.map(u =>
    `<tr class="${u.journal ? 'unitrow' : ''}${$('#logWhich').value === 'unit' && LOG.unit === u.unit ? ' sel' : ''}" ${u.journal ? `data-unit="${esc(u.unit)}" title="Click: the journal of this service"` : (/^meteorlink-(keep|pack|keepleft)-/.test(u.unit) ? 'title="A work of the end of a night: what it says is in the log of the night runner"' : 'title="Its journal is not shown here: read it on the machine (journalctl)"')}><td>${foldBtn(u)}${esc(u.what || '')}</td><td class="lvl ${u.level}">${esc(u.active)} (${esc(u.sub)})${u.result && u.result !== 'success' ? ' · ' + esc(u.result) : ''}${u.restarts ? ` · restarted ${u.restarts}×` : ''}</td>` +
    `<td class="n">${u.since ? fmtDur(Date.now() / 1000 - u.since) : '—'}</td><td class="n">${fmtCpu(u.cpu)}</td><td class="n">${fmtMem(u.mem)}</td><td>${esc(u.enabled || '—')}</td>` +
    `<td class="mono" title="journalctl ${u.user ? '--user ' : ''}-u '${esc(u.unit)}'">${esc(u.unit)}</td></tr>` + procRows(u)).join('') ||
    `<tr><td colspan="${COLS.length}" class="note">${all.length ? 'No service is in a state ticked in Show' : 'No service'}</td></tr>`;
  if (fold != null) [...$('#logUnits tbody').querySelectorAll('[data-fold]')].find(b => b.dataset.fold === fold)?.focus({preventScroll: true});
}

export async function loadUnits() {
  const r = await api('/api/units', undefined, {quiet: true}), box = $('#logUnitsBox');
  if (r.error) return;
  box.style.display = r.systemd ? '' : 'none';
  UNITS.all = r.units;
  drawUnits();
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  logLevel();
  $('#logBtn').onclick = () => { getSelection().removeAllRanges(); loadLog(); loadUnits(); };   // (a text being selected holds the drawing back)
  const ub = $('#logUnitsBox');   // the table of the services, above the log: folded or not as it was left
  ub.open = localStorage.getItem('logUnitsOpen') !== '0';
  ub.addEventListener('toggle', () => localStorage.setItem('logUnitsOpen', ub.open ? '1' : '0'));
  try { UNITS.hide = new Set(JSON.parse(localStorage.getItem('logUnitsHide') || '[]')); } catch (e) { UNITS.hide = new Set(); }
  try { UNITS.open = new Set(JSON.parse(localStorage.getItem('logUnitsProcs') || '[]')); } catch (e) { UNITS.open = new Set(); }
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
  $('#logWhich').onchange = () => { if (std()) LOG.unit = EASY_UNIT; loadLog(); };
  $('#logRaw').checked = localStorage.getItem('logRaw') === '1';
  $('#logRaw').onchange = e => { localStorage.setItem('logRaw', e.target.checked ? '1' : '0'); drawLog(); };
  $('#logFind').oninput = $('#logBad').onchange = () => drawLog();
  $('#logList').addEventListener('click', e => {   // the name of a program: its lines alone; again: all of them
    const b = e.target.closest('[data-prog]'); if (!b) return;
    LOG.prog = LOG.prog === b.dataset.prog ? '' : b.dataset.prog; drawLog();
  });
  $('#logList').addEventListener('toggle', e => { const k = e.target.dataset && e.target.dataset.key; if (k != null) e.target.open ? LOG.open.add(k) : LOG.open.delete(k); }, true);
  $('#logUnits').addEventListener('click', e => {   // a service of the table: its journal
    const f = e.target.closest('[data-fold]');
    if (f) {   // the triangle of a night: its programs, and not its journal
      const u = f.dataset.fold; UNITS.open.has(u) ? UNITS.open.delete(u) : UNITS.open.add(u);
      localStorage.setItem('logUnitsProcs', JSON.stringify([...UNITS.open]));
      drawUnits();
      return;
    }
    const tr = e.target.closest('tr[data-unit]'); if (!tr) return;
    LOG.unit = tr.dataset.unit; $('#logWhich').value = 'unit';
    loadLog(); loadUnits();
  });
  $('#logRun').onchange = loadLog;
  const again = async () => { if (LOG_BUSY) return; LOG_BUSY = true; try { await loadLog(); } finally { LOG_BUSY = false; } };
  setInterval(() => { if (live() && fmdtShown()) again(); }, 1000);   // FMDT: its progress line moves at each frame
  every(async () => { if (live()) { if (!fmdtShown()) await again(); await loadUnits(); } }, 1);
}
