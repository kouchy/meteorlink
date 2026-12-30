import {$, api, ASK, ask, CUR_TAB, esc, notify, ntfOpen, placePop, ROLE} from './base/core.js';
import {store} from './base/theme.js';
import {MIX, sndShow} from './sounds.js';
import {poll} from './monitor/status.js';

// ---------------- roles: operator / observer, people connected ----------------
// The server decides (roles.py): every action is refused to an observer with 403 {need: 'operator'}; api() turns that
// into ONE dialog that offers to log in. Here: the button of the header (my role, people connected), the login,
// and the dimming of the main action buttons (marked data-op) for an observer. /api/status carries `presence`:
// {mode: 'open' | 'roles', count, operators: [{name, since}], observers, me: {role, name}}; the status poll is the heartbeat.
// Open mode (no operator password defined): everybody can do everything; an optional name signs the labels.
const roleOpen = () => !!ROLE.p && ROLE.p.mode === 'open';
function rolePopClose() { $('#rolePop').hidden = true; $('#roleBtn').classList.remove('primary'); }
export function roleSet(p) {
  if (!p || !p.me) return;
  const was = ROLE.p; ROLE.p = p;
  const op = p.me.role === 'operator', open = p.mode === 'open';
  if (was && Date.now() - ROLE.mine > 4000) {   // changed without this page asking for it
    if (was.mode === 'roles' && was.me.name && !op) notify('warn', 'You are an observer again (the dashboard restarted, or the operator password changed): log in again to act.', 15000);
    else if (was.mode === 'open' && !open && !op) notify('info', 'An operator password is now defined: you are an observer (read only) until you log in as operator.', 15000);
    else if (was.mode === 'roles' && open) notify('info', 'The operator password was removed: open mode, everybody can do everything.', 10000);
  }
  document.documentElement.classList.toggle('observer', !op);
  if (!op && CUR_TAB === 'start') document.querySelector('nav button[data-tab=mon]').click();   // Start is not shown to an observer
  const b = $('#roleBtn'); b.hidden = false;
  b.classList.toggle('op', op && !open);
  b.querySelector('ui-icon').setAttribute('name', open ? 'users' : op ? 'shield-check' : 'eye');
  $('#roleTxt').textContent = open ? 'open' : op ? p.me.name : 'observer';
  // one button for who you are and who is connected: its number is the people connected
  $('#pplN').textContent = p.count;
  b.title = (open ? 'Open mode: no operator password is defined, everybody who opens this page can do everything. Click: your name, set a password, who is connected'
    : op ? `You are operator (${p.me.name}): your annotations are signed with this name. Click: log out, password, who is connected`
    : 'You are an observer: you see everything, you cannot change anything. Click: log in as operator, who is connected') +
    ` · ${p.count} ${p.count === 1 ? 'person' : 'people'} connected` + (open ? '' : `: ${p.operators.length} operator${p.operators.length === 1 ? '' : 's'}${p.operators.length ? ' (' + p.operators.map(o => o.name).join(', ') + ')' : ''}, ${p.observers} observer${p.observers === 1 ? '' : 's'}`);
  // (not under the fingers of who types in it, unless the role itself changed: it would say what is no longer true)
  if (!$('#rolePop').hidden && (!$('#rolePop').contains(document.activeElement) || !was || was.mode !== p.mode || was.me.role !== p.me.role)) roleRender();
}
function pplHtml() {   // the second half of the bubble: who is connected
  const p = ROLE.p, hm = t => t ? new Date(t * 1000).toISOString().slice(11, 16) + ' UTC' : '';
  return `<b class="pplh">${p.count} ${p.count === 1 ? 'person' : 'people'} connected</b>` + (p.mode === 'open'
    ? ''
    : `<div><span class="muted">Operators (they can act)</span>${p.operators.length ? '<ul>' + p.operators.map(o => `<li><b>${esc(o.name)}</b>${p.me.name === o.name ? ' (you)' : ''} <span class="muted">since ${hm(o.since)}</span></li>`).join('') + '</ul>' : '<div>nobody</div>'}</div>` +
      `<div><span class="muted">Observers (read only)</span><div>${p.observers}${p.me.role === 'observer' ? ', you included' : ''}</div></div>`) +
    '<span class="muted" style="font-size:var(--fs-xs)">connected = this page open in a browser during the last 25 s</span>';
}
let SHOWN = null;   // what the bubble of the role holds
function roleRender() {
  // (written again only when it changed: a poll would else take away a selection, or the button under a click)
  const p = ROLE.p, pop = $('#rolePop'); let html = '';
  const put = () => { if (html === SHOWN) return false; SHOWN = html; pop.innerHTML = html; return true; };
  if (p.mode === 'roles' && p.me.role !== 'operator') {
    html = '<b>Observer</b><span>You see everything, you cannot change anything.</span>' +
      '<div class="row"><button class="btn primary" id="roleIn" type="button"><ui-icon name="log-in"></ui-icon>Log in as operator…</button></div>' + pplHtml();
    if (!put()) return;
    $('#roleIn').onclick = () => { rolePopClose(); roleLogin(); };
  } else if (p.mode === 'open') {
    html = '<b>Open mode</b><span>No operator password is defined: everybody who opens this page can do everything.</span>' +
      `<label style="width:100%">Your name <span class="muted">(optional: it signs your labels)</span><input id="roleName" maxlength="24" value="${esc(store('op_name') || '')}" placeholder="not signed"></label>` +
      '<span>With an operator password, the others only read until they log in with it. The first one is set on the machine, not from this page (nobody on the Wi-Fi can lock the others out):</span>' +
      '<span class="mono" style="user-select:all">python3 campaign.py set-operator-password</span>' +
      '<span class="muted" style="font-size:var(--fs-xs)">in the folder of the dashboard, over SSH. This page follows at once; then log in from this button.</span>' + pplHtml();
    if (!put()) return;
    $('#roleName').onchange = e => store('op_name', e.target.value.trim());
  } else {
    html = `<b>Operator: ${esc(p.me.name)}</b><span>Your annotations are signed with this name.</span>` +
      '<div class="row"><button class="btn" id="roleOut" type="button"><ui-icon name="log-out"></ui-icon>Log out</button>' +
      '<button class="btn" id="rolePw" type="button"><ui-icon name="lock"></ui-icon>Change password…</button>' +
      '<button class="btn" id="roleNoPw" type="button">Remove password…</button></div>' + pplHtml();
    if (!put()) return;
    $('#roleOut').onclick = async () => { rolePopClose(); ROLE.mine = Date.now(); const r = await api('/api/auth/logout', {});
      if (r.error) { return notify('error', 'Log out: ' + r.error); } roleSet(r.presence); notify('info', 'Logged out: you are an observer.'); };
    $('#rolePw').onclick = () => { rolePopClose(); rolePassword(); };
    $('#roleNoPw').onclick = async () => { rolePopClose();
      if (!await ask({title: 'Remove the operator password?', html: 'Back to the <b>open mode</b>: everybody who opens this page can start or stop a night, change the settings and the labels, without logging in.', yes: 'Remove it', danger: true})) return;
      ROLE.mine = Date.now(); const r = await api('/api/auth/password', {password: ''});
      if (r.error) { return notify('error', 'Password not removed: ' + r.error); } roleSet(r.presence); notify('ok', 'Operator password removed: open mode.'); };
  }
}
// a dialog with fields, on ask(): Enter in a field = the main button; -> the values, or null when cancelled
async function roleForm(title, intro, fields, yes, err) {
  const pr = ask({title, yes, html: `<p style="margin:var(--sp-2) 0">${intro}</p>${err ? `<div class="lvl error">${esc(err)}</div>` : ''}<div class="roleform">` +
    fields.map(f => `<label for="rf_${f.k}">${f.label}</label><input id="rf_${f.k}" type="${f.type || 'text'}" maxlength="${f.max || 128}" value="${esc(f.value || '')}" autocomplete="${f.auto || 'off'}">`).join('') + '</div>'});
  const ins = fields.map(f => $('#rf_' + f.k));
  ins.forEach(i => i.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); $('#askYes').click(); } });
  (ins.find(i => !i.value) || ins[0]).focus();
  const ok = await pr, v = Object.fromEntries(fields.map((f, n) => [f.k, ins[n].value]));
  if (ins[0] && ins[0].isConnected) $('#askBody').innerHTML = '';   // the password does not stay in the page (unless another question took the place of this one: its text is not ours to remove)
  return ok ? v : null;
}
async function roleLogin() {
  if (ROLE.asking) return false;
  if (roleOpen()) { notify('info', 'Open mode: no operator password is defined, everybody can already do everything.'); return false; }
  ROLE.asking = true;
  try {
    let err = '', name = store('op_name') || '';
    for (;;) {
      const v = await roleForm('Log in as operator', 'Operators can start and stop a night, change the settings and annotate. Your name signs your annotations; two connected operators cannot have the same one.',
        [{k: 'pw', label: 'Operator password', type: 'password', auto: 'current-password'}, {k: 'name', label: 'Your name', value: name, max: 24, auto: 'nickname'}], 'Log in', err);
      if (!v) return false;
      name = v.name.trim();
      if (!v.pw || !name) { err = !v.pw ? 'the password is required' : 'a name is required: it signs your annotations'; continue; }
      ROLE.mine = Date.now();
      const r = await api('/api/auth/login', {password: v.pw, name});
      if (!r.error) { store('op_name', name); roleSet(r.presence); notify('ok', `You are operator (${r.presence.me.name}).`); return true; }
     
      if (r.offline) { notify('error', 'Log in: ' + r.error); return false; }
      err = r.error;
    }
  } finally { ROLE.asking = false; }
}
async function rolePassword() {   // define (open mode: with the name of the first operator) or change the operator password
  if (ROLE.asking || !ROLE.p) return;
  ROLE.asking = true;
  try {
    const open = roleOpen();
    let err = '', name = store('op_name') || '';
    for (;;) {
      const v = await roleForm(open ? 'Set the operator password' : 'Change the operator password',
        (open ? 'From now on, the others only read until they log in with this password. You become the first operator. ' : 'The other operators will have to log in again with the new password. ') +
        'It travels unencrypted on the Wi-Fi of the campaign (plain HTTP): do not reuse a password of yours.',
        [{k: 'pw', label: 'New password', type: 'password', auto: 'new-password'}, {k: 'pw2', label: 'Again', type: 'password', auto: 'new-password'}]
          .concat(open ? [{k: 'name', label: 'Your name', value: name, max: 24, auto: 'nickname'}] : []), open ? 'Set password' : 'Change password', err);
      if (!v) return;
      name = (v.name || '').trim();
      if (v.pw !== v.pw2) { err = 'the two passwords differ'; continue; }
      if (!v.pw) { err = 'the password is required'; continue; }
      if (open && !name) { err = 'a name is required: it signs your annotations'; continue; }
      ROLE.mine = Date.now();
      const r = await api('/api/auth/password', open ? {password: v.pw, name} : {password: v.pw}, {quiet: true});
      if (!r.error) { if (open) store('op_name', name); roleSet(r.presence); notify('ok', open ? `Operator password set: you are operator (${r.presence.me.name}), the others only read.` : 'Operator password changed.'); return; }
     
      if (r.offline || r.denied) { notify('error', 'Password not changed: ' + (r.denied ? 'you are not operator any more' : r.error)); return; }
      err = r.error;
    }
  } finally { ROLE.asking = false; }
}
// An action was refused to an observer (api()), or an observer clicked a dimmed button: one dialog, with the way out
export async function roleDenied(quiet) {
  if (ROLE.p && ROLE.p.me.role === 'operator') setTimeout(poll, 0);   // the server says otherwise (it restarted): ask who I am now
  if (quiet) return;
  ROLE.deniedAt = Date.now();
  if (ROLE.asking || ASK) return;   // a dialog is already open
  ROLE.asking = true;
  let go = false;
  try { go = await ask({title: 'Reserved to the operators', html: 'You are connected as an <b>observer</b>: you can watch everything (Monitor, Viewer, logs, downloads) but not change anything.<br>With the operator password you can act, and your annotations are signed with your name.', yes: 'Log in as operator', no: 'Close'}); }
  finally { ROLE.asking = false; }
  if (go) roleLogin();
}

