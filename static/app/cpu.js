import {$, api, ask, busy, CUR_TAB, esc, notify, num, setDis} from './base/core.js';

// ---------------- Machine tab, section Processor: its mode and its highest frequency (meteorlink/machine/cpu.py) ----------------
// The server does the change through a small root program (install step cpu); this page only shows and asks.
const CP = {st: null, t: null, opts: ''};
const ghz = k => k == null ? '—' : num(k / 1e6, 1) + ' GHz';

export async function cpuLoad() {
  clearTimeout(CP.t);
  const r = await api('/api/machine/cpu');
  if (r.error) $('#cpuNow').innerHTML = `<tr><td class="lvl error">${esc(r.error)}</td></tr>`;
  else { CP.st = r; cpuRender(); }
  if (CUR_TAB === 'pre') CP.t = setTimeout(cpuLoad, 5000);
}

function cpuRender() {
  const s = CP.st, row = (k, v) => `<tr><td class="nm">${k}</td><td class="dt">${v}</td></tr>`;
  const cur = !s.cur_khz ? '—' : s.cur_khz[0] === s.cur_khz[1] ? ghz(s.cur_khz[0]) : `${ghz(s.cur_khz[0])} to ${ghz(s.cur_khz[1])}, core by core`;
  $('#cpuNow').innerHTML = row('Processor', `${esc(s.model || 'unknown')}${s.cores ? `, ${s.cores} cores` : ''}`)
    + (s.available ? row('Frequency now', `${cur} <span class="note">· it can go from ${ghz(s.min_khz)} to ${ghz(s.max_khz)}</span>`) : '')
    + row('Temperature', s.temp_c == null ? 'no sensor' : num(s.temp_c) + ' °C')
    + (s.available ? row('For Linux', `<span class="mono">governor ${esc(s.governors.join(', '))}, driver ${esc(s.drivers.join(', '))}</span>`) : '');
  $('#cpuSet').hidden = !s.available;
  $('#cpuWhy').textContent = s.can_change ? (s.night ? 'A night is running: only the full speed can be chosen.' : '') : s.why_not;
  if (!s.available) return;
  $('#cpuMode').querySelectorAll('[data-cpu]').forEach(b => {
    b.setAttribute('aria-pressed', String(b.dataset.cpu === s.mode));
    setDis(b, !s.can_change ? s.why_not : s.night && b.dataset.cpu !== 'performance' ? 'a night is running' : '');
  });
  const sel = $('#cpuMax');
  const opts = [...s.freqs].reverse().map(k => `<option value="${k}">${k === s.max_khz ? 'full speed: ' : ''}${ghz(k)}</option>`).join('')
    + (s.freqs.includes(s.limit_khz) ? '' : `<option value="${s.limit_khz}" disabled>${ghz(s.limit_khz)}</option>`);
  if (opts !== CP.opts) { CP.opts = opts; sel.innerHTML = opts; }
  if (document.activeElement !== sel) sel.value = String(s.limit_khz);
  setDis(sel, !s.can_change ? s.why_not : s.night ? 'a night is running' : '');
  const warn = s.mode === 'other' ? 'The governor of Linux is neither automatic nor performance: choose one of the two.'
    : s.limit_khz < s.max_khz ? `Limited to ${ghz(s.limit_khz)}: the detection and the compression of a night may not keep up.`
    : !s.kept && s.mode === 'performance' ? 'Not chosen from this page: it is forgotten when the machine restarts. Click Performance to keep it.' : '';
  $('#cpuWarn').textContent = warn; $('#cpuWarn').hidden = !warn;
}

async function cpuSend(mode, khz) {
  const s = CP.st, r = await api('/api/machine/cpu', {mode, max_khz: khz === s.max_khz ? null : khz});
  if (r.error) notify('error', r.error, 10000);
  else { CP.st = r; notify('ok', `Processor: ${mode}, up to ${ghz(khz)}`); }
  $('#cpuMax').blur(); cpuRender();
}

export function init() {
  $('#cpuMode').querySelectorAll('[data-cpu]').forEach(b => b.onclick = () => busy(b, async () => {
    const s = CP.st, mode = b.dataset.cpu;
    if (!s || (mode === s.mode && s.kept && s.kept.mode === mode)) return;
    await cpuSend(mode, s.night ? s.max_khz : s.limit_khz);
  }));
  $('#cpuMax').onchange = async () => {
    const s = CP.st, khz = +$('#cpuMax').value;
    if (khz < s.max_khz && !await ask({title: `Limit the processor to ${ghz(khz)}?`, yes: 'Limit it', html:
      'It heats less and uses less power, but the detection and the compression of a night may no longer keep up: <b>frames can be lost</b>. Try it on a short night first.'})) {
      $('#cpuMax').blur(); cpuRender(); return;
    }
    await cpuSend(s.mode === 'performance' ? 'performance' : 'automatic', khz);
  };
}
