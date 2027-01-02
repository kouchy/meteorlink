import {$, api, ask, busy, DEF, esc, fmtDur, notify, ST} from './base/core.js';
import {dtAttach} from './base/datetime.js';
import {tzLabel} from './header.js';
import {camRid, MON, poll, recordingCams} from './monitor/status.js';
import {updActions} from './availability.js';
import {ageFields} from './start/ageing.js';
import {updMode} from './start/options.js';

// ---------------- scheduled nights: a night every evening, from dusk to dawn (campaign/schedule.py) ----------------
// What the server says of them comes with the status (ST.schedules); Start makes them, Monitor lists them, the Stop
// button of the header stops a night, cancels a schedule, or both.
export const schedules = (s = ST) => (s && s.schedules) || [];
export const activeSchedules = (s = ST) => schedules(s).filter(v => v.active);
export const scheduleOf = (key, s = ST) => activeSchedules(s).find(v => v.camera_key === key) || null;

const p2 = n => String(n).padStart(2, '0');
const hm = t => { const d = new Date(t); return `${p2(d.getHours())}:${p2(d.getMinutes())}`; };
const hmU = t => { const d = new Date(t); return `${p2(d.getUTCHours())}:${p2(d.getUTCMinutes())}`; };
const TW = {civil: 'civil twilight (Sun 6° under the horizon)', nautical: 'nautical twilight (Sun 12° under the horizon)', astronomical: 'astronomical twilight (Sun 18° under the horizon)'};
// "2026-12-26, 18:12 → 07:19 Paris (GMT+1)": a night, in the time of this computer; its UTC times in the title
export function nightText(x) {
  const a = x.start * 1000, b = x.end * 1000;
  return `<span title="${esc(hmU(a))} → ${esc(hmU(b))} UTC · the evening of ${esc(x.date)} at the site">${esc(x.date)}, <b>${hm(a)} → ${hm(b)}</b> ${esc(tzLabel(a))}</span>`;
}
export function periodText(v) {
  const m = Math.round((v.margin_s || 0) / 60);
  return `${v.first ? 'from ' + esc(v.first) : 'every night'}${v.last ? ' to ' + esc(v.last) : v.first ? ', no end' : ', no end'}` +
    ` · <span title="${esc(TW[v.twilight] || '')}">${esc(v.twilight || 'nautical')}</span>${m ? ` ${m > 0 ? '+' : '−'}${Math.abs(m)} min` : ''}`;
}
function stateText(v, now, s) {
  if (v.unreadable) return `<span class="lvl error">its file cannot be read (${esc(v.unreadable)}): no night will start. Cancel it, then make it again from Start</span>`;
  if (v.stopped) return `<span class="muted">cancelled ${esc(String(v.stopped).slice(0, 16).replace('T', ' '))} UTC</span>`;
  if (!v.active) return '<span class="muted">ended: its last evening is past</span>';
  if (!v.scheduler_alive && v.dead_s > 90 && now / 1000 - (v.created_t || 0) > 90) return '<span class="lvl error">its scheduler does not run: no night will start</span>';
  if (v.status === 'recording') return `<span class="lvl ok">● recording${v.date ? ' the night of ' + esc(v.date) : ''}</span>` + until(v, now, s) + (v.waiting ? ` · <span class="lvl warn">waiting: ${esc(v.waiting)}</span>` : '');
  if (v.error && v.next) return `<span class="lvl error">tonight's night does not start: ${esc(v.error)}</span> · tried again every few minutes`;
  if (v.next) return (v.next.start * 1000 > now ? `next night in <b>${fmtDur(v.next.start - now / 1000)}</b>: ` : 'starting the night: ') + nightText(v.next) +
    ` <span class="muted" title="The position the night is computed from (Machine, Site)">· ${esc((v.next.site || {}).source || '')}</span>`;
  if (v.waiting) return `<span class="lvl warn">waiting: ${esc(v.waiting)}</span>`;
  return '<span class="muted">starting…</span>';
}
function until(v, now, s) {   // when the night that records ends, as its runner says it (the end can be moved in Monitor)
  const b = recordingCams(s).find(x => camRid(x) === v.runner), left = b && b.night.remaining_s;
  if (!(left > 0)) return '';
  const t = now + left * 1000;
  return ` until <b>${hm(t)}</b> ${esc(tzLabel(t))}`;
}
const HIST = {finished: ['ok', '●', 'recorded'], failed: ['error', '✕', 'not recorded to its end'], interrupted: ['error', '✕', 'interrupted'],
  refused: ['error', '✕', 'refused'], 'disk full': ['error', '✕', 'stopped before its end'], skipped: ['warn', '–', 'not recorded']};
