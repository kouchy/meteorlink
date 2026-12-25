// MeteorLink Catalog: the page of the site. It only reads: every request is a GET, nothing is sent to the server.
// Five views, chosen by the address (stable: a publication may cite it):   /   the datasets and their timeline;
// /c/<campaign>   one campaign;   /d/<dataset>   one dataset;   /d/<dataset>/v<n>   one of its versions;
// /d/<dataset>/<session>?g=<frame>   the viewer of one session. The timelines are in timeline.js.
// /h/<fingerprint> is answered by the server, which leads to what has it. The old addresses #/d/... still work.
// Everything shown comes from the server as data and is written with esc(): no text of a description is ever HTML.
// The look is that of MeteorLink Campaign: ui/base.css (header, buttons, tiles, tables, bubbles), ui/icons.js, and
// ui/settings.js for the theme and the interface size.

import { icon } from '/ui/icons.js';
import { overview, lanes, period, campaignSpan, hide as hideTip } from '/catalog/timeline.js';
import * as viewer from '/catalog/viewer.js';
import { placesMap, placesOf } from '/catalog/map.js';
import { ask, init as chrome, notify } from '/app/base/core.js';

const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const utc = (t, ms) => t == null || !isFinite(t) ? '' : new Date(t * 1000).toISOString().replace('T', ' ').slice(0, ms ? 23 : 19) + ' UTC';
const day = t => t == null || !isFinite(t) ? '' : new Date(t * 1000).toISOString().slice(0, 10);
const days = (a, b) => day(a) + (day(b) && day(b) !== day(a) ? ' → ' + day(b) : '');
const size = b => b >= 1e12 ? (b / 1e12).toFixed(2) + ' TB' : b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b >= 1e6 ? (b / 1e6).toFixed(1) + ' MB' : Math.round(b / 1e3) + ' kB';
const dur = s => s >= 3600 ? (s / 3600).toFixed(1) + ' h' : s >= 60 ? Math.round(s / 60) + ' min' : Math.round(s) + ' s';
const num = n => (n || 0).toLocaleString('en');
const plural = (n, w) => num(n) + ' ' + w + (n === 1 ? '' : 's');
const fpShort = fp => fp ? fp.slice(7, 19) : '';

// The roles, lowest first, each with its colour: what a role adds to the pages is drawn with a line and a badge of
// that colour (roleBadge, .rolep). The server says what each may do (CAT.can: the lowest role that may) and checks it.
const ROLES = ['visitor', 'annotator', 'validator', 'admin'];
const ROLE_INFO = {visitor: ['eye', 'Visitor', 'reads, downloads within the limits of an address, makes and proposes labels'],
  reader: ['user', 'Reader', 'signed in, reads as a visitor'],
  annotator: ['pencil', 'Annotator', 'proposes labels under the account, with the limits of the team'],
  validator: ['circle-check', 'Validator', 'decides the proposals, edits the descriptions and the thumbnails, asks FMDT again'],
  admin: ['shield-check', 'Admin', 'the settings of the site, the roles, the downloads, the audit log']};
const rank = r => ['visitor', 'reader', 'annotator', 'validator', 'admin'].indexOf(r);
// the role of the page: chosen in the header while the server runs with --dev-roles (development, before LDAP)
let ROLE = ROLES.includes(localStorage.getItem('catalog_role')) ? localStorage.getItem('catalog_role') : 'visitor';
// the role of who looks: with accounts (the front server and the LDAP: CAT.account) the one of the account; with
// --dev-roles (development only) the one chosen in the header, sent with every request
// --dev-roles also offers the accounts of a simulated LDAP directory (directory.dev.toml): one taken (LOGIN), its role
// is the one the real site would give it (roles.dev.toml and its groups), said by the server (CAT.dev_account)
let LOGIN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(localStorage.getItem('catalog_login') || '') ? localStorage.getItem('catalog_login') : '';
const devAcc = () => CAT && CAT.dev_account && CAT.dev_account.login ? CAT.dev_account : null;
// the account signed in (the front server's, or one of the simulated directory): {login, role, name}, else null
const myAccount = () => CAT && CAT.account && CAT.account.login ? CAT.account : devAcc();
// the name an account gives itself (people.py): written with the labels it proposes, instead of its login
async function setMyName(name) {
  const r = await post('api/me/name', {name});
  const A = myAccount();
  if (A) A.name = r.name;
  return r.name;
}
const nameBox = A => `<div class="setgrp myname"><span class="t">Your name on the labels</span>
    <div class="dlrow"><input type="text" id="my_name" maxlength="40" value="${esc(A.name || '')}" placeholder="${esc(A.login)}" autocomplete="name" aria-label="Your name or a pseudonym">
      <button class="btn small" type="button" data-myname>${icon('check', 'sm')}Save</button></div>
    <p class="note">${A.name ? `Written with the labels you propose that the team accepts: “(proposed by ${esc(A.name)})”.`
      : `None yet: your login <b class="mono">${esc(A.login)}</b> is written with the labels you propose that the team accepts. Your first and last name, or a pseudonym, if you prefer.`}</p></div>`;
const myRole = () => !CAT ? 'visitor' : CAT.account ? CAT.account.role || 'visitor' : CAT.dev_roles ? (devAcc() ? devAcc().role : ROLE) : 'visitor';
const can = what => !!CAT && !!CAT.can && rank(myRole()) >= rank(CAT.can[what] || 'admin');
const need = what => (CAT && CAT.can && CAT.can[what]) || 'admin';   // the role a thing needs: its colour
const TEAM = ['validator', 'admin'];
const admin = () => !!CAT && (CAT.account || CAT.dev_roles) && rank(myRole()) >= rank('validator');   // the administration
const roleHeaders = () => LOGIN ? {'X-Catalog-Login': LOGIN} : CAT && CAT.dev_roles && ROLE !== 'visitor' ? {'X-Catalog-Role': ROLE} : {};
// a badge of a role: what is shown here because of it
const roleBadge = r => `<span class="rbadge r-${esc(r)}" title="Shown to ${esc(ROLE_INFO[r] ? ROLE_INFO[r][1].toLowerCase() : r)}s and above">${icon(ROLE_INFO[r] ? ROLE_INFO[r][0] : 'user', 'sm')}${esc(ROLE_INFO[r] ? ROLE_INFO[r][1] : r)}</span>`;

async function api(path) {
  const r = await fetch('/' + path, {headers: {Accept: 'application/json', ...roleHeaders()}});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || 'error ' + r.status);
  return j;
}

async function post(path, body) {
  const r = await fetch('/' + path, {method: 'POST', headers: {'Content-Type': 'application/json', ...roleHeaders()}, body: JSON.stringify(body)});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || 'error ' + r.status);
  return j;
}

function roleUi() {
  const A = CAT && CAT.account, w = $('#acctW');
  w.hidden = !A;
  if (A) {   // who the front server says is signed in, and where to sign in or out (its pages, not the catalog's)
    w.innerHTML = A.login
      ? `<span class="setw"><button class="btn htext acct" type="button" data-pop="acctPop" title="Signed in (the LDAP of the laboratory) · role: ${esc(A.role)} · your name on the labels"
          aria-haspopup="true" aria-expanded="false">${icon(TEAM.includes(A.role) ? 'shield-check' : 'user', 'sm')}<b>${esc(A.name || A.login)}</b> ${A.role && A.role !== 'reader' ? roleBadge(A.role) : `<span class="muted">${esc(A.role)}</span>`}</button>
          <div id="acctPop" class="pop help" hidden><div class="setgrp"><span class="t">Account</span><p>Signed in as <b class="mono">${esc(A.login)}</b> (the LDAP of the laboratory).</p></div>${nameBox(A)}</div></span>
         ${TEAM.includes(A.role) ? `<a class="btn small" href="/admin">${icon('shield-check', 'sm')}Administration</a>` : ''}
         ${A.logout_url ? `<a class="btn small" href="${esc(A.logout_url)}">${icon('log-out', 'sm')}Sign out</a>` : ''}`
      : A.login_url ? `<a class="btn small" href="${esc(A.login_url)}" title="For the team: the account of the laboratory">${icon('log-in', 'sm')}Sign in</a>` : '';
  }
  $('#roleW').hidden = !(CAT && CAT.dev_roles);
  const me = myRole(), da = devAcc(), D = CAT && CAT.dev_account;
  $('#roleT').textContent = da ? da.login : ROLE_INFO[me][1];
  $('#roleI').setAttribute('name', ROLE_INFO[me][0]);
  const rb = $('#roleW [data-pop]');
  for (const r of ROLES) rb.classList.toggle('r-' + r, r === me);
  rb.classList.toggle('rolebtn', me !== 'visitor');
  for (const b of document.querySelectorAll('button[data-role]')) b.setAttribute('aria-pressed', String(!da && b.dataset.role === ROLE));
  const ra = $('#roleAcc');   // the accounts of the simulated directory, each with the role the real site would give it
  ra.hidden = !D;
  if (D) ra.innerHTML = `<span class="t">Accounts · simulated LDAP</span>
    ${D.accounts.length ? `<div class="rolelist acclist" role="group" aria-label="Account">${D.accounts.map(a => `<button type="button" data-login="${esc(a.login)}" class="r-${esc(a.role === 'reader' ? 'visitor' : a.role)}" aria-pressed="${String(!!da && da.login === a.login)}">
      ${icon(ROLE_INFO[a.role] ? ROLE_INFO[a.role][0] : 'user', 'sm')}<b>${esc(a.login)}</b><span>${esc(a.name || '')}${a.name ? ' · ' : ''}${esc(a.role)}</span></button>`).join('')}</div>`
      : `<p>No account in <span class="mono">${esc(D.file)}</span> of the catalog folder.</p>`}
    ${D.error ? `<p class="err">${esc(D.error)}</p>` : ''}
    <p>Signed in as one of them, the role comes from the roles of the site and the groups of the account, as on the real site.</p>`
    + (da ? nameBox(da) : '');
  $('#adminLink').hidden = rank(me) < rank('validator');
  document.documentElement.dataset.role = myRole();   // the style of what each role adds (catalog.css, .rolep)
}
document.addEventListener('click', async e => {
  const nb = e.target.closest('[data-myname]');
  if (nb) {   // the name of the account, saved for it
    chrome();   // the toasts of the shared page, on any page
    nb.classList.add('busy');
    try { await setMyName($('#my_name').value.trim()); notify('ok', 'Your name is saved', 2500); roleUi(); }
    catch (err) { notify('error', 'Not saved: ' + err.message, 6000); } finally { nb.classList.remove('busy'); }
    return;
  }
  if (e.target.closest('[data-pop="rolePop"]')) setTimeout(() => quotaBars($('#roleQ')), 0);   // opened: what is left today
  const a = e.target.closest('[data-login]');
  if (a) {   // an account of the simulated directory: the catalog again as it sees it
    LOGIN = a.dataset.login; localStorage.setItem('catalog_login', LOGIN);
    api('api/catalog').then(c => { CAT = c; roleUi(); route.keepPops = true; route(); quotaBars($('#roleQ')); });
    return;
  }
  const b = e.target.closest('button[data-role]');   // (the page itself says its role in <html data-role>: not a choice)
  if (!b || (b.dataset.role === ROLE && !LOGIN)) return;
  ROLE = b.dataset.role; localStorage.setItem('catalog_role', ROLE);
  if (LOGIN) {   // back to a role without an account
    LOGIN = ''; localStorage.removeItem('catalog_login');
    api('api/catalog').then(c => { CAT = c; roleUi(); route.keepPops = true; route(); quotaBars($('#roleQ')); });
    return;
  }
  roleUi();
  route.keepPops = true; route();   // the page again for this role, the menu of the roles left open (to try another)
  quotaBars($('#roleQ'));           // the limits of this role
});
// What this address (or account) used today of its daily limits, as bars: downloads, proposals of labels.
async function quotaBars(el) {
  if (!el) return;
  const q = await quota(true);
  if (!q) { el.innerHTML = ''; return; }
  const bar = (ic, what, used, limit, show) => {
    const p = limit ? Math.min(100, 100 * used / limit) : 0, lvl = !limit ? '' : p >= 100 ? 'err' : p >= 80 ? 'warn' : 'ok';
    return `<div class="qrow">${icon(ic, 'sm')}<span>${what}</span><span class="mono">${limit == null ? `${show(used)} · no limit` : limit === 0 ? 'not for this role' : `${show(used)} / ${show(limit)}`}</span>
      ${limit ? `<div class="qbar ${lvl}" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(p)}" aria-label="${what}"><i style="width:${p.toFixed(1)}%"></i></div>` : ''}</div>`;
  };
  const D = q.downloads, P = q.proposals;
  el.innerHTML = `<span class="t">Today ${q.signed ? 'with this account' : 'from this address'}</span>
    ${bar('download', 'Downloads', D.used, D.limit, size)}
    ${P ? bar('upload', 'Proposals of labels', P.used, P.limit, num) : ''}
    <span class="note">Starts again at 00:00 UTC.</span>`;
}

let CAT = null;          // the list of datasets, events and campaigns
const view = () => $('#view');

function crumbs(parts) {   // [[text, address]], the last one without address
  const sep = icon('chevron-right', 'sm');
  $('#crumbs').innerHTML = parts.length ? sep + parts.map(([t, h]) => h ? `<a href="${esc(h)}">${esc(t)}</a>` : `<span class="here">${esc(t)}</span>`).join(sep) : '';
  const up = parts.filter(([, h]) => h).pop();   // on a phone the trail does not fit: one link back up instead
  $('#back').innerHTML = up ? `<a href="${esc(up[1])}">${icon('chevron-left', 'sm')}${esc(up[0])}</a>` : '';
  document.title = parts.length ? parts[parts.length - 1][0] + ' · ' + (CAT ? CAT.title : 'MeteorLink Catalog') : (CAT ? CAT.title : 'MeteorLink Catalog');
}

// ---- small pieces ----
const tile = (k, v, s, cls = '') => `<div class="tile"><span class="k">${esc(k)}</span><span class="v ${cls}">${esc(v)}</span>${s ? `<span class="s">${esc(s)}</span>` : ''}</div>`;
const chip = (text, cls = '', ic = '') => text ? `<span class="chip ${cls}">${ic ? icon(ic, 'sm') : ''}${esc(text)}</span>` : '';
const copyBtn = (text, label = 'Copy', title = 'Copy to the clipboard') =>
  `<button class="btn hicon small copy" type="button" data-copy="${esc(text)}" title="${esc(title)}" aria-label="${esc(label)}">${icon('copy', 'sm')}</button>`;
const thumb = d => (Array.isArray(d.sessions) ? d.sessions.length : d.sessions)
  ? `<div class="thumb"><img src="/api/thumb.png?d=${encodeURIComponent(d.id)}${THUMBV ? '&v=' + THUMBV : ''}" alt="A frame of ${esc(d.title)}" loading="lazy"></div>`
  : `<div class="thumb noimg">${icon('image')}</div>`;
// a thumbnail that cannot be made: an icon in its place (no inline handler: the policy of the site forbids them)
document.addEventListener('error', e => {
  const t = e.target;
  if (t.tagName === 'IMG' && t.parentNode && t.parentNode.classList.contains('thumb')) { t.parentNode.classList.add('noimg'); t.parentNode.innerHTML = icon('image'); }
}, true);
let THUMBV = 0;   // changed when an admin chooses a thumbnail: the browser asks the new one
const verChip = (d, nvers) => d.version_now ? chip('v' + d.version_now, 'ok', 'shield-check') : nvers ? chip('changed since v' + nvers, 'warn', 'triangle-alert') : '';
const evTitle = id => (CAT.events[id] || {}).title;
const caTitle = id => (CAT.campaigns[id] || {}).title;
const hoursOf = d => d.fps ? d.frames / d.fps / 3600 : 0;

