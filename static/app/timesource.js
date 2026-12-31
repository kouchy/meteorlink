import {$, api, ask, ASK, busy, CUR_TAB, esc, notify, num, setDis} from './base/core.js';

// ---------------- Machine tab, section Time: the time source of the machine ----------------
// Two sources, chosen here before the night and never switched by themselves: the GPS (in the field) or Internet
// time servers (NTP), those of Ubuntu or addresses given here, which take their place. With neither, Manual: chrony
// follows no source and the clock is set by hand, here. The server does the changes through a small root program
// (install step timesource); this page only shows, measures and asks.
// The clock is set by a difference, not by a time: the page asks the machine its time a few times, compares with
// the clock of this device, and sends "move your clock by so much". A difference stays true while the request
// travels; a time would be late by the trip. A time typed from a watch goes the same way: this device is then only
// the stopwatch (performance.now(), not its clock) between the click, the moment the watch showed that time, and the
// measure.
const TS = {st: null, key: null, draft: null, t: null,   // draft: the list of servers being edited, null when none
            m: null, tick: null,                         // m: the last measure {off, unc, token, rt} or {error}
            seq: 0, lock: false};                        // seq: counts what this page asked to change; lock: a change of the section is being asked
const HOUR = 3600, HAND_S = 0.5;                         // a move of an hour or more is asked twice; how sure a click on a watch is
const OPEN = 'Another question was open while the clock was measured: answer it, then set the clock again.';   // (the question of the setting must not come under a hand that answers another one)
const HOST = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$/;
const IPV6 = /^[0-9A-Fa-f:]{2,39}$/;
const MAX_SERVERS = 8;
const LBL = {gps: 'GPS', internet: 'Internet', manual: 'Manual'};
const two = n => String(n).padStart(2, '0');
function span(s, fine) {   // a length of time in words: 4 ms, 0.21 s, 3 min 12 s, 2 h 05 min, 412 d 3 h. fine (how far a clock is): one unit more, 2 h 05 min 09 s
  s = Math.abs(s);
  if (s < 0.9995) return num(s * 1000, s < 0.00995 ? 1 : 0) + ' ms';
  if (s < 59.95) return num(s, s < 9.995 ? 2 : 1) + ' s';
  s = Math.round(s);
  const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  if (s < 3600) return m + ' min ' + two(x) + ' s';
  if (s < 86400) return h + ' h ' + two(m) + ' min' + (fine ? ' ' + two(x) + ' s' : '');
  return d + ' d ' + h + ' h' + (fine ? ' ' + two(m) + ' min' : '');
}
// (the offset of a source that is only watched is the real error of a clock set by hand: it may be minutes)
const ms = s => s == null ? '—' : (s >= 0 ? '+' : '−') + (Math.abs(s) < 1 ? num(Math.abs(s) * 1000, Math.abs(s) < 0.01 ? 2 : 1) + ' ms' : span(s, true));
const pm = s => s == null ? '' : ' (± ' + (s < 1 ? num(s * 1000, s < 0.01 ? 2 : 1) + ' ms' : span(s)) + ')';
const utc = t => { const d = new Date(t * 1000); return isNaN(d) ? '—' : d.toISOString().slice(0, 19).replace('T', ' '); };   // seconds -> 2026-12-13 21:45:00
const utcFine = t => { const d = new Date(Math.round(t * 100) * 10); return isNaN(d) ? '—' : d.toISOString().slice(0, 22).replace('T', ' '); };   // ... to the hundredth: 21:44:59.94
const cap = x => x ? x[0].toUpperCase() + x.slice(1) : '';
// how far a clock is from a source, in words. d: the clock minus the source, e: how sure that is
const tsOff = (d, e) => Math.abs(d) <= e ? 'at' : `${span(d, true)} ${d > 0 ? 'ahead of' : 'behind'}`;
function typedUtc(text) {   // "2026-12-13 21:45:00" (UTC) -> seconds, null when it is not a time
  const m = /^(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d)(?::(\d\d))?$/.exec(text.trim());
  if (!m) return null;
  const [y, mo, d, h, mi, se] = m.slice(1).map(x => +(x || 0));
  const t = Date.UTC(y, mo - 1, d, h, mi, se), b = new Date(t);
  return b.getUTCFullYear() === y && b.getUTCMonth() === mo - 1 && b.getUTCDate() === d && h < 24 && mi < 60 && se < 60 ? t / 1000 : null;   // (no 31st of February)
}
const goodAddress = a => a.length <= 253 && (HOST.test(a) || (a.includes(':') && IPV6.test(a)));

