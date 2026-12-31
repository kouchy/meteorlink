import {$, api, ask, busy, esc, fmtDur, notify, setDis, ST} from '../base/core.js';
import {dtAttach, dtParse, dtUtcNow, dtVal} from '../base/datetime.js';
import {updActions} from '../availability.js';
import {tzLabel} from '../header.js';
import {MON, poll} from './status.js';
import {optRows} from '../start/options.js';
import {FP_KEYS, fpValues, mInit, setMInit} from '../start/presets.js';

// ---- Monitor: end of the night, always shown in UTC AND local time; it can be moved, both ways, during the night ----
const tzName = t => tzLabel(t);
const p2 = n => String(n).padStart(2, '0');
const fmtUtc = t => new Date(t).toISOString().slice(0, 19).replace('T', ' ');
const fmtLoc = t => { const d = new Date(t); return `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())} ${p2(d.getHours())}:${p2(d.getMinutes())}:${p2(d.getSeconds())}`; };
let mEndInit = null;
function mEndField(t) { $('#m_endT').value = ($('#m_endTz').value === 'utc' ? fmtUtc(t) : fmtLoc(t)).replace(' ', 'T'); }
function mEndParsed() {   // the field, read in the chosen time zone -> epoch ms (NaN if not valid)
  const full = dtVal($('#m_endT')); if (!dtParse(full)) return NaN;
  return $('#m_endTz').value === 'utc' ? Date.parse(full + 'Z') : new Date(full).getTime();
}
export function renderEnd(s) {
  const n = s.night || {};
  $('#m_endBox').style.display = n.running ? '' : 'none';
  $('#m_endTz').options[1].textContent = tzName();
  if (!n.running) { mEndInit = null; return; }
  const end = n.end_iso ? Date.parse(n.end_iso) : null, planned = n.end_planned_iso ? Date.parse(n.end_planned_iso) : null;
  $('#m_endNow').innerHTML = end
    ? `Ends at <b>${fmtUtc(end).slice(11)} UTC</b> · <b>${fmtLoc(end).slice(11)} ${esc(tzName(end))}</b> (${fmtUtc(end).slice(0, 10)} UTC)` +
      ` | in ${fmtDur(n.remaining_s)} | ` + (n.end_override ? `<span class="lvl warn">moved ${n.end_override === 'later' ? 'later' : 'earlier'} here</span> (planned: ${planned ? `${fmtUtc(planned).slice(11)} UTC · ${fmtLoc(planned).slice(11)} ${esc(tzName(planned))}` : 'none'})` : 'planned at the start')
    : 'No end time: the night runs until it is stopped (Stop night).';
  const key = (n.started || '') + '|' + (n.end_iso || '');
  if (end && mEndInit !== key && document.activeElement !== $('#m_endT')) { mEndInit = key; mEndField(end); }
  setDis('#m_endReset', n.stopping ? 'the night is stopping' : !n.end_override ? 'the end is already the planned one'
    : planned && planned <= Date.now() + 30000 ? 'the planned end is over (Stop night stops now)' : '');
  const t = mEndParsed();
  setDis('#m_endApply', n.stopping ? 'the night is stopping' : isNaN(t) ? 'type a date and time' : t <= Date.now() + 30000 ? 'this time is in the past (Stop night stops now)' : '');
}
export function renderLive(s) {   // Monitor: change the 4 FMDT settings of the running night
  const n = s.night || {}, f = s.fmdt || {};
  $('#m_box').style.display = n.running && s.procs.run_night.length && n.fmdt_enabled !== false ? '' : 'none';
  if (!n.running) { setMInit(null); return; }
  if (f.params && mInit !== f.launch) {   // once per night: show the values really in use
    setMInit(f.launch);
    FP_KEYS.forEach(k => $('#m_' + k).value = f.params[k]);
    $('#m_preset').value = '';
    $('#m_opts').value = f.params.opts || ''; mCheckOpts();
  }
  const pz = !!f.paused, gone = n.fmdt_state === 'given_up', pb = $('#m_pause');
  $('#m_box').toggleAttribute('data-changed', pz || gone);   // (Standard, base/level.js: shown when FMDT is to be started again)
  pb.textContent = gone ? '↻ Try FMDT again' : pz ? '▶ Start FMDT' : '⏸ Stop FMDT'; pb.className = 'btn ' + (pz || gone ? 'primary' : 'danger');
  $('#m_pauseMsg').textContent = gone ? 'FMDT was given up (it ended too fast, 5 times in a row): no detection, the raw recording goes on. ' + (n.fmdt_error || '')
    : pz ? 'FMDT is stopped: no detection, the raw recording goes on (the frames can be analyzed later).'
    : f.running ? 'FMDT is running.' : 'FMDT is starting…';
  $('#m_cur').textContent = f.params ? `in use by FMDT run ${f.runs}: ${f.params.raw}` + (f.cmd_opts ? `\nall the options of the running FMDT: ${f.cmd_opts}` : '') : 'FMDT not started yet';
}
const mOpts = () => $('#m_opts').value.trim().split(/\s+/).filter(Boolean).join(' ');
export const mSame = () => !!(ST && ST.fmdt && ST.fmdt.params) && FP_KEYS.every(k => parseFloat($('#m_' + k).value) === parseFloat(ST.fmdt.params[k]))
  && mOpts() === (ST.fmdt.params.opts || '').trim().split(/\s+/).filter(Boolean).join(' ');
