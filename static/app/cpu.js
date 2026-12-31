import {$, api, ask, busy, CUR_TAB, esc, notify, num, setDis} from './base/core.js';

// ---------------- Machine tab, section Processor: its mode and its highest frequency (meteorlink/machine/cpu.py) ----------------
// The server does the change through a small root program (install step cpu); this page only shows and asks.
const CP = {st: null, t: null, opts: '', co: null, list: ''};
const ghz = k => k == null ? '—' : num(k / 1e6, 1) + ' GHz';

export async function cpuLoad() {
  clearTimeout(CP.t);
  const [r, co] = await Promise.all([api('/api/machine/cpu'), api('/api/machine/cores')]);
  if (co.error) $('#coWhy').textContent = co.error;
  else { CP.co = co; coresRender(); }
  if (r.error) $('#cpuNow').innerHTML = `<tr><td class="lvl error">${esc(r.error)}</td></tr>`;
  else { CP.st = r; cpuRender(); }
  if (CUR_TAB === 'pre') CP.t = setTimeout(cpuLoad, 5000);
}

// Standard (base/level.js) leaves this section out, unless it warns or a core is dedicated
const marks = () => document.querySelectorAll('#mc-cpu, [data-goto="mc-cpu"]').forEach(e => e.toggleAttribute('data-changed', !!CP.warn || !!CP.co && CP.co.mode !== 'off'));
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
    b.setAttribute('aria-pressed', String(b.dataset.cpu === (s.nights ? 'nights' : s.mode)));
    setDis(b, !s.can_change ? s.why_not : s.night && b.dataset.cpu === 'automatic' ? 'a night is running' : '');
  });
  const sel = $('#cpuMax');
  const opts = [...s.freqs].reverse().map(k => `<option value="${k}">${k === s.max_khz ? 'full speed: ' : ''}${ghz(k)}</option>`).join('')
    + (s.freqs.includes(s.limit_khz) ? '' : `<option value="${s.limit_khz}" disabled>${ghz(s.limit_khz)}</option>`);
  if (opts !== CP.opts) { CP.opts = opts; sel.innerHTML = opts; }
  if (document.activeElement !== sel) sel.value = String(s.limit_khz);
  setDis(sel, !s.can_change ? s.why_not : s.night ? 'a night is running' : '');
  const warn = s.nights ? (s.mode === (s.night ? 'performance' : 'automatic') ? '' : `Performance during nights: the processor is not yet in the mode of ${s.night ? 'a night' : 'the time between two nights'}; it is set again within a few seconds.`)
    : s.mode === 'other' ? 'The governor of Linux is neither automatic nor performance: choose one of the two.'
    : s.limit_khz < s.max_khz ? `Limited to ${ghz(s.limit_khz)}: the detection and the compression of a night may not keep up.`
    : !s.kept && s.mode === 'performance' ? 'Not chosen from this page: it is forgotten when the machine restarts. Click Performance to keep it.' : '';
  CP.warn = !!warn; marks();
  $('#cpuWarn').textContent = warn; $('#cpuWarn').hidden = !warn;
}

// The cores of the cameras (meteorlink/machine/cores.py): chosen here, taken by the night runners when a night starts.
const coreName = c => 'Core ' + c.id + (c.cpus.length > 1 ? ` (${c.cpus.join(', ')})` : '');

function coresRender() {
  const s = CP.co, by = Object.fromEntries(s.cores.map(c => [c.id, c])), names = ids => ids.map(i => coreName(by[i])).join(', then ');
  $('#coNow').innerHTML = (s.used.length ? s.used.map(u => `<tr><td class="nm">In use now</td><td class="dt">${coreName(u)}: ${esc(u.camera || 'a camera')}</td></tr>`).join('')
    : '<tr><td class="nm">In use now</td><td class="dt">none</td></tr>')
    + `<tr><td class="nm">Next nights</td><td class="dt">${s.next.length ? names(s.next) : 'no dedicated core'}</td></tr>`;
  marks();
  $('#coSet').hidden = !!s.why_not;
  $('#coWhy').textContent = s.why_not ? `Not on this machine: ${s.why_not}.`
    : `Up to ${s.most} of the ${s.cores.length} cores; the camera driver must know how to use one (Basler does).`;
  $('#coMode').querySelectorAll('[data-co]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.co === s.mode)));
  const list = $('#coList');
  list.hidden = s.mode !== 'manual';
  const html = s.cores.map(c => `<button type="button" data-core="${c.id}" data-op title="${coreName(c)}${c.slow ? ', a slow one' : ''}${c.cpus.includes(0) ? ': Linux often handles the devices there' : ''}">${c.id}</button>`).join('');
  if (html !== CP.list) { CP.list = html; list.innerHTML = html; }
  list.querySelectorAll('[data-core]').forEach(b => {
    const on = s.chosen.includes(+b.dataset.core);
    b.setAttribute('aria-pressed', String(on));
    setDis(b, on && s.chosen.length === 1 ? 'at least one core' : !on && s.chosen.length >= s.most ? `${s.most} cores at most` : '');
  });
}

async function coresSend(mode, cores) {
  const r = await api('/api/machine/cores', {mode, cores});
  if (r.error) notify('error', r.error, 10000);
  else { CP.co = r; notify('ok', 'Cores of the cameras: used by the next nights'); }
  coresRender();
}

async function cpuSend(mode, khz) {
  const s = CP.st, r = await api('/api/machine/cpu', {mode, max_khz: khz === s.max_khz ? null : khz});
  if (r.error) notify('error', r.error, 10000);
  else { CP.st = r; notify('ok', mode === 'nights' ? `Processor: performance during the nights, automatic${khz < s.max_khz ? ' up to ' + ghz(khz) : ''} otherwise` : `Processor: ${mode}, up to ${ghz(khz)}`); }
  $('#cpuMax').blur(); cpuRender();
}

export function init() {
  $('#coMode').querySelectorAll('[data-co]').forEach(b => b.onclick = () => busy(b, async () => {
    const s = CP.co, mode = b.dataset.co;
    if (s && mode !== s.mode) await coresSend(mode, mode === 'manual' ? s.automatic.slice(0, 1) : []);
  }));
  $('#coList').onclick = async e => {
    const b = e.target.closest('[data-core]'), s = CP.co;
    if (!b || !s || b.disabled || b.getAttribute('aria-disabled') === 'true') return;
    const id = +b.dataset.core;
    await coresSend('manual', s.chosen.includes(id) ? s.chosen.filter(i => i !== id) : [...s.chosen, id]);
  };
  $('#cpuMode').querySelectorAll('[data-cpu]').forEach(b => b.onclick = () => busy(b, async () => {
    const s = CP.st, mode = b.dataset.cpu;
    if (!s || (mode === 'nights' ? s.nights : !s.nights && mode === s.mode && s.kept && s.kept.mode === mode)) return;
    await cpuSend(mode, s.night ? s.max_khz : s.limit_khz);
  }));
  $('#cpuMax').onchange = async () => {
    const s = CP.st, khz = +$('#cpuMax').value;
    if (khz < s.max_khz && !await ask({title: `Limit the processor to ${ghz(khz)}?`, yes: 'Limit it', html:
      'It heats less and uses less power, but the detection and the compression of a night may no longer keep up: <b>frames can be lost</b>. Try it on a short night first.'})) {
      $('#cpuMax').blur(); cpuRender(); return;
    }
    await cpuSend(s.nights ? 'nights' : s.mode === 'performance' ? 'performance' : 'automatic', khz);   // (nights: the limit of the time between two nights)
  };
}