function histText(v) {
  const h = (v.history || []).filter(e => e.outcome || e.done);
  if (!h.length) return '<span class="muted">—</span>';
  return '<span class="schedhist">' + h.map(e => { const k = HIST[e.outcome] || ['', '·', e.outcome || 'being tried'];
    return `<span class="lvl ${k[0]}" title="${esc(e.date)}: ${esc(k[2])}${e.detail ? ' (' + esc(e.detail) + ')' : ''}">${k[1]}</span>`; }).join('') + '</span>';
}
let SIG = '';
export function renderSchedules(s) {   // Monitor: the list, and what the header says of them
  const L = schedules(s), now = (s.now_epoch || Date.now() / 1000) * 1000, act = L.filter(v => v.active);
  $('#schedBox').hidden = !L.length;
  if (L.length) {
    const html = '<tr><th>camera</th><th>nights</th><th>now</th><th title="The last evenings: ● recorded, – not recorded (no night for the twilight, no camera, no disk), ✕ not recorded to its end">last evenings</th><th></th></tr>' +
      L.map(v => `<tr class="${v.active ? '' : 'off'}"><td><b>${esc(v.camera_name || v.runner)}</b></td><td>${periodText(v)}</td><td>${stateText(v, now, s)}</td><td>${histText(v)}</td>` +
        `<td>${v.active ? `<button class="btn" data-op data-sched-cancel="${esc(v.runner)}" title="No more nights start by themselves for this camera">Cancel the schedule</button>`
          : `<button class="btn" data-op data-sched-remove="${esc(v.runner)}" title="Takes this schedule out of the list; its nights stay where they are">Remove from the list</button>`}</td></tr>`).join('');
    if (html !== SIG) { $('#schedTbl').innerHTML = html; SIG = html; }
    $('#schedNote').textContent = act.length ? `· ${act.length} camera${act.length > 1 ? 's' : ''}: a night every evening, from dusk to dawn` : '· none goes on';
  }
  // the header: what is to come when nothing records, and the Stop button
  const rec = recordingCams(s).length, n = s.night || {};
  if (!rec && act.length) {
    const nx = act.map(v => v.next).filter(Boolean).sort((a, b) => a.start - b.start)[0], ph = $('#phase');
    if (['idle', 'finished'].includes(s.phase_all || s.phase)) { ph.textContent = 'SCHEDULED'; ph.title = `${act.length} camera${act.length > 1 ? 's have' : ' has'} a schedule: a night every evening (Monitor)`; }
    $('#elapsed').innerHTML = nx ? `| next night ${nx.start * 1000 > now ? 'in ' + fmtDur(nx.start - now / 1000) : 'starting'} · ${hm(nx.start * 1000)} → ${hm(nx.end * 1000)} ${esc(tzLabel(nx.start * 1000))}` : '| scheduled';
  }
  const b = $('#stopBtn');
  b.style.display = rec || act.length ? '' : 'none';
  b.classList.toggle('danger', rec > 0);
  // an icon and a word: on a phone only the icon shows, the word is in the title
  const word = rec === 1 && !act.length ? (n.stopping ? 'Stopping… (force)' : 'Stop night') : rec ? 'Stop…' : 'Schedules…';
  if (b.dataset.word !== word) {
    b.dataset.word = word;
    b.innerHTML = `<ui-icon name="${rec ? 'circle-stop' : 'moon'}"></ui-icon>${esc(word)}`;
  }
  b.title = rec === 1 && !act.length ? (n.stopping ? 'The night is stopping: click to force it' : 'Stop the night cleanly') : 'Stop a night that records, cancel a schedule, or both';
}

