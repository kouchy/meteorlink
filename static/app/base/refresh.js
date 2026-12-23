import {$} from './core.js';
import {store} from './theme.js';

// How often the page asks the machine for news (⚙ > Refresh): one period for every tab, kept in this browser.
const PERIODS = [0.5, 1, 2, 5, 10], LOOPS = [];
let period = 5;
export const refreshS = (least = 0) => Math.max(least, period);
// Calls fn every period, the next call only once the one before has ended: a slow answer never piles up requests.
// least: never more often than that, for what is slow to read on the machine.
export function every(fn, least = 0) {
  const loop = {t: 0, least, busy: false, run: async () => { loop.busy = true; try { await fn(); } catch (e) { console.error(e); } loop.busy = false; plan(loop); }};
  LOOPS.push(loop); plan(loop);
}
function plan(loop) { clearTimeout(loop.t); loop.t = setTimeout(loop.run, refreshS(loop.least) * 1000); }
function show() { document.querySelectorAll('[data-refresh-s]').forEach(e => { e.textContent = period + ' s'; }); $('#refreshSel').value = String(period); }

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  const v = +store('refresh_s'); if (PERIODS.includes(v)) period = v;
  $('#refreshSel').innerHTML = PERIODS.map(p => `<option value="${p}">${p} s</option>`).join('');
  $('#refreshSel').onchange = () => { period = +$('#refreshSel').value; store('refresh_s', String(period)); show(); LOOPS.forEach(l => { if (!l.busy) plan(l); }); };
  show();
}
