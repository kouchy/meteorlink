import {$, api, esc, fmtDur} from './base/core.js';
import {every} from './base/refresh.js';
import {pvOf} from './availability.js';
import {MON} from './monitor/status.js';
import {schedules} from './schedule.js';

// ---------------- logs ----------------
export async function loadLog() {
  let which = $('#logWhich').value, unit = LOG.unit;
  const run = $('#logRun').selectedIndex > 0 ? $('#logRun').value : '';   // first entry = always the newest run
  if (which === 'schedule') {   // the scheduler of the nights of the camera of Monitor: the journal of its service
    const v = MON.rid ? schedules().find(x => x.runner === MON.rid) : schedules()[0];
    if (!v) { $('#logPath').textContent = 'the camera shown in Monitor has no schedule (Start, Multiple nights)'; $('#logOut').textContent = '—'; $('#logState').textContent = ''; $('#logRunL').style.display = 'none'; return; }
    if (v.systemd) { which = 'unit'; unit = v.unit; }
    LOG.rid = v.runner;
  }
  if (which === 'unit' && !unit) { $('#logPath').textContent = 'click a service of the table above'; $('#logOut').textContent = '—'; $('#logState').textContent = ''; $('#logRunL').style.display = 'none'; return; }
  const r = await api(`/api/log?which=${which}&n=${$('#logN').value}&run=${encodeURIComponent(run)}` + (which === 'unit' ? `&unit=${encodeURIComponent(unit)}` : '') +
    (which === 'schedule' ? `&runner=${encodeURIComponent(LOG.rid || '')}` : MON.rid && which !== 'preview' ? `&runner=${encodeURIComponent(MON.rid)}` : '') +   // the camera shown in Monitor
    (which === 'preview' && pvOf($('#c_cam').value) ? `&camera=${encodeURIComponent($('#c_cam').value)}` : ''));   // that of the Viewer
  $('#logRunL').style.display = which.startsWith('fmdt') ? '' : 'none';
  if (which.startsWith('fmdt')) {   // FMDT runs of the night, newest selected by default
    const keep = r.run || run;
    $('#logRun').innerHTML = (r.runs || []).slice().reverse().map(x => `<option ${x === keep ? 'selected' : ''}>${esc(x)}</option>`).join('');
  }
  $('#logPath').textContent = (r.path || '') + (r.error ? (r.path ? ' · ' : '') + r.error : '') || '(no file)';
  $('#logState').innerHTML = which === 'unit' ? `<b class="mono">${esc(unit)}</b>` + (r.active ? ` · ${esc(r.active)}` : '') : !which.startsWith('fmdt') || r.error ? '' : (r.running ? '<span class="lvl ok">● FMDT is running</span>' : 'this FMDT run is over') + (r.stdout_pending && which === 'fmdt' ? ' · no stdout yet' : '');
  const pre = $('#logOut'); const atBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 20;
  pre.textContent = (r.lines || []).join('\n') || '—';
  if (atBottom) pre.scrollTop = pre.scrollHeight;
}
  
let LOG_BUSY = false;
const LOG = {unit: '', rid: ''};   // the service whose journal is shown (Log: journal of a systemd service)
const live = () => $('#logAuto').checked && $('#tab-logs').classList.contains('active');
const fmdtShown = () => $('#logWhich').value.startsWith('fmdt');

// The units of systemd the campaign relies on: the dashboard, the night runner of each camera, the clock, the network
const fmtMem = b => b == null ? '—' : b >= 1073741824 ? (b / 1073741824).toFixed(2) + ' GB' : Math.round(b / 1048576) + ' MB';
const fmtCpu = p => p == null ? '—' : (p < 10 ? p.toFixed(1) : Math.round(p)) + ' %';
export async function loadUnits() {
  const r = await api('/api/units', undefined, {quiet: true}), box = $('#logUnitsBox');
  if (r.error) return;
  box.style.display = r.systemd ? '' : 'none';
  const bad = r.units.filter(u => u.level === 'error').length, on = r.units.filter(u => u.active === 'active').length;
  $('#logUnitsNote').innerHTML = `· ${on} running` + (bad ? ` · <span class="lvl error">${bad} failed</span>` : '');
  $('#logUnits').innerHTML = '<tr><th>service</th><th>state</th><th class="n">since</th><th class="n" title="Of one core, since the refresh before: 100 % is a core kept busy. Every process of the service counts: for a night, its driver, FMDT and the encoders">CPU</th><th class="n" title="The memory of the processes of the service, every one of them; the files the system keeps in memory are not counted">memory</th><th>started at boot</th><th>unit</th></tr>' + r.units.map(u =>
    `<tr class="${u.journal ? 'unitrow' : ''}${$('#logWhich').value === 'unit' && LOG.unit === u.unit ? ' sel' : ''}" ${u.journal ? `data-unit="${esc(u.unit)}" title="Click: the journal of this service"` : 'title="Its journal is not shown here: read it on the machine (journalctl)"'}><td>${esc(u.what || '')}</td><td class="lvl ${u.level}">${esc(u.active)} (${esc(u.sub)})${u.result && u.result !== 'success' ? ' · ' + esc(u.result) : ''}${u.restarts ? ` · restarted ${u.restarts}×` : ''}</td>` +
    `<td class="n">${u.since ? fmtDur(Date.now() / 1000 - u.since) : '—'}</td><td class="n">${fmtCpu(u.cpu)}</td><td class="n">${fmtMem(u.mem)}</td><td>${esc(u.enabled || '—')}</td>` +
    `<td class="mono" title="journalctl ${u.user ? '--user ' : ''}-u '${esc(u.unit)}'">${esc(u.unit)}</td></tr>`).join('');
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#logBtn').onclick = () => { loadLog(); loadUnits(); };
  const ub = $('#logUnitsBox');   // the table of the services, above the log: folded or not as it was left
  ub.open = localStorage.getItem('logUnitsOpen') !== '0';
  ub.addEventListener('toggle', () => localStorage.setItem('logUnitsOpen', ub.open ? '1' : '0'));
  $('#logWhich').onchange = loadLog;
  $('#logUnits').addEventListener('click', e => {   // a service of the table: its journal
    const tr = e.target.closest('tr[data-unit]'); if (!tr) return;
    LOG.unit = tr.dataset.unit; $('#logWhich').value = 'unit';
    loadLog(); loadUnits();
  });
  $('#logRun').onchange = loadLog;
  const again = async () => { if (LOG_BUSY) return; LOG_BUSY = true; try { await loadLog(); } finally { LOG_BUSY = false; } };
  setInterval(() => { if (live() && fmdtShown()) again(); }, 1000);   // FMDT: its progress line moves at each frame
  every(async () => { if (live()) { if (!fmdtShown()) await again(); await loadUnits(); } }, 1);
}