export async function tsLoad() {
  clearTimeout(TS.t);
  const seq = TS.seq;
  const r = await api('/api/machine/timesource');
  if (seq === TS.seq) {   // (not what was read before, or while, this page set the clock or changed the source: it may say the state of before)
    if (r.error) { TS.key = null; $('#tsSources').innerHTML = `<tr><td class="lvl error">${esc(r.error)}</td></tr>`; }   // (drawn again at the next answer)
    else {
      tsTake(r);
      if (r.chrony && r.mode !== 'manual' && !r.followed) tsChronyText();   // nothing followed: the section sends the reader to what chrony says of each source, below, read again with it
      if (r.mode === 'manual') tsMeasured(await tsMeasure(3));   // the two clocks drift apart: measured again at every look
    }
  }
  clearTimeout(TS.t);   // (two calls may overlap: one timer all the same)
  if (CUR_TAB === 'pre') TS.t = setTimeout(tsLoad, 10000);   // offsets and reachability move
}

function tsTake(r) {   // a state of the server: drawn again when something else than the age of the setting changed
  const fresh = !!(r.clock && r.clock.set && r.clock.age_s < 120);   // (but for what the lines say of a setting just made)
  const key = JSON.stringify([fresh, r], (k, v) => k === 'age_s' ? undefined : v);
  const at = s => s && s.clock && s.clock.set ? s.clock.set.at : null;
  if (at(TS.st) !== at(r)) TS.m = null;   // the clock was set, maybe from another page: a measure of before says nothing of it
  TS.st = r;
  if (key !== TS.key) { TS.key = key; tsRender(); }
  else if (r.mode === 'manual') { tsSetText(); tsRun(); }   // ("set 3 min ago" moves by itself; the clocks stopped when the tab was left)
}

async function tsOne(btn, fn) {   // one change of the section at a time: their questions must not take the place of one another
  if (TS.lock) {   // (said, unless it is the same button clicked twice: a click on a watch that is dropped must be known)
    if (!btn.classList.contains('busy')) notify('warn', 'Another change of this section is in progress: click again when it is over.');
    return;
  }
  TS.lock = true;
  try { return await busy(btn, fn); } finally { TS.lock = false; }
}