// ---------------- the Stop button of the header: nights that record, schedules that go on ----------------
const FORCE_TXT = 'Forcing kills the camera driver at once (and its acquisition program): the segment being written may be cut. Without it, the night runner kills it by itself 4 min after the stop.';
export async function stopDialog() {
  const rec = recordingCams(ST), act = activeSchedules(ST);
  const on = rec.filter(b => !b.night.stopping), ending = rec.filter(b => b.night.stopping);
  const sOf = rid => act.find(v => v.runner === rid);
  const nightRow = (b, cls, tick) => `<label class="cb stoprow"><input type="checkbox" class="${cls}" value="${esc(camRid(b))}" ${tick ? 'checked' : ''}> <span><b>${esc(b.name || camRid(b))}</b> ` +
    `<span class="muted">${!b.night.stopping && b.night.remaining_s > 60 ? fmtDur(b.night.remaining_s) + ' left · ' : ''}<span class="mono">${esc(b.night.out || '')}</span></span>` +
    (sOf(camRid(b)) && cls === 'stopcam' ? '<br><span class="note">its schedule goes on: a night starts again the next evening of the schedule, unless it is cancelled too</span>' : '') + '</span></label>';
  const schedRow = v => `<label class="cb stoprow"><input type="checkbox" class="stopsched" value="${esc(v.runner)}"> <span><b>${esc(v.camera_name || v.runner)}</b> <span class="muted">${periodText(v)}</span>` +
    `<br><span class="note">${v.night_running ? 'the night that records now goes on to its end, unless it is stopped too' : v.next ? 'next night: ' + nightText(v.next) : 'no night to come yet'}</span></span></label>`;
  const html = (on.length ? `<h4 class="stoph">Nights that record now</h4><p class="note">A night ticked ends now, cleanly: its last segment is closed, its summary written. The others go on.</p>` +
      on.map(b => nightRow(b, 'stopcam', !act.length && (on.length === 1 || camRid(b) === MON.rid))).join('') : '') +
    (act.length ? `<h4 class="stoph">Schedules: the nights to come</h4><p class="note">A schedule ticked is cancelled: no more nights start by themselves for its camera.</p>` + act.map(schedRow).join('') : '') +
    (ending.length ? `<h4 class="stoph">Already stopping</h4><p class="note">The last segment is being closed, FMDT finishes its tracks. <span class="lvl warn">Tick one only to FORCE it.</span> ${FORCE_TXT}</p>` +
      ending.map(b => nightRow(b, 'forcecam', false)).join('') : '') +
    (on.length + act.length > 1 ? '<p><label class="cb"><input type="checkbox" id="stopAll"> <b>Everything</b>: stop every night and cancel every schedule</label></p>' : '');
  const answer = ask({title: 'Stop what?', danger: true, yes: '■ Stop', no: 'Close', html});
  const ticked = c => [...document.querySelectorAll(`#askBody .${c}:checked`)].map(x => x.value);
  const upd = () => {   // the button says what it will do, and does nothing while nothing is ticked
    const a = ticked('stopcam').length, c = ticked('stopsched').length, f = ticked('forcecam').length, parts = [];
    if (a) parts.push(`stop ${a} night${a > 1 ? 's' : ''}`);
    if (f) parts.push(`force ${f} stop${f > 1 ? 's' : ''}`);
    if (c) parts.push(`cancel ${c} schedule${c > 1 ? 's' : ''}`);
    $('#askYes').disabled = !parts.length;
    $('#askYes').textContent = parts.length ? '■ ' + parts.join(', ').replace(/^./, x => x.toUpperCase()) : 'Tick what to stop';
  };
  $('#askBody').onchange = e => {
    if (e.target.id === 'stopAll') document.querySelectorAll('#askBody .stopcam, #askBody .stopsched').forEach(x => { x.checked = e.target.checked; });
    upd();
  };
  upd();
  const ok = await answer;
  const stop = ticked('stopcam'), force = ticked('forcecam'), cancel = ticked('stopsched');
  $('#askBody').onchange = null;
  if (!ok) return;
  const name = id => { const b = rec.find(x => camRid(x) === id), v = sOf(id); return (b && b.name) || (v && v.camera_name) || id; };
  // the window showed the nights of when it opened: a night that ended meanwhile, or another one of the same camera
  // that started since, is left alone
  const same = id => { const was = rec.find(x => camRid(x) === id), b = recordingCams(ST).find(x => camRid(x) === id); return !!(was && b && b.night.out === was.night.out); };
  const gone = stop.concat(force).filter(id => !same(id));
  if (gone.length) notify('warn', `Not stopped, the night shown is over: ${gone.map(name).join(', ')}`, 15000);
  for (const rid of cancel) {   // the schedules first: a night stopped is then not followed by another
    const r = await api('/api/schedule/stop', {runner: rid});
    if (r.error) notify('error', `Schedule of ${name(rid)} not cancelled: ${r.error}`, 20000);
    else if (r.night_running && !stop.includes(rid) && !force.includes(rid)) notify('warn', `Schedule of ${name(rid)} cancelled. Its night records now and goes on to its end: Stop ends it`, 20000);
    else notify('info', `Schedule of ${name(rid)} cancelled`);
  }
  for (const [all, escalate] of [[stop, false], [force, true]]) {
    const ids = all.filter(same);
    if (!ids.length) continue;
    const r = await api('/api/stop', {runners: ids, escalate});
    if (r.error) notify('error', 'Stop refused: ' + r.error); else notify('info', `${escalate ? 'Stop forced' : 'Stop requested'}: ${(r.runners || ids).map(name).join(', ')}`);
  }
  poll();
}
async function cancelOne(rid) {   // Monitor, the button of a schedule
  const v = schedules().find(x => x.runner === rid); if (!v) return;
  const out = ((recordingCams(ST).find(x => camRid(x) === rid) || {}).night || {}).out;
  if (!await ask({title: `Cancel the schedule of ${v.camera_name || rid}?`, danger: true, yes: 'Cancel the schedule', no: 'Keep it',
      html: `No more nights start by themselves for this camera (${periodText(v)}).<br>` +
        (v.night_running ? '<label class="cb"><input type="checkbox" id="cancelNight"> Also stop the night that records now (it ends cleanly). Without it the night goes on to its end.</label>'
          : 'Nothing records now: nothing else changes. The nights already recorded stay where they are.')})) return;
  const also = $('#cancelNight') && $('#cancelNight').checked;
  const r = await api('/api/schedule/stop', {runner: rid});
  if (r.error) { notify('error', `Schedule not cancelled${also ? ', and its night not stopped' : ''}: ${r.error}`, 20000); return; }
  const now = ((recordingCams(ST).find(x => camRid(x) === rid) || {}).night || {}).out;
  if (also && now && now === out) {   // the night the window told of, not another one
    const q = await api('/api/stop', {runners: [rid], escalate: false});
    notify(q.error ? 'error' : 'info', q.error ? 'Schedule cancelled, but the stop of its night is refused: ' + q.error : `Schedule of ${v.camera_name || rid} cancelled, stop of its night requested`);
  } else if (r.night_running) notify('warn', `Schedule of ${v.camera_name || rid} cancelled. Its night records now and goes on to its end: Stop ends it`, 20000);
  else notify('info', `Schedule of ${v.camera_name || rid} cancelled`);
  poll();
}

