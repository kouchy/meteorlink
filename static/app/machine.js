import {$, api, ask, ASK, busy, cmdBox, CUR_TAB, esc, fmtDur, notify, num, ROLE} from './base/core.js';
import {refreshS} from './base/refresh.js';
import {MIX, MIX_ROWS, MIXB, mixSaveB, playSound, SB, sndCtx, sndShow} from './sounds.js';

// ---------------- Machine tab: audio output, Bluetooth, file indexer, configuration checks ----------------
const MC = {st: null, t: null};
const KIND_LBL = {bluetooth: 'Bluetooth', jack: 'jack', hdmi: 'HDMI'};
const fmtBytes = b => b >= 1e9 ? num(b / 1e9, 1) + ' GB' : b >= 1e6 ? num(b / 1e6) + ' MB' : num(b / 1e3) + ' kB';
async function mcForce(r, again, what) {   // the server refuses some actions during a night until confirmed
  if (!r.need_force) return r;
  if (!await ask({title: 'A night is running', danger: true, yes: what, html: esc(r.error) + '.<br>Do it anyway?'})) return {cancel: true};
  return again();
}
export async function mcLoad() {
  clearTimeout(MC.t);
  const r = await api('/api/machine');
  if (!r.error) {   // redraw only on a change (the buttons stay clickable) and never while a volume slider is held
    MC.st = r;
    // Ubuntu Server: no desktop, no PipeWire: the sections that need them are not shown, nor their buttons
    for (const [id, on] of [['mc-audio', r.audio], ['mc-bt', r.bluetooth], ['mc-indexer', r.desktop], ['mc-rdp', r.desktop]])
      if (on != null) for (const e of document.querySelectorAll(`#${id}, [data-goto="${id}"]`)) e.style.display = on ? '' : 'none';
    const key = JSON.stringify([r.sinks, r.devices, r.prefs, r.indexer, r.events, r.reconnect, r.adapter, r.job && r.job.busy, r.job && r.job.last]);
    if (key !== MC.key && !(document.activeElement && document.activeElement.type === 'range')) { MC.key = key; mcRender(); }
    else mcJobText();
  }
  if (CUR_TAB === 'pre') MC.t = setTimeout(mcLoad, MC.st && MC.st.job && MC.st.job.busy ? 1000 : refreshS(1) * 1000);
}
function mcJobText() {
  const s = MC.st, ad = s.adapter, j = s.job || {}, ka = s.keep_awake || {};
  $('#mcAwakeState').textContent = s.prefs.keep_awake && ka.last ? `last signal ${new Date(ka.last * 1000).toISOString().slice(11, 19)}Z` : '';
  $('#mcScan').disabled = !ad.present || !!j.busy;
  $('#mcJob').innerHTML = !ad.present ? '<span class="lvl error">no Bluetooth adapter</span>' : (ad.powered ? '' : '<span class="lvl warn">adapter off</span> ') +
    (j.busy ? `⏳ ${esc(j.busy)}… (${Math.round(Date.now() / 1000 - j.started)} s)` : j.last ? `<span class="lvl ${j.last.ok ? 'ok' : 'error'}">${j.last.ok ? '✔' : '✘'}</span> ${esc(j.last.label)}${j.last.msg ? ': ' + esc(j.last.msg) : ''}` : '');
}
function mcRender() {
  const s = MC.st, pr = s.prefs;
  $('#mcAuto').checked = pr.auto_output; $('#mcRecon').checked = pr.auto_reconnect;
  $('#mcAwake').checked = pr.keep_awake;
  if (document.activeElement !== $('#mcAwakeMin')) $('#mcAwakeMin').value = pr.keep_awake_min;
  $('#mcOrder').innerHTML = pr.order.map((k, i) => `${i ? '<button class="btn" style="padding:0 6px" data-up="' + i + '" title="Move before ' + KIND_LBL[pr.order[i - 1]] + '">⇆</button> ' : ''}${KIND_LBL[k]}`).join(' ');
  $('#mcOrder').querySelectorAll('[data-up]').forEach(b => b.onclick = async () => {
    const o = pr.order.slice(), i = +b.dataset.up; [o[i - 1], o[i]] = [o[i], o[i - 1]];
    await api('/api/machine/audio', {action: 'order', order: o}); mcLoad();
  });
  const sk = s.sinks;
  $('#mcSinks').innerHTML = sk == null ? '<tr><td class="lvl error">PipeWire not reachable</td></tr>' :
    '<colgroup><col><col style="width:9em"><col style="width:7em"><col style="width:16em"><col style="width:10.5em"></colgroup>' +
    '<tr><th>output</th><th>kind</th><th>state</th><th>volume</th><th></th></tr>' + (sk.length ? sk.map(x => `<tr>
      <td>${x.default ? '🔊 <b>' : ''}${esc(x.desc)}${x.default ? '</b> <span class="note">(default)</span>' : ''}</td>
      <td>${KIND_LBL[x.kind]}${x.codec ? ' <span class="note">' + esc(x.codec) + '</span>' : ''}</td><td class="note">${esc(x.state)}</td>
      <td style="white-space:nowrap"><input type="range" min="0" max="100" value="${Math.round((x.volume || 0) * 100)}" data-vol="${x.id}" style="width:120px;vertical-align:middle"> <span class="note" data-volpc="${x.id}" style="display:inline-block;width:4.5em;text-align:right;font-variant-numeric:tabular-nums">${Math.round((x.volume || 0) * 100)} %</span>${x.muted ? ' <span class="note">muted</span>' : ''}</td>
      <td><div style="display:flex;gap:6px;align-items:center"><button class="btn" data-test="${x.id}">▶ test</button>${x.default ? '' : `<button class="btn" data-def="${x.id}" title="Make it the output now (with automatic output, the order may change it back)">use</button>`}</div></td></tr>`).join('')
      : '<tr><td colspan="5" class="muted">no audio output: no speaker connected; jack / HDMI need the group audio (see Machine configuration)</td></tr>');
  $('#mcSinks').querySelectorAll('[data-test]').forEach(b => b.onclick = () => api('/api/machine/audio', {action: 'test', id: +b.dataset.test}));
  $('#mcSinks').querySelectorAll('[data-def]').forEach(b => b.onclick = async () => { await api('/api/machine/audio', {action: 'default', id: +b.dataset.def}); mcLoad(); });
  $('#mcSinks').querySelectorAll('[data-vol]').forEach(b => b.oninput = () => { $(`[data-volpc="${b.dataset.vol}"]`).textContent = b.value + ' %'; });
  $('#mcSinks').querySelectorAll('[data-vol]').forEach(b => b.onchange = async () => { await api('/api/machine/audio', {action: 'volume', id: +b.dataset.vol, volume: b.value / 100}); mcLoad(); });
  mcJobText();
  if (!s.audio && !$('#mcAll').dataset.set) { $('#mcAll').checked = true; $('#mcAll').dataset.set = 1; }   // no sound on this machine: Bluetooth is for a keyboard, a mouse
  const pref = pr.bt_preferred, all = $('#mcAll').checked;
  const dev = s.devices.filter(d => all || d.audio || d.paired).sort((a, b) => (b.paired - a.paired) || ((b.rssi ?? -999) - (a.rssi ?? -999)));
  $('#mcBt').innerHTML = '<colgroup><col><col style="width:19em"><col style="width:22em"></colgroup><tr><th>device</th><th>state</th><th></th></tr>' + (dev.length ? dev.map(d => `<tr>
    <td>${d.mac === pref ? '★ ' : ''}${esc(d.name)} <span class="note mono">${d.mac}${d.rssi != null ? ' · ' + d.rssi + ' dBm' : ''}${d.audio ? '' : ' · not audio'}</span></td>
    <td>${d.connected ? '<span class="lvl ok">connected</span>' : d.paired ? 'paired, not connected' : '<span class="note">found</span>'}${d.mac === pref ? ' <span class="note">(preferred' + (s.reconnect.paused ? ', reconnection paused 10 min' : s.reconnect.fails ? ', ' + s.reconnect.fails + ' failed reconnection(s)' : '') + ')</span>' : ''}</td>
    <td><div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">${!d.paired ? `<button class="btn primary" data-bt="pair" data-mac="${d.mac}">Pair</button>` :
      (d.connected ? `<button class="btn" data-bt="disconnect" data-mac="${d.mac}">Disconnect</button>` : `<button class="btn primary" data-bt="connect" data-mac="${d.mac}">Connect</button>`) +
      (d.mac === pref || !d.audio ? '' : `<button class="btn" data-bt="prefer" data-mac="${d.mac}" title="Reconnect this one automatically">★ preferred</button>`) +
      `<button class="btn danger" data-bt="remove" data-mac="${d.mac}">Forget</button>`}</div></td></tr>`).join('')
    : '<tr><td colspan="3" class="muted">no device: put the device (speaker, keyboard, mouse) in pairing mode and search</td></tr>');
  $('#mcBt').querySelectorAll('[data-bt]').forEach(b => { b.disabled = !!(s.job && s.job.busy) && b.dataset.bt !== 'prefer'; b.onclick = async () => {
    const act = b.dataset.bt, mac = b.dataset.mac, d = s.devices.find(x => x.mac === mac);
    if (act === 'remove' && !await ask({title: 'Forget the device?', danger: true, yes: 'Forget', html: `<b>${esc(d.name)}</b> will have to be paired again (pairing mode on the device).`})) return;
    const r = await api('/api/machine/bt', {action: act, mac});
    if (r.error) notify('error', 'Bluetooth: ' + r.error); mcLoad();
  }; });
  $('#mcEvents').textContent = (s.events || []).slice(-4).reverse().map(e => new Date(e.t * 1000).toISOString().slice(11, 19) + 'Z ' + e.msg).join(' · ');
  const ix = s.indexer;
  $('#mcIdx').innerHTML = (ix.enabled ? '<span class="lvl warn">enabled</span>' : '<span class="lvl ok">disabled</span>') +
    (ix.running ? ' · <b>running</b>' : ' · not running') + ' · cache ' + fmtBytes(ix.cache_bytes);
  $('#mcIdxBtn').textContent = ix.enabled ? 'Disable' : 'Enable';
  $('#mcIdxFlush').disabled = !ix.cache_bytes;
}
export async function mcChecks() {
  const r = await api('/api/machine/checks');
  // one line per setting: its state as a pictogram, its name, what was found, and the command to run when it is not right
  const st = c => c.ok ? ['ok', 'check', 'ok'] : c.ok === false ? ['warn', 'triangle-alert', 'to fix'] : ['unk', 'info', 'cannot be checked'];
  $('#mcChk').innerHTML = r.error ? `<tr><td class="lvl error">${esc(r.error)}</td></tr>` : '<tr><th></th><th>setting</th><th>state</th><th>to fix (run it yourself on the machine)</th></tr>' + r.checks.map(c => `<tr class="${st(c)[0]}">
    <td class="ic" title="${st(c)[2]}"><ui-icon name="${st(c)[1]}"></ui-icon></td><td class="nm">${esc(c.name)}</td>
    <td class="dt">${esc(c.detail)}</td><td class="fx">${cmdBox(c.ok ? '' : c.fix, {before: c.fix_before, after: c.fix_after, check: c.fix_check})}</td></tr>`).join('');
}