function tsRender() {
  const s = TS.st, g = s.gps, n = s.internet, fol = s.followed;
  const tag = (kind, label) => (s.mode === kind ? ' <span class="lvl ok">chosen</span>' : '')
    + (fol && (fol.kind === 'gps' ? 'gps' : 'internet') === kind ? ` <span class="note">followed now${label ? ': ' + esc(label) : ''}</span>` : '');
  const gpsTxt = !g.configured ? 'none set up on this machine (install steps gps and chrony-gps): the clock follows Internet'
    : g.reachable ? 'gives the time, offset ' + ms(g.offset_s) + pm(g.error_s) + ' (NMEA without PPS: about 0.1 s)'
    : 'gives no time now (no reception)';
  const best = n.sources.filter(x => x.reachable).sort((a, b) => a.error_s - b.error_s)[0];
  const netTxt = (n.reachable ? `${n.reachable} server(s) answer; the best: ${esc(best.name)}, offset ${ms(best.offset_s)}${pm(best.error_s)}`
    : s.mode === 'manual' && s.clock.set && s.clock.age_s < 120 ? 'no server answers yet: chrony measures them again after a setting of the clock (it takes up to a minute)'
    : 'no server answers (no Internet?)')
    + (s.dhcp.length ? `<br><span class="note">Given by the network (DHCP), ${s.dhcp_selectable ? 'could be followed' : 'only watched'}: <span class="mono">${esc(s.dhcp.map(d => d.name).join(', '))}</span></span>` : '');
  const row = (cls, icon, name, txt, kind, label) => `<tr class="${cls}"><td class="ic"><ui-icon name="${icon}"></ui-icon></td>
    <td class="nm">${name}${tag(kind, label)}</td><td class="dt">${txt}</td></tr>`;
  $('#tsSources').innerHTML = row(g.reachable ? 'ok' : s.mode === 'gps' ? 'warn' : 'unk', 'satellite', 'GPS', gpsTxt, 'gps', '')
    + row(n.reachable ? 'ok' : s.mode === 'internet' ? 'warn' : 'unk', 'server', 'Internet', netTxt, 'internet', fol && fol.kind === 'ntp' ? fol.name : '');
  $('#tsMode').querySelectorAll('[data-ts]').forEach(b => {
    b.setAttribute('aria-pressed', String(b.dataset.ts === s.mode));
    setDis(b, !s.can_change ? s.why_not : b.dataset.ts === 'gps' && !g.configured ? 'no GPS is set up on this machine'
      : b.dataset.ts === 'manual' && s.helper_old ? s.why_not_set : '');
  });
  // what is wrong now, in one line
  let warn = '';
  if (!s.chrony) warn = 'chronyc does not answer: is chrony running?';
  else if (s.mode === 'both') warn = 'The GPS and the Internet servers can both be followed: chrony chooses by itself. Choose one.';
  // (what is wrong with the clock itself is said below; a night that runs, beside the buttons)
  else if (s.mode === 'manual') warn = s.can_set || !s.can_change || s.why_not_set === s.clock.why ? '' : esc(cap(s.why_not_set)) + '.';
  else if (s.mode === 'none') warn = 'No source can be followed: the clock is not corrected. Choose one.';
  else if (s.dhcp_selectable) warn = `Servers given by the network (DHCP) could be followed: ${esc(s.dhcp.filter(d => d.selectable).map(d => d.name).join(', '))}. Click ${s.mode === 'internet' ? 'Internet' : 'GPS'} again to keep them watched only (install step timesource up to date).`;
  else if (s.mode === 'gps' && !g.reachable) warn = 'The GPS gives no time: the clock is not corrected until it does (the Internet servers are only watched).';
  else if (s.mode === 'internet' && !n.reachable) warn = 'No Internet server answers: the clock is not corrected until one does (the GPS is only watched).';
  else if (!fol) warn = `chrony follows no source now, although it hears the one chosen (${LBL[s.mode]}). After a change, or a start of the machine, it takes up to a minute; if it lasts, read below what chrony says of each source.`;
  else if ((fol.kind === 'gps') !== (s.mode === 'gps')) warn = `chrony follows ${esc(fol.name)}, not the chosen source.`;
  $('#tsWarn').innerHTML = warn ? `<ui-icon name="triangle-alert" size="sm"></ui-icon> ${warn}` : '';
  $('#tsWarn').hidden = !warn;
  $('#tsWhy').textContent = s.can_change ? '' : s.why_not;
  tsServers();
  tsManual();
}

// ---- Manual: the clock set by hand ----
function tsManual() {
  const s = TS.st, on = s.mode === 'manual';
  $('#tsManual').hidden = !on;
  if (!on) { clearInterval(TS.tick); TS.tick = null; TS.m = null; return; }
  tsSetText();
  const c = s.clock;
  $('#tsRtc').innerHTML = !c.rtc ? 'This machine has no hardware clock: when it is switched off its time is lost, and the clock is to be set again after every start.'
    : c.rtc_set.ok === false ? `<span class="lvl warn">The hardware clock of the machine could not be set from its clock</span> (${esc(c.rtc_set.error || 'no reason given')}): after a restart the clock is to be set again.`
    : 'The hardware clock of the machine is set from its clock at every setting, then every hour: '
      + (c.battery === false ? 'it keeps the time through a restart. <span class="lvl warn">It has no battery</span>: when the power is cut the time is lost, the clock is to be set again, and no night starts until it is.'
        : c.battery ? 'it keeps the time while the machine is off, on its battery.'
        : 'it keeps the time while the machine is off, as long as it has a battery. After a power cut without one, the clock is to be set again.');
  const h = c.history || [];
  $('#tsHist').hidden = !h.length;
  $('#tsHistT').innerHTML = '<tr><th>When (UTC)</th><th>How</th><th>Moved by</th><th>To within</th></tr>' + h.slice().reverse().map(e =>
    `<tr><td class="mono">${utc(e.at)}</td><td>${tsHow(e)}</td><td>${typeof e.moved_s === 'number' ? (e.moved_s >= 0 ? '+' : '−') + span(e.moved_s, true) : '—'}</td>
     <td>${typeof e.uncertainty_s === 'number' ? '± ' + span(e.uncertainty_s) : '—'}</td></tr>`).join('');
  ['#tsSetDev', '#tsTyped', '#tsSetTyped'].forEach(b => setDis(b, s.can_set ? '' : s.why_not_set));
  tsShow();
  tsRun();
}