export let M_OPTI = [], M_SEQ = 0, M_T = null;
async function mCheckOpts() {   // same checks as the option fields of Start (names from fmdt-detect --help, forbidden ones)
  const seq = ++M_SEQ, r = await api('/api/start/check', {fmdt_live: mOpts()});
  if (seq !== M_SEQ || r.error) return;
  M_OPTI = (r.issues || []).filter(i => i.field === 'fmdt_live');
  $('#m_opts').classList.toggle('bad', M_OPTI.some(i => i.level === 'error'));
  $('#m_optsIssues').innerHTML = optRows(M_OPTI);
  updActions();
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  dtAttach($('#m_endT'), () => $('#m_endTz').value === 'utc' ? dtUtcNow() : dtParse(fmtLoc(Date.now())));
  $('#m_endTz').onchange = () => { const t = mEndParsed(); if (!isNaN(t)) {   // same instant, shown in the other time zone
    const prev = $('#m_endTz').value === 'utc' ? 'local' : 'utc'; const v = $('#m_endT').value;
    const full = v.length === 16 ? v + ':00' : v, t0 = prev === 'utc' ? Date.parse(full + 'Z') : new Date(full).getTime(); mEndField(t0); }
    if (ST) renderEnd(ST); };
  $('#m_endT').addEventListener('input', () => ST && renderEnd(ST));
  $('#m_endApply').onclick = () => busy($('#m_endApply'), async () => {
    const t = mEndParsed(); if (isNaN(t)) return;
    const left = ST && ST.disk && ST.disk.hours_left, full = left != null && (t - Date.now()) / 3.6e6 > left;   // more night than disk
    if (!await ask({title: 'Change the end of the night?', yes: 'Set the end', html:
      `The night will stop cleanly at <b>${fmtUtc(t).slice(11)} UTC</b> · <b>${fmtLoc(t).slice(11)} ${esc(tzName(t))}</b> (${fmtUtc(t).slice(0, 10)} UTC), in ${fmtDur((t - Date.now()) / 1000)}.`
      + (full ? `<br><span class="lvl warn">The disk is full before that: about ${fmtDur(left * 3600)} of recording left.</span>` : '')})) return;
    const r = await api('/api/night/end', {until: fmtUtc(t).replace(' ', 'T'), runner: MON.rid});
    if (r.error) notify('error', 'End not changed: ' + r.error); else notify('ok', `The night will stop at ${fmtUtc(t).slice(11)} UTC · ${fmtLoc(t).slice(11)} ${tzName(t)}`);
    mEndInit = null; await poll();
  });
  $('#m_endReset').onclick = () => busy($('#m_endReset'), async () => {
    const r = await api('/api/night/end', {reset: true, runner: MON.rid});
    if (r.error) notify('error', r.error); else notify('ok', 'Back to the planned end');
    mEndInit = null; await poll();
  });
  $('#m_opts').addEventListener('input', () => { clearTimeout(M_T); M_T = setTimeout(mCheckOpts, 350); updActions(); });
  $('#m_apply').onclick = () => busy($('#m_apply'), async () => {
    const v = fpValues('m'), o = mOpts();
    if (!await ask({title: 'Apply these FMDT settings now?', yes: 'Apply now', html: `<span class="mono">${esc(FP_KEYS.map(k => v[k]).join(' / '))}${o ? '<br>' + esc(o) : ''}</span><br>FMDT is restarted with these values: about 3 s without detection. The acquisition and the raw recording continue.`})) return;
    const r = await api('/api/fmdt/apply', {values: v, opts: o, preset: $('#m_preset').value || null, runner: MON.rid});
    if (r.error) notify('error', 'FMDT settings not applied: ' + r.error); else notify('ok', 'Sent: FMDT restarts with the new values in a few seconds');
    setTimeout(poll, 4000);
  });
  $('#m_pause').onclick = () => busy($('#m_pause'), async () => {
    if (ST && ST.night && ST.night.fmdt_state === 'given_up') {   // after a crash loop: one more try, with the same values
      const r = await api('/api/fmdt/retry', {runner: MON.rid});
      if (r.error) notify('error', 'FMDT not started: ' + r.error); else notify('ok', 'FMDT starts again in a few seconds');
      setTimeout(poll, 2500); return;
    }
    const stop = !(ST && ST.fmdt && ST.fmdt.paused);
    if (!await ask(stop ? {title: 'Stop FMDT?', yes: '⏸ Stop FMDT', danger: true, html: 'FMDT ends cleanly (its tracks are written) and is not restarted: <b>no meteor detection</b> until you start it again. The acquisition and the raw recording go on.'}
      : {title: 'Start FMDT again?', yes: '▶ Start FMDT', html: 'FMDT starts again within a few seconds, with the settings below, on the frames from now on (the frames recorded while it was stopped can be analyzed later).'})) return;
    const r = await api('/api/fmdt/pause', {paused: stop, runner: MON.rid});
    if (r.error) notify('error', (stop ? 'FMDT not stopped: ' : 'FMDT not started: ') + r.error);
    else notify('ok', stop ? 'FMDT stopped: the acquisition goes on without detection' : 'FMDT starts again in a few seconds');
    setTimeout(poll, 2500);
  });
}