// ---------------- Machine tab: Wi-Fi access point and RDP server (read-only) ----------------
// Same table as the configuration: pictogram, name, what was found, and a command to run by hand when there is one.
const NETW = {t: null, kw: null, kr: null, kn: null, kc: null, pk: null, end: 0, acting: false, net: null, ch: null, edit: null, tick: null, seq: 0, fast: 0};
// A change may cut the very link of this page without the browser noticing: every request of this section gives up
// after a while (the longest, Apply: NetworkManager is given a minute to start the connection).
const NET_T = {get: 25000, apply: 90000, act: 30000};
const NET_LVL = {ok: ['ok', 'check', 'ok'], warn: ['warn', 'triangle-alert', 'to look at'], error: ['warn', 'x', 'error'], info: ['unk', 'info', 'for information']};
const netRows = rows => '<tr><th></th><th>setting</th><th>state</th><th>command (run it yourself on the machine)</th></tr>' + rows.map(c => { const l = NET_LVL[c.level] || NET_LVL.info; return `<tr class="${l[0]}">
    <td class="ic" title="${l[2]}"><ui-icon name="${l[1]}"></ui-icon></td><td class="nm">${esc(c.name)}</td>
    <td class="dt"><span class="vl">${esc(c.value)}</span>${c.detail ? '<br>' + esc(c.detail) : ''}</td>
    <td class="fx">${cmdBox(c.cmd, {check: c.cmd_check})}</td></tr>`; }).join('');