function tsRun() { if (!TS.tick) TS.tick = setInterval(tsClocks, 100); tsClocks(); }   // (tsClocks stops it when the clocks are not shown)

const tsHow = e => e.by === 'device' ? 'from the clock of a device' : e.by === 'typed' ? 'typed from a watch'
  : 'as chrony left it' + (e.source ? ` (it followed ${esc(e.source)})` : '');

// how sure a setting is: how well the clock was copied from that device or that watch, not how right they were
const tsSure = e => typeof e.uncertainty_s !== 'number' ? '' : ', to within ' + span(e.uncertainty_s) + (e.by === 'device' ? ' of that device' : e.by === 'typed' ? ' of that watch' : '');
// what the best source chrony only watches says of the clock of the machine: the real error of a clock set by hand
const tsSeen = w => `${esc(w.name)}, a source chrony only watches, sees it ${tsOff(w.offset_s, Math.abs(w.error_s))} its time${pm(Math.abs(w.error_s))}`;

function tsSetText() {   // what the clock is worth: set when and how, what a watched source says of it, or what is wrong
  const c = TS.st.clock, e = c.set, w = c.watched;
  const last = e ? `${utc(e.at)} UTC, ${tsHow(e)}${tsSure(e)}` : '';
  const age = Math.max(0, c.age_s || 0);   // (as the machine counts it: the clock of this device may be the wrong one)
  const ago = `Set ${age < 60 ? 'less than a minute' : age < 3600 ? Math.floor(age / 60) + ' min' : span(age)} ago: ${last}.`;
  const when = TS.st.can_set || !TS.st.why_not_set ? '' : `, as soon as it can be (${esc(TS.st.why_not_set)})`;   // (not during a night)
  $('#tsSet').innerHTML = c.valid
    ? (c.far ? `<span class="lvl warn">The clock is set, but a source says another time.</span> ${tsSeen(w)}: set the clock again, from a device whose clock is right or from a watch${when}. ${ago}`
       : `<span class="lvl ok">The clock can be trusted.</span> ${ago}` + (w ? ` ${tsSeen(w)}.` : ''))
      + (c.restarts ? ` The machine restarted ${c.restarts} time${c.restarts > 1 ? 's' : ''} since, off for ${span(c.off_s)} in all: its clock was then kept by the hardware clock alone, which drifts more.` : '')
    : `<span class="lvl error">The clock is to be set.</span> ${esc(cap(c.why || ''))}.` + (e ? ` <span class="note">Last setting: ${last}.</span>` : '');
}

async function tsMeasure(n) {   // this device minus the machine, in seconds: asked n times, the fastest answer is the surest
  let best = null;
  const seq = TS.seq;
  for (let i = 0; i < n; i++) {
    const p0 = performance.now(), d0 = Date.now();
    const r = await api('/api/machine/clock', undefined, {timeout: 5000});
    const rt = performance.now() - p0;
    if (r.error || typeof r.utc !== 'number' || typeof r.token !== 'string') return {seq, error: r.error || 'the machine did not say its time'};
    // (the machine read its clock somewhere in the trip: taken as its middle. utc, at: that time, and when it was on the stopwatch of this page)
    if (!best || rt < best.rt) best = {seq, rt, off: (d0 + rt / 2) / 1000 - r.utc, unc: rt / 2000 + 0.001, token: r.token, utc: r.utc, at: p0 + rt / 2, dat: d0 + rt / 2};
  }
  return best;
}

