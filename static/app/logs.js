import {$, api, esc, fmtDur} from './base/core.js';
import {every} from './base/refresh.js';
import {pvOf} from './availability.js';
import {MON} from './monitor/status.js';

// ---------------- logs ----------------
export async function loadLog() {
  const which = $('#logWhich').value, run = $('#logRun').selectedIndex > 0 ? $('#logRun').value : '';   // first entry = always the newest run
  const r = await api(`/api/log?which=${which}&n=${$('#logN').value}&run=${encodeURIComponent(run)}` +
    (MON.rid && which !== 'preview' ? `&runner=${encodeURIComponent(MON.rid)}` : '') +   // the camera shown in Monitor
    (which === 'preview' && pvOf($('#c_cam').value) ? `&camera=${encodeURIComponent($('#c_cam').value)}` : ''));   // that of Camera / Replay
  $('#logRunL').style.display = which.startsWith('fmdt') ? '' : 'none';
  if (which.startsWith('fmdt')) {   // FMDT runs of the night, newest selected by default
    const keep = r.run || run;
    $('#logRun').innerHTML = (r.runs || []).slice().reverse().map(x => `<option ${x === keep ? 'selected' : ''}>${esc(x)}</option>`).join('');
  }
  $('#logPath').textContent = r.path || r.error || '(no file)';
  $('#logState').innerHTML = !which.startsWith('fmdt') || r.error ? '' : (r.running ? '<span class="lvl ok">● FMDT is running</span>' : 'this FMDT run is over') + (r.stdout_pending && which === 'fmdt' ? ' · no stdout yet' : '');
  const pre = $('#logOut'); const atBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 20;
  pre.textContent = (r.lines || []).join('\n') || '—';
  if (atBottom) pre.scrollTop = pre.scrollHeight;
}
  
let LOG_BUSY = false;
const live = () => $('#logAuto').checked && $('#tab-logs').classList.contains('active');
const fmdtShown = () => $('#logWhich').value.startsWith('fmdt');

// The units of systemd the campaign relies on: the dashboard, the night runner of each camera, the clock, the network
export async function loadUnits() {
  const r = await api('/api/units', undefined, {quiet: true}), box = $('#logUnitsBox');
  if (r.error) return;
  box.style.display = r.systemd ? '' : 'none';
  const bad = r.units.filter(u => u.level === 'error').length, on = r.units.filter(u => u.active === 'active').length;
  $('#logUnitsNote').innerHTML = `· ${on} running` + (bad ? ` · <span class="lvl error">${bad} failed</span>` : '');
  $('#logUnits').innerHTML = '<tr><th>service</th><th>state</th><th>since</th><th>started at boot</th><th>unit</th></tr>' + r.units.map(u =>
    `<tr><td>${esc(u.what || '')}</td><td class="lvl ${u.level}">${esc(u.active)} (${esc(u.sub)})${u.result && u.result !== 'success' ? ' · ' + esc(u.result) : ''}${u.restarts ? ` · restarted ${u.restarts}×` : ''}</td>` +
    `<td>${u.since ? fmtDur(Date.now() / 1000 - u.since) : '—'}</td><td>${esc(u.enabled || '—')}</td>` +
    `<td class="mono" title="journalctl ${u.user ? '--user ' : ''}-u '${esc(u.unit)}'">${esc(u.unit)}</td></tr>`).join('');
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#logBtn').onclick = () => { loadLog(); loadUnits(); };
  $('#logWhich').onchange = loadLog;
  $('#logRun').onchange = loadLog;
  const again = async () => { if (LOG_BUSY) return; LOG_BUSY = true; try { await loadLog(); } finally { LOG_BUSY = false; } };
  setInterval(() => { if (live() && fmdtShown()) again(); }, 1000);   // FMDT: its progress line moves at each frame
  every(async () => { if (live()) { if (!fmdtShown()) await again(); await loadUnits(); } });
}