const netSel = id => { const n = getSelection().anchorNode; return !!n && !getSelection().isCollapsed && $(id).contains(n); };   // a command being selected is not redrawn
// ---- the Wi-Fi in detail: a dialog opened from its line (Details), kept up to date while it is open ----
const wifiBad = w => { const r = ((w || {}).rows || []).find(c => ['warn', 'error'].includes(c.level)); return r ? `${r.name}: ${r.value}` : ''; };   // what the button warns about
function wifiOpen(on) {
  const m = $('#wifiModal'); if (m.hidden === !on) return;
  m.hidden = !on;
  if (on) $('#wifiClose').focus();
  else { NETW.kw = null; const b = document.querySelector('[data-wifidet]'); if (b) b.focus({preventScroll: true}); }   // (kw: drawn again at the next look, a selection may have held it)
}
// ---- the interfaces: one line each, their role, address, link, the devices they serve; Internet, you, the .local name ----
const IF_ICON = {wifi: 'wifi', ethernet: 'arrow-left-right', usb: 'usb', other: 'link'};
const ROLE_LBL = {ap: ['access point', 'ok'], server: ['serves (DHCP, NAT)', 'ok'], client: ['client', 'ok'], off: ['off', ''], unplugged: ['no cable', '']};
function netIfaces(n) {
  if (!n) { $('#netSum').innerHTML = $('#netIf').innerHTML = $('#netDev').innerHTML = $('#netOrder').innerHTML = ''; return; }
  const fa = document.activeElement, fk = fa && $('#mc-net').contains(fa) ? ['netedit', 'wifidet', 'ord', 'mv', 'add'].map(k => fa.dataset[k] === undefined ? '' : `[data-${k}="${CSS.escape(fa.dataset[k])}"]`).join('') : '';
  const i = n.internet, you = n.you || {}, md = n.mdns || {};
  const li = (lvl, ic, html) => `<li class="${lvl}"><ui-icon name="${ic}" size="sm"></ui-icon> ${html}</li>`;
  $('#netSum').innerHTML = li(i.level === 'ok' ? 'ok' : 'warn', i.level === 'ok' ? 'check' : 'triangle-alert', `<b>Internet</b>: ${esc(i.text)}` +
      (i.others && i.others.length ? ` <span class="muted">· next if it stops: ${esc(i.others.join(', '))}</span>` : '')) +
    li('', 'link', `<b>This page</b>: ${you.local ? 'opened on the machine itself' : you.via ? `reached through <b>${esc(you.via)}</b> (your address ${esc(you.address || '?')}): if it stops, this page is cut off` : `your address ${esc(you.address || '?')}`}`) +
    li(md.running !== 'active' ? 'warn' : md.everywhere ? 'ok' : '', md.running !== 'active' ? 'triangle-alert' : md.everywhere ? 'check' : 'info', `<b>${esc(md.name || 'name.local')}</b>: ` +
      (md.running !== 'active' ? `not announced (Avahi ${esc(md.running || 'not installed')})` : md.everywhere ? 'announced on every interface' :
        md.ifaces.length ? `announced on ${esc(md.ifaces.join(', '))} only` : 'announced on no interface'));
  const ch = NETW.ch || {}, wf = NETW.wifi || {}, wbad = wifiBad(wf);
  const det = x => x.kind !== 'wifi' || (wf.iface && wf.iface !== x.iface) ? '' : `<button class="btn sm" data-wifidet="${esc(x.iface)}" aria-haspopup="dialog" title="${wbad ? esc(wbad) + ': ' : ''}the settings of the Wi-Fi and the devices connected to it">${wbad ? '<ui-icon name="triangle-alert" size="sm"></ui-icon> ' : ''}Details</button> `;
  $('#netIf').innerHTML = '<tr><th>interface</th><th>role</th><th>address</th><th>link</th><th>devices</th><th title="the name of the machine (mDNS) answers there">.local</th><th></th></tr>' +
    n.ifaces.map(x => { const r = ROLE_LBL[x.role] || [x.role, '']; return `<tr class="${x.you ? 'you' : ''}${['off', 'unplugged'].includes(x.role) ? ' idle' : ''}">
      <td><span class="ifn"><span class="ifk"><ui-icon name="${IF_ICON[x.kind] || 'link'}" size="sm"></ui-icon> <b>${esc(x.label)}</b></span> <span class="mono muted">${esc(x.iface)}</span></span>${x.internet ? ' <span class="lvl ok" title="the way out to Internet now (default route)">Internet</span>' : ''}${x.you ? ' <span class="lvl ok">you</span>' : ''}</td>
      <td><span class="lvl ${r[1]}">${esc(r[0])}</span><br><span class="note">${esc(x.role_text)}${x.connection ? ` · connection “${esc(x.connection)}”` : ''}${x.priority ? ` · priority ${x.priority}` : ''}</span></td>
      <td class="mono">${x.address ? esc(x.address + (x.prefix ? '/' + x.prefix : '')) : '—'}${x.gateway ? `<br><span class="note">router ${esc(x.gateway)}</span>` : ''}</td>
      <td>${esc(x.link || '—')}</td>
      <td>${x.devices == null ? (['ap', 'server'].includes(x.role) ? '?' : '—') : x.devices.length}</td>
      <td>${x.mdns ? '<ui-icon name="check" size="sm"></ui-icon>' : '—'}</td>
      <td class="act">${det(x)}${x.iface === ch.rescue ? '<span class="note" title="chosen at the installation (step net-roles): never changed from this page, so that the machine stays reachable"><ui-icon name="lock" size="sm"></ui-icon> way back in</span>'
        : NET_KINDS.includes(x.kind) && NETW.ch ? `<button class="btn sm" data-op data-netedit="${esc(x.iface)}" aria-label="Change ${esc(x.label)} ${esc(x.iface)}"${ch.pending ? ' disabled title="a change waits for its confirmation"' : ''}>Change…</button>` : ''}</td></tr>`; }).join('');
  $('#netIf').querySelectorAll('[data-netedit]').forEach(b => b.onclick = () => { NETW.edit = b.dataset.netedit; netForm(); });
  $('#netIf').querySelectorAll('[data-wifidet]').forEach(b => b.onclick = () => wifiOpen(true));
  if (wbad && !n.ifaces.some(x => det(x))) {   // no line of the Wi-Fi to carry the button (no interface, a tool missing): said here
    $('#netSum').insertAdjacentHTML('beforeend', li('warn', 'triangle-alert', `<b>Wi-Fi</b>: ${esc(wbad)} <button class="btn sm" data-wifidet="" aria-haspopup="dialog">Details</button>`));
    $('#netSum').querySelector('[data-wifidet]').onclick = () => wifiOpen(true);
  }
  netOrder(n);
  const srv = n.ifaces.filter(x => x.role === 'server' && x.devices);   // the devices of the access point are in the details of the Wi-Fi
  $('#netDev').innerHTML = srv.map(x => `<h3>Devices on ${esc(x.label)} ${esc(x.iface)}</h3><table class="netdev"><tr><th>device</th><th>address</th></tr>` +
    (x.devices.length ? x.devices.map(d => `<tr${d.you ? ' class="you"' : ''}><td><span class="mono" title="${esc(d.mac)}">…${esc(d.mac.slice(-8))}</span>${d.you ? ' <span class="lvl ok">this device (you)</span>' : ''}</td><td class="mono">${esc(d.ip || '—')}</td></tr>`).join('')
      : '<tr><td colspan="2" class="muted">no device seen on this port</td></tr>') + '</table>').join('');
  const again = fk && $('#mc-net').querySelector(fk);   // the button that had the focus, drawn again
  if (again && !again.disabled) again.focus({preventScroll: true});
}
// ---- the order of the Internet sources (the first one that has Internet is used), a phone as "usb" ----
function netOrder(n) {
  const ch = NETW.ch || {}, order = ch.order || [], box = $('#netOrder');
  if (!ch.order) { box.innerHTML = ''; return; }
  const lbl = k => k === 'usb' ? 'a phone shared by USB' : ((n.ifaces.find(x => x.iface === k) || {}).label || '') + ' ' + k;
  const cand = ['usb'].concat(n.ifaces.filter(x => ['ethernet', 'wifi'].includes(x.kind)).map(x => x.iface));
  const rest = cand.filter(k => !order.includes(k));
  const inet = ch.inet || {};
  const serves = k => ['ap', 'server'].includes((n.ifaces.find(x => x.iface === k) || {}).role) ? ' <span class="muted">(serves a network now: no Internet from it)</span>' : '';
  box.innerHTML = `<h3>Order of the Internet sources</h3>
    <p class="note">When several interfaces bring Internet, the first one of this order that is connected is used; the next ones take over, in this order, when it stops. An interface left out of the order comes after those in it.</p>
    <ol class="netorder">${order.map((k, i) => `<li><span>${esc(lbl(k))}${serves(k)}</span>
      <button class="btn sm" data-op data-ord="${i}" data-mv="-1"${i ? '' : ' disabled'} aria-label="${esc(lbl(k))}: up">↑</button><button class="btn sm" data-op data-ord="${i}" data-mv="1"${i < order.length - 1 ? '' : ' disabled'} aria-label="${esc(lbl(k))}: down">↓</button>
      <button class="btn sm" data-op data-ord="${i}" data-mv="0" aria-label="${esc(lbl(k))}: out of the order">×</button>${inet.iface && (k === inet.iface || (k === 'usb' && (n.ifaces.find(x => x.iface === inet.iface) || {}).kind === 'usb')) ? ' <span class="lvl ok">in use</span>' : ''}</li>`).join('')}</ol>
    ${order.length ? '' : '<p class="note">No order set: NetworkManager chooses (Ethernet before Wi-Fi).</p>'}
    ${rest.length ? `<p class="note">${order.length ? 'Add to the order' : 'Set an order, starting with'}: ${rest.map(k => `<button class="btn sm" data-op data-add="${esc(k)}">+ ${esc(lbl(k))}${serves(k)}</button>`).join(' ')}</p>` : ''}`;
  const save = o => busy(box, async () => { const r = await api('/api/machine/net/order', {order: o}, {timeout: NET_T.act});
    const bad = (r.applied || []).some(s => / failed: /.test(s));
    notify(r.error ? 'error' : bad ? 'warn' : 'ok', 'Internet sources: ' + (r.error || (r.later ? 'saved; applied once no change of the network waits' : r.applied && r.applied.length ? r.applied.join(', ') : 'saved'))); await netLoad(); });
  box.querySelectorAll('[data-ord]').forEach(b => b.onclick = () => {
    const o = order.slice(), i = Number(b.dataset.ord), mv = Number(b.dataset.mv);
    if (!mv) o.splice(i, 1); else [o[i], o[i + mv]] = [o[i + mv], o[i]];
    save(o);
  });
  box.querySelectorAll('[data-add]').forEach(b => b.onclick = () => save(order.concat([b.dataset.add])));
}
// ---- changing the role of an interface: a form, then the change waits to be kept (undone by itself otherwise) ----
const NET_KINDS = ['ethernet', 'wifi'];   // the kinds whose role is chosen here
const nfv = id => ($('#' + id) || {}).value || '';
const netUrl = () => `http://${(NETW.net.mdns || {}).name || location.hostname}${location.port && location.port !== '80' ? ':' + location.port : ''}/#machine`;
const netRelog = () => ROLE.p && ROLE.p.mode === 'roles' ? ' (a new address for the browser: log in as operator again there)' : '';
async function netSend(box, body) {   // Apply: the answer, or the page cut off by the change itself
  const a = await api('/api/machine/net/apply', body, {timeout: NET_T.apply});
  if (a.offline) {
    NETW.edit = null; box.innerHTML = ''; NETW.fast = Date.now() + 130000;   // look often: the two minutes are running
    notify('warn', 'Network: the machine stopped answering: the change may be in place (it may have cut this page); it is undone by itself within 2 minutes unless it is kept.', 20000);
    return netLoad();
  }
  if (a.error) { notify('error', 'Network: ' + a.error); return; }
  NETW.edit = null; box.innerHTML = '';
  notify('info', 'Network: ' + a.what + ': keep it within 2 minutes, or it is undone');
  await netLoad();
}
function netForm() {
  const n = NETW.net, x = n && n.ifaces.find(i => i.iface === NETW.edit), box = $('#netEdit');
  if (!x || (NETW.ch || {}).pending) { NETW.edit = null; box.innerHTML = ''; return; }
  if (x.kind === 'wifi') return wifiForm(x, box);
  const cur = x.address ? x.address + (x.prefix ? '/' + x.prefix : '') : '';
  const role = x.role === 'server' ? 'server' : 'client', manual = x.method === 'manual';
  box.innerHTML = `<div class="netform"><h3>Change ${esc(x.label)} <span class="mono">${esc(x.iface)}</span> <span class="muted">now: ${esc(x.role_text)}</span></h3>
    <div class="row">
      <label>Role <select id="nfRole"><option value="server"${role === 'server' ? ' selected' : ''}>serves a network (DHCP, Internet shared)</option><option value="client"${role === 'client' ? ' selected' : ''}>client of a network (a box, a lab)</option></select></label>
      <label class="nf-server">Address of the machine on it <input id="nfAddr" size="18" class="mono" placeholder="10.43.0.1/24" value="${esc(role === 'server' ? cur : '')}"></label>
      <label class="nf-client">Its address <select id="nfMethod"><option value="dhcp">given by the network (DHCP)</option><option value="manual"${manual ? ' selected' : ''}>fixed</option></select></label>
      <label class="nf-manual">Fixed address <input id="nfCAddr" size="18" class="mono" placeholder="192.168.1.20/24" value="${esc(manual ? cur : '')}"></label>
      <label class="nf-manual">Router <input id="nfGw" size="14" class="mono" placeholder="192.168.1.1" value="${esc(manual ? x.gateway || '' : '')}"></label>
      <label class="nf-manual">Name servers (DNS) <input id="nfDns" size="22" class="mono" placeholder="192.168.1.1, 1.1.1.1" value="${esc(manual ? x.dns || '' : '')}"></label>
    </div>
    <ul class="netwarn" id="nfWarn" aria-live="polite"></ul>
    <div class="row acts"><button class="btn primary" id="nfApply">Apply</button><button class="btn" id="nfCancel">Cancel</button>
      <span class="note">undone by itself after ${Math.round(((NETW.ch || {}).rollback_s || 120) / 60)} minutes unless you keep it</span></div></div>`;
  const sync = () => {
    const r = nfv('nfRole'), m = nfv('nfMethod');
    box.querySelectorAll('.nf-server').forEach(e => e.hidden = r !== 'server');
    box.querySelectorAll('.nf-client').forEach(e => e.hidden = r !== 'client');
    box.querySelectorAll('.nf-manual').forEach(e => e.hidden = r !== 'client' || m !== 'manual');
    const w = [];
    if (x.you) w.push(['warn', `This page reaches the machine through ${x.iface}: if the change cuts it, the page goes quiet and the change is undone by itself within 2 minutes.`]);
    const dv = (x.devices || []).length;
    if (dv) w.push(['warn', `${dv} device${dv > 1 ? 's are' : ' is'} on ${x.iface} now: ${dv > 1 ? 'they' : 'it'} may lose ${dv > 1 ? 'their' : 'its'} connection.`]);
    if (r === 'server') w.push(['', `The machine gives the addresses on ${x.iface} (DHCP) and shares its Internet there: never plug this port into a network that has its own server (a box, a lab network), whose devices could take their address from the machine.`]);
    if (x.internet && r === 'server') w.push(['warn', `Internet comes through ${x.iface} now: it will not any more.`]);
    if (r === 'client' && nfv('nfMethod') === 'manual' && !nfv('nfGw').trim()) w.push(['', `No router: Internet does not come through ${x.iface}, only its own network is reached.`]);
    if (r === 'client' && nfv('nfMethod') === 'manual' && !nfv('nfDns').trim()) w.push(['warn', 'No name server: names (Internet sites, the time servers) will not resolve through this port.']);
    $('#nfWarn').innerHTML = w.map(([l, t]) => `<li class="${l}"><ui-icon name="${l ? 'triangle-alert' : 'info'}" size="sm"></ui-icon> ${esc(t)}</li>`).join('');
  };
  $('#nfRole').onchange = $('#nfMethod').onchange = sync; $('#nfDns').oninput = $('#nfGw').oninput = sync; sync();
  $('#nfCancel').onclick = () => { NETW.edit = null; box.innerHTML = ''; };
  $('#nfApply').onclick = () => busy($('#nfApply'), async () => {
    const r = nfv('nfRole'), body = {iface: x.iface, role: r};
    if (r === 'server') body.address = nfv('nfAddr').trim() || '10.43.0.1/24';
    else { body.method = nfv('nfMethod'); if (body.method === 'manual') Object.assign(body, {address: nfv('nfCAddr').trim(), gateway: nfv('nfGw').trim(), dns: nfv('nfDns').trim()}); }
    if ((x.you || (x.devices || []).length) && !await ask({title: `Change ${x.iface}?`, danger: true, yes: 'Apply',
      html: `${x.you ? 'This page reaches the machine through it. ' : ''}${(x.devices || []).length ? 'Devices are on it now. ' : ''}The change is undone by itself after 2 minutes unless you keep it from this page.`})) return;
    await netSend(box, body);
  });
}
// the Wi-Fi: access point (name, passphrase, channel, width, address) or client of a network seen or typed
function wifiForm(x, box) {
  const ap = x.role === 'ap', A0 = (NETW.ch || {}).ap || {}, A = !A0.iface || A0.iface === x.iface ? A0 : {};   // the access point profile of this card
  // the band: 2.4 GHz, or 5 GHz when the radio of this card may start an access point there (its country, its rules)
  const RD = ((NETW.ch || {}).radio || {})[x.iface] || {ap5: [], w80: false, country: null};
  const ALL5 = [36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140, 144, 149, 153, 157, 161, 165];
  const UP5 = [40, 48, 56, 64, 104, 112, 120, 128, 136, 144, 153, 161];   // the upper channel of each 40 MHz pair (netconf.UPPER5)
  const radar = c => c >= 52 && c <= 144, why = c => RD.ap5.includes(c) ? '' : radar(c) ? 'radar' : 'not allowed';   // why a 5 GHz channel has to be forced
  const CH = {bg: [...Array(13)].map((_, i) => i + 1), a: ALL5}, band0 = A.band === 'a' ? 'a' : 'bg';
  const kept = !!A.channel && !(CH[band0] || []).includes(A.channel);   // a channel set by hand that is not offered: not lost by changing something else
  const chanOpts = b => '<option value="0">auto</option>' + CH[b].map(c => `<option value="${c}"${b === band0 && A.channel === c ? ' selected' : ''}>${c}${b === 'a' && why(c) ? ' (' + why(c) + ')' : ''}</option>`).join('') +
    (kept && b === band0 ? `<option value="keep" selected>${A.channel} (kept)</option>` : '');
  const widthOpts = b => { const ws = ['20', '40'].concat(b === 'a' ? ['80'] : []), wk = A.width && A.width !== 'auto' && !ws.includes(A.width);
    return '<option value="auto">auto</option>' + ws.map(v => `<option value="${v}"${A.width === v ? ' selected' : ''}>${v} MHz</option>`).join('') +
      (wk && b === band0 ? `<option value="keep" selected>${esc(A.width)} MHz (kept)</option>` : ''); };
  // what the radio forbids in the form as it is now ('' : nothing): said as a warning, and forced on Apply
  const force5 = () => { const c = nfv('nfChan'), n = Number(c);
    if (nfv('nfBand') !== 'a' || c === 'keep') return '';
    if (n ? RD.ap5.includes(n) : RD.ap5.length) return nfv('nfWidth') === '80' && !RD.w80 ? 'This card lists no 80 MHz channel on 5 GHz.' : '';
    return (n && radar(n) && RD.ap5.length ? `Channel ${n} is shared with the radars.` : `The radio of this card does not allow an access point on ${n ? 'the 5 GHz channel ' + n : '5 GHz'}`
      + (RD.country ? ` in ${RD.country}.` : ': it has no country (installer step wifi-country), or it never allows it.')); };
  box.innerHTML = `<div class="netform"><h3>Change ${esc(x.label)} <span class="mono">${esc(x.iface)}</span> <span class="muted">now: ${esc(x.role_text)}</span></h3>
    <div class="row">
      <label>Role <select id="nfRole"><option value="ap"${ap ? ' selected' : ''}>access point (the machine is the network)</option><option value="client"${ap ? '' : ' selected'}>client of another network</option></select></label>
      <label class="nf-ap">Network name (SSID) <input id="nfSsidAp" size="16" maxlength="32" value="${esc(A.ssid || '')}"></label>
      <label class="nf-ap">Passphrase <input id="nfPskAp" type="password" size="16" autocomplete="new-password" placeholder="${A.connection ? 'unchanged' : '8 to 63 characters'}"></label>
      <label class="nf-ap" title="2.4 GHz reaches further and every device knows it. 5 GHz is faster and less crowded, over a shorter distance; a channel this card does not allow in the country of its radio, or one shared with the radars (52 to 144), can be forced">Band <select id="nfBand"><option value="bg"${band0 === 'bg' ? ' selected' : ''}>2.4 GHz</option><option value="a"${band0 === 'a' ? ' selected' : ''}>5 GHz</option></select></label>
      <label class="nf-ap">Channel <select id="nfChan">${chanOpts(band0)}</select></label>
      <label class="nf-ap" title="Wider is faster and takes more of the band; a width is chosen with a channel (auto leaves both to NetworkManager)">Width <select id="nfWidth">${widthOpts(band0)}</select></label>
      <label class="nf-ap">Address of the machine on it <input id="nfAddrAp" size="16" class="mono" value="${esc(A.address || '10.42.0.1/24')}"></label>
      <label class="nf-client">Network to join <input id="nfSsid" size="20" maxlength="32" placeholder="its name (SSID)"></label>
      <label class="nf-client">Security <select id="nfSec"><option value="psk">WPA2 (passphrase)</option><option value="sae">WPA3 only</option><option value="open">open (none)</option></select></label>
      <label class="nf-client">Passphrase <input id="nfPsk" type="password" size="16" autocomplete="new-password" placeholder="8 to 63 characters"></label>
      <label class="nf-client"><input type="checkbox" id="nfHidden"> hidden network</label>
    </div>
    <p class="note nf-ap">Country of the radio: ${RD.country ? esc(RD.country) : 'not set (installer step <span class="mono">wifi-country</span>): the channels and the power are those common to every country'}.</p>
    <div class="nf-client" id="nfSeen"><span class="note">looking for the networks around…</span></div>
    <div class="nf-client" id="nfKnownBox"></div>
    <ul class="netwarn" id="nfWarn" aria-live="polite"></ul>
    <div class="row acts"><button class="btn primary" id="nfApply">Apply</button><button class="btn" id="nfCancel">Cancel</button>
      <span class="note">undone by itself after ${Math.round(((NETW.ch || {}).rollback_s || 120) / 60)} minutes unless you keep it</span></div></div>`;
  const known = () => (NETW.ch || {}).known || [];
  const kn = s => known().find(c => c.ssid === s);
  const seen = {};   // the networks of the scan, by name: their security
  const ssid = () => { const v = nfv('nfSsid'); return seen[v] ? v : v.trim(); };   // a name clicked is taken as it is
  const mdnsHere = x.mdns, url = netUrl(), form = box.firstElementChild;   // (form: an answer that comes after the form was closed is dropped)
  const SEC = {user: 'psk', auto: false};   // the security chosen by hand, and whether the one shown was taken from a name
  const sync = () => {
    const r = nfv('nfRole'), open = nfv('nfSec') === 'open';
    box.querySelectorAll('.nf-ap').forEach(e => e.hidden = r !== 'ap');
    box.querySelectorAll('.nf-client').forEach(e => e.hidden = r !== 'client');
    $('#nfPsk').disabled = open;
    $('#nfPsk').placeholder = open ? 'none' : kn(ssid()) ? 'known: unchanged' : '8 to 63 characters';
    const wr = [], dv = x.role === 'ap' ? (x.devices || []).length : 0;
    if (x.you && x.role === 'ap') wr.push(['warn', r === 'client' ? `This page comes through the access point: as a client of another network, the machine leaves it. Join that network too and open ${url} to keep the change${netRelog()}; else it is undone by itself within 2 minutes.`
      : 'This page comes through the access point: it restarts, your device has to join it again (with the new passphrase if you change it).']);
    if (x.you && x.role !== 'ap') wr.push(['warn', r === 'ap' ? `This page comes through the network the machine is a client of: as the access point, the machine leaves it. Join the network of the machine and open ${url} (or http://${(nfv('nfAddrAp').split('/')[0] || '10.42.0.1')}${location.port && location.port !== '80' ? ':' + location.port : ''}) to keep the change${netRelog()}; else it is undone by itself within 2 minutes.`
      : `This page comes through the network the machine is a client of: if the machine joins another one, join it too and open ${url} to keep the change${netRelog()}; else it is undone by itself within 2 minutes.`]);
    if (x.you && !mdnsHere) wr.push(['warn', `${(NETW.net.mdns || {}).name || location.hostname} is not announced on ${x.iface} now (Avahi): use the address of the machine on the new network instead.`]);
    if (x.internet && r === 'ap') wr.push(['warn', `Internet comes through ${x.iface} now: it will not any more.`]);
    if (dv) wr.push(['warn', `${dv} device${dv > 1 ? 's are' : ' is'} on the access point now: ${dv > 1 ? 'they lose' : 'it loses'} the connection${r === 'ap' ? ' while it restarts' : ''}.`]);
    if (r === 'client' && kn(ssid()) === undefined && known().length) wr.push(['', 'A new known network. NetworkManager chooses among the known networks (by priority) when it looks for one: at start-up, or when the Wi-Fi is a client and loses its network. While the machine is the access point it does not look.']);
    if (r === 'client' && open) wr.push(['warn', 'An open network: what goes through it can be read by anyone near.']);
    const b5 = nfv('nfBand') === 'a', wd = nfv('nfWidth');
    const c5 = Number(nfv('nfChan')), f5 = force5();
    if (r === 'ap' && f5) wr.push(['warn', f5 + ' Apply asks you to force it: the machine tries, and the change is undone by itself if the access point does not start or if you do not keep it.']);
    if (r === 'ap' && b5 && radar(c5)) wr.push(['warn', 'A channel shared with the radars: the access point listens for a minute before it starts, and leaves the channel when a radar is heard. Many cards refuse it as an access point.']);
    if (r === 'ap' && b5) wr.push(['', '5 GHz: faster, over a shorter distance and through fewer walls than 2.4 GHz. A device that only knows 2.4 GHz does not see the network any more.']);
    if (r === 'ap' && b5 && (wd === '40' || wd === '80') && UP5.includes(c5)) wr.push(['warn', `Channel ${c5} is the upper channel of its pair: the access point would be 20 MHz wide. With ${wd} MHz choose channel ${c5 - 4}.`]);
    if (r === 'ap' && wd !== 'auto' && wd !== 'keep' && nfv('nfChan') === '0') wr.push(['warn', 'A width is chosen with a channel: choose a channel, or leave the width on auto.']);
    if (r === 'ap' && !b5 && wd === '40') wr.push(['', '40 MHz is refused by the card when other networks are near (20/40 coexistence): it then stays at 20 MHz.']);
    $('#nfWarn').innerHTML = wr.map(([l, tx]) => `<li class="${l}"><ui-icon name="${l ? 'triangle-alert' : 'info'}" size="sm"></ui-icon> ${esc(tx)}</li>`).join('');
  };
  const drawKnown = () => {
    const k = known(), el = $('#nfKnownBox'); if (!el) return;
    el.innerHTML = k.length ? `<h3>Known networks <span class="muted">the machine joins the one of highest priority in reach when it looks for a network (at start-up, or when the Wi-Fi is a client and loses its network); not while it is the access point</span></h3>
      <table class="netdev" id="nfKnown"><tr><th>network</th><th>priority</th><th></th></tr>${k.map(c =>
      `<tr><td>${esc(c.ssid)}${c.secured ? '' : ' <span class="muted">(open)</span>'} <span class="note mono">${esc(c.connection)}</span></td><td><input type="number" min="1" max="999" step="1" size="4" value="${c.priority}" data-op data-kprio="${esc(c.connection)}" aria-label="Priority of ${esc(c.ssid)}"></td>
        <td><button class="btn sm" data-op data-kdel="${esc(c.connection)}" aria-label="Forget ${esc(c.ssid)}">Remove</button></td></tr>`).join('')}</table>` : '';
    el.querySelectorAll('[data-kprio]').forEach(i => i.onchange = async () => {
      const was = (known().find(c => c.connection === i.dataset.kprio) || {}).priority, v = i.value.trim();
      if (!/^\d{1,3}$/.test(v) || +v < 1) { notify('error', 'Known network: priority: a whole number from 1 to 999'); i.value = was; return; }
      const r = await api('/api/machine/net/known', {connection: i.dataset.kprio, priority: parseInt(v, 10)}, {timeout: NET_T.act});
      notify(r.error ? 'error' : 'ok', 'Known network: ' + (r.error || r.done));
      if (r.error) i.value = was;
      await netLoad(); drawKnown();
    });
    el.querySelectorAll('[data-kdel]').forEach(b => b.onclick = () => busy(b, async () => {
      if (!await ask({title: 'Forget this network?', danger: true, yes: 'Remove', html: 'The machine will not join it by itself any more; its passphrase is deleted.'})) return;
      const r = await api('/api/machine/net/known', {connection: b.dataset.kdel, delete: true}, {timeout: NET_T.act}); notify(r.error ? 'error' : 'ok', 'Known network: ' + (r.error || r.done));
      await netLoad(); drawKnown(); sync(); }));
  };
  drawKnown();
  const asKnown = () => {   // a name typed that is seen around or known: its security; any other name: the one chosen by hand again
    const kd = seen[ssid()] || (kn(ssid()) || {}).kind;
    if (['open', 'psk', 'sae'].includes(kd)) { $('#nfSec').value = kd; SEC.auto = true; }
    else if (SEC.auto) { $('#nfSec').value = SEC.user; SEC.auto = false; }
  };
  ['nfRole', 'nfWidth', 'nfChan'].forEach(id => $('#' + id).onchange = sync);
  $('#nfBand').onchange = () => { const b = nfv('nfBand'); $('#nfChan').innerHTML = chanOpts(b); $('#nfWidth').innerHTML = widthOpts(b); sync(); }; $('#nfSec').onchange = () => { SEC.user = nfv('nfSec'); SEC.auto = false; sync(); };
  $('#nfSsid').oninput = () => { asKnown(); sync(); }; $('#nfAddrAp').oninput = sync; sync();
  api('/api/machine/net/scan?iface=' + encodeURIComponent(x.iface), undefined, {timeout: NET_T.get}).then(s => {
    const el = $('#nfSeen'); if (!el || box.firstElementChild !== form) return;
    const ns = (s.networks || []).filter(m => !(ap && m.in_use));
    ns.forEach(m => { seen[m.ssid] = m.kind || 'psk'; });
    el.innerHTML = s.error ? `<span class="note">${esc(s.error)}</span>` : ns.length ? '<span class="note">seen around (click one):</span> ' + ns.map((m, i) =>
      `<button class="btn sm" data-si="${i}">${esc(m.ssid)} <span class="muted">${m.signal}%${m.kind === 'open' ? ', open' : m.kind === 'sae' ? ', WPA3' : ''}</span></button>`).join(' ')
      : `<span class="note">no other network seen${ap ? ': while the machine is the access point its card does not look around; type the name' : ''}</span>`;
    el.querySelectorAll('[data-si]').forEach(b => b.onclick = () => { const m = ns[+b.dataset.si]; $('#nfSsid').value = m.ssid; $('#nfSec').value = m.kind || 'psk'; SEC.auto = true; $('#nfHidden').checked = false; sync(); if (m.kind !== 'open') $('#nfPsk').focus(); });
  });
  $('#nfCancel').onclick = () => { NETW.edit = null; box.innerHTML = ''; };
  $('#nfApply').onclick = () => busy($('#nfApply'), async () => {
    const r = nfv('nfRole');
    const k = kn(ssid()), sec = nfv('nfSec'), psk = sec === 'open' ? '' : nfv('nfPsk');
    const apName = nfv('nfSsidAp'), keep = v => v === 'keep' ? undefined : v;   // (undefined: left out of the request, the profile keeps its own)
    const body = r === 'ap' ? {iface: x.iface, role: 'ap', ssid: apName === A.ssid ? apName : apName.trim(), psk: nfv('nfPskAp'), channel: keep(nfv('nfChan')) && Number(nfv('nfChan')), band: keep(nfv('nfChan')) && nfv('nfBand'), width: keep(nfv('nfWidth')), address: nfv('nfAddrAp').trim()}
      : {iface: x.iface, role: 'client', ssid: ssid(), psk, known: !!k, hidden: $('#nfHidden').checked};
    if (r === 'client' && !(k && k.kind === 'other' && !psk && sec !== 'open')) body.security = sec;   // a known network of another kind (WPA-Enterprise…) keeps its own
    const f5 = r === 'ap' ? force5() : '';
    if (f5 && !await ask({title: 'Force this access point?', danger: true, yes: 'Force', html: esc(f5) + ' It may be against the rules of the country you are in, and the card may refuse it: the change is then undone by itself.'})) return;
    if (f5) body.force = true;
    if ((x.you || (x.devices || []).length) && !await ask({title: `Change the Wi-Fi ${x.iface}?`, danger: true, yes: 'Apply',
      html: (x.you ? 'This page comes through it: it may go quiet. ' : '') + 'The change is undone by itself after 2 minutes unless you keep it from this page' + (x.you && r !== x.role ? `, reached on the new network at ${esc(url)}${esc(netRelog())}` : '') + '.'})) return;
    await netSend(box, body);
  });
}
const pendKey = p => p ? JSON.stringify([p.id, p.what, p.deadline, !!p.busy]) : '';
const netHostOk = () => {   // the names the server accepts a request under (web.py own_host): else Keep is refused
  const h = location.hostname.toLowerCase().replace(/\.$/, ''), me = (((NETW.net || {}).mdns || {}).name || '').toLowerCase();
  return /^[\d.]+$/.test(h) || h.includes(':') || h === 'localhost' || !me || h === me || h === me.replace(/\.local$/, '');
};
const netVia = net => ((net || {}).you || {}).iface;
function netPending() {   // the change waiting to be kept: what, how long is left, Keep / Undo
  const c = NETW.ch || {}, p = c.pending, box = $('#netPend'), was = NETW.pk;
  clearInterval(NETW.tick);
  NETW.pk = pendKey(p);
  if (!p) {
    const l = c.last, age = l && (l.age_s != null ? l.age_s : Date.now() / 1000 - l.t_end);   // age_s: by the clock of the machine, not of this device
    box.innerHTML = l && age < 600 ? `<p class="note"><ui-icon name="info" size="sm"></ui-icon> Last change: ${esc(l.what)}: ${esc(l.outcome)}.</p>` : '';
    return;
  }
  if (p.busy) { box.innerHTML = '<div class="netpend"><ui-icon name="hourglass"></ui-icon><div>A change of the network is being made (up to a minute)…</div></div>'; return; }
  NETW.end = Date.now() + p.remaining_s * 1000;
  const mine = netVia(NETW.net) === p.iface;   // this browser, not the one that made the change
  box.innerHTML = `<div class="netpend" tabindex="-1"><ui-icon name="hourglass"></ui-icon><div><b>${esc(p.what)}</b>: keep this change?
    It is undone by itself in <b id="npLeft"></b>. <span id="npNote">${mine ? 'This page comes through it: it still answers, so the machine is reachable.' : ''}</span>
    ${netHostOk() ? '' : `<br><b class="lvl warn">This page is opened as ${esc(location.hostname)}</b>: the machine refuses a change asked under that name. Open it by its address or as ${esc(netUrl())} to keep the change.`}</div>
    <button class="btn primary" id="npKeep" data-op>Keep it</button><button class="btn" id="npUndo" data-op>Undo now</button></div>`;
  if (!was && CUR_TAB === 'pre') { const el = box.firstElementChild; el.scrollIntoView({block: 'center'}); el.focus({preventScroll: true}); }   // a change just made: in view, and read out (role=status)
  const show = () => { const s = Math.max(0, Math.round((NETW.end - Date.now()) / 1000)); const el = $('#npLeft'); if (el) el.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
    if (!s) { clearInterval(NETW.tick); ['#npKeep', '#npUndo'].forEach(q => { if ($(q)) $(q).disabled = true; }); netLoad(); } };
  show(); NETW.tick = setInterval(show, 1000);
  const act = (b, path, ok) => { if (NETW.acting) return; NETW.acting = true; return busy(b, async () => {
    try { const r = await api(path, {id: p.id}, {timeout: NET_T.act}); notify(r.error ? 'error' : 'ok', 'Network: ' + (r.error || (r.kept ? 'kept: ' + r.kept : ok)), r.kept && /~new/.test(r.kept) ? 15000 : undefined); }
    finally { NETW.acting = false; } await netLoad(); }); };
  $('#npKeep').onclick = () => act($('#npKeep'), '/api/machine/net/confirm', 'change kept');
  $('#npUndo').onclick = () => act($('#npUndo'), '/api/machine/net/undo', 'change undone');
}
const netKey = (net, ch) => JSON.stringify([net, ch && ch.inet && ch.inet.iface, wifiBad(NETW.wifi), (NETW.wifi || {}).iface], (k, v) => k === 'detail' || k === 'driver' ? undefined : v);   // what the table shows, not a signal that moves
export async function netLoad() {
  clearTimeout(NETW.t);
  const my = ++NETW.seq;
  const r = await api('/api/machine/net', undefined, {timeout: NET_T.get});
  if (my !== NETW.seq) return;   // a later call was made meanwhile (Keep, Refresh): its answer is the one shown
  try { netDraw(r); } catch (e) { console.error('network section:', e); }   // a field that surprises the page must not stop the polls
  if (CUR_TAB === 'pre') NETW.t = setTimeout(netLoad, (NETW.ch || {}).pending || Date.now() < NETW.fast ? 3000 : 10000);   // the list of devices and their signal move
}
function netDraw(r) {
  const ch = r.change || null, p = ch && ch.pending;
  if (ch || !r.error) {   // the change that waits comes even when the interfaces could not be read
    if (!r.error) { NETW.net = r.net; NETW.wifi = r.wifi; }
    const kc = JSON.stringify(ch && Object.assign({}, ch, {pending: pendKey(p), inet: null, last: ch.last && Object.assign({}, ch.last, {age_s: null})}));   // the countdown and the watch move every poll: not a redraw
    const wasPend = NETW.pk;
    NETW.ch = ch;
    if (kc !== NETW.kc) { NETW.kc = kc; NETW.kn = null; }
    if (pendKey(p) !== wasPend || !p) netPending();
    else { NETW.end = Math.min(NETW.end, Date.now() + p.remaining_s * 1000); const nt = $('#npNote'); if (nt && nt.dataset.off) { delete nt.dataset.off; nt.textContent = netVia(NETW.net) === p.iface ? 'This page comes through it: it still answers, so the machine is reachable.' : ''; } }
  }
  if (!r.error) {
    const kn = netKey(r.net, ch);
    if (kn !== NETW.kn && !netSel('#mc-net')) { NETW.kn = kn; netIfaces(r.net); }
    $('#netIf').querySelectorAll('[data-netedit]').forEach(b => { b.disabled = !!p; });   // also when the table was not drawn again
  }
  if (r.error && !ch && (NETW.ch || {}).pending && $('#npNote')) {   // no news of the change that waits: say so, never "reachable"
    $('#npNote').dataset.off = '1';
    $('#npNote').innerHTML = r.offline ? '<b class="lvl warn">The machine does not answer this page</b>: the change is undone by itself when the countdown ends, unless it is kept from elsewhere.'
      : `<b class="lvl warn">The machine answers with an error</b> (${esc(r.error)}): the change is undone by itself when the countdown ends unless it is kept.`;
  }
  if (r.error) { NETW.kw = NETW.kr = NETW.kn = null; netIfaces(null);
    $('#netSum').innerHTML = `<li class="warn"><ui-icon name="triangle-alert" size="sm"></ui-icon> The network cannot be read: ${esc(r.error)}</li>`;   // (the Wi-Fi table is in its dialog)
    $('#netWifi').innerHTML = $('#netRdp').innerHTML = `<tr><td class="lvl error">${esc(r.error)}</td></tr>`; $('#netSta').innerHTML = $('#netVia').innerHTML = $('#netRdpSum').innerHTML = ''; }
  else {
    const w = r.wifi, d = r.rdp, kw = JSON.stringify(w), kr = JSON.stringify(d);
    if (kw !== NETW.kw && !netSel('#wifiModal')) {
      NETW.kw = kw;
      $('#netVia').innerHTML = w.you.via_wifi ? '<ui-icon name="link" size="sm"></ui-icon> <b>You reach the dashboard through this network</b>: if it stops, this page is cut off.'
        : w.you.local ? 'This page is opened on the machine itself, not through the Wi-Fi.' : '';
      $('#netWifi').innerHTML = netRows(w.rows);
      const st = w.stations;
      $('#netSta').innerHTML = st == null ? '' : '<tr><th>device</th><th>address</th><th>signal</th><th>bitrate to it / from it</th><th>connected for</th><th>last heard</th></tr>' + (st.length ? st.map(x => `<tr${x.you ? ' class="you"' : ''}>
        <td><span class="mono" title="${esc(x.mac)}">…${esc(x.mac.slice(-8))}</span>${x.you ? ' <span class="lvl ok">this device (you)</span>' : ''}</td>
        <td class="mono">${esc(x.ip || '—')}</td><td>${x.signal_dbm == null ? '—' : x.signal_dbm + ' dBm'}</td>
        <td>${num(x.tx_mbps, 1)} / ${num(x.rx_mbps, 1)} Mbit/s</td><td>${x.connected_s == null ? '—' : fmtDur(x.connected_s)}</td>
        <td class="note">${x.inactive_ms == null ? '—' : x.inactive_ms < 1000 ? 'now' : num(x.inactive_ms / 1000) + ' s ago'}</td></tr>`).join('')
        : '<tr><td colspan="6" class="muted">no device connected to the access point</td></tr>');
    }
    if (kr !== NETW.kr && !netSel('#mc-rdp')) {
      NETW.kr = kr;
      const sl = d.summary.level;
      $('#netRdpSum').innerHTML = `<span class="lvl ${sl === 'info' ? '' : sl}">${esc(d.summary.text)}</span>`;
      $('#netRdp').innerHTML = netRows(d.rows);
    }
  }
}