function tsMeasured(m) {   // shown, unless the clock was set or its source changed since this measure started
  if (m.seq === TS.seq && TS.st && TS.st.mode === 'manual') { TS.m = m; tsShow(); tsClocks(); }
  return m;
}

const tsFar = m => Math.abs(m.off) <= m.unc ? `the same as this device (± ${span(m.unc)})`
  : `${span(m.off, true)} ${m.off > 0 ? 'behind' : 'ahead of'} this device (± ${span(m.unc)})`;

// What a source chrony only watches says of the clock of this device: the device minus the machine (the measure m)
// plus the machine minus the source. {d: this device minus the source, e: how sure, far: it is the device that
// seems wrong, name}, null when no such source answers or nothing is measured. The clock is set from this device as
// it is: a device that is wrong sets the clock wrong, however well it is copied
function tsDevice(m) {
  const c = TS.st && TS.st.clock, w = c && c.watched;
  if (!w || !m || m.error) return null;
  const d = m.off + w.offset_s, e = m.unc + Math.abs(w.error_s);
  return {d, e, far: Math.abs(d) - e > c.far_s, name: w.name};
}

function tsShow() {   // the difference between the two clocks, in words
  const m = TS.m, v = tsDevice(m);
  $('#tsDiff').textContent = !m ? 'measuring…' : m.error ? 'not measured: ' + m.error : tsFar(m);
  $('#tsDevNote').innerHTML = v && v.far
    ? `<span class="lvl warn">${tsOff(v.d, v.e)} ${esc(v.name)}</span>, a source chrony only watches (± ${span(v.e)}): the clock of this device seems wrong, do not set the clock of the machine from it`
    : 'taken as right when the clock is set from it' + (v ? `: ${tsOff(v.d, v.e)} the time of ${esc(v.name)}, a source chrony only watches (± ${span(v.e)})` : '');
}

function tsClocks() {   // the two clocks, every tenth of a second while they are shown
  if (CUR_TAB !== 'pre' || !TS.st || TS.st.mode !== 'manual') { clearInterval(TS.tick); TS.tick = null; return; }
  const now = Date.now() / 1000, m = TS.m && !TS.m.error ? TS.m : null;
  const a = m ? utc(now - m.off) + ' UTC' : '—', b = utc(now) + ' UTC';
  if ($('#tsNowM').textContent !== a) $('#tsNowM').textContent = a;
  if ($('#tsNowD').textContent !== b) $('#tsNowD').textContent = b;
}

function tsTypedNote() {
  const v = $('#tsTyped').value, t = typedUtc(v);
  $('#tsTypedNote').textContent = !v.trim() ? '' : t === null ? 'year-month-day hour:minute:second, in UTC'
    : `${new Date(t * 1000).toLocaleTimeString([], {timeZoneName: 'short'})} on this device`;
}

async function tsSetClock(m, off, unc, by) {
  TS.seq++;   // what was asked before, or is while the clock is set, is not shown: it may say the clock of before
  const r = await api('/api/machine/clock', {offset_s: Math.round(off * 1e6) / 1e6, uncertainty_s: Math.round(unc * 1e6) / 1e6, by, token: m.token},
                      {timeout: 90000});   // (the server gives the root program a minute; a link that hangs must not hold the section for ever)
  TS.seq++; TS.m = null;
  if (r.error) { notify('error', cap(r.error), 12000); tsShow(); tsLoad(); return false; }   // (the clock may have moved all the same: the state and a measure are asked again)
  tsTake(r);
  notify('ok', `Clock of the machine moved ${r.moved_s >= 0 ? 'forward' : 'back'} by ${span(r.moved_s, true)}` + (r.rtc === true ? '; its hardware clock is set too' : ''));
  if (r.rtc === false) notify('warn', `The hardware clock of the machine was not set (${r.rtc_error || 'no reason given'}): after a restart the clock is to be set again.`, 12000);
  tsChronyText();
  tsMeasure(5).then(tsMeasured);   // (not waited for: the section is free again)
  return true;
}