let RED, DIM;   // set in init()
function applyTheme() {
  // red light and dimming are for the observing site: the indoor and the light themes show the real colours at full brightness
  const indoor = document.documentElement.dataset.theme !== 'outdoor';
  const nf = indoor ? 'none' : (RED ? 'grayscale(1) sepia(1) saturate(5) hue-rotate(-45deg) ' : '') + `brightness(${DIM / 100})`;
  $('#setNight').style.opacity = indoor ? .45 : ''; $('#dim').disabled = $('#redBtn').disabled = indoor;
  $('#dimV').textContent = DIM + ' %';
  document.documentElement.style.filter = nf;
  document.documentElement.style.setProperty('--nf', nf);   // the full-screen player is outside the page filter
  $('#redBtn').textContent = RED ? 'on' : 'off'; $('#redBtn').classList.toggle('danger', RED);
  $('#dim').value = DIM;
}
// display settings bubble (⚙): opens on click, closes on a click elsewhere or Esc
// one panel at a time: opening the settings closes the notifications, and the other way round
// (the notifications call it when they open: the bubble of the role closes with the settings, one bubble at a time)
export function setClose() { $('#setPop').hidden = true; $('#setBtn').classList.remove('primary'); rolePopClose(); }

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  document.addEventListener('click', e => {   // an observer on a dimmed button: the explanation instead of the action
    if (!document.documentElement.classList.contains('observer') || !e.target.closest('[data-op]')) return;
    e.preventDefault(); e.stopImmediatePropagation(); roleDenied();
  }, true);
  $('#roleBtn').onclick = e => {
    e.stopPropagation(); if (!ROLE.p) return;
    const open = $('#rolePop').hidden; rolePopClose(); setClose(); ntfOpen(false);
    if (open) { $('#rolePop').hidden = false; $('#roleBtn').classList.add('primary'); SHOWN = null; roleRender(); placePop($('#rolePop'), $('#roleBtn')); }
  };
  document.addEventListener('click', e => { if (!e.target.closest('#roleW')) rolePopClose(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') rolePopClose(); });
  RED = store('red') !== '0'; DIM = parseInt(store('dim') || '55', 10);
  $('#setBtn').onclick = e => { e.stopPropagation(); ntfOpen(false); rolePopClose();   // (one bubble of the header at a time)
    $('#setPop').hidden = !$('#setPop').hidden; if (!$('#setPop').hidden) api('/api/sounds').then(r => { if (!r.error) { MIX.srv = r; sndShow(); } }); $('#setBtn').classList.toggle('primary', !$('#setPop').hidden); };
  document.addEventListener('click', e => { if (!$('#setPop').hidden && !e.target.closest('.setw')) { $('#setPop').hidden = true; $('#setBtn').classList.remove('primary'); } });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#setPop').hidden) { $('#setPop').hidden = true; $('#setBtn').classList.remove('primary'); } });
  document.addEventListener('ui-settings', applyTheme);   // the theme changed (ui/settings.js)
  $('#redBtn').onclick = () => { RED = !RED; store('red', RED ? '1' : '0'); applyTheme(); };
  $('#dim').oninput = () => { DIM = parseInt($('#dim').value, 10); store('dim', String(DIM)); applyTheme(); };
  applyTheme();
}
