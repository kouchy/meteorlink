import {$, api, ask, busy, CUR_TAB, esc, notify, num, setDis} from './base/core.js';

// ---------------- Machine tab, section Chrony: the time source of the machine ----------------
// Two sources, chosen here before the night and never switched by themselves: the GPS (in the field) or Internet
// time servers (NTP), those of Ubuntu or addresses given here, which take their place. The server does the change
// through a small root program (install step timesource); this page only shows and asks.
const TS = {st: null, key: null, draft: null, t: null};   // draft: the list of servers being edited, null when none
const HOST = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$/;
const IPV6 = /^[0-9A-Fa-f:]{2,39}$/;
const MAX_SERVERS = 8;
const LBL = {gps: 'GPS', internet: 'Internet'};
const ms = s => s == null ? '—' : (s >= 0 ? '+' : '−') + num(Math.abs(s) * 1000, Math.abs(s) < 0.01 ? 2 : 1) + ' ms';
const pm = s => s == null ? '' : ' (± ' + num(s * 1000, s < 0.01 ? 2 : 1) + ' ms)';
const goodAddress = a => a.length <= 253 && (HOST.test(a) || (a.includes(':') && IPV6.test(a)));

export async function tsLoad() {
  clearTimeout(TS.t);
  const r = await api('/api/machine/timesource');
  if (r.error) $('#tsSources').innerHTML = `<tr><td class="lvl error">${esc(r.error)}</td></tr>`;
  else {
    const key = JSON.stringify(r);
    if (key !== TS.key) { TS.key = key; TS.st = r; tsRender(); }
  }
  if (CUR_TAB === 'pre') TS.t = setTimeout(tsLoad, 10000);   // offsets and reachability move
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
    : 'no server answers (no Internet?)')
    + (s.dhcp.length ? `<br><span class="note">Given by the network (DHCP), ${s.dhcp_selectable ? 'could be followed' : 'only watched'}: <span class="mono">${esc(s.dhcp.map(d => d.name).join(', '))}</span></span>` : '');
  const row = (cls, icon, name, txt, kind, label) => `<tr class="${cls}"><td class="ic"><ui-icon name="${icon}"></ui-icon></td>
    <td class="nm">${name}${tag(kind, label)}</td><td class="dt">${txt}</td></tr>`;
  $('#tsSources').innerHTML = row(g.reachable ? 'ok' : s.mode === 'gps' ? 'warn' : 'unk', 'satellite', 'GPS', gpsTxt, 'gps', '')
    + row(n.reachable ? 'ok' : s.mode === 'internet' ? 'warn' : 'unk', 'server', 'Internet', netTxt, 'internet', fol && fol.kind === 'ntp' ? fol.name : '');
  $('#tsMode').querySelectorAll('[data-ts]').forEach(b => {
    b.setAttribute('aria-pressed', String(b.dataset.ts === s.mode));
    setDis(b, !s.can_change ? s.why_not : b.dataset.ts === 'gps' && !g.configured ? 'no GPS is set up on this machine' : '');
  });
  // what is wrong now, in one line
  let warn = '';
  if (!s.chrony) warn = 'chronyc does not answer: is chrony running?';
  else if (s.mode === 'both') warn = 'The GPS and the Internet servers can both be followed: chrony chooses by itself. Choose one.';
  else if (s.mode === 'manual') warn = 'Manual: no source is followed, the clock is set by hand. Choose a source to have it corrected.';
  else if (s.mode === 'none') warn = 'No source can be followed: the clock is not corrected. Choose one.';
  else if (s.dhcp_selectable) warn = `Servers given by the network (DHCP) could be followed: ${esc(s.dhcp.filter(d => d.selectable).map(d => d.name).join(', '))}. Click ${s.mode === 'internet' ? 'Internet' : 'GPS'} again to keep them watched only (install step timesource up to date).`;
  else if (s.mode === 'gps' && !g.reachable) warn = 'The GPS gives no time: the clock is not corrected until it does (the Internet servers are only watched).';
  else if (s.mode === 'internet' && !n.reachable) warn = 'No Internet server answers: the clock is not corrected until one does (the GPS is only watched).';
  else if (!fol) warn = 'chrony follows no source yet (it takes up to a minute after a change).';
  else if ((fol.kind === 'gps') !== (s.mode === 'gps')) warn = `chrony follows ${esc(fol.name)}, not the chosen source.`;
  $('#tsWarn').innerHTML = warn ? `<ui-icon name="triangle-alert" size="sm"></ui-icon> ${warn}` : '';
  $('#tsWarn').hidden = !warn;
  $('#tsWhy').textContent = s.can_change ? '' : s.why_not;
  tsServers();
}