async function tsSetDevice() {
  const st = await api('/api/machine/timesource', undefined, {quiet: true});   // what a watched source says now, not at the last look
  if (!st.error) tsTake(st);
  let m = tsMeasured(await tsMeasure(5));
  const failed = x => x.error && (notify('error', 'The clock of the machine was not measured: ' + x.error, 8000), true);
  if (failed(m)) return;
  const v = tsDevice(m);
  if (Math.abs(m.off) >= HOUR || (v && v.far)) {   // asked twice: a move of an hour or more, or a device that a watched source contradicts
    if (ASK) { notify('warn', OPEN); return; }
    const now = Date.now() / 1000, dir = m.off >= 0 ? 'forward' : 'back', w = TS.st.clock.watched;
    const html = `The clock of the machine says <b class="mono">${utc(now - m.off)} UTC</b>, this device <b class="mono">${utc(now)} UTC</b>.
          The clock of the machine will be moved <b>${dir} by ${span(m.off, true)}</b>.<br><br>`;
    if (!await ask(v && v.far
        ? {title: 'Set the clock from a device that seems wrong?', danger: true, yes: 'Set the clock',
           html: html + `<b>${esc(v.name)}</b>, a source chrony only watches, sees the clock of this device <b>${tsOff(v.d, v.e)} its time</b> (± ${span(v.e)}),
             and the clock of the machine ${tsOff(w.offset_s, Math.abs(w.error_s))} its time${pm(Math.abs(w.error_s))}.
             Set the clock of this device first, or set the clock of the machine from a watch.`}
        : {title: `Move the clock ${dir} by ${span(m.off, true)}?`, danger: true, yes: 'Set the clock',
           html: html + 'Check that the clock of this device is right.'})) return;
    // the question may have stayed open for minutes, and the clock of this device may have been set meanwhile (the
    // question says to check it): what is sent is what is measured now, if it is still what the question said
    const again = tsMeasured(await tsMeasure(5));
    if (failed(again)) return;
    if (Math.abs(again.off - m.off) > m.unc + again.unc + 0.05) {
      notify('warn', `The two clocks moved while the question was open (was the clock of this device set?): the clock of the machine is now ${tsFar(again)}. Nothing was changed: click again.`, 15000);
      return;
    }
    m = again;
  }
  await tsSetClock(m, m.off, m.unc, 'device');
}

async function tsSetTyped(click) {   // click: {p: the stopwatch of this page (performance.now()), d: the clock of this device} when the button was pressed, the moment the watch showed the time typed
  const inp = $('#tsTyped'), text = inp.value, t = typedUtc(text);
  if (t === null) { notify('warn', 'Not a time: type year-month-day hour:minute:second in UTC, such as 2026-12-13 21:45:00'); return; }
  const m = tsMeasured(await tsMeasure(5));
  if (m.error) { notify('error', 'The clock of the machine was not measured: ' + m.error, 8000); return; }
  // was: what the machine said at the click. Only the stopwatch goes from the click to the measure: the clock of this
  // device, right or wrong, has no part in it. But a stopwatch may stop while a device sleeps, and a clock may be set:
  // when the two do not count the same time from the click to the measure, neither is believed
  if (Math.abs((m.dat - click.d) - (m.at - click.p)) > 500) {
    notify('warn', 'This device slept, or its clock was set, between the click and the measure of the clock of the machine. Nothing was changed: type a time again and click when the watch shows it.', 12000);
    return;
  }
  const was = m.utc - (m.at - click.p) / 1000, off = t - was, dir = off >= 0 ? 'forward' : 'back';
  if (ASK) { notify('warn', OPEN); return; }
  if (!await ask({title: `Move the clock ${dir} by ${span(off, true)}?`, danger: Math.abs(off) >= HOUR, yes: 'Set the clock',
      html: `When you clicked, the watch showed <b class="mono">${utc(t)} UTC</b> and the clock of the machine said <b class="mono">${Math.abs(off) < 60 ? utcFine(was) : utc(was)} UTC</b>.
        The clock of the machine will be moved <b>${dir} by ${span(off, true)}</b> (to within about half a second: the hand on the button).`
        + (Math.abs(off) >= HOUR ? '<br><br><b>That is an hour or more</b>: check the date and the time typed.' : '')})) return;
  if (await tsSetClock(m, off, m.unc + HAND_S, 'typed') && inp.value === text) { inp.value = ''; tsTypedNote(); }   // (the time typed is past: not to be used again)
}