// ---------------- Start: Schedule = Single night / Multiple nights ----------------
export const SCHED = {every: false, preview: null, sig: '', busy: false};
export const schedEvery = () => SCHED.every;
export function schedBody() {   // the part of the request that is the schedule
  const m = parseFloat($('#f_schedMargin').value);
  return {first: $('#f_schedFirst').value || null, last: $('#f_schedLast').value || null, twilight: $('#f_schedTw').value, margin_min: isNaN(m) ? 0 : m};
}
export function schedIssue() {   // why such a schedule cannot be made ('' when it can)
  const b = schedBody(), p = SCHED.preview;
  if (b.first && b.last && b.last < b.first) return 'the last evening of the schedule is before the first';
  if (Math.abs(b.margin_min) > 360) return 'the margin of the schedule is 360 min at most';
  if (!p) return 'the nights of the schedule are being computed';
  if (p.error) return p.error;
  if (!p.site) return (p.why_none || 'no position') + ': the nights are computed from the position of the site';
  if (!(p.nights || []).length) return 'no night in this schedule: its last evening is past, or the Sun does not go low enough at this place on these dates';
  return '';
}
export async function loadSchedPreview(force) {   // the nights such a schedule would record, asked when its fields change
  if (!SCHED.every) return;
  const b = schedBody(), cam = $('#f_cam').value || '', sig = JSON.stringify([b, cam]);
  if (!force && sig === SCHED.sig && (SCHED.preview || SCHED.busy)) return;
  if (sig !== SCHED.sig) SCHED.preview = null;   // another camera, other dates: what was computed is not theirs
  SCHED.sig = sig; SCHED.busy = true;
  const q = new URLSearchParams({first: b.first || '', last: b.last || '', twilight: b.twilight, margin_min: String(b.margin_min), camera: cam});
  const r = await api('/api/schedule/preview?' + q, undefined, {quiet: true});
  if (sig !== SCHED.sig) return;   // the fields changed meanwhile (the request of the new ones is on its way)
  SCHED.busy = false;
  SCHED.preview = r.error && !r.nights ? {error: r.error} : r;
  schedDraw(); updActions();
}
function schedDraw() {
  const p = SCHED.preview, why = schedIssue(), el = $('#f_schedInfo');
  if (!SCHED.every) { el.innerHTML = ''; return; }
  if (!p) { el.innerHTML = '<span class="muted">computing the nights…</span>'; return; }
  // each night and the position: a piece that is not cut, the pieces fill the width there is before a new line
  const src = p.site ? `<span class="muted nw">position: ${p.site.lat.toFixed(3)}°, ${p.site.lon.toFixed(3)}° (${esc(p.site.source)}${p.site.since ? ' of ' + esc(String(p.site.since).slice(0, 10)) : ''}; Machine, Site)</span>` : '';
  el.innerHTML = why ? `<span class="lvl error">${esc(why)}</span>` : (p.nights || []).map((x, i) => `<span class="nw">${i ? 'then ' : x.now ? '→ the night going on: ' : '→ first night: '}${nightText(x)}` +
    ` <span class="muted">(${fmtDur(x.end - x.start)})</span></span>`).join(' · ') + ((p.no_night || []).length ? `<br><span class="lvl warn">no night for this twilight on ${esc(p.no_night.slice(0, 3).join(', '))}${p.no_night.length > 3 ? '…' : ''}: skipped</span><br>` : ' · ') + src;
}
export function setSchedule(every) {
  SCHED.every = !!every;
  localStorage.setItem('sched:every', SCHED.every ? '1' : '');
  document.querySelectorAll('#f_sched button').forEach(b => b.setAttribute('aria-pressed', String((b.dataset.sched === 'every') === SCHED.every)));
  $('#f_schedRow').hidden = !SCHED.every; $('#f_untilRow').hidden = SCHED.every;
  schedDraw(); updMode(); updActions();
  if (SCHED.every) loadSchedPreview(true);
}
// Start, every night: one schedule per camera of the form. tabs: [{camera, settings, ...}], fd: the fields of the form
export async function scheduleAll(tabs, fd) {
  const sch = schedBody(), out = [];
  for (const x of tabs) {
    const body = {...fd, ...ageFields(x), camera: x.camera, settings: x.settings || {}, compress: x.compress, codec: x.codec, codec_speed: x.codec_speed, segment_s: x.segment_s, ram_mb: x.ram_mb, fmdt_preset: x.fmdt_preset,
      fmdt_off: !!x.fmdt_off || DEF.fmdt_built === false, ...(x.base && x.base.path ? {folder: x.base.path} : {}), schedule: sch};
    ['night', 'until', 'duration_min', 'out', 'cameras', 'restart_after_reboot'].forEach(k => delete body[k]);
    Object.keys(body).forEach(k => { if (body[k] === undefined || body[k] === '') delete body[k]; });
    out.push({camera: x.camera, r: await api('/api/schedule', body)});
  }
  return out;
}