async function copyText(text, btn) {
  let ok = false;
  try { await navigator.clipboard.writeText(text); ok = true; } catch (e) {   // not over plain http: the old way
    const t = document.createElement('textarea');
    t.value = text; t.setAttribute('readonly', ''); t.style.position = 'fixed'; t.style.opacity = '0';
    document.body.appendChild(t); t.select();
    try { ok = document.execCommand('copy'); } catch (x) {}
    t.remove();
  }
  if (!btn) return;
  const was = btn.innerHTML, title = btn.title;
  btn.classList.add('done'); btn.innerHTML = icon(ok ? 'check' : 'x', 'sm'); btn.title = ok ? 'Copied' : 'Cannot copy here: select the text';
  setTimeout(() => { btn.classList.remove('done'); btn.innerHTML = was; btn.title = title; }, 1500);
}
document.addEventListener('click', e => { const b = e.target.closest('[data-copy]'); if (b && !b.classList.contains('done')) copyText(b.dataset.copy, b); });

// the bubbles of the header (help, settings): one open at a time, closed by a click elsewhere or Escape
function pops(open) {
  for (const b of document.querySelectorAll('[data-pop]')) {
    const on = b.dataset.pop === open, p = $('#' + b.dataset.pop);
    p.hidden = !on; b.setAttribute('aria-expanded', String(on));
    p.style.translate = '';
    if (on) {   // hung on the right of its button: when the button is on the left (a narrow window), kept inside the window
      const r = p.getBoundingClientRect(), m = 8;
      if (r.left < m) p.style.translate = `${Math.min(m - r.left, Math.max(0, innerWidth - m - r.right))}px 0`;
    }
  }
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-pop]');
  if (b) { pops(b.getAttribute('aria-expanded') === 'true' ? null : b.dataset.pop); return; }
  if (!e.composedPath().some(x => x.matches && x.matches('.pop'))) pops(null);   // (the path of the click: a button copied over plain http writes its own content again)
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') pops(null); });

// ---- the datasets ----
function listView() {
  const f = listView.filter, ds = CAT.datasets;
  const opts = (o, all) => `<option value="">${all}</option>` + Object.values(o).map(x => `<option value="${esc(x.id)}">${esc(x.title)}</option>`).join('');
  const hours = ds.reduce((a, d) => a + hoursOf(d), 0);
  crumbs([]);
  view().innerHTML = `<section class="hero"><div><span class="kicker">${icon('meteor', 'sm')}Meteor camera datasets</span>
      <h1 class="title">${esc(CAT.title)}</h1>${CAT.summary ? `<p class="lead">${esc(CAT.summary)}</p>` : ''}
      <div class="actions"><a class="btn" href="/objects">${icon('search')}Search the labelled objects</a></div></div>
      <div class="stats">${tile('Datasets', num(ds.length))}${tile('Sessions', num(ds.reduce((a, d) => a + d.sessions, 0)))}
        ${tile('Recorded', dur(hours * 3600))}${tile('Frames', num(ds.reduce((a, d) => a + d.frames, 0)), '', 'small')}
        ${tile('Volume', size(ds.reduce((a, d) => a + d.bytes, 0)), '', 'small')}</div></section>
    <div class="filters" role="search">
      <label class="search">${icon('search')}<input id="f_text" type="search" placeholder="Search: camera, place, format…" aria-label="Search the datasets"></label>
      ${Object.keys(CAT.events).length ? `<select id="f_event" aria-label="Event">${opts(CAT.events, 'All events')}</select>` : ''}
      ${Object.keys(CAT.campaigns).length ? `<select id="f_campaign" aria-label="Campaign">${opts(CAT.campaigns, 'All campaigns')}</select>` : ''}
      <span class="count" id="f_count"></span>
      <span class="seg" role="group" aria-label="Show as"><button type="button" data-lview="cards" title="Cards with their thumbnails">${icon('layout-grid', 'sm')}Cards</button><button type="button" data-lview="table" title="A table: click a column to sort by it">${icon('table', 'sm')}Table</button></span>
    </div><div id="cards"></div>`;
  for (const b of document.querySelectorAll('[data-lview]')) b.onclick = () => { localStorage.setItem('catalog_list', b.dataset.lview); cards(); };
  // the timeline between the figures and the list: what was observed when, the campaigns and the datasets alone
  $('.hero').insertAdjacentHTML('afterend', '<section class="tlh panel" id="tlh" aria-label="Timeline of the datasets"></section>'
    + '<section class="tlh panel maph" id="maph" aria-label="Map of the places" hidden></section>');
  const where = placesMap($('#maph'), placesOf(CAT), {tiles: CAT.map, title: 'Where'});
  const place = (k, id) => {   // the place of a dataset: its own, else that of its campaign
    if (k === 'c') return '/c/' + id;
    const d = CAT.datasets.find(x => x.id === id);
    return where && where.has('/d/' + id) ? '/d/' + id : d && d.campaign ? '/c/' + d.campaign : null;
  };
  const onMap = where && {has: (k, id) => { const h = place(k, id); return !!h && where.has(h); }, show: (k, id) => where.show(place(k, id))};
  listView.tl = overview($('#tlh'), CAT, {onWindow: (a, b) => where && where.only(a, b), onMap, onEvent: id => {
    f.event = f.event === id ? '' : id;
    const sel = $('#f_event');
    if (sel) sel.value = f.event;
    cards();
    $('.filters').scrollIntoView({behavior: 'smooth', block: 'start'});
  }});
  for (const [id, k] of [['f_event', 'event'], ['f_campaign', 'campaign'], ['f_text', 'text']]) {
    const el = $('#' + id);
    if (!el) continue;
    el.value = f[k];
    el.addEventListener('input', () => { f[k] = el.value; cards(); });
  }
  cards();
}
listView.filter = {event: '', campaign: '', text: ''};
listView.sort = {k: 'start', dir: -1};   // the table: the newest first

function cards() {
  const f = listView.filter, words = f.text.toLowerCase().split(/\s+/).filter(Boolean);
  const hay = d => [d.id, d.title, d.summary, d.format, d.platform, d.license, evTitle(d.event), caTitle(d.campaign)].join(' ').toLowerCase();
  const keep = d => (!f.event || d.event === f.event) && (!f.campaign || d.campaign === f.campaign) && words.every(w => hay(d).includes(w));
  const ds = CAT.datasets.filter(keep);
  if (listView.tl) listView.tl.dim(keep);   // the timeline fades what the filters leave out
  $('#f_count').textContent = ds.length === CAT.datasets.length ? plural(ds.length, 'dataset') : `${ds.length} of ${plural(CAT.datasets.length, 'dataset')}`;
  const table = localStorage.getItem('catalog_list') === 'table';
  for (const b of document.querySelectorAll('[data-lview]')) b.setAttribute('aria-pressed', String((b.dataset.lview === 'table') === table));
  $('#cards').className = table ? 'scroll' : 'cards';
  $('#cards').innerHTML = !CAT.datasets.length ? `<div class="empty">${icon('database')}<b>No dataset yet.</b>${can('datasets') && admin() ? '<a class="btn" href="/admin/manage">Add a dataset</a>' : ''}</div>`
    : !ds.length ? `<div class="empty">${icon('search')}<b>No dataset matches.</b><span>Try fewer words, or all the events and campaigns.</span></div>`
    : table ? listTable(ds) : ds.map(card).join('');
  for (const b of document.querySelectorAll('[data-sort]')) b.onclick = () => {
    const S = listView.sort;
    S.dir = S.k === b.dataset.sort ? -S.dir : (COLS.find(c => c[0] === b.dataset.sort)[3] ? -1 : 1); S.k = b.dataset.sort;
    cards(); const again = document.querySelector(`[data-sort="${S.k}"]`); if (again) again.focus();
  };
}