function tsServers() {   // the Internet servers: Ubuntu's, or our own list (being edited: TS.draft)
  $('#tsMore').toggleAttribute('data-changed', !TS.st.ubuntu);   // (Standard: shown when they are not Ubuntu's)
  const s = TS.st, list = TS.draft ?? (s.ubuntu ? [] : s.servers);
  const edited = TS.draft !== null && JSON.stringify(TS.draft) !== JSON.stringify(s.ubuntu ? [] : s.servers);
  $('#tsSrvNow').innerHTML = (s.ubuntu
    ? `In use: <b>the servers of Ubuntu</b> <span class="note mono">${esc(s.ubuntu_servers.join(', ') || '—')}</span>`
    : 'In use: <b>these servers</b>, in place of those of Ubuntu.')
    + (edited ? ' <span class="lvl warn">The list below is not applied yet: Apply, or Cancel.</span>' : '');
  $('#tsServers').innerHTML = list.length ? list.map((a, i) => `<li><span class="mono">${esc(a)}</span>
    <button type="button" class="btn ghost" data-del="${i}" data-op title="Remove this server"><ui-icon name="x" size="sm"></ui-icon></button></li>`).join('')
    : TS.draft ? '<li class="note">no server: Apply goes back to the servers of Ubuntu</li>' : '';
  $('#tsServers').querySelectorAll('[data-del]').forEach(b => b.onclick = () => {
    TS.draft = [...list]; TS.draft.splice(+b.dataset.del, 1); tsServers();
  });
  const changed = edited;
  const modeOk = s.mode in LBL, old = s.mode === 'manual' && s.helper_old ? s.why_not_set : '';
  setDis('#tsApply', !changed ? 'nothing changed in the list' : !modeOk ? 'choose a time source first' : !s.can_change ? s.why_not : old);
  setDis('#tsCancel', TS.draft === null ? 'nothing being edited' : '');
  setDis('#tsReset', s.ubuntu && TS.draft === null ? 'the servers of Ubuntu are already in use' : !modeOk ? 'choose a time source first' : !s.can_change ? s.why_not : old);
  setDis('#tsAddBtn', list.length >= MAX_SERVERS ? `${MAX_SERVERS} servers at most` : '');
}

async function tsSend(body, what) {
  TS.seq++;   // what was asked before, or is while the source changes, is not shown: it may say the state of before
  const r = await api('/api/machine/timesource', body, {timeout: 150000});   // (the server gives the root program two minutes)
  TS.seq++; TS.m = null;
  if (r.error) { notify('error', r.error, 10000); tsLoad(); return false; }   // (something may have changed all the same)
  TS.draft = null; tsTake(r);
  tsChronyText();
  if (r.mode === 'manual') tsMeasure(3).then(tsMeasured);
  notify('ok', what + (!r.restarted ? ': nothing had to change' : r.mode === 'manual' ? ': chrony restarted, it follows no source'
    : ': chrony restarted, it takes up to a minute to follow the new source'));
  return true;
}

async function tsChronyText() {   // the raw output of chronyc, below (also filled by the pre-flight checks)
  const c = await api('/api/clock');
  if (!c.error) $('#chrony').textContent = (c.tracking || '') + '\n\n' + (c.sources || '');
}