// ---------------- Machine: the position of the site ----------------
const deg = (v, pos, neg) => v == null ? '—' : `${Math.abs(v).toFixed(4)}° ${v >= 0 ? pos : neg}`;
export async function loadSite() {
  const r = await api('/api/machine/site', undefined, {quiet: true});
  if (r.error) return;
  const row = (k, v, lvl) => `<tr><td>${k}</td><td class="${lvl ? 'lvl ' + lvl : ''}">${v}</td></tr>`, g = r.gps, t = r.typed || {}, u = r.used;
  $('#siteNow').innerHTML = row('GPS', g ? `${deg(g.lat, 'N', 'S')}, ${deg(g.lon, 'E', 'W')}${g.alt != null ? ', ' + Math.round(g.alt) + ' m' : ''}` : 'no fix now', g ? 'ok' : '') +
    row('Typed', t.lat != null ? `${deg(t.lat, 'N', 'S')}, ${deg(t.lon, 'E', 'W')}${t.alt != null ? ', ' + Math.round(t.alt) + ' m' : ''}${t.force ? ' · used even when the GPS has a fix' : ''}` : 'none') +
    row('Used by the schedules', u ? `${deg(u.lat, 'N', 'S')}, ${deg(u.lon, 'E', 'W')} · ${esc(u.source)}${u.since ? ' of ' + esc(String(u.since).slice(0, 16).replace('T', ' ')) + ' UTC' : ''}` : esc(r.why_none || 'none'), u ? 'ok' : 'warn');
  if (document.activeElement && document.activeElement.closest && document.activeElement.closest('#siteSet')) return;   // being typed: left alone
  $('#siteLat').value = t.lat != null ? t.lat : ''; $('#siteLon').value = t.lon != null ? t.lon : ''; $('#siteAlt').value = t.alt != null ? t.alt : '';
  $('#siteForce').checked = !!t.force;
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#stopBtn').onclick = () => busy($('#stopBtn'), stopDialog);
  $('#schedTbl').addEventListener('click', e => {
    const c = e.target.closest('[data-sched-cancel]'), r = e.target.closest('[data-sched-remove]');
    if (c) busy(c, () => cancelOne(c.dataset.schedCancel));
    if (r) busy(r, async () => { const q = await api('/api/schedule/remove', {runner: r.dataset.schedRemove}); if (q.error) notify('error', 'Not removed: ' + q.error); poll(); });
  });
  document.querySelectorAll('#f_sched button').forEach(b => { b.onclick = () => setSchedule(b.dataset.sched === 'every'); });
  for (const [sel, k] of [['#f_schedTw', 'twilight'], ['#f_schedMargin', 'margin']]) {   // kept from one schedule to the next
    const v = localStorage.getItem('sched:' + k); if (v != null && v !== '') $(sel).value = v;
    $(sel).addEventListener('change', () => localStorage.setItem('sched:' + k, $(sel).value));
  }
  // the two evenings: a day picked in the calendar of the page, as the end of a single night is (today: the day of this computer)
  const today = () => { const d = new Date(); return [d.getFullYear(), d.getMonth() + 1, d.getDate(), 0, 0, 0]; };
  dtAttach($('#f_schedFirst'), today, true); dtAttach($('#f_schedLast'), today, true);
  ['#f_schedFirst', '#f_schedLast', '#f_schedTw', '#f_schedMargin'].forEach(sel => $(sel).addEventListener('input', () => { SCHED.preview = null; schedDraw(); updActions(); loadSchedPreview(); }));
  setInterval(() => { if (SCHED.every && $('#tab-start').classList.contains('active')) loadSchedPreview(true); }, 30000);   // the night moves with the clock and the GPS
  SCHED.every = localStorage.getItem('sched:every') === '1';
  document.querySelectorAll('#f_sched button').forEach(b => b.setAttribute('aria-pressed', String((b.dataset.sched === 'every') === SCHED.every)));
  $('#f_schedRow').hidden = !SCHED.every; $('#f_untilRow').hidden = SCHED.every;
  if (SCHED.every) loadSchedPreview(true);
  $('#siteSave').onclick = () => busy($('#siteSave'), async () => {
    const num = sel => $(sel).value.trim() === '' ? null : Number($(sel).value.replace(',', '.'));
    const body = {lat: num('#siteLat'), lon: num('#siteLon'), force: $('#siteForce').checked};
    if (num('#siteAlt') != null) body.alt = num('#siteAlt');
    const r = await api('/api/machine/site', body);
    if (r.error) { notify('error', 'Position not saved: ' + r.error, 15000); return; }
    notify('ok', 'Position of the site saved'); document.activeElement.blur(); await loadSite(); loadSchedPreview(true);
  });
  $('#siteClear').onclick = () => busy($('#siteClear'), async () => {
    const r = await api('/api/machine/site', {clear: true});
    if (r.error) { notify('error', 'Not removed: ' + r.error); return; }
    notify('info', 'Typed position removed'); document.activeElement.blur(); await loadSite(); loadSchedPreview(true);
  });
  $('#siteGps').onclick = async () => {   // what the GPS says now, copied in the fields (then Save)
    const r = await api('/api/machine/site', undefined, {quiet: true});
    if (r.error || !r.gps) { notify('warn', 'The GPS has no fix now'); return; }
    $('#siteLat').value = r.gps.lat; $('#siteLon').value = r.gps.lon; $('#siteAlt').value = r.gps.alt != null ? Math.round(r.gps.alt) : '';
  };
  loadSite();
  setInterval(() => { if ($('#tab-pre').classList.contains('active')) loadSite(); }, 20000);
}