// ---------------- Machine tab: sound mixer ----------------
const MIX_LBL = {meteor: ['☄ Meteor', 'each new meteor clip of the running night'], error: ['⛔ Error', 'a new error, then its repeats on the machine'],
  warning: ['⚠ Warning', 'a new warning'], reminder: ['⏰ Reminder', 'before the end of the night: 60, 30, 10, 5 and 1 min']};
export async function mixLoad() {
  clearTimeout(MIX.t);
  const r = await api('/api/sounds');
  if (!r.error) {
    MIX.srv = r; SB.cat = r.catalog; sndShow();
    $('#mixNone').textContent = r.why_none || ''; $('#mixNone').hidden = !r.why_none;
    const key = JSON.stringify([r.settings, r.catalog, r.events, r.errors_active, r.acked, r.player && r.player.error]);
    if (key !== MIX.key && !(document.activeElement && ['range', 'number'].includes(document.activeElement.type) && document.activeElement.closest('#tab-pre'))) { MIX.key = key; mixRender(); }
    else mixStateText();
  }
  if (CUR_TAB === 'pre') MIX.t = setTimeout(mixLoad, refreshS(1) * 1000);
}
const mixPc = v => Math.round((v || 0) * 100);
function mixStateText() {
  const r = MIX.srv, p = r.player || {};
  $('#mixState').innerHTML = (p.error ? `<span class="lvl error">player: ${esc(p.error)}</span> ` : '') + (p.open ? `🔊 machine stream open${p.playing ? ' · playing' : ''}` : 'machine stream closed') +
    (r.errors_active.length ? ` · ${r.errors_active.length} active error(s), ${r.acked.length} acknowledged` : '');
}
export function mixRender() {
  const r = MIX.srv; if (!r) return;
  const S = r.settings, opts = cur => r.catalog.map(c => `<option value="${c.id}" ${c.id === cur ? 'selected' : ''}>${esc(c.label)}</option>`).join('');
  const vol = (side, row, v) => `<input type="range" min="0" max="100" value="${mixPc(v)}" data-mv="${side}|${row}" style="width:90px;vertical-align:middle"> <span class="note" data-mvl="${side}|${row}" style="display:inline-block;width:3.2em;text-align:right;font-variant-numeric:tabular-nums">${mixPc(v)} %</span>`;
  const side = (sd, row, R) => `<td class="mixs"><input type="checkbox" data-mon="${sd}|${row}" ${R.on ? 'checked' : ''} style="vertical-align:middle"> ${vol(sd, row, R.volume)} <button class="btn" data-mt="${sd}|${row}" style="padding:2px 8px" title="Play it now ${sd === 'm' ? 'on the machine' : 'in this browser'}">▶</button></td>`;
  $('#mixT').innerHTML = '<colgroup><col style="width:17em"><col style="width:18em"><col style="width:15.5em"><col style="width:15.5em"></colgroup>' +
    '<tr><th>event</th><th>sound <span class="note">(same everywhere)</span></th><th class="mixs">🔊 machine <span class="note">(shared)</span></th><th class="mixs">💻 this browser</th></tr>' +
    `<tr><td><b>All sounds</b> <span class="note">master volume</span></td><td></td>` +
    `<td class="mixs"><input type="checkbox" data-mon="m|*" ${S.master.on ? 'checked' : ''} title="Every sound of the machine on / off" style="vertical-align:middle"> ${vol('m', '*', S.master.volume)}</td>` +
    `<td class="mixs"><input type="checkbox" data-mon="b|*" ${MIXB.on ? 'checked' : ''} title="Every sound of this browser on / off" style="vertical-align:middle"> ${vol('b', '*', MIXB.volume)}</td></tr>` +
    MIX_ROWS.map(k => `<tr><td title="${esc(MIX_LBL[k][1])}">${MIX_LBL[k][0]}<div class="note">${esc(MIX_LBL[k][1])}</div></td>` +
      `<td><select data-ms="${k}" style="width:100%">${opts(S.rows[k].sound)}</select></td>${side('m', k, S.rows[k])}${side('b', k, MIXB.rows[k])}</tr>`).join('');
  $('#mixNight').checked = S.master.night_only;
  if (document.activeElement !== $('#mixRep')) $('#mixRep').value = S.master.repeat_min;
  $('#mixAck').disabled = !r.errors_active.length;
  mixStateText();
  $('#mixLog').textContent = r.events.length ? 'Played by the machine: ' + r.events.slice(-5).reverse().map(e => new Date(e.t * 1000).toISOString().slice(11, 19) + 'Z ' + e.msg).join(' · ') : '';
  const sset = async patch => { const x = await api('/api/sounds', patch); if (x.error) notify('error', 'Sounds: ' + x.error); else { MIX.srv = x; MIX.key = null; sndShow(); } mixLoad(); };
  const split = el => el.split('|');
  $('#mixT').querySelectorAll('[data-mon]').forEach(b => b.onchange = () => {
    const [sd, row] = split(b.dataset.mon);
    if (sd === 'm') sset(row === '*' ? {master: {on: b.checked}} : {rows: {[row]: {on: b.checked}}});
    else if (row === '*') { MIXB.on = b.checked; mixSaveB(); }
    else { MIXB.rows[row].on = b.checked; mixSaveB(); sndCtx(); }   // silent (▶ to hear it); the click unlocks the browser audio
  });
  $('#mixT').querySelectorAll('[data-ms]').forEach(b => b.onchange = () => {   // silent: ▶ to hear it
    sset({rows: {[b.dataset.ms]: {sound: b.value}}});
  });
  $('#mixT').querySelectorAll('[data-mv]').forEach(b => {
    b.oninput = () => { $(`[data-mvl="${b.dataset.mv}"]`).textContent = b.value + ' %'; };
    b.onchange = () => {
      const [sd, row] = split(b.dataset.mv), v = b.value / 100;
      if (sd === 'm') sset(row === '*' ? {master: {volume: v}} : {rows: {[row]: {volume: v}}});
      else { if (row === '*') MIXB.volume = v; else MIXB.rows[row].volume = v; mixSaveB(); }
    };
  });
  $('#mixT').querySelectorAll('[data-mt]').forEach(b => b.onclick = () => {
    const [sd, row] = split(b.dataset.mt);
    if (sd === 'm') api('/api/sounds/test', {sound: S.rows[row].sound, volume: S.rows[row].volume}).then(x => { if (x.error) notify('error', 'Sounds: ' + x.error); });
    else playSound(S.rows[row].sound, MIXB.volume * MIXB.rows[row].volume);
  });
  $('#mixNight').onchange = () => sset({master: {night_only: $('#mixNight').checked}});
  $('#mixRep').onchange = () => sset({master: {repeat_min: Math.max(0, parseInt($('#mixRep').value, 10) || 0)}});
  $('#mixAck').onclick = async () => { await api('/api/sounds/ack', {}); MIX.key = null; mixLoad(); notify('ok', 'Errors acknowledged: the machine will not repeat them'); };
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#mcAll').onchange = () => MC.st && mcRender();   // (MC.key unchanged: a filter change redraws directly)
  $('#mcAuto').onchange = async () => { await api('/api/machine/audio', {action: 'order', order: MC.st.prefs.order, auto_output: $('#mcAuto').checked}); mcLoad(); };
  $('#mcAwake').onchange = async () => { await api('/api/machine/audio', {action: 'keep_awake', on: $('#mcAwake').checked}); mcLoad(); };
  $('#mcAwakeMin').onchange = async () => { await api('/api/machine/audio', {action: 'keep_awake', minutes: +$('#mcAwakeMin').value}); mcLoad(); };
  $('#mcRecon').onchange = async () => { await api('/api/machine/audio', {action: 'auto_reconnect', on: $('#mcRecon').checked}); mcLoad(); };
  $('#mcScan').onclick = async () => {
    const go = () => api('/api/machine/bt/scan', {seconds: 15, force: true});
    const r = await mcForce(await api('/api/machine/bt/scan', {seconds: 15}), go, 'Search');
    if (r.error) notify('error', 'Bluetooth: ' + r.error); mcLoad();
  };
  $('#mcIdxBtn').onclick = () => busy($('#mcIdxBtn'), async () => {
    const on = !MC.st.indexer.enabled;
    const r = await mcForce(await api('/api/machine/indexer', {enable: on}), () => api('/api/machine/indexer', {enable: on, force: true}), 'Enable');
    if (r.error) notify('error', 'Indexer: ' + r.error); else if (!r.cancel) notify('ok', 'File indexer ' + (on ? 'enabled' : 'disabled'));
    mcLoad(); mcChecks();
  });
  $('#mcIdxFlush').onclick = () => busy($('#mcIdxFlush'), async () => {
    if (!await ask({title: 'Empty the indexer cache?', danger: true, yes: 'Delete', html: `<span class="mono">${esc(MC.st.indexer.cache)}</span> (${fmtBytes(MC.st.indexer.cache_bytes)}) is deleted for good. ${MC.st.indexer.enabled ? 'The indexer is stopped first and rebuilds it afterwards.' : 'The indexer is disabled: it stays empty.'}`})) return;
    const r = await mcForce(await api('/api/machine/indexer/flush', {}), () => api('/api/machine/indexer/flush', {force: true}), 'Delete');
    if (r.error) notify('error', 'Indexer: ' + r.error); else if (!r.cancel) notify('ok', 'Indexer cache emptied: ' + fmtBytes(r.freed_bytes) + ' freed');
    mcLoad();
  });
  $('#mcChkBtn').onclick = () => busy($('#mcChkBtn'), mcChecks);
  $('#netBtn').onclick = () => busy($('#netBtn'), netLoad);
  $('#wifiClose').onclick = () => wifiOpen(false);
  $('#wifiModal').addEventListener('click', e => { if (e.target === $('#wifiModal')) wifiOpen(false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#wifiModal').hidden && !ASK) wifiOpen(false); });
}