async function tsChoose(mode) {
  const s = TS.st;
  // the same choice again: only to put the DHCP servers back in their place; Manual again: also the way out when chrony
  // still goes by a source, or does not say
  if (!s || (mode === s.mode && mode !== 'manual' && !s.dhcp_selectable)) return;
  const same = mode === s.mode, fol = s.followed;
  let title, html, yes, danger = false;
  if (mode === 'manual' && same) {
    title = 'Choose Manual again?'; yes = 'Choose Manual';
    html = `chrony is asked again to follow no source: it is restarted if it still goes by one, and the servers given by the network (DHCP) are only watched.
      If chrony went by a source, what was set by hand is over and the clock is to be set again; otherwise nothing changes.`;
  } else if (mode === 'manual') {
    title = 'Set the clock by hand?'; yes = 'Choose Manual'; danger = !fol;
    html = `<b>No source</b> will be followed: the GPS and the Internet servers will only be watched. chrony is restarted. Nothing switches back by itself.<br><br>`
      + (fol ? `The clock keeps the time chrony gave it (it follows <b>${esc(fol.name)}</b> now), noted as set now. It then runs by itself: set it again in this section from time to time.`
        : '<b>chrony follows no source now</b>: the clock will have to be set in this section before a night.');
  } else if (same) {
    title = 'Watch only the servers of the network?'; yes = 'Watch only';
    html = `The servers given by the network (DHCP) will only be watched; the clock keeps following <b>${LBL[mode]}</b>. chrony is restarted.`;
  } else {
    const src = mode === 'gps' ? s.gps.reachable : s.internet.reachable;
    title = `Follow ${LBL[mode]}?`; yes = `Follow ${LBL[mode]}`; danger = !src;
    html = `The clock of the machine will follow <b>${LBL[mode]}</b>; ${mode === 'gps' ? 'the Internet servers' : 'the GPS'} will only be watched.
      chrony is restarted and the clock may jump to the new source. Nothing switches back by itself.`
      + (s.mode === 'manual' ? '<br><br>What was set by hand is over: if Manual is chosen again later, the clock is to be set again unless chrony has synchronized it meanwhile.' : '')
      + (src ? '' : `<br><br><b>${LBL[mode]} gives no time now</b>: until it does, the clock is not corrected.`);
  }
  if (!await ask({title, html, yes, danger})) return;
  await tsSend({mode, servers: s.ubuntu ? null : s.servers}, 'Time source: ' + LBL[mode]);
}

function tsAdd() {
  const s = TS.st, inp = $('#tsAdd'), a = inp.value.trim();
  if (!s || !a) return;
  const list = TS.draft ?? (s.ubuntu ? [] : s.servers);
  if (!goodAddress(a)) { notify('warn', `Not a server address: ${a} (a host name such as ntp.example.org, or an IP address)`); return; }
  if (list.some(x => x.toLowerCase() === a.toLowerCase())) { notify('warn', `${a} is already in the list`); return; }
  if (list.length >= MAX_SERVERS) return;
  TS.draft = [...list, a]; inp.value = ''; tsServers();
}

async function tsApply() {
  const s = TS.st, list = TS.draft || [];
  const what = list.length ? `these ${list.length} server(s), in place of those of Ubuntu` : 'the servers of Ubuntu';
  const used = s.mode === 'internet' ? 'The clock follows them: chrony is restarted.'
    : s.mode === 'manual' ? 'They are only watched in manual mode: chrony is restarted, the clock set by hand stays.' : 'They are only watched while the GPS is chosen.';
  if (!await ask({title: 'Change the Internet servers?', html: `Use ${esc(what)}. ${used}`, yes: 'Apply'})) return;
  await tsSend({mode: s.mode, servers: list.length ? list : null}, 'Internet servers changed');
}

async function tsReset() {
  const s = TS.st;
  if (!await ask({title: 'Back to the servers of Ubuntu?', html: 'Your own servers are removed from the list; the servers that came with Ubuntu are used again.', yes: 'Reset'})) return;
  await tsSend({mode: s.mode, servers: null}, 'Servers of Ubuntu again');
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#tsMode').querySelectorAll('[data-ts]').forEach(b => b.onclick = () => tsOne(b, () => tsChoose(b.dataset.ts)));
  $('#tsAddBtn').onclick = tsAdd;
  $('#tsAdd').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); tsAdd(); } };
  $('#tsApply').onclick = () => tsOne($('#tsApply'), tsApply);
  $('#tsCancel').onclick = () => { TS.draft = null; tsServers(); };
  $('#tsReset').onclick = () => tsOne($('#tsReset'), tsReset);
  $('#tsMeasure').onclick = () => busy($('#tsMeasure'), async () => tsMeasured(await tsMeasure(5)));
  $('#tsSetDev').onclick = () => tsOne($('#tsSetDev'), tsSetDevice);
  $('#tsSetTyped').onclick = () => { const click = {p: performance.now(), d: Date.now()}; tsOne($('#tsSetTyped'), () => tsSetTyped(click)); };   // (read first: nothing must delay it)
  $('#tsTyped').oninput = tsTypedNote;
}
