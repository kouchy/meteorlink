// Monitor: the old events of the nights that asked for it (Start, 3 Keep), encoded between the nights (campaign/ageing.py, shown()): what
// waits, what it does, the room it gave back, and its pause. Nothing is drawn when no night asked for it.
import {$, api, busy, esc, fmtDur, notify, num} from '../base/core.js';
import {poll} from './status.js';

const size = b => b >= 1e12 ? num(b / 1e12, 2) + ' TB' : b >= 1e9 ? num(b / 1e9, b < 1e10 ? 1 : 0) + ' GB' : num(b / 1e6) + ' MB';
const many = (k, w) => `${num(k)} ${w}${k === 1 ? '' : 's'}`;
const night = d => String(d || '').split('/').filter(Boolean).slice(-2).join('/');
let drawn = '';

export function ageing(a) {
  $('#agePanel').hidden = !a;
  if (!a) return;
  const w = a.work || {}, now = a.todo || {}, at = w.since > (a.t || 0) ? w : {}, T = a.total || {}, going = !!w.since && !w.until, late = a.looking && Date.now() / 1000 - a.looking > 60;
  // (the counts are those of the last look: what this turn did since is taken off)
  const gone = (at.done || 0) + (at.failed || 0) + (at.kept || 0), todo = {...now, events: Math.max(0, (now.events || 0) - gone), bytes: Math.max(0, now.bytes - (at.raw_bytes || 0)), gain: Math.max(0, now.gain - ((at.raw_bytes || 0) - (at.bytes || 0)))};
  const word = going && a.paused ? 'stopping…' : a.paused ? 'paused' : going ? 'encoding' : a.waiting ? 'waiting' : a.looking ? 'looking' : todo.events ? 'will go on' : 'up to date';
  const note = a.paused ? 'Nothing is encoded until you let it go on. The raw files stay, and the disk fills as without it.'
    : going ? (w.busy ? `Event <span class="mono">${esc(w.busy)}</span> of <span class="mono">${esc(night(w.folder))}</span>` : 'Between two events') + ` · ${many(w.done, 'event')} done in this turn. A camera that begins to record stops it at once; it goes on afterwards.`
    : late ? `It has been looking at the nights for ${fmtDur(Date.now() / 1000 - a.looking)}: a disk may not answer.`
    : a.waiting ? `It waits: ${esc(a.waiting)}.` : a.clock && !todo.events ? `Nothing goes by its age now: ${esc(a.clock)}.` : 'It looks at the nights every ten minutes, when no camera records.';
  const row = (k, v, lvl) => `<tr><td>${k}</td><td${lvl ? ` class="lvl ${lvl}"` : ''}>${v}</td></tr>`, left = Math.max(0, (a.raw || 0) - (now.events || 0)), saved = (T.raw_bytes || 0) - (T.bytes || 0);
  const html = (a.trial_day_s ? row('TRIAL', `a day of the rules lasts <b>${fmtDur(a.trial_day_s)}</b> on this machine (METEORLINK_AGEING_DAY_S): the events are compressed much sooner than asked. Not for the nights of a mission`, 'warn') : '') +
    (todo.events ? row('To compress now', `${many(todo.events, 'event')}, ${size(todo.bytes)}` + (todo.room ? ` · ${num(todo.room)} for want of room` : '') + (todo.gain > 0 ? ` · about ${size(todo.gain)} given back` : '')) : '') +
    (left ? row('Not to be compressed yet', many(left, 'event')) : '') +
    row('Done on this machine', T.done ? `${many(T.done, 'event')} · ${size(T.raw_bytes)} → ${size(T.bytes)}${saved > 0 ? ` · <b>${size(saved)} given back</b>` : ''}` : 'nothing yet') +
    (w.kept ? row('Left raw', `${many(w.kept, 'event')}: a video would take about as much room as the raw file`) : '') +
    (w.failed && w.last_failure ? row('Not compressed', `${many(w.failed, 'event')}: <span class="mono">${esc(night(w.last_failure.folder))}/${esc(w.last_failure.event)}</span>, ${esc(w.last_failure.why)}. The raw file stays; it is tried again another day, three days in all`, 'warn') : '') +
    (w.ended && !going && !/^(a camera records|paused|stopped|a file is being made)/.test(w.ended) ? row('Last turn', esc(w.ended), 'warn') : '') +
    (a.left || []).map(x => row('Left alone', `<span class="mono">${esc(night(x.folder))}</span>: ${esc(x.why)}`)).join('');
  const sig = [word, note, html].join('\n');
  if (sig === drawn) return;   // (a button being pressed is not replaced)
  drawn = sig;
  $('#ageWord').textContent = word; $('#ageNote').innerHTML = note; $('#ageRows').innerHTML = html;
  const b = $('#ageBtn'); b.textContent = a.paused ? 'Go on' : 'Pause'; b.dataset.pause = a.paused ? '' : '1';
  b.title = a.paused ? 'Compress the old events again, between the nights' : 'Nothing more is compressed until you let it go on: what is being encoded stops, its raw file stays';
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#ageBtn').onclick = () => busy($('#ageBtn'), async () => {
    const paused = !!$('#ageBtn').dataset.pause, r = await api('/api/ageing', {paused});
    if (r.error) notify('error', 'Old events: ' + r.error); else notify('ok', paused ? 'Old events: paused' : 'Old events: it goes on, between the nights');
    drawn = ''; await poll();
  });
}