// the list as a table: a column per figure, sorted by a click on its head (again: the other way)
const COLS = [   // key, head, value to sort by, a number (sorted from the largest first), cell
  ['title', 'dataset', d => d.title.toLowerCase(), false, d => `<a class="open" href="/d/${esc(d.id)}">${esc(d.title)}</a><div class="mono muted">/d/${esc(d.id)}</div>`],
  ['event', 'event', d => (evTitle(d.event) || '~').toLowerCase(), false, d => esc(evTitle(d.event) || '—')],
  ['campaign', 'campaign', d => (caTitle(d.campaign) || '~').toLowerCase(), false, d => esc(caTitle(d.campaign) || '—'), 'opt'],
  ['platform', 'platform', d => d.platform || '~', false, d => esc(d.platform || '—'), 'opt'],
  ['start', 'start', d => d.start_utc || 0, true, d => `<span class="mono">${day(d.start_utc)}</span>`],
  ['sessions', 'sessions', d => d.sessions, true, d => num(d.sessions), 'num opt'],
  ['hours', 'recorded', d => hoursOf(d), true, d => dur(hoursOf(d) * 3600), 'num'],
  ['frames', 'frames', d => d.frames, true, d => num(d.frames), 'num opt'],
  ['bytes', 'size', d => d.bytes, true, d => size(d.bytes), 'num opt'],
  ['labels', 'labelled', d => d.labels, true, d => num(d.labels), 'num'],
];
function listTable(ds) {
  const S = listView.sort, col = COLS.find(c => c[0] === S.k) || COLS[4];
  const rows = ds.slice().sort((a, b) => { const x = col[2](a), y = col[2](b); return (x < y ? -1 : x > y ? 1 : 0) * S.dir || a.title.localeCompare(b.title); });
  return `<table class="data list"><thead><tr>${COLS.map(([k, h, , , , cls]) => `<th class="${cls || ''}" aria-sort="${k === col[0] ? (S.dir > 0 ? 'ascending' : 'descending') : 'none'}">
      <button type="button" class="sorth" data-sort="${k}" title="Sort by ${h}">${h}${k === col[0] ? icon(S.dir > 0 ? 'arrow-up' : 'arrow-down', 'sm') : ''}</button></th>`).join('')}</tr></thead>
    <tbody>${rows.map(d => `<tr>${COLS.map(c => `<td class="${c[5] || ''}">${c[4](d)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
}

function card(d) {
  return `<a class="card" href="/d/${esc(d.id)}">${thumb(d)}
    <div class="body"><h3>${esc(d.title)}</h3>${d.summary ? `<p class="sum">${esc(d.summary)}</p>` : ''}
      <p class="meta"><span>${icon('calendar', 'sm')}${days(d.start_utc, d.end_utc)}</span><span>${icon('film', 'sm')}${plural(d.sessions, 'session')}</span>
        <span>${icon('clock', 'sm')}${dur(hoursOf(d) * 3600)}</span><span>${icon('hard-drive', 'sm')}${size(d.bytes)}</span>
        ${d.width ? `<span>${icon('image', 'sm')}${d.width}×${d.height} ${esc(d.pixel_format || '')}</span>` : ''}
        ${d.labels ? `<span>${icon('tag', 'sm')}${plural(d.labels, 'labelled object')}</span>` : ''}</p>
      <div class="chips">${chip(evTitle(d.event), 'ev', 'sparkles')}${chip(caTitle(d.campaign), '', 'map-pin')}${chip(d.platform, '', platformIcon(d.platform))}${chip(d.license, '', 'file-text')}</div>
      <div class="foot2"><span class="mono">/d/${esc(d.id)}</span><span class="spacer"></span>${d.version_now ? chip('v' + d.version_now, 'ok', 'shield-check') : ''}
        ${d.fingerprint ? `<span class="mono" title="Fingerprint of the recordings">${esc(d.fingerprint)}</span>` : ''}</div></div></a>`;
}

// ---- one campaign ----
// a campaign (who observed, where) or an event (what was observed: a shower, a fireball): the same page, its datasets
// on a timeline, one line each, their nights on it
async function groupView(kind, id) {
  const ev = kind === 'event', c = await api(`api/${kind}?id=` + encodeURIComponent(id)), ds = c.datasets;
  crumbs([['Datasets', '/'], [c.title]]);
  const [a, b] = campaignSpan(c, ds);   // as on the timelines: its dates, stretched to its recordings
  const hours = ds.reduce((x, d) => x + hoursOf(d), 0), addr = location.origin + (ev ? '/e/' : '/c/') + c.id;
  const evs = ev ? [] : Object.values(c.events || {}), camps = ev ? Object.values(c.campaigns || {}) : [];
  const link = (href, cls, ic, text) => `<a class="chip link ${cls}" href="${href}">${icon(ic, 'sm')}${esc(text)}</a>`;
  const list = (ic, title, xs) => xs && xs.length ? `<div class="panel"><h3>${icon(ic)}${esc(title)}</h3><ul class="plain">${xs.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : '';
  view().innerHTML = `<section class="dhead"><div>
      <span class="kicker">${icon(ev ? 'sparkles' : 'map-pin', 'sm')}${ev ? 'Event' + (c.kind ? ' · ' + esc(c.kind) : '') : 'Campaign'}</span><h1 class="title">${esc(c.title)}</h1>
      ${c.summary ? `<p class="lead">${esc(c.summary)}</p>` : ''}
      <div class="chips">${chip(period(a, b), '', 'calendar')}${chip(c.place, '', 'map-pin')}${evs.map(e => link('/e/' + esc(e.id), 'ev', 'sparkles', e.title)).join('')}
        ${camps.map(x => link('/c/' + esc(x.id), '', 'map-pin', x.title)).join('')}</div>
      <div class="actions"><button class="btn" type="button" data-copy="${esc(addr)}">${icon('link')}Copy the address</button></div>
    </div></section>
    <div class="grid kpis">${tile('Datasets', num(ds.length))}${tile('Sessions', num(ds.reduce((x, d) => x + d.sessions, 0)))}
      ${tile('Recorded', dur(hours * 3600))}${tile('Frames', num(ds.reduce((x, d) => x + d.frames, 0)))}
      ${tile('Size', size(ds.reduce((x, d) => x + d.bytes, 0)))}${tile('Labelled objects', num(ds.reduce((x, d) => x + d.labels, 0)))}</div>
    <section class="tlh panel" id="tlc" aria-label="${ev ? 'Nights recorded during the event' : 'Nights of the campaign'}"></section>
    <section class="tlh panel maph" id="mapc" aria-label="Map of the places" hidden></section>
    ${[list('users', 'Team', c.team), list('file-text', 'Publications', c.publications)].join('').replace(/^(.+)$/s, '<div class="panels">$1</div>')}
    <h2>${icon('database', 'sm')}Datasets</h2><div class="cards">${ds.map(card).join('')}</div>`;
  lanes($('#tlc'), c, ev ? 'Nights recorded during the event' : 'Nights of the campaign');
  // where: the campaign and its datasets that say where they were (an event: the places of its campaigns and datasets)
  const pts = ev ? placesOf({campaigns: Object.fromEntries(camps.map(x => [x.id, CAT.campaigns[x.id] || x])), datasets: ds})
                 : placesOf({campaigns: {[c.id]: c}, datasets: ds}, c.id);
  placesMap($('#mapc'), pts, {tiles: CAT.map, title: 'Where'});
}

// ---- one dataset ----
const facts = o => Object.entries(o || {}).map(([k, v]) => `<dt>${esc(k.replace(/_/g, ' '))}</dt><dd>${esc(Array.isArray(v) ? v.join(', ') : typeof v === 'object' ? JSON.stringify(v) : v)}</dd>`).join('');
const fpLink = fp => fp ? `<a class="mono" href="/h/${esc(fpShort(fp))}" title="${esc(fp)}">${esc(fpShort(fp))}</a>` : '<span class="muted">not computed yet</span>';

function citation(d) {   // the one written by the owner of the dataset, else one made from its description
  if (d.cite) return d.cite;
  const ts = d.sessions.map(s => s.start_utc).filter(x => x != null), year = ts.length ? day(Math.min(...ts)).slice(0, 4) : '';
  return [(d.owners || []).join(', '), `${d.title}${year ? ' (' + year + ')' : ''}`, `${CAT.title}, ${location.origin}/d/${d.id}${d.version_now ? ', version ' + d.version_now : ''}`,
          d.doi ? 'doi:' + d.doi : ''].filter(Boolean).join('. ') + '.';
}

// What the team edits on the page of a dataset, where a visitor sees it (the role that may: need('describe')): a pencil
// by each text (a dialog), the event and the campaign chosen in their panels, the keys of the sensor, the optics, the
// settings and the position. Each change is written in datasets/<id>.toml by the server (admin.py), the rest of the
// file as it was, and in the audit log; the page is drawn again where it was.
const pencil = (f, title) => `<button class="btn hicon small edbtn r-${esc(need('describe'))}" type="button" data-edf="${esc(f)}" title="${esc(title)}" aria-label="${esc(title)}">${icon('pencil', 'sm')}</button>`;
const FIELD_HELP = {title: 'The title, on the cards and the page', summary: 'A paragraph that says what these recordings are', license: 'The licence, e.g. CC-BY-4.0',
  doi: 'The DOI once one is given (10.xxxx/..., without https://doi.org/)', cite: 'How to cite, as its owners write it (empty: one is made from the description)',
  owners: 'Who answers for these recordings: a name a line'};
// The usual licences of open data (SPDX identifiers), what each lets others do; another may be written
const LICENCES = [
  ['CC-BY-4.0', 'Creative Commons Attribution 4.0', 'Anyone may copy, share and adapt them, commercial uses included, crediting the authors. The usual one for open science data.', 'https://creativecommons.org/licenses/by/4.0/'],
  ['CC-BY-SA-4.0', 'Creative Commons Attribution-ShareAlike 4.0', 'As CC-BY, and what is made from them must be shared under the same licence.', 'https://creativecommons.org/licenses/by-sa/4.0/'],
  ['CC-BY-NC-4.0', 'Creative Commons Attribution-NonCommercial 4.0', 'As CC-BY, for non-commercial uses only.', 'https://creativecommons.org/licenses/by-nc/4.0/'],
  ['CC-BY-NC-SA-4.0', 'Creative Commons Attribution-NonCommercial-ShareAlike 4.0', 'Non-commercial uses only, and what is made from them under the same licence.', 'https://creativecommons.org/licenses/by-nc-sa/4.0/'],
  ['CC0-1.0', 'Creative Commons Zero (public domain)', 'No condition at all: the authors give up their rights where the law allows (a credit stays welcome).', 'https://creativecommons.org/publicdomain/zero/1.0/'],
  ['ODbL-1.0', 'Open Database License 1.0', 'For a database: use it crediting the source; a database made from it is shared under the same licence, and kept open.', 'https://opendatacommons.org/licenses/odbl/1-0/'],
  ['etalab-2.0', 'Licence Ouverte / Open Licence 2.0 (Etalab)', 'The licence of French public open data: reuse freely, commercial uses included, citing the source and the date. Close to CC-BY.', 'https://www.etalab.gouv.fr/licence-ouverte-open-licence/'],
];
const licenceOf = id => LICENCES.find(l => l[0].toLowerCase() === String(id || '').toLowerCase());
function licenceText(id) {   // the licence of a dataset as a visitor reads it: its name, a link to its text, what it allows
  const l = licenceOf(id);
  if (!id) return '<span class="muted">not stated: ask the owner before reusing them</span>';
  return l ? `<a href="${esc(l[3])}" rel="noopener" title="${esc(l[1])}">${esc(l[0])}</a> <span class="muted">· ${esc(l[2])}</span>` : esc(id);
}
// The box that chooses a licence (the page of a dataset and Administration > Datasets): the usual ones, explained;
// else the one written. Resolves to the licence chosen ('' : not stated), null when cancelled.
async function chooseLicence(v) {
  v = v || '';
  const known = licenceOf(v), other = v && !known;
  const asked = ask({title: 'Licence of this dataset', yes: 'Save', html: `<p class="note">What others may do with these recordings. Choose the one that fits, or write another.</p>
    <div class="liclist">${LICENCES.map(([id, name, what, url]) => `<label class="licopt"><input type="radio" name="lic" value="${esc(id)}"${known && known[0] === id ? ' checked' : ''}>
      <span><b>${esc(id)}</b> <span class="muted">${esc(name)}</span> <a href="${esc(url)}" target="_blank" rel="noopener" title="Its text">${icon('external-link', 'sm')}</a><br><span class="note">${esc(what)}</span></span></label>`).join('')}
      <label class="licopt"><input type="radio" name="lic" value=""${other ? ' checked' : ''}><span><b>Another licence</b><br>
        <input type="text" id="lic_other" maxlength="100" placeholder="its name or SPDX identifier, e.g. CC-BY-ND-4.0" value="${esc(other ? v : '')}" style="width:100%"></span></label>
      <label class="licopt"><input type="radio" name="lic" value="-"${v ? '' : ' checked'}><span><b>Not stated</b><br><span class="note">Nobody may reuse them without asking the owner.</span></span></label></div>`});
  $('#lic_other').addEventListener('focus', () => { document.querySelector('input[name="lic"][value=""]').checked = true; });   // writing one: chosen
  if (!await asked) return null;
  const pick = document.querySelector('input[name="lic"]:checked');
  return !pick || pick.value === '-' ? '' : pick.value || $('#lic_other').value.trim();
}
async function editLicence(d) {
  const v = d.license || '', nv = await chooseLicence(v);
  if (nv !== null && nv !== v) edited(d.id, () => post('api/admin/dataset', {d: d.id, field: 'license', value: nv}));
}
function typed(v) {   // what a key of a table holds: a number, yes / no, else the text
  v = v.trim();
  if (/^-?\d{1,15}$/.test(v)) return parseInt(v, 10);
  if (/^-?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d{1,3})?$/.test(v)) return parseFloat(v);
  if (v === 'true' || v === 'false') return v === 'true';
  return v;
}
async function edited(did, fn) {   // a change, then the page again at the same place
  const y = scrollY;
  try { await fn(); CAT = await api('api/catalog'); notify('ok', 'Saved', 2000); }
  catch (e) { notify('error', 'Not saved: ' + e.message); return; }
  await datasetView(did); scrollTo(0, y);
}
const LONG = ['summary', 'cite', 'owners'];   // edited over several lines (owners: a name a line)
function editWire(d) {
  for (const b of document.querySelectorAll('[data-edf]')) b.onclick = async () => {
    const f = b.dataset.edf, long = LONG.includes(f), v = Array.isArray(d[f]) ? d[f].join('\n') : d[f] || '';
    if (f === 'license') return editLicence(d);
    const yes = await ask({title: 'Edit the ' + (f === 'cite' ? 'citation' : f === 'doi' ? 'DOI' : f), yes: 'Save', html: `<p class="note">${esc(FIELD_HELP[f] || '')}</p>
      ${long ? `<textarea id="ef_v" rows="6" style="width:100%">${esc(v)}</textarea>` : `<input type="text" id="ef_v" style="width:100%" value="${esc(v)}">`}`});
    if (!yes) return;
    const nv = $('#ef_v') ? $('#ef_v').value : v;
    if (nv !== v) edited(d.id, () => post('api/admin/dataset', {d: d.id, field: f, value: nv}));
  };
  for (const s of document.querySelectorAll('[data-choose]')) s.onchange = () => edited(d.id, () => post('api/admin/dataset', {d: d.id, field: s.dataset.choose, value: s.value}));
  for (const p of document.querySelectorAll('[data-table]')) {
    const t = p.dataset.table;
    // a key that holds a text keeps a text ("0042" stays "0042"); a number or yes / no is read again from what is typed
    for (const i of p.querySelectorAll('[data-tk]')) i.onchange = () => edited(d.id, () => post('api/admin/dataset/table',
      {d: d.id, table: t, key: i.dataset.tk, value: i.dataset.tt === 'string' ? i.value.trim() : typed(i.value)}));
    // a key offered and not set yet: set when it is filled (a number for a key of numbers, else the text)
    for (const i of p.querySelectorAll('[data-tsk]')) i.onchange = () => {
      const v = i.value.trim();
      if (!v) return;
      if (i.dataset.tkind === 'number' && typeof typed(v) !== 'number') { notify('warn', `${i.dataset.tsk}: a number`); return; }
      edited(d.id, () => post('api/admin/dataset/table', {d: d.id, table: t, key: i.dataset.tsk, value: i.dataset.tkind === 'number' ? typed(v) : v}));
    };
    for (const b of p.querySelectorAll('[data-tdel]')) b.onclick = () => edited(d.id, () => post('api/admin/dataset/table', {d: d.id, table: t, key: b.dataset.tdel, value: null}));
    const add = p.querySelector('[data-tadd]');
    if (add) add.onclick = () => {
      const k = p.querySelector('[data-tnk]').value.trim(), v = p.querySelector('[data-tnv]').value;
      if (!k) { notify('warn', 'A name first (lower-case letters, digits, _)'); return; }
      edited(d.id, () => post('api/admin/dataset/table', {d: d.id, table: t, key: k, value: typed(v)}));
    };
  }
}

const TABLES_PREVIEW = {on: false};   // the panels of the instrument as a visitor sees them (the team, on a dataset page)
async function datasetView(id) {
  const d = await api('api/dataset?id=' + encodeURIComponent(id));
  const ED = can('describe') && !!d.choices;   // the team edits here (the server sent what it may choose)
  const R = need('describe');
  if (d.id !== id) history.replaceState(null, '', '/d/' + d.id);   // a former id: the address it has now
  crumbs([['Datasets', '/'], [d.title]]);
  const vs = d.versions || [], addr = location.origin + '/d/' + d.id;
  const frames = d.sessions.reduce((a, s) => a + s.frames, 0), secs = d.sessions.reduce((a, s) => a + (s.fps ? s.frames / s.fps : 0), 0);
  const vnow = d.version_now ? `version ${d.version_now}${d.version_now !== vs.length ? ' (an older one)' : ''}`
    : vs.length ? `changed since version ${vs.length}: not a declared version` : 'no version declared yet';
  const doi = d.doi ? `<a href="https://doi.org/${esc(encodeURI(d.doi))}" rel="noopener">${esc(d.doi)}</a>` : '<span class="muted">none yet</span>';
  const TE = ED && !TABLES_PREVIEW.on;   // the tables in their fields, or as a visitor sees them (the button of the section)
  const unitless = (k, x) => x && x.unit ? k.replace(/_(ms|um|px|deg|db|mm|m|bits)$/, '') : k;   // exposure_ms: "exposure" and its unit beside
  const keyOf = (t, k) => ((d.table_keys || {})[t] || []).find(x => x.key === k);
  const panel = (ic, title, o, t) => TE ? `<div class="panel rolep r-${R}" data-table="${t}"><h3>${icon(ic)}${esc(title)} ${roleBadge(R)}</h3>
      <div class="tedit">${Object.entries(o || {}).map(([k, v]) => `<label class="tline"><span class="mono">${esc(unitless(k, keyOf(t, k)).replace(/_/g, ' '))}${keyOf(t, k) && keyOf(t, k).unit ? ` <span class="muted">${esc(keyOf(t, k).unit)}</span>` : ''}</span>
        <input type="text" data-tk="${esc(k)}" data-tt="${typeof v}" value="${esc(typeof v === 'object' && v !== null ? JSON.stringify(v) : v)}"${typeof v === 'object' && v !== null ? ' disabled title="A list or a table: edit the file by hand"' : ''} aria-label="${esc(k)}">
        <button class="btn hicon small" type="button" data-tdel="${esc(k)}" title="Remove ${esc(k)}" aria-label="Remove ${esc(k)}">${icon('trash-2', 'sm')}</button></label>`).join('')
        }
      ${((d.table_keys || {})[t] || []).filter(x => !(o && x.key in o)).map(x => `<label class="tline tsug" title="${esc(x.what)}${x.unit ? ' (' + esc(x.unit) + ')' : ''}"><span class="mono">${esc(unitless(x.key, x).replace(/_/g, ' '))}${x.unit ? ` <span class="muted">${esc(x.unit)}</span>` : ''}</span>
        <input type="text" inputmode="${x.kind === 'number' ? 'decimal' : 'text'}" data-tsk="${esc(x.key)}" data-tkind="${esc(x.kind)}" placeholder="${esc(x.example)}" aria-label="${esc(x.what)}"></label>`).join('')}
      ${!Object.keys(o || {}).length && !((d.table_keys || {})[t] || []).length ? '<p class="note">Nothing yet.</p>' : ''}
      <div class="tline tadd"><input type="text" class="mono" data-tnk placeholder="new_key" aria-label="Name of a new key" maxlength="40"><input type="text" data-tnv placeholder="value (text, number, true / false)" aria-label="Its value" maxlength="200">
        <button class="btn small" type="button" data-tadd>${icon('plus', 'sm')}Add</button></div></div></div>`
    : o && Object.keys(o).length ? `<div class="panel"><h3>${icon(ic)}${esc(title)}</h3><dl class="facts">${facts(o)}</dl></div>` : '';
  const about = (ic, kind, o, f) => TE ? `<div class="panel rolep r-${R}"><h3>${icon(ic)}${kind}${o ? `: ${kind === 'Campaign' ? `<a href="/c/${esc(o.id)}">${esc(o.title)}</a>` : `<a href="/e/${esc(o.id)}">${esc(o.title)}</a>`}` : ''} ${roleBadge(R)}</h3>
      <label class="wide choose">${kind} of this dataset <select data-choose="${f}"><option value="">none</option>${Object.entries(d.choices[f === 'event' ? 'events' : 'campaigns']).map(([i, t]) => opt(i, t + ' · ' + i, i === d[f])).join('')}</select></label>
      ${o && o.summary ? `<p class="lead">${esc(o.summary)}</p>` : ''}${o ? `<dl class="facts">${facts(Object.fromEntries(Object.entries(o).filter(([k]) => !['id', 'title', 'summary'].includes(k))))}</dl>` : ''}</div>`
    : o ? `<div class="panel"><h3>${icon(ic)}${kind}: ${kind === 'Campaign' ? `<a href="/c/${esc(o.id)}">${esc(o.title)}</a>` : esc(o.title)}</h3>${o.summary ? `<p class="lead">${esc(o.summary)}</p>` : ''}
    <dl class="facts">${facts(Object.fromEntries(Object.entries(o).filter(([k]) => !['id', 'title', 'summary'].includes(k))))}</dl></div>` : '';
  const cite = citation(d), first = d.sessions[0], T = d.thumbnail;
  const wget = `wget -x -nH --cut-dirs=1 -c -i "${location.origin}/api/manifest?d=${d.id}"`;   // puts every file in <dataset>/<session>/
  // the same with curl, which Windows 10 and 11 have (curl.exe: in PowerShell 5, "curl" is another command), as macOS and Linux
  const curlCmd = exe => `${exe} -s "${location.origin}/api/manifest?d=${d.id}&fmt=curl" | ${exe} -K -`;
  const DL = [['wget', 'Linux, macOS (wget installed)', wget], ['curl', 'macOS, Linux', curlCmd('curl')], ['windows', 'Windows 10 and 11 (PowerShell or the command prompt)', curlCmd('curl.exe')]];
  const dlTool = DL.find(t => t[0] === localStorage.getItem('catalog_dltool')) || (/Windows/.test(navigator.userAgent) ? DL[2] : DL[0]);
  // an admin declares the next version here: what is served now, frozen to be cited (admin.declare_version)
  const RV = need('version'), nextV = vs.length + 1;
  const verPanel = !can('version') ? '' : `<h2>${icon('history', 'sm')}Declare a version ${roleBadge(RV)}</h2><div class="panel rolep r-${RV}">`
    + (d.version_now ? `<p class="note">The recordings served are version ${d.version_now}: nothing to declare. When they change (a session added,
          removed or changed), the next version can be declared here.</p>`
      : !d.fingerprint ? `<p class="note">The fingerprints of its sessions are not all known yet: <span class="mono">catalog.py fingerprint</span>,
          then <span class="mono">catalog.py index</span>.</p>`
      : `<p class="note">${vs.length ? `The recordings changed since version ${vs.length}.` : 'No version declared yet.'} Declaring version ${nextV}
          freezes what is served now, to be cited: the fingerprint of each of its ${plural(d.sessions.length, 'session')}, dated today. It is written in
          <span class="mono">datasets/${esc(d.id)}.toml</span> and stays there for good.</p>
        <div class="actions"><button class="btn primary" type="button" id="v_declare">${icon('history')}Declare version ${nextV}</button></div>`) + '</div>';
  const thumbPanel = !can('describe') ? '' : !d.viewer ? `<h2>${icon('image', 'sm')}Thumbnail ${roleBadge(R)}</h2><div class="panel rolep r-${R}">
      <p class="note">The summary image the reader gives (${esc(d.reader.name)}): for RMS, the maxpixel image of the block with the most meteors. The viewer does not read this format, so it is not chosen there.</p></div>`
    : `<h2>${icon('image', 'sm')}Thumbnail ${roleBadge(R)}</h2><div class="panel rolep r-${R}">
      <p class="note">${T ? `Chosen on ${esc((T.utc || '').slice(0, 10))}: session ${esc(T.session)}, frames ${T.first + 1} to ${T.last + 1}, ${esc(T.mode)}${T.crop ? ', cropped' : ''}.`
        : CAT.composites ? 'The default one: the first meteor labelled in the ground truth with its whole trail, else the middle frame of the first session.'
        : 'The middle frame of the first session: composite images need numpy on the server.'}</p>
      <div class="actions">${first ? `<a class="btn" href="/d/${esc(d.id)}/${esc(T ? T.session : first.id)}${T ? '?g=' + T.first : ''}">${icon('image')}Choose it in the viewer</a>` : ''}
        ${T ? `<button class="btn" type="button" id="t_reset">${icon('rotate-ccw')}Back to the default</button>` : ''}</div></div>`;
  view().innerHTML = `<section class="dhead"><div>
      <span class="kicker">${icon('database', 'sm')}Dataset</span><h1 class="title">${esc(d.title)}${ED ? pencil('title', 'Edit the title') : ''}</h1>
      ${d.summary ? `<p class="lead">${esc(d.summary)}${ED ? pencil('summary', 'Edit the summary') : ''}</p>` : ED ? `<p class="lead muted">No summary yet ${pencil('summary', 'Write a summary')}</p>` : ''}
      <div class="chips">${d.event_info ? `<a class="chip link ev" href="/e/${esc(d.event)}" title="The page of the event">${icon('sparkles', 'sm')}${esc(d.event_info.title)}</a>` : ''}${d.campaign_info ? `<a class="chip link" href="/c/${esc(d.campaign)}" title="The page of the campaign">${icon('map-pin', 'sm')}${esc(d.campaign_info.title)}</a>` : ''}
        ${chip(d.platform, '', platformIcon(d.platform))}${chip(d.license || 'licence not stated', '', 'file-text')}${verChip(d, vs.length)}</div>
      <div class="actions">${first && d.viewer ? `<a class="btn primary" href="/d/${esc(d.id)}/${esc(first.id)}">${icon('play')}Open the viewer</a>` : ''}
        <button class="btn" type="button" data-copy="${esc(addr)}">${icon('link')}Copy the address</button>
        <button class="btn" type="button" data-copy="${esc(cite)}">${icon('file-text')}Copy the citation</button>
        ${d.doi ? `<a class="btn" href="https://doi.org/${esc(encodeURI(d.doi))}" rel="noopener">${icon('external-link')}DOI</a>` : ''}</div>
    </div>${thumb(d)}</section>
    <div class="grid kpis">${tile('Sessions', num(d.sessions.length))}${tile('Recorded', dur(secs))}${tile('Frames', num(frames))}
      ${tile('Size', size(d.sessions.reduce((a, s) => a + s.bytes, 0)))}${tile('Labelled objects', num(d.sessions.reduce((a, s) => a + s.labels, 0)))}
      ${tile('Version', d.version_now ? 'v' + d.version_now : '—', d.version_now ? 'served now' : vs.length ? 'changed since v' + vs.length : 'none declared')}</div>
    <div class="two"><div>
      <h2>${icon('film', 'sm')}Sessions</h2><div class="scroll"><table class="data"><thead><tr><th>session</th><th class="opt">start</th><th class="num">duration</th>
        <th class="num">frames</th><th class="opt">image</th><th class="num opt">size</th><th class="num">labelled</th></tr></thead><tbody>
      ${d.sessions.map(s => `<tr><td>${d.viewer ? `<a class="open" href="/d/${esc(d.id)}/${esc(s.id)}">${icon('circle-play', 'sm')}${esc(s.title || s.id)}</a>` : esc(s.title || s.id)}</td>
        <td class="mono opt">${utc(s.start_utc)}</td><td class="num">${dur(s.end_utc - s.start_utc)}</td><td class="mono num">${num(s.frames)}</td>
        <td class="mono opt">${s.width}×${s.height} ${esc(s.pixel_format)} · ${s.fps} fps</td><td class="mono num opt">${size(s.bytes)}</td><td class="mono num">${num(s.labels)}</td></tr>`).join('')}
      </tbody></table></div>
      ${d.viewer ? '' : `<p class="note">${icon('info', 'sm')}The viewer reads the recordings of MeteorLink; these are ${esc(d.reader.description)}: their files are here to
        download, and <span class="mono">formats.open_session</span> reads them (below).</p>`}
      ${vs.length ? `<h2>${icon('history', 'sm')}Versions</h2><div class="scroll"><table class="data"><thead><tr><th>version</th><th>date</th><th>what changed</th>
        <th class="num opt">sessions</th><th class="opt">fingerprint</th></tr></thead><tbody>
      ${vs.slice().reverse().map(v => `<tr><td><a class="open" href="/d/${esc(d.id)}/v${v.version}">v${v.version}</a> ${v.current ? chip('served now', 'ok') : ''}</td>
        <td class="mono">${esc(v.date)}</td><td>${esc(v.note)}</td><td class="num opt">${v.sessions.length}</td><td class="opt">${fpLink(v.fingerprint)}</td></tr>`).join('')}</tbody></table></div>` : ''}
      ${verPanel}
    </div><div>
      <h2>${icon('file-text', 'sm')}How to cite</h2><div class="panel">
        <p class="cite">${esc(cite)}</p><div class="citebar">${copyBtn(cite, 'Copy the citation')}<span class="note">${d.cite ? 'as written by the owner of the dataset' : 'made from the description of the dataset'}</span>${ED ? pencil('cite', 'Write the citation') : ''}</div>
        <h2>Identifiers</h2><dl class="ids">
          <dt>${icon('link', 'sm')}address</dt><dd class="mono"><a href="/d/${esc(d.id)}">${esc(addr)}</a></dd><dd>${copyBtn(addr)}</dd>
          ${(d.former_ids || []).length ? `<dt>${icon('history', 'sm')}formerly</dt><dd class="mono wrap" style="grid-column: span 2">${esc(d.former_ids.join(', '))}</dd>` : ''}
          <dt>${icon('shield-check', 'sm')}fingerprint</dt><dd>${fpLink(d.fingerprint)} <span class="muted">· ${esc(vnow)}</span></dd><dd>${d.fingerprint ? copyBtn(d.fingerprint) : ''}</dd>
          <dt>${icon('external-link', 'sm')}DOI</dt><dd>${doi}</dd><dd>${d.doi ? copyBtn(d.doi) : ''}${ED ? pencil('doi', 'Edit the DOI') : ''}</dd>
          <dt>${icon('file-text', 'sm')}licence</dt><dd class="wrap">${licenceText(d.license)}</dd><dd>${ED ? pencil('license', 'Edit the licence') : ''}</dd>
          ${(d.owners || []).length || ED ? `<dt>${icon('user', 'sm')}${(d.owners || []).length > 1 ? 'owners' : 'owner'}</dt><dd class="wrap">${esc((d.owners || []).join(', ') || '—')}</dd><dd>${ED ? pencil('owners', 'Edit the owners') : ''}</dd>` : ''}
        </dl></div>
      <h2>${icon('download', 'sm')}Download</h2><div class="panel">
        <p class="note">${esc(size(d.sessions.reduce((a, s) => a + s.bytes, 0)))} in ${plural(d.sessions.reduce((a, s) => a + s.files, 0), 'file')}: too heavy for one
          archive.${d.extract ? ' An extract of frames (an object, a range) is in the <b>Download</b> menu of the viewer;' : d.viewer ? ' A video of a range is in the <b>Download</b> menu of the viewer;' : ''} The files themselves, one by one, with a
          download tool that resumes where it stopped:</p>
        <div class="seg dltools" role="group" aria-label="Your system">${DL.map(([k, what]) => `<button type="button" data-dlt="${k}" title="${esc(what)}" aria-pressed="${k === dlTool[0]}">${k === 'windows' ? 'Windows' : k}</button>`).join('')}</div>
        <div class="codebox"><pre class="code" id="dl_cmd">${esc(dlTool[2])}</pre>${copyBtn(dlTool[2], 'Copy the command')}</div>
        <p class="note" id="dl_for">${esc(dlTool[1])}</p>
        <p class="note">This command is all you need: it asks the site for the <b>manifest</b>, the list of the addresses of every file, then fetches
          them into <span class="mono">${esc(d.id)}/&lt;session&gt;/</span>; run it again to resume. Without wget, curl does the same: it is part of
          Windows 10 and 11 (<span class="mono">curl.exe</span>), macOS and Linux. The manifest itself is for other tools (a download
          manager, a script): one address per line, or JSON with the size of each file.</p>
        <div class="actions"><a class="btn small" href="/api/manifest?d=${esc(d.id)}" download>${icon('file-text', 'sm')}Manifest</a>
          <a class="btn small" href="/api/manifest?d=${esc(d.id)}&amp;fmt=json" download>${icon('file-text', 'sm')}Manifest (JSON)</a></div>
        <p class="note quota" id="q_dl"></p></div>${thumbPanel}
    </div></div>
    ${[panel('camera', 'Sensor', d.sensor, 'sensor'), panel('telescope', 'Optics', d.optics, 'optics'), panel('sliders-horizontal', 'Settings', d.settings, 'settings'),
       panel('map-pin', 'Position', d.position, 'position'), about('sparkles', 'Event', d.event_info, 'event'), about('map-pin', 'Campaign', d.campaign_info, 'campaign')].join('')
      .replace(/^(.+)$/s, `<h2>${icon('info', 'sm')}Instrument and context${ED ? `<button class="btn small hbtn" type="button" id="t_preview"
        title="${TE ? 'See these panels as a visitor sees them' : 'Back to their fields, to change them'}">${icon(TE ? 'eye' : 'pencil', 'sm')}${TE ? 'Preview' : 'Edit'}</button>` : ''}</h2><div class="panels">$1</div>`)}
    <h2>${icon('terminal', 'sm')}Reading the files</h2>
    <p class="lead">Format <b class="mono">${esc(d.reader.name)}</b>: ${esc(d.reader.description)}. With the MeteorLink Python package:</p>
    <div class="codebox"><pre class="code">${esc(d.reader.example)}</pre>${copyBtn(d.reader.example, 'Copy the code')}</div>`;
  if (ED) { editWire(d); chrome(); }
  for (const b of document.querySelectorAll('[data-dlt]')) b.onclick = () => {   // the command for the system of the visitor (kept)
    const t = DL.find(x => x[0] === b.dataset.dlt);
    localStorage.setItem('catalog_dltool', t[0]);
    for (const o of document.querySelectorAll('[data-dlt]')) o.setAttribute('aria-pressed', String(o === b));
    $('#dl_cmd').textContent = t[2]; $('#dl_cmd').parentElement.querySelector('[data-copy]').dataset.copy = t[2]; $('#dl_for').textContent = t[1];
  };
  if ($('#t_preview')) $('#t_preview').onclick = () => { TABLES_PREVIEW.on = !TABLES_PREVIEW.on; const y = scrollY; route.keepPops = true; Promise.resolve(route()).then(() => scrollTo(0, y)); };
  quotaNote($('#q_dl'));
  const vd = $('#v_declare');
  if (vd) vd.onclick = async () => {   // the version: its note asked, what it freezes shown, then written by the server
    chrome();
    const yes = await ask({title: `Declare version ${nextV} of ${d.title}`, yes: `Declare version ${nextV}`, html: `
      <p>The recordings served now become <b>version ${nextV}</b>, dated today (UTC): their fingerprints, below, are written in the description.
        A version cannot be taken back from the site: it is how the dataset is cited.</p>
      <label class="wide">What this version holds, or what changed <span class="muted">(shown with it)</span>
        <textarea id="v_note" rows="2" maxlength="500" placeholder="${vs.length ? 'e.g. night 14 added' : 'e.g. First release: the two nights.'}"></textarea></label>
      <div class="scroll"><table class="data"><thead><tr><th>session</th><th>fingerprint</th></tr></thead><tbody>
        ${d.sessions.map(s => `<tr><td>${esc(s.title || s.id)}</td><td class="mono">${esc(fpShort(s.fingerprint || ''))}…</td></tr>`).join('')}</tbody></table></div>
      <p class="note">Fingerprint of the dataset: <span class="mono">${esc(fpShort(d.fingerprint))}…</span></p>`});
    if (!yes) return;
    vd.disabled = true;
    try {
      const r = await post('api/admin/version', {d: d.id, note: ($('#v_note') ? $('#v_note').value : '').trim(), fingerprint: d.fingerprint});
      notify('ok', `Version ${r.version.version} is declared.`, 5000);
      route();
    } catch (e) { notify('error', 'Not declared: ' + e.message, 9000); vd.disabled = false; }
  };
  const reset = $('#t_reset');
  if (reset) reset.addEventListener('click', async () => {
    try { await post('api/thumbnail', {d: d.id, reset: true}); THUMBV = Date.now(); route(); } catch (e) { reset.title = e.message; reset.classList.add('danger'); }
  });
}

// What this address (or this account) downloaded today, and may still: under the download tools of a page.
const QUOTA = {at: 0, j: null};
// the icon of a platform (model.PLATFORMS): where the camera was
function platformIcon(p) { return {aircraft: 'plane', balloon: 'balloon', satellite: 'satellite'}[p] || 'telescope'; }
async function quota(fresh, proposing) {   // proposing: also whether the queue of the team is full (read by the server, not free)
  if (proposing) return api('api/quota?p=1').catch(() => null);
  if (fresh || !QUOTA.j || Date.now() - QUOTA.at > 30000) { QUOTA.j = await api('api/quota').catch(() => null); QUOTA.at = Date.now(); }
  return QUOTA.j;
}
function quotaText(q) {
  if (!q) return '';
  const D = q.downloads, at = 'starts again at 00:00 UTC';
  return D.limit == null ? `${q.signed ? 'Your account has' : 'This site sets'} no daily limit of downloads.`
    : `Today ${q.signed ? 'with your account' : 'from your address'}: ${size(D.used)} of ${size(D.limit)} downloaded, ${size(Math.max(0, D.limit - D.used))} left (${at}).`;
}
async function quotaNote(el, fresh) {
  if (!el) return;
  const q = await quota(fresh);
  if (!el.isConnected || !q) return;
  el.innerHTML = `${icon('gauge', 'sm')}${esc(quotaText(q))}`;
  el.classList.toggle('err', q.downloads.limit != null && q.downloads.used >= q.downloads.limit);
}

// ---- one session: the viewer of MeteorLink Campaign (viewer.js), on the session named by the address ----
async function sessionView(did, sid, g0, me) {
  const d = await api('api/dataset?id=' + encodeURIComponent(did));
  if (me !== route.seq) return;   // another page was asked meanwhile
  const s = d.sessions.find(x => x.id === sid);
  if (!s) throw new Error('not found');
  if (!d.viewer) {   // a format the viewer does not read: its sessions have no page, the dataset says what it has
    history.replaceState(null, '', '/d/' + d.id);
    return datasetView(d.id);
  }
  if (d.id !== did) history.replaceState(null, '', `/d/${d.id}/${sid}` + location.search);   // a former id: the address it has now
  crumbs([['Datasets', '/'], [d.title, '/d/' + d.id], [s.title || s.id]]);
  const i = d.sessions.indexOf(s), prev = d.sessions[i - 1], next = d.sessions[i + 1];
  const go = (x, ic, t) => x ? `<a class="btn small" href="/d/${esc(d.id)}/${esc(x.id)}" title="${t}: ${esc(x.title || x.id)}">${icon(ic, 'sm')}${esc(x.title || x.id)}</a>` : '';
  const head = `<div class="vhead"><h1 class="title">${esc(s.title || s.id)}</h1><span class="note"><a href="/d/${esc(d.id)}">${esc(d.title)}</a> · ${utc(s.start_utc)}
      · ${dur(s.end_utc - s.start_utc)} · ${s.width}×${s.height} ${esc(s.pixel_format)} · ${s.fps} fps</span>
    <span class="spacer"></span>${d.sessions.length > 1 ? `<span class="sessnav">${go(prev, 'chevron-left', 'Previous session')}${go(next, 'chevron-right', 'Next session')}</span>` : ''}
    <span class="setw"><button class="btn small" type="button" data-pop="v_dlPop" title="An extract of frames, the files of the session, its detections and labels" aria-haspopup="true" aria-expanded="false">${icon('download', 'sm')}Download</button>
      <div id="v_dlPop" class="pop dlpop" hidden></div></span></div>`;
  view().hidden = true; view().innerHTML = '';
  await viewer.open({d: d.id, s: sid, admin, can, need, roleBadge, headers: roleHeaders, post, composites: !!CAT.composites, video: CAT.video || null, proposals: !!CAT.proposals, extract: d.extract !== false, thumbnail: d.thumbnail, fps: s.fps,
                     quota, quotaText, account: myAccount(), setName: setMyName, onSaved: () => { THUMBV = Date.now(); }}, head, g0 == null ? null : Math.max(0, g0 | 0));
}

// ---- the labelled objects of every dataset: a search across the catalog (/api/objects) ----
async function objectsView() {
  crumbs([['Datasets', '/'], ['Labelled objects']]);
  const p = new URLSearchParams(location.search), f = k => p.get(k) || '';
  const opts = (o, all, v) => `<option value="">${all}</option>` + Object.values(o).map(x => `<option value="${esc(x.id)}"${x.id === v ? ' selected' : ''}>${esc(x.title)}</option>`).join('');
  view().innerHTML = `<div class="vhead"><h1 class="title">${icon('search')}Labelled objects</h1><span class="note">every object labelled by hand in the public datasets, the longest first</span></div>
    <form class="filters" id="o_form" role="search">
      <select id="o_class" aria-label="Class"><option value="">Every class</option></select>
      <label class="dur">longer than <input type="number" id="o_min" min="0" step="0.1" value="${esc(f('min'))}" aria-label="Shortest, in seconds"> s</label>
      <label class="dur">shorter than <input type="number" id="o_max" min="0" step="0.1" value="${esc(f('max'))}" aria-label="Longest, in seconds"> s</label>
      ${Object.keys(CAT.events).length ? `<select id="o_event" aria-label="Event">${opts(CAT.events, 'All events', f('event'))}</select>` : ''}
      ${Object.keys(CAT.campaigns).length ? `<select id="o_campaign" aria-label="Campaign">${opts(CAT.campaigns, 'All campaigns', f('campaign'))}</select>` : ''}
      <label class="search">${icon('search')}<input id="o_text" type="search" placeholder="Words of the note or of the dataset" value="${esc(f('text'))}" aria-label="Words"></label>
      <span class="seg" role="group" aria-label="Order"><button type="button" data-osort="duration">Longest first</button><button type="button" data-osort="time">Newest first</button></span>
      <span class="count" id="o_count"></span></form>
    <div class="scroll" id="o_list"></div>`;
  let sort = f('sort') || 'duration', seq = 0;
  const query = () => {
    const q = new URLSearchParams();
    for (const [k, id] of [['class', 'o_class'], ['min', 'o_min'], ['max', 'o_max'], ['event', 'o_event'], ['campaign', 'o_campaign'], ['text', 'o_text']]) {
      const el = $('#' + id); if (el && el.value.trim()) q.set(k, el.value.trim());
    }
    if (sort !== 'duration') q.set('sort', sort);
    return q.toString();
  };
  const run = async (first) => {
    const q = query(), my = ++seq;
    if (!first) history.replaceState(null, '', '/objects' + (q ? '?' + q : ''));   // the address of this search, to keep or to send
    for (const b of document.querySelectorAll('[data-osort]')) b.setAttribute('aria-pressed', String(b.dataset.osort === sort));
    let r;
    try { r = await api('api/objects?' + q); } catch (e) { if (my === seq && $('#o_list')) $('#o_list').innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
    if (my !== seq || !$('#o_list')) return;   // a later search, or another page, since
    if (!run.classes) run.classes = true, $('#o_class').innerHTML = '<option value="">Every class</option>' + r.classes.map(c => `<option${c === f('class') ? ' selected' : ''}>${esc(c)}</option>`).join('');
    $('#o_count').textContent = r.total > r.objects.length ? `the first ${num(r.objects.length)} of ${plural(r.total, 'object')}` : plural(r.total, 'object');
    $('#o_list').innerHTML = !r.objects.length ? `<div class="empty">${icon('search')}<b>No labelled object matches.</b><span>Try another class, or no duration.</span></div>`
      : `<table class="data list"><thead><tr><th>object</th><th>class</th><th class="num">duration</th><th>when (UTC)</th><th class="opt">dataset · session</th><th class="opt">note</th></tr></thead><tbody>
        ${r.objects.map(o => `<tr><td><a class="open" href="/d/${esc(o.dataset)}/${esc(o.session)}?g=${Math.max(0, o.g - 5)}" title="Open the viewer at this object">${icon('circle-play', 'sm')}G${esc(o.num ?? '?')}</a></td>
          <td><span class="dot" style="background:var(${Object.hasOwn(GT_VAR, o.class) ? GT_VAR[o.class] : '--c-other'})"></span> ${esc(o.class)}</td><td class="num mono">${o.s.toFixed(2)} s</td>
          <td class="mono">${utc(o.utc, true)}</td><td class="opt"><a href="/d/${esc(o.dataset)}">${esc(o.title)}</a> · ${esc(o.session_title)}</td><td class="opt wrap">${esc(o.note)}</td></tr>`).join('')}</tbody></table>`;
  };
  let t = 0;
  for (const el of document.querySelectorAll('#o_form select, #o_form input')) el.addEventListener('input', () => { clearTimeout(t); t = setTimeout(() => run(), 250); });
  for (const b of document.querySelectorAll('[data-osort]')) b.onclick = () => { sort = b.dataset.osort; run(); };
  $('#o_form').onsubmit = e => { e.preventDefault(); run(); };
  await run(true);
}
const GT_VAR = {'meteor': '--c-meteor', 'false positive': '--c-false', 'plane': '--c-plane', 'satellite': '--c-satellite', 'star': '--c-star', 'other': '--c-other'};

// ---- administration (admin.py): descriptions, requests of computation, downloads, the audit log ----
// a request as the runner (runner.py) left it: its state, how far it went, what it found or why it failed
function runState(r) {
  const tone = {waiting: 'warn', running: 'warn', done: 'ok', failed: 'err'}[r.state] || '';
  const more = r.state === 'running' ? ` <span class="mono muted">${+r.progress || 0} %</span>`
    : r.state === 'done' ? `<br><span class="muted">${num(+r.tracks || 0)} tracks · ${num(+r.meteors || 0)} meteors · ${Math.round(+r.seconds || 0)} s</span>`
    : r.state === 'failed' ? `<br><span class="muted wrap">${esc(r.error || '')}</span>` : '';
  return chip(r.state, tone) + more + runFiles(r);
}
const RUN_FILES = {'tracks.txt': 'tracks', 'run.json': 'run', 'stderr.log': 'log', 'fmdt_params.txt': 'settings'};
function runFiles(r) {   // the files of its run, fetched with the role of the page (a plain link would not carry it)
  const L = Object.keys(RUN_FILES).filter(f => r.files && f in r.files);
  return L.length ? '<br>' + L.map(f => `<a href="#" class="mono" data-run="${esc(r.id)}" data-f="${esc(f)}" title="download ${esc(f)} (${size(r.files[f])})">${RUN_FILES[f]}</a>`).join(' · ') : '';
}
async function runFile(b) {
  const r = await fetch(`/api/admin/run?id=${encodeURIComponent(b.dataset.run)}&f=${encodeURIComponent(b.dataset.f)}`, {headers: roleHeaders()});
  if (!r.ok) { b.classList.add('err'); b.title = 'not available (' + r.status + ')'; return; }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(await r.blob()); a.download = b.dataset.run + '_' + b.dataset.f;
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}
// the proposals of labels of the visitors (proposals.py): seen by the admins only; their differences with the
// published ground truth (the comparison of MeteorLink Campaign), the file for Proposal... of its Viewer, a decision
const PROP_TONE = {waiting: 'warn', accepted: 'ok', refused: 'err', unreadable: 'err'};
const DECIDED = p => p.state === 'accepted' || p.state === 'refused';   // an unreadable file counts as waiting, as the server counts it
function propSection(A) {
  const P = A.proposals || [], decided = P.filter(DECIDED).length, bad = P.filter(p => p.state === 'unreadable').length;
  const full = A.proposals_files_max && P.length >= A.proposals_files_max;
  return `<h2>${icon('upload', 'sm')}Proposals of labels ${roleBadge(need('review'))} <span class="note">${num(P.length - decided)} waiting, at most ${num(A.proposals_max)} · ${num(P.length)} kept, at most ${num(A.proposals_files_max || 0)}</span></h2>
    ${full ? `<p class="note err">The queue keeps as many files as it can: visitors cannot propose any more until decided proposals are removed.</p>` : ''}
    ${bad ? `<p class="note err">${num(bad)} file${bad === 1 ? '' : 's'} of the queue cannot be read (damaged, or written by hand): only removing ${bad === 1 ? 'it' : 'them'} is possible.</p>` : ''}
    <p class="note">Labels that visitors made in the viewer and sent, with their comment and, when they gave one, an e-mail address to thank them (never published, gone with the proposal). Nobody else sees them. Accept them where the ground truth is written: download the file and open it with <b>Proposal…</b> in the Viewer of MeteorLink Campaign (a new object accepted there keeps the name of who proposed it), then mark it here.</p>
    <div class="scroll"><table class="data"><thead><tr><th>sent (UTC)</th><th>session</th><th>by</th><th class="num">labels</th><th>state</th><th></th></tr></thead><tbody>
    ${P.map(p => `<tr><td class="mono">${esc(String(p.utc || '').slice(0, 10))}<br>${esc(String(p.utc || '').slice(11, 16))}</td>
        <td>${p.dataset ? `<a href="/d/${esc(p.dataset)}/${esc(p.session)}">${esc(p.dataset)} / ${esc(p.session)}</a>` : `<span class="mono muted">${esc(p.id)}.json</span>`}</td>
        <td class="wrap">${esc(p.name)}${p.login ? ` <span class="muted" title="sent by this account">(${esc(p.login)})</span>` : ''}${p.email ? `<br><a class="mono" href="mailto:${esc(encodeURIComponent(p.email).replace(/%40/g, '@'))}" title="to thank them: never published">${esc(p.email)}</a>` : ''}
          ${p.comment ? `<div class="pcomment">${esc(p.comment).replace(/\n/g, '<br>')}</div>` : ''}</td>
        <td class="num mono">${num(+p.count || 0)}${+p.left_out ? `<br><span class="muted" title="objects of the file that could not be read">+${num(+p.left_out)} left out</span>` : ''}</td>
        <td>${chip(String(p.state || ''), PROP_TONE[p.state] || '')}${p.decided_by ? `<br><span class="muted">${esc(p.decided_by)}</span>` : ''}</td>
        <td><div class="pact">${p.state === 'unreadable' ? '' : `<button class="btn small" type="button" data-pdiff="${esc(p.id)}">${icon('layers', 'sm')}Differences</button>
          <a class="btn small" href="/d/${esc(p.dataset)}/${esc(p.session)}?proposal=${encodeURIComponent(p.id)}" title="Its objects on the image and the timeline of the session, one after the other">${icon('play', 'sm')}In the viewer</a>
          <button class="btn small" type="button" data-pfile="${esc(p.id)}" title="the file for Proposal… of MeteorLink Campaign">${icon('download', 'sm')}File</button>
          <button class="btn small" type="button" data-pstate="${esc(p.id)}" data-v="accepted" title="Every object of the proposal accepted">${icon('circle-check', 'sm')}Accept all</button>
          <button class="btn small" type="button" data-pstate="${esc(p.id)}" data-v="refused" title="Every object of the proposal refused">${icon('x', 'sm')}Refuse all</button>`}
          <button class="btn small danger" type="button" data-premove="${esc(p.id)}" title="remove it from the queue">${icon('trash-2', 'sm')}</button></div></td></tr>
      <tr class="pdiff" data-pfor="${esc(p.id)}" hidden><td colspan="6"></td></tr>`).join('')
      || '<tr><td colspan="6" class="note">No proposal yet.</td></tr>'}</tbody></table></div>
    ${decided ? `<div class="actions"><button class="btn small" type="button" id="p_clean">${icon('trash-2', 'sm')}Remove the ${num(decided)} decided</button></div>` : ''}`;
}
function propDiff(j) {   // what the comparison of recording/proposal.py found, the objects to decide first
  if (!j.diff) return `<span class="note err">${esc(j.diff_error || 'cannot be compared now')}</span>`;
  const D = j.diff, p = j.proposal, c = D.count, at = g => `/d/${esc(p.dataset)}/${esc(p.session)}?g=${+g || 0}&proposal=${encodeURIComponent(p.id)}`;
  const rows = D.rows.filter(r => r.status !== 'same').slice(0, 200).map(r => `<li>${chip(r.status, r.status === 'new' ? 'ok' : 'warn')}
      <b>${esc(r.entry.class)}</b> <a class="mono" href="${at(r.entry.gbeg)}">frames ${num(r.entry.gbeg)}–${num(r.entry.gend)}</a>
      ${r.status === 'changed' ? `<span class="muted">${esc((r.changes || []).join(', '))}</span>` : ''}${r.entry.note ? ` <span class="muted wrap">“${esc(r.entry.note)}”</span>` : ''}
      <span class="pdec">${r.decision ? chip(r.decision, r.decision === 'accepted' ? 'ok' : 'err') : ''}
        <button class="btn small" type="button" data-pdec="${+r.index}" data-v="accepted"${r.decision === 'accepted' ? ' disabled' : ''} title="Accept this object">${icon('check', 'sm')}</button>
        <button class="btn small" type="button" data-pdec="${+r.index}" data-v="refused"${r.decision === 'refused' ? ' disabled' : ''} title="Refuse this object">${icon('x', 'sm')}</button>
        ${r.decision ? `<button class="btn small" type="button" data-pdec="${+r.index}" data-v="" title="To decide again">${icon('undo-2', 'sm')}</button>` : ''}</span></li>`).join('');
  const left = D.rows.filter(r => r.status !== 'same' && !r.decision).length;
  const skip = Object.entries(D.skipped || {}).map(([k, v]) => `${num(v)} ${esc(k)}`).join(', ');
  return `<div class="note">${num(c.new)} new · ${num(c.changed)} changed · ${num(c.same)} the same as published${D.missing.length ? ` · ${num(D.missing.length)} published label${D.missing.length === 1 ? '' : 's'} not in it` : ''}${skip ? ` · left out: ${skip}` : ''}</div>
    ${rows ? `<div class="note">${num(D.rows.filter(r => r.decision === 'accepted').length)} accepted · ${num(D.rows.filter(r => r.decision === 'refused').length)} refused · <b>${num(left)} to decide</b></div><ul class="plist">${rows}</ul>` : '<div class="note">Nothing new: every object is already published.</div>'}`;
}
function propWire() {
  for (const b of document.querySelectorAll('[data-pdiff]')) b.onclick = async () => {
    const tr = document.querySelector(`tr[data-pfor="${CSS.escape(b.dataset.pdiff)}"]`);
    if (!tr.hidden) { tr.hidden = true; return; }
    tr.hidden = false; tr.firstElementChild.innerHTML = '<span class="note">comparing…</span>';
    const show = async () => {
      const j = await api('api/admin/proposal?id=' + encodeURIComponent(b.dataset.pdiff));
      tr.firstElementChild.innerHTML = propDiff(j);
      for (const x of tr.querySelectorAll('[data-pdec]')) x.onclick = async () => {   // one object, as in a merge
        try {
          const got = await post('api/admin/proposal/decide', {id: j.proposal.id, decisions: {[x.dataset.pdec]: x.dataset.v || null},
            skip: j.diff.rows.filter(r => r.status === 'same').map(r => r.index)});
          const c = tr.previousElementSibling && tr.previousElementSibling.querySelector('.chip');   // the state of the proposal, in its row
          if (c) { c.textContent = got.proposal.state; c.className = 'chip ' + (got.proposal.state === 'accepted' ? 'ok' : got.proposal.state === 'refused' ? 'err' : 'warn'); }
          await show();
        } catch (e) { notify('error', e.message); }
      };
    };
    try { await show(); }
    catch (e) { tr.firstElementChild.innerHTML = `<span class="note err">${esc(e.message)}</span>`; }
  };
  for (const b of document.querySelectorAll('[data-pfile]')) b.onclick = async () => {   // with the role of the page: a plain link would not carry it
    const r = await fetch('/api/admin/proposal/file?id=' + encodeURIComponent(b.dataset.pfile), {headers: roleHeaders()});
    if (!r.ok) { b.classList.add('danger'); b.title = 'not available (' + r.status + ')'; return; }
    const name = ((r.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/) || [])[1] || b.dataset.pfile + '.json';
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await r.blob()); a.download = name;
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  };
  for (const b of document.querySelectorAll('[data-pstate]')) b.onclick = async () => {
    try { await post('api/admin/proposal/state', {id: b.dataset.pstate, state: b.dataset.v}); route(); } catch (e) { b.title = e.message; b.classList.add('danger'); }
  };
  for (const b of document.querySelectorAll('[data-premove]')) b.onclick = async () => {
    if (!await ask({title: 'Remove this proposal?', html: '<p>Its file goes from the queue (what was accepted in Campaign stays there). The audit log keeps that it was removed.</p>', yes: 'Remove it', danger: true})) return;
    try { await post('api/admin/proposal/remove', {ids: [b.dataset.premove]}); route(); } catch (e) { b.title = e.message; }
  };
  if ($('#p_clean')) $('#p_clean').onclick = async () => {
    const A = await api('api/admin'), ids = A.proposals.filter(DECIDED).map(p => p.id);
    if (!ids.length || !await ask({title: `Remove ${ids.length} decided proposal${ids.length === 1 ? '' : 's'}?`, html: '<p>The accepted and refused ones go from the queue; the waiting ones stay.</p>', yes: 'Remove them', danger: true})) return;
    try { await post('api/admin/proposal/remove', {ids}); route(); } catch (e) { notify('error', e.message); }
  };
}

// The administration: one tab per subject, each for the roles that may (the server checks it again). A validator: the
// datasets, the proposals, the computations; an admin also the downloads, the settings, the roles, the audit log.
const TABS = [['datasets', 'database', 'Datasets', 'describe'], ['manage', 'plus', 'Add and remove', 'datasets'], ['proposals', 'upload', 'Proposals', 'review'], ['computations', 'cpu', 'Computations', 'fmdt'],
  ['downloads', 'download', 'Downloads', 'admin'], ['settings', 'sliders-horizontal', 'Settings', 'admin'], ['roles', 'users', 'Accounts and roles', 'admin'],
  ['audit', 'history', 'Audit log', 'admin']];

async function adminView(tab) {
  crumbs([['Datasets', '/'], ['Administration']]);
  if (!admin()) {
    const A = CAT.account;
    view().innerHTML = `<div class="empty">${icon('shield-check')}<b>For the team only.</b><span>${CAT.dev_roles ? 'Choose <b>Validator</b> or <b>Admin</b> in the header (development roles).'
      : A && A.login ? `Signed in as <b>${esc(A.login)}</b>, ${esc(A.role)}: the administration is for a validator or an admin (roles.toml).`
      : `Sign in with the account of the laboratory${A && A.login_url ? ` (<a href="${esc(A.login_url)}">sign in</a>)` : ''}.`}</span>
      <a class="btn" href="/">${icon('arrow-left')}Back to the datasets</a></div>`;
    return;
  }
  const A = await api('api/admin');
  const tabs = TABS.filter(t => A.can[t[3]]), T = tabs.find(t => t[0] === tab) || tabs[0];
  if (!tab || T[0] !== tab) history.replaceState(null, '', '/admin/' + T[0] + location.search);
  crumbs([['Datasets', '/'], ['Administration', '/admin'], [T[2]]]);
  const waiting = A.requests.filter(r => r.state === 'waiting').length, pw = A.proposals.filter(p => p.state === 'waiting').length;
  const count = {proposals: pw, computations: waiting};
  view().innerHTML = `<div class="vhead"><h1 class="title">${icon('shield-check')}Administration</h1><span class="note">as ${esc(A.who)} ${roleBadge(A.role)} · every action is written in the audit log</span></div>
    <nav class="atabs" aria-label="Administration">${tabs.map(([k, ic, t, w]) => `<a href="/admin/${k}" class="atab r-${esc(need(w))}"${k === T[0] ? ' aria-current="page"' : ''}>${icon(ic, 'sm')}${t}${count[k] ? `<span class="n">${num(count[k])}</span>` : ''}</a>`).join('')}</nav>
    <div id="a_tab"></div>`;
  const box = $('#a_tab');
  chrome();   // the dialog and the toasts of the shared page (app/base/core.js)
  ({datasets: aDatasets, manage: aManage, proposals: aProposals, computations: aComputations, downloads: aDownloads, settings: aSettings, roles: aRoles, audit: aAudit})[T[0]](box, A);
}

const opt = (v, t, sel) => `<option value="${esc(v)}"${sel ? ' selected' : ''}>${esc(t)}</option>`;

// the datasets: chosen on the timeline (as on the home page) or in the list, their text edited here; the rest of
// their description (sensor, event, campaign, thumbnail) on their own page, where the team edits it in place
function aDatasets(box, A) {
  const q = new URLSearchParams(location.search), cur = A.datasets.find(d => d.id === q.get('d')) || A.datasets[0];
  box.innerHTML = `<section class="tlh panel" id="a_tl" aria-label="Timeline: choose a dataset"></section>
    <div class="two"><div><div class="panel adminform rolep r-${need('describe')}"><h3>${icon('file-text')}Description of a dataset ${roleBadge(need('describe'))}</h3>
      <label class="wide">Dataset <select id="a_ds">${A.datasets.map(d => opt(d.id, d.title + ' · ' + d.id, d === cur)).join('')}</select></label>
      <div id="a_fields"></div>
      <p class="note">Written in <span class="mono">datasets/&lt;id&gt;.toml</span>, the rest of the file as it was (comments too).</p></div></div>
    <div><div class="panel"><h3>${icon('pencil')}On its own page</h3><p class="note">The sensor, the optics, the settings, the position, the event, the campaign and the thumbnail
      are edited where a visitor sees them: on the page of the dataset, in the colour of your role.</p>
      <div class="actions"><a class="btn primary" id="a_open" href="/d/${esc(cur ? cur.id : '')}">${icon('database')}Open its page</a></div></div></div></div>`;
  const tl = overview($('#a_tl'), CAT, {title: 'Choose a dataset', href: d => '/admin/datasets?d=' + encodeURIComponent(d.id), hint: 'edit its description here'});
  const show = () => {
    const d = A.datasets.find(x => x.id === $('#a_ds').value);
    if (!d) return;
    $('#a_open').href = '/d/' + d.id;
    if (tl) tl.dim(x => x.id === d.id);   // the one chosen stands out
    $('#a_fields').innerHTML = Object.entries(A.fields).map(([k, f]) => k === 'license' ? `<div class="afield"><span class="wide">${esc(k)}${f.required ? ' *' : ''}
        <span class="licnow" data-licnow>${licenceText(d.license)}</span></span><span class="note">${esc(f.help)}</span>
        <button class="btn small" type="button" data-lic>${icon('list', 'sm')}Choose…</button><span class="note" data-said="license"></span></div>`
      : `<div class="afield"><label class="wide">${esc(k)}${f.required ? ' *' : ''}
        ${LONG.includes(k) ? `<textarea data-field="${k}" maxlength="${f.max}" rows="3">${esc(Array.isArray(d[k]) ? d[k].join('\n') : d[k])}</textarea>` : `<input type="text" data-field="${k}" maxlength="${f.max}" value="${esc(d[k])}">`}</label>
        <span class="note">${esc(f.help)}</span><button class="btn small" type="button" data-save="${k}">${icon('check', 'sm')}Save</button><span class="note" data-said="${k}"></span></div>`).join('');
    const save = async (b, k, v) => {
      const said = document.querySelector(`[data-said="${k}"]`);
      b.classList.add('busy');
      try {
        const r = await post('api/admin/dataset', {d: d.id, field: k, value: v});
        d[k] = r.after || ''; said.textContent = r.before === r.after ? 'unchanged' : 'saved'; said.classList.remove('err');
        CAT = await api('api/catalog');   // the list and the pages show the new text (the role stays: CAT is never empty)
      } catch (e) { said.textContent = e.message; said.classList.add('err'); } finally { b.classList.remove('busy'); }
    };
    for (const b of document.querySelectorAll('[data-save]')) b.onclick = () => save(b, b.dataset.save, document.querySelector(`[data-field="${b.dataset.save}"]`).value);
    const lb = document.querySelector('[data-lic]');   // the licence: the same box as on the page of the dataset
    if (lb) lb.onclick = async () => {
      const nv = await chooseLicence(d.license);
      if (nv === null) return;
      await save(lb, 'license', nv);
      document.querySelector('[data-licnow]').innerHTML = licenceText(d.license);
    };
  };
  $('#a_ds').onchange = () => { history.replaceState(null, '', '/admin/datasets?d=' + encodeURIComponent($('#a_ds').value)); show(); };
  show();
}

// Add a dataset from the recordings of the data folders, remove one, put back one that was removed (manage.py). The
// recordings are never touched. What is chosen is kept while one walks through the folders of one data root.
function aManage(box, A) {
  const N = {root: '', here: null, chosen: new Map(), id: false};   // chosen: path from the root -> {id, title}
  box.innerHTML = `<div class="two"><div><div class="panel adminform rolep r-${need('datasets')}"><h3>${icon('plus')}Add a dataset ${roleBadge(need('datasets'))}</h3>
      <p class="note">One camera, one format, one licence. Tick its recordings in the data folders: the site reads them where they are and never writes in them.</p>
      <label class="wide">Data folder <select id="n_root"></select></label>
      <div class="dlrow"><button class="btn small" type="button" id="n_up">${icon('arrow-left', 'sm')}Up</button><span class="mono" id="n_at"></span></div>
      <div class="fold" id="n_fold" aria-label="Folders"></div><p class="err" id="n_foldErr" role="alert"></p>
      <div class="adminform" id="n_sess"></div>
      <label class="wide">Title *<input type="text" id="n_title" maxlength="200"></label>
      <label class="wide">Its address on the site *<input type="text" id="n_id" class="mono" maxlength="64" placeholder="lower-case letters, digits and -"></label>
      <p class="note">Publications cite <span class="mono">${esc(location.origin)}/d/<b id="n_idv">…</b></span>: choose it short, it does not change.</p>
      <label class="wide">Who sees it *<select id="n_vis"><option value="">Choose…</option><option value="public">Everyone</option><option value="groups">The members of some groups only</option></select></label>
      <label class="wide" id="n_grpL" hidden>Groups, one a line<textarea id="n_grp" rows="2" class="mono"></textarea></label>
      <div class="actions"><button class="btn primary" type="button" id="n_add">${icon('check', 'sm')}Add the dataset</button></div>
      <p class="note">The licence, the sensor, the position and the rest are completed on its page.</p><p class="err" id="n_err" role="alert"></p></div></div>
    <div><div class="panel adminform rolep r-${need('datasets')}"><h3>${icon('trash-2')}Remove a dataset ${roleBadge(need('datasets'))}</h3>
      <p class="note">It leaves the site at once. Its recordings stay on the disk, and its description is kept: it can be put back.</p>
      <label class="wide">Dataset <select id="x_ds">${A.datasets.map(d => opt(d.id, d.title + ' · ' + d.id)).join('')}</select></label>
      <div class="actions"><button class="btn danger" type="button" id="x_go"${A.datasets.length ? '' : ' disabled'}>${icon('trash-2', 'sm')}Remove…</button></div></div>
      <div class="panel"><h3>${icon('history')}Removed datasets</h3>${(A.removed || []).length ? `<div class="scroll"><table class="data"><tbody>${A.removed.map(r => `<tr><td class="wrap">${esc(r.title)}<br><span class="mono muted">${esc(r.id)}</span></td>
        <td class="mono">${esc(r.utc.slice(0, 16).replace('T', ' '))}</td><td><button class="btn small" type="button" data-back="${esc(r.name)}">${icon('rotate-ccw', 'sm')}Put back</button></td></tr>`).join('')}</tbody></table></div>`
        : '<p class="note">None.</p>'}</div></div></div>`;
  const slug = t => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 64);
  const sessId = p => { let i = slug(p.split('/').slice(-2).join('-')) || 'recording'; if (/^v\d+$/.test(i)) i = 's-' + i; return i; };
  const tick = e => e.dataset ? `<span class="note">${icon('database', 'sm')} in <a href="/d/${esc(e.dataset)}">${esc(e.dataset)}</a></span>`
    : `<label><input type="checkbox" data-rec="${esc(e.path)}"${N.chosen.has(e.path) ? ' checked' : ''}> ${esc(e.name)} <span class="note">${esc(e.format)}</span></label>`;
  const sessions = () => {
    $('#n_sess').innerHTML = N.chosen.size ? `<b>${plural(N.chosen.size, 'recording')} chosen</b><span class="note">Each is a session: its id is in its address, its title is optional.</span>`
      + [...N.chosen].map(([p, s]) => `<div class="sessrow" data-sess="${esc(p)}"><input type="text" class="mono" data-k="id" maxlength="64" value="${esc(s.id)}" aria-label="Id of ${esc(p)}">
        <input type="text" data-k="title" maxlength="200" value="${esc(s.title)}" placeholder="${esc(p)}" aria-label="Title of ${esc(p)}"><button class="btn hicon small" type="button" data-un title="Leave out">${icon('x', 'sm')}</button></div>`).join('') : '';
  };
  const folders = async path => {
    $('#n_foldErr').textContent = '';
    try {
      const F = await api('api/admin/folders?root=' + encodeURIComponent(N.root) + '&path=' + encodeURIComponent(path));
      if (!N.root) {
        $('#n_root').innerHTML = F.roots.map(r => `<option value="${esc(r.path)}"${r.there ? '' : ' disabled'}>${esc(r.path)}${r.there ? '' : ' (not there now)'}</option>`).join('');
        N.root = (F.roots.find(r => r.there) || {}).path || '';
        if (N.root) return folders('');
        $('#n_foldErr').textContent = 'None of the data folders is there: is a disk not mounted?';
        return;
      }
      N.here = F;
      $('#n_at').textContent = F.path || '/';
      $('#n_up').disabled = !F.path;
      $('#n_fold').innerHTML = (F.itself.format ? `<div>${tick(Object.assign({}, F.itself, {name: 'this folder'}))}</div>` : '') + F.folders.map(e => e.format ? `<div>${tick(e)}</div>`
        : `<div><button class="btn small" type="button" data-cd="${esc(e.path)}"${e.folders ? '' : ' disabled'}>${icon('folder', 'sm')}${esc(e.name)}</button>${e.below.map(tick).join('')}</div>`).join('')
        + (F.more ? `<div class="note">${num(F.more)} more folders are not shown.</div>` : '') || '<div class="note">No folder here.</div>';
    } catch (e) { $('#n_foldErr').textContent = e.message; }
  };
  $('#n_root').onchange = () => { N.root = $('#n_root').value; N.chosen.clear(); sessions(); folders(''); };
  $('#n_up').onclick = () => folders(N.here.path.split('/').slice(0, -1).join('/'));
  $('#n_fold').onclick = e => { const b = e.target.closest('[data-cd]'); if (b) folders(b.dataset.cd); };
  $('#n_fold').onchange = e => {
    const p = e.target.dataset.rec;
    if (p === undefined) return;
    if (e.target.checked) N.chosen.set(p, {id: sessId(p), title: ''}); else N.chosen.delete(p);
    sessions();
  };
  $('#n_sess').oninput = e => { N.chosen.get(e.target.closest('[data-sess]').dataset.sess)[e.target.dataset.k] = e.target.value; };
  $('#n_sess').onclick = e => {
    if (!e.target.closest('[data-un]')) return;
    const p = e.target.closest('[data-sess]').dataset.sess;
    N.chosen.delete(p); sessions();
    for (const c of $('#n_fold').querySelectorAll('[data-rec]')) if (c.dataset.rec === p) c.checked = false;
  };
  const idv = () => { $('#n_idv').textContent = $('#n_id').value || '…'; };
  $('#n_title').oninput = () => { if (!N.id) { $('#n_id').value = slug($('#n_title').value); idv(); } };   // proposed until one is typed
  $('#n_id').oninput = () => { N.id = !!$('#n_id').value; idv(); };
  $('#n_vis').onchange = () => { $('#n_grpL').hidden = $('#n_vis').value !== 'groups'; };
  const refresh = async () => { CAT = await api('api/catalog'); };
  $('#n_add').onclick = async () => {
    const b = $('#n_add'), v = $('#n_vis').value;
    $('#n_err').textContent = '';
    if (!v) { $('#n_err').textContent = 'Choose who sees it.'; return; }
    b.disabled = true; b.classList.add('busy');
    try {
      const r = await post('api/admin/dataset/add', {id: $('#n_id').value.trim(), title: $('#n_title').value, root: N.root,
        visibility: v === 'public' ? v : $('#n_grp').value.split('\n').map(x => x.trim()).filter(Boolean), sessions: [...N.chosen].map(([path, s]) => ({path, id: s.id.trim(), title: s.title.trim()}))});
      await refresh();
      notify('ok', 'The dataset is on the site', 3000);
      history.pushState(null, '', '/d/' + r.id); route();
    } catch (e) { $('#n_err').textContent = e.message; } finally { b.disabled = false; b.classList.remove('busy'); }
  };
  $('#x_go').onclick = async () => {
    const d = A.datasets.find(x => x.id === $('#x_ds').value), pub = CAT.datasets.find(x => x.id === d.id) || {};
    const yes = ask({title: 'Remove ' + d.id + ' from the site?', yes: 'Remove', danger: true, html: `<p><b>${esc(d.title)}</b>, ${plural(d.sessions.length, 'session')}.</p>
      <p>Its address <span class="mono">/d/${esc(d.id)}</span> will answer “does not exist”.${pub.doi || pub.version_now ? ' <b>It has a DOI or a declared version: publications may cite this address.</b>' : ''} The recordings stay on the disk.</p>
      <label class="wide">Write its id to confirm <input type="text" id="x_id" class="mono" autocomplete="off"></label>`});
    $('#askYes').disabled = true;
    $('#x_id').oninput = () => { $('#askYes').disabled = $('#x_id').value.trim() !== d.id; };
    $('#x_id').focus();
    if (!await yes) return;
    try { await post('api/admin/dataset/remove', {d: d.id, confirm: d.id}); await refresh(); notify('ok', d.id + ' is removed from the site', 3000); route(); }
    catch (e) { notify('error', 'Not removed: ' + e.message, 6000); }
  };
  for (const b of box.querySelectorAll('[data-back]')) b.onclick = async () => {
    b.disabled = true;
    try { await post('api/admin/dataset/restore', {name: b.dataset.back}); await refresh(); notify('ok', 'The dataset is back on the site', 3000); route(); }
    catch (e) { b.disabled = false; notify('error', 'Not put back: ' + e.message, 6000); }
  };
  folders('');
}

function aProposals(box, A) {
  box.innerHTML = propSection(A);
  propWire();
}

function aComputations(box, A) {
  const dsel = id => A.datasets.map(d => opt(d.id, d.title + ' · ' + d.id, d.id === id)).join('');
  box.innerHTML = `<div class="two"><div>
      <div class="panel adminform rolep r-${need('fmdt')}"><h3>${icon('cpu')}Ask FMDT again ${roleBadge(need('fmdt'))}</h3>
        <p class="note">The site never runs a command: the request waits in a queue, and a separate runner takes them one at a time
          (<span class="mono">catalog.py run-requests</span>). The same form is in the viewer of a session (<b>FMDT</b> panel), where everyone sees FMDT run.</p>
        <div class="dlrow"><label>Dataset <select id="r_ds">${dsel()}</select></label><label>Session <select id="r_ss"></select></label>
          <a class="btn small" id="r_open" href="#">${icon('play', 'sm')}Open its viewer</a></div>
        <div class="fmdtp" id="r_form"></div></div>
    </div><div>
      <h2>${icon('list', 'sm')}Queue of requests <span class="note">${num(A.requests.filter(r => r.state === 'waiting').length)} waiting, at most ${num(A.queue_max)}</span></h2>
      <div class="scroll"><table class="data"><thead><tr><th>request</th><th>session</th><th>FMDT</th><th>state</th><th></th></tr></thead><tbody>
        ${A.requests.map(r => `<tr><td class="mono" title="${esc(r.note || '')}">${esc(String(r.utc || '').slice(0, 16).replace('T', ' '))}${r.who ? `<br><span class="muted">${esc(r.who)}</span>` : ''}${r.note ? `<br><span class="muted">${esc(r.note)}</span>` : ''}</td>
          <td><a href="/d/${esc(r.dataset)}/${esc(r.session)}">${esc(r.dataset)} / ${esc(r.session)}</a></td><td class="mono nowrap" title="${esc(r.options)}">${r.fmdt ? fmdtShort(Object.assign({}, r.fmdt, r.fmdt_more || {})) + (r.fmdt_extra ? `<br>${esc(r.fmdt_extra)}` : '') + (r.live_tracks ? '<br><span class="muted">live tracks</span>' : '') : esc(r.options)}</td>
          <td>${runState(r)}</td><td>${r.state === 'waiting' ? `<button class="btn small" type="button" data-cancel="${esc(r.id)}">${icon('x', 'sm')}Cancel</button>` : ''}</td></tr>`).join('')
          || '<tr><td colspan="5" class="note">No request yet.</td></tr>'}</tbody></table></div>
    </div></div>`;
  // the same form as the FMDT panel of the viewer (viewer.fmdtForm), for the session chosen here
  const form = () => {
    const d = $('#r_ds').value, s = $('#r_ss').value;
    $('#r_open').href = `/d/${encodeURIComponent(d)}/${encodeURIComponent(s)}`;
    viewer.fmdtForm($('#r_form'), {d, s, post, headers: roleHeaders, list: false, onSent: () => route()});
  };
  const sessions = () => { const d = A.datasets.find(x => x.id === $('#r_ds').value); $('#r_ss').innerHTML = d.sessions.map(x => opt(x, x)).join(''); form(); };
  $('#r_ds').onchange = sessions; $('#r_ss').onchange = form; sessions();
  for (const b of document.querySelectorAll('[data-run]')) b.onclick = ev => { ev.preventDefault(); runFile(b).catch(e => { b.classList.add('err'); b.title = e.message; }); };
  for (const b of document.querySelectorAll('[data-cancel]')) b.onclick = async () => {
    try { await post('api/admin/request/cancel', {id: b.dataset.cancel}); route(); } catch (e) { b.title = e.message; b.classList.add('danger'); }
  };
}
const fmdtShort = f => Object.entries(f).map(([k, v]) => `${esc(k.replace(/_/g, ' '))} ${esc(v)}`).join('<br>');

function aDownloads(box, A) {
  box.innerHTML = `<div class="grid kpis">${tile('Downloaded', size(A.downloads.reduce((a, o) => a + o.bytes, 0)))}${tile('Extracts', num(A.downloads.reduce((a, o) => a + o.extracts, 0)))}
      ${tile('Files', num(A.downloads.reduce((a, o) => a + o.files, 0)))}</div>
    <p class="note">From <span class="mono">logs/downloads.jsonl</span>: what was taken away, never by whom (no address is written). The limits are in <a href="/admin/settings">Settings</a>.</p>
    <div class="scroll"><table class="data"><thead><tr><th>dataset</th><th class="num">extracts</th><th class="num">files</th><th class="num">bytes</th><th>last</th></tr></thead><tbody>
      ${A.downloads.map(o => `<tr><td>${esc(o.dataset)}</td><td class="num mono">${num(o.extracts)}</td><td class="num mono">${num(o.files)}</td><td class="num mono">${size(o.bytes)}</td><td class="mono">${esc((o.last || '').slice(0, 16).replace('T', ' '))}</td></tr>`).join('')
        || '<tr><td colspan="5" class="note">Nothing downloaded yet.</td></tr>'}</tbody></table></div>`;
}

// the settings of the site (settings.toml in the catalog folder): one row each, saved one by one
function aSettings(box, A) {
  const S = A.settings, groups = {};
  for (const x of S.settings) (groups[x.key.split('.')[0]] = groups[x.key.split('.')[0]] || []).push(x);
  const errs = Object.entries(S.errors || {});
  box.innerHTML = `<p class="note">Kept in <span class="mono">${esc(S.file)}</span> of the catalog folder (its comments too): changed here one at a time, or by hand. A value
      missing or not valid takes its default. The data folders and the accounts are changed on the machine
      only, in <span class="mono">catalog.toml</span>.</p>
    <div class="panel rolep r-admin setpanel"><h3>${icon('file-text')}The site ${roleBadge('admin')}</h3>
      <div class="setlist">${(A.site || []).map(x => `<div class="setline wide"><label for="c_${esc(x.key)}"><b>${esc(x.help)}</b><span class="mono muted">${esc(x.key)} · in catalog.toml</span></label>
        <span class="setin"><input type="text" id="c_${esc(x.key)}" maxlength="${x.max}" value="${esc(x.value)}"></span>
        <span class="setact"><button class="btn small" type="button" data-site="${esc(x.key)}">${icon('check', 'sm')}Save</button><span class="note" data-csaid="${esc(x.key)}"></span></span></div>`).join('')}</div></div>
    ${errs.length ? `<div class="note err">${errs.map(([k, e]) => `<div><span class="mono">${esc(k)}</span>: ${esc(e)}</div>`).join('')}</div>` : ''}
    ${Object.entries(groups).map(([g, xs]) => `<div class="panel rolep r-admin setpanel"><h3>${icon({downloads: 'download', proposals: 'upload', names: 'user'}[g] || 'settings')}${esc(S.groups[g] || g)} ${roleBadge('admin')}</h3>
      <div class="setlist">${xs.map(x => `<div class="setline${x.type === 'names' ? ' wide' : ''}"><label for="s_${esc(x.key)}"><b>${esc(x.help)}</b><span class="mono muted">${esc(x.key)} · default ${
          x.type === 'bool' ? (x.default ? 'yes' : 'no') : x.type === 'names' ? 'none' : esc(x.default) + (x.unit ? ' ' + esc(x.unit) : '') + ` · from ${esc(x.min)} to ${esc(x.max)}`}</span></label>
        <span class="setin">${x.type === 'bool' ? `<input type="checkbox" id="s_${esc(x.key)}" data-set="${esc(x.key)}"${x.value ? ' checked' : ''}>`
          : x.type === 'names' ? `<textarea id="s_${esc(x.key)}" data-set="${esc(x.key)}" rows="3" placeholder="a name a line">${esc((x.value || []).join('\n'))}</textarea>`
          : `<input type="number" id="s_${esc(x.key)}" data-set="${esc(x.key)}" value="${esc(x.value)}" min="${x.min}" max="${x.max}" step="${x.integer ? 1 : 'any'}">`}${x.unit ? `<span class="muted">${esc(x.unit)}</span>` : ''}</span>
        <span class="setact"><button class="btn small" type="button" data-sset="${esc(x.key)}">${icon('check', 'sm')}Save</button>
          ${x.set ? `<button class="btn small" type="button" data-sdef="${esc(x.key)}" title="Back to the default (${esc(x.default)})">${icon('rotate-ccw', 'sm')}</button>` : ''}
          <span class="note" data-ssaid="${esc(x.key)}"></span></span></div>`).join('')}</div></div>`).join('')}`;
  const save = async (key, value, b) => {
    const said = document.querySelector(`[data-ssaid="${CSS.escape(key)}"]`);
    b.classList.add('busy');
    try { await post('api/admin/settings', {key, value}); notify('ok', 'Setting saved', 2500); route(); }
    catch (e) { said.textContent = e.message; said.classList.add('err'); } finally { b.classList.remove('busy'); }
  };
  for (const b of document.querySelectorAll('[data-sset]')) b.onclick = () => {
    const i = document.querySelector(`[data-set="${CSS.escape(b.dataset.sset)}"]`);
    save(b.dataset.sset, i.type === 'checkbox' ? i.checked : i.tagName === 'TEXTAREA' ? i.value.split('\n') : i.value, b);
  };
  for (const b of document.querySelectorAll('[data-site]')) b.onclick = async () => {
    const k = b.dataset.site, said = document.querySelector(`[data-csaid="${k}"]`);
    b.classList.add('busy');
    try { await post('api/admin/site', {key: k, value: $('#c_' + k).value}); CAT = await api('api/catalog'); notify('ok', 'Saved', 2500); route(); }
    catch (e) { said.textContent = e.message; said.classList.add('err'); } finally { b.classList.remove('busy'); }
  };
  for (const b of document.querySelectorAll('[data-sdef]')) b.onclick = () => save(b.dataset.sdef, null, b);
}

// the roles: who has which (roles.toml: logins and groups of the LDAP), what each may do, in its colour
function aRoles(box, A) {
  const R = A.roles, S = A.accounts;
  const list = v => (v || []).join(', ');
  box.innerHTML = `<p class="note">An account takes the highest role among those of its login and of its groups. An account in none is a reader, as a visitor.
      ${R.live ? 'Signed in by the front server (the LDAP of the laboratory).' : A.directory && A.directory.startsWith('simulated')
        ? 'The LDAP is not connected yet (development roles): a simulated directory (<span class="mono">directory.dev.toml</span>) gives the accounts of the menu of the role and their groups, searched as the real one will be.'
        : 'The LDAP is not connected yet (development roles): the roles are ready for when it is.'}
      Kept in <span class="mono">${esc(R.file)}</span> of the catalog folder, read again when it changes; the file before a change is kept as <span class="mono">${esc(R.file)}.bak</span>.</p>
    ${R.error ? `<p class="note err">${esc(R.error)}</p>` : ''}${S && S.ldap_error ? `<p class="note err">The directory did not answer the last time: ${esc(S.ldap_error)}.</p>` : ''}
    ${S && S.rescue_admin ? `<p class="note">Rescue admin (catalog.toml, not changeable here): <span class="mono">${esc(S.rescue_admin)}</span>.</p>` : ''}
    <div class="rolecards">${['annotator', 'validator', 'admin'].map(r => {
      const e = R.roles[r] || {users: [], groups: []};
      return `<div class="panel rolep r-${r} adminform"><h3>${roleBadge(r)}<span class="muted">${esc(ROLE_INFO[r][2])}</span></h3>
        <label class="wide">LDAP groups <input type="text" data-rg="${r}" value="${esc(list(e.groups))}" placeholder="${esc(R.defaults[r])}"></label>
        <label class="wide">Logins <input type="text" data-ru="${r}" value="${esc(list(e.users))}" placeholder="login, login"></label>
        <div class="actions"><button class="btn small" type="button" data-rsave="${r}">${icon('check', 'sm')}Save</button>
          ${!(e.groups || []).length ? `<button class="btn small" type="button" data-rdef="${r}" title="The group of this role in the LDAP">${icon('plus', 'sm')}${esc(R.defaults[r])}</button>` : ''}
          <span class="note" data-rsaid="${r}"></span></div></div>`; }).join('')}</div>
    ${membersSection(A)}
    <h2>${icon('table', 'sm')}What each role may do</h2>
    <div class="scroll"><table class="data"><thead><tr><th></th>${['visitor', 'annotator', 'validator', 'admin'].map(r => `<th>${roleBadge(r)}</th>`).join('')}</tr></thead><tbody>
      ${Object.entries(R.can).map(([k, c]) => `<tr><td class="wrap">${esc(c.what)}</td>${['visitor', 'annotator', 'validator', 'admin'].map(r => `<td>${rank(r) >= rank(c.need) ? icon('check', 'sm') : ''}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  const names = v => v.split(/[,;\n]+/).map(x => x.trim()).filter(Boolean);   // a group name may hold spaces (LDAP): commas part them
  const save = async (r, b) => {
    const said = document.querySelector(`[data-rsaid="${r}"]`);
    b.classList.add('busy');
    try { await post('api/admin/roles', {role: r, users: names(document.querySelector(`[data-ru="${r}"]`).value), groups: names(document.querySelector(`[data-rg="${r}"]`).value)});
      notify('ok', 'Roles saved', 2500); route(); }
    catch (e) { said.textContent = e.message; said.classList.add('err'); } finally { b.classList.remove('busy'); }
  };
  for (const b of document.querySelectorAll('[data-rsave]')) b.onclick = () => save(b.dataset.rsave, b);
  const mf = $('#m_fresh');
  if (mf) mf.onclick = async () => {   // the directory asked again now, not in ten minutes
    mf.classList.add('busy');
    try { aRoles(box, await api('api/admin?fresh=1')); }
    catch (e) { notify('error', e.message); } finally { mf.classList.remove('busy'); }
  };
  for (const b of document.querySelectorAll('[data-rdef]')) b.onclick = () => { document.querySelector(`[data-rg="${b.dataset.rdef}"]`).value = R.defaults[b.dataset.rdef]; save(b.dataset.rdef, b); };
}

// who is in the groups of the roles, as the directory says (the real LDAP, or the simulated one of --dev-roles): each
// login with its name and the role it gets; the groups of roles.toml and those of DEFAULT_GROUPS (meteorlink_*)
function membersSection(A) {
  const M = A.members;
  if (!M) return '';
  const role = l => M.roles[l] || 'reader';
  const person = l => `<span class="member r-${esc(role(l) === 'reader' ? 'visitor' : role(l))}" title="${esc(M.names[l] || l)} · ${esc(role(l))}">${icon(ROLE_INFO[role(l)] ? ROLE_INFO[role(l)][0] : 'user', 'sm')}<b class="mono">${esc(l)}</b>${M.names[l] ? `<span class="muted">${esc(M.names[l])}</span>` : ''}${(M.chosen || {})[l] ? `<span class="muted" title="The name this account gave itself, written with its labels">“${esc(M.chosen[l])}”</span>` : ''}</span>`;
  return `<section id="m_sec"><h2>${icon('users', 'sm')}Members of the groups <span class="note">${esc(A.directory)} · read ${esc((M.utc || '').replace('T', ' ').replace('Z', ' UTC'))}</span>
      <button class="btn small hbtn" type="button" id="m_fresh" title="Ask the directory again now (else every ten minutes)">${icon('refresh-cw', 'sm')}Read again</button></h2>
    ${M.error ? `<p class="note err">${esc(M.error)}</p>` : ''}
    <div class="scroll"><table class="data members"><thead><tr><th>group</th><th>gives</th><th>members (role each one gets)</th></tr></thead><tbody>
      ${Object.entries(M.groups).map(([g, ms]) => {
        const gives = ['admin', 'validator', 'annotator'].filter(r => (A.roles.roles[r] || {groups: []}).groups.includes(g));
        return `<tr><td class="mono">${esc(g)}</td><td>${gives.length ? gives.map(roleBadge).join(' ') : '<span class="note">no role in the roles file</span>'}</td>
          <td class="wrap">${ms === null || ms === undefined ? '<span class="note">not in the directory</span>' : ms.length ? ms.map(person).join(' ') : '<span class="note">nobody</span>'}</td></tr>`;
      }).join('')}</tbody></table></div></section>`;
}

function aAudit(box, A) {
  const what = x => Object.entries(x).filter(([k]) => !['utc', 'who', 'action'].includes(k))
    .map(([k, v]) => `<span class="muted">${esc(k)}</span> ${esc(typeof v === 'object' && v !== null ? JSON.stringify(v) : String(v ?? '—'))}`).join(' · ');
  box.innerHTML = `<p class="note">Every action of the team, newest first (<span class="mono">logs/audit.jsonl</span>, appended only).</p>
    <div class="scroll"><table class="data audit"><thead><tr><th>when (UTC)</th><th>who</th><th>action</th><th>what</th></tr></thead><tbody>
      ${A.audit.map(x => `<tr><td class="mono">${esc((x.utc || '').replace('T', ' ').replace('Z', ''))}</td><td>${esc(x.who)}</td><td class="mono">${esc(x.action)}</td><td class="wrap">${what(x)}</td></tr>`).join('')
        || '<tr><td colspan="4" class="note">Nothing yet.</td></tr>'}</tbody></table></div>`;
}

// ---- one version ----
async function versionView(did, n) {
  const d = await api('api/dataset?id=' + encodeURIComponent(did)), v = (d.versions || []).find(x => x.version === n);
  if (!v) throw new Error('not found');
  crumbs([['Datasets', '/'], [d.title, '/d/' + d.id], ['Version ' + n]]);
  const now = Object.fromEntries(d.sessions.map(s => [s.id, s])), addr = `${location.origin}/d/${d.id}/v${n}`;
  view().innerHTML = `<section class="dhead"><div><span class="kicker">${icon('history', 'sm')}Version ${n} of a dataset</span>
      <h1 class="title">${esc(d.title)} — v${n}</h1>${v.note ? `<p class="lead">${esc(v.note)}</p>` : ''}
      <div class="chips">${chip(v.date, '', 'calendar')}${v.current ? chip('served now', 'ok', 'shield-check') : chip(d.version_now ? 'now version ' + d.version_now : 'changed since', 'warn', 'triangle-alert')}</div>
      <div class="actions"><a class="btn primary" href="/d/${esc(d.id)}">${icon('database')}The dataset now</a>
        <button class="btn" type="button" data-copy="${esc(addr)}">${icon('link')}Copy the address</button></div></div>
      <div class="panel"><dl class="ids">
        <dt>${icon('link', 'sm')}address</dt><dd class="mono"><a href="/d/${esc(d.id)}/v${n}">${esc(addr)}</a></dd><dd>${copyBtn(addr)}</dd>
        <dt>${icon('calendar', 'sm')}date</dt><dd class="mono" style="grid-column: span 2">${esc(v.date)}</dd>
        <dt>${icon('shield-check', 'sm')}fingerprint</dt><dd class="mono" title="${esc(v.fingerprint)}">${esc(fpShort(v.fingerprint))}…</dd><dd>${copyBtn(v.fingerprint)}</dd>
        <dt>${icon('circle-check', 'sm')}served now</dt><dd class="wrap" style="grid-column: span 2">${v.current ? 'yes: the recordings served are exactly those of this version'
          : `no: the dataset is now ${d.version_now ? 'version ' + d.version_now : 'different from every declared version'}`}</dd></dl></div></section>
    <h2>${icon('film', 'sm')}Recordings of this version</h2><div class="scroll"><table class="data"><thead><tr><th>session</th><th>fingerprint</th><th>now</th></tr></thead><tbody>
    ${v.sessions.map(s => `<tr><td>${now[s.id] && d.viewer ? `<a class="open" href="/d/${esc(d.id)}/${esc(s.id)}">${icon('circle-play', 'sm')}${esc(now[s.id].title || s.id)}</a>` : esc(s.id)}</td>
      <td class="mono" title="${esc(s.fingerprint)}">${esc(fpShort(s.fingerprint))}</td>
      <td>${s.still ? chip('unchanged, served', 'ok') : now[s.id] ? chip('changed since', 'warn') : chip('no longer served')}</td></tr>`).join('')}
    </tbody></table></div>
    <p class="note">A fingerprint is a SHA-256 of the frames as the camera gave them and of their times: the same recordings
    give the same fingerprint, raw or compressed. <a href="/h/${esc(fpShort(v.fingerprint))}">/h/${esc(fpShort(v.fingerprint))}</a> leads here.</p>`;
}

// ---- which view ----
const OLD_RE = /^\/(d\/[a-z0-9][a-z0-9-]{0,63}(\/[a-z0-9][a-z0-9-]{0,63})?)?$/;   // #/  #/d/<id>  #/d/<id>/<session>

async function route() {
  const me = route.seq = (route.seq || 0) + 1;   // the page asked last: an older one that answers late shows nothing
  viewer.hide();   // the viewer of a session is kept, hidden, for the next one
  view().hidden = false;
  listView.tl = null;
  hideTip(0);   // a bubble of the timeline left by the view before
  if (!route.keepPops) pops(null);
  route.keepPops = false;
  if (location.hash.startsWith('#/')) {   // an address of the first version of the site: the same page, at its address
    const [h, q] = location.hash.slice(1).split('?');   // now (asked to the server, which knows the former ids). Only
    const ok = OLD_RE.test(h), g = /^g=\d{1,9}$/.test(q || '');   // its own shapes: never a way to another site
    location.replace(ok ? h + (g ? '?' + q : '') : '/');
    return;
  }
  try {
    const p = location.pathname.split('/').filter(Boolean).map(decodeURIComponent);
    if (!CAT) {
      CAT = await api('api/catalog');
      $('#demoB').hidden = !CAT.dev_roles;   // the name of the application in the header; the title of the catalog on its home page
      roleUi();
      $('#foot').innerHTML = `<span>${esc(CAT.title)}</span><span>${plural(CAT.datasets.length, 'public dataset')}</span>`
        + (CAT.built_utc ? `<span>index of ${esc(String(CAT.built_utc).slice(0, 16).replace('T', ' '))} UTC</span>` : '') + '<span class="spacer"></span><span>MeteorLink Catalog</span>';
    }
    if (p.length > 3) throw new Error('not found');   // the server answers these 404 too
    if (p[0] === 'd' && /^v[1-9]\d{0,3}$/.test(p[2] || '')) await versionView(p[1], +p[2].slice(1));
    else if (p[0] === 'd' && p[2]) { const g = new URLSearchParams(location.search).get('g'); await sessionView(p[1], p[2], g === null ? null : +g || 0, me); }
    else if (p[0] === 'd' && p[1]) await datasetView(p[1]);
    else if (p[0] === 'c' && p[1] && !p[2]) await groupView('campaign', p[1]);
    else if (p[0] === 'e' && p[1] && !p[2]) await groupView('event', p[1]);
    else if (p[0] === 'admin' && p.length <= 2 && (CAT.dev_roles || CAT.account)) await adminView(p[1]);
    else if (p[0] === 'objects' && p.length === 1) await objectsView();
    else if (p.length) throw new Error('not found');
    else listView();
  } catch (e) {
    if (me !== route.seq) return;   // another page was asked since: this one shows nothing
    const missing = e.message === 'not found' || e instanceof URIError;
    crumbs([['Datasets', '/']]);
    view().hidden = false;   // the viewer may have hidden it before failing: the error is never a blank page
    view().innerHTML = `<div class="empty">${icon(missing ? 'search' : 'triangle-alert')}<b>${missing ? 'This page does not exist (or is not public).'
      : 'The catalog cannot be read now.'}</b>${missing ? '' : `<span class="err">${esc(e.message)}</span>`}<a class="btn" href="/">${icon('arrow-left')}Back to the datasets</a></div>`;
  }
  scrollTo(0, 0);
}
// the links of the page change the address without loading the page again
document.addEventListener('click', e => {
  const a = e.target.closest('a[href^="/"]:not([href^="//"])');
  if (!a || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button || a.target || a.hasAttribute('download')
      || a.getAttribute('href').startsWith('/h/')) return;
  e.preventDefault();
  if (a.getAttribute('href') !== location.pathname + location.search) history.pushState(null, '', a.getAttribute('href'));
  route();
});
addEventListener('popstate', route);
route();
