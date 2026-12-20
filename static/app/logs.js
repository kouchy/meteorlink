import {$, api, esc} from './base/core.js';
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
  
let LOG_TICK = 0, LOG_BUSY = false;

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#logBtn').onclick = loadLog;
  $('#logWhich').onchange = loadLog;
  $('#logRun').onchange = loadLog;
  setInterval(async () => {   // live: every second for FMDT (its progress line moves at each frame), every 5 s for the other logs
    LOG_TICK++;
    if (LOG_BUSY || !$('#logAuto').checked || !$('#tab-logs').classList.contains('active')) return;
    if (!$('#logWhich').value.startsWith('fmdt') && LOG_TICK % 5) return;
    LOG_BUSY = true; try { await loadLog(); } finally { LOG_BUSY = false; }
  }, 1000);
}