function tsServers() {   // the Internet servers: Ubuntu's, or our own list (being edited: TS.draft)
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
  const modeOk = s.mode === 'gps' || s.mode === 'internet';
  setDis('#tsApply', !changed ? 'nothing changed in the list' : !modeOk ? 'choose GPS or Internet first' : s.can_change ? '' : s.why_not);
  setDis('#tsCancel', TS.draft === null ? 'nothing being edited' : '');
  setDis('#tsReset', s.ubuntu && TS.draft === null ? 'the servers of Ubuntu are already in use' : !modeOk ? 'choose GPS or Internet first' : s.can_change ? '' : s.why_not);
  setDis('#tsAddBtn', list.length >= MAX_SERVERS ? `${MAX_SERVERS} servers at most` : '');
}

async function tsSend(body, what) {
  const r = await api('/api/machine/timesource', body);
  if (r.error) { notify('error', r.error, 10000); return false; }
  TS.draft = null; TS.key = JSON.stringify(r); TS.st = r; tsRender();
  tsChronyText();
  notify('ok', what + (r.restarted ? ': chrony restarted, it takes up to a minute to follow the new source' : ': nothing had to change'));
  return true;
}

async function tsChronyText() {   // the raw output of chronyc, below (also filled by the pre-flight checks)
  const c = await api('/api/clock');
  if (!c.error) $('#chrony').textContent = (c.tracking || '') + '\n\n' + (c.sources || '');
}

async function tsChoose(mode) {
  const s = TS.st;
  if (!s || (mode === s.mode && !s.dhcp_selectable)) return;   // the same choice again: only to put the DHCP servers back in their place
  const src = mode === 'gps' ? s.gps.reachable : s.internet.reachable;
  const html = `The clock of the machine will follow <b>${LBL[mode]}</b>; ${mode === 'gps' ? 'the Internet servers' : 'the GPS'} will only be watched.
    chrony is restarted and the clock may jump to the new source. Nothing switches back by itself.`
    + (src ? '' : `<br><br><b>${LBL[mode]} gives no time now</b>: until it does, the clock is not corrected.`);
  const same = mode === s.mode;   // chosen again: only the servers given by the network go back to watched
  const htmlSame = `The servers given by the network (DHCP) will only be watched; the clock keeps following <b>${LBL[mode]}</b>.
    chrony is restarted.`;
  if (!await ask({title: same ? 'Watch only the servers of the network?' : `Follow ${LBL[mode]}?`, html: same ? htmlSame : html,
                  yes: same ? 'Watch only' : `Follow ${LBL[mode]}`, danger: !same && !src})) return;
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
  const used = s.mode === 'internet' ? 'The clock follows them: chrony is restarted.' : 'They are only watched while the GPS is chosen.';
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
  $('#tsMode').querySelectorAll('[data-ts]').forEach(b => b.onclick = () => busy(b, () => tsChoose(b.dataset.ts)));
  $('#tsAddBtn').onclick = tsAdd;
  $('#tsAdd').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); tsAdd(); } };
  $('#tsApply').onclick = () => busy($('#tsApply'), tsApply);
  $('#tsCancel').onclick = () => { TS.draft = null; tsServers(); };
  $('#tsReset').onclick = () => busy($('#tsReset'), tsReset);
}
