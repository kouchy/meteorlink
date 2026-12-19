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

// the role of the page: chosen in the header while the server runs with --dev-roles (development, before LDAP)
let ROLE = localStorage.getItem('catalog_role') === 'admin' ? 'admin' : 'visitor';
// the team on the site: with accounts (the front server and the LDAP: CAT.account) a validator or an admin; with
// --dev-roles (development only) the role chosen in the header, sent with every request
const TEAM = ['validator', 'admin'];
const admin = () => !!(CAT && (CAT.account ? TEAM.includes(CAT.account.role) : CAT.dev_roles && ROLE === 'admin'));
const roleHeaders = () => CAT && CAT.dev_roles && ROLE === 'admin' ? {'X-Catalog-Role': 'admin'} : {};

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
      ? `<span class="acct" title="Signed in (the LDAP of the laboratory) · role: ${esc(A.role)}">${icon(TEAM.includes(A.role) ? 'shield-check' : 'user', 'sm')}<b>${esc(A.login)}</b> <span class="muted">${esc(A.role)}</span></span>
         ${TEAM.includes(A.role) ? `<a class="btn small" href="/admin">${icon('shield-check', 'sm')}Administration</a>` : ''}
         ${A.logout_url ? `<a class="btn small" href="${esc(A.logout_url)}">${icon('log-out', 'sm')}Sign out</a>` : ''}`
      : A.login_url ? `<a class="btn small" href="${esc(A.login_url)}" title="For the team: the account of the laboratory">${icon('log-in', 'sm')}Sign in</a>` : '';
  }
  $('#roleW').hidden = !(CAT && CAT.dev_roles);
  $('#roleT').textContent = ROLE === 'admin' ? 'Admin' : 'Visitor';
  $('#roleI').setAttribute('name', ROLE === 'admin' ? 'shield-check' : 'user');
  $('#roleW [data-pop]').classList.toggle('adminrole', ROLE === 'admin');
  for (const b of document.querySelectorAll('[data-role]')) b.setAttribute('aria-pressed', String(b.dataset.role === ROLE));
  $('#adminLink').hidden = ROLE !== 'admin';
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-role]');
  if (!b || b.dataset.role === ROLE) return;
  ROLE = b.dataset.role; localStorage.setItem('catalog_role', ROLE); roleUi(); route();
});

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
  if (!e.target.closest('.pop')) pops(null);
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
  $('.hero').insertAdjacentHTML('afterend', '<section class="tlh panel" id="tlh" aria-label="Timeline of the datasets"></section>');
  listView.tl = overview($('#tlh'), CAT, {onEvent: id => {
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
  $('#cards').innerHTML = !ds.length ? `<div class="empty">${icon('search')}<b>No dataset matches.</b><span>Try fewer words, or all the events and campaigns.</span></div>`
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
      <div class="chips">${chip(evTitle(d.event), 'ev', 'sparkles')}${chip(caTitle(d.campaign), '', 'map-pin')}${chip(d.platform, '', 'telescope')}${chip(d.license, '', 'file-text')}</div>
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
    ${[list('users', 'Team', c.team), list('file-text', 'Publications', c.publications)].join('').replace(/^(.+)$/s, '<div class="panels">$1</div>')}
    <h2>${icon('database', 'sm')}Datasets</h2><div class="cards">${ds.map(card).join('')}</div>`;
  lanes($('#tlc'), c, ev ? 'Nights recorded during the event' : 'Nights of the campaign');
}

// ---- one dataset ----
const facts = o => Object.entries(o || {}).map(([k, v]) => `<dt>${esc(k.replace(/_/g, ' '))}</dt><dd>${esc(Array.isArray(v) ? v.join(', ') : typeof v === 'object' ? JSON.stringify(v) : v)}</dd>`).join('');
const fpLink = fp => fp ? `<a class="mono" href="/h/${esc(fpShort(fp))}" title="${esc(fp)}">${esc(fpShort(fp))}</a>` : '<span class="muted">not computed yet</span>';

function citation(d) {   // the one written by the owner of the dataset, else one made from its description
  if (d.cite) return d.cite;
  const ts = d.sessions.map(s => s.start_utc).filter(x => x != null), year = ts.length ? day(Math.min(...ts)).slice(0, 4) : '';
  return [d.owner, `${d.title}${year ? ' (' + year + ')' : ''}`, `${CAT.title}, ${location.origin}/d/${d.id}${d.version_now ? ', version ' + d.version_now : ''}`,
          d.doi ? 'doi:' + d.doi : ''].filter(Boolean).join('. ') + '.';
}

async function datasetView(id) {
  const d = await api('api/dataset?id=' + encodeURIComponent(id));
  if (d.id !== id) history.replaceState(null, '', '/d/' + d.id);   // a former id: the address it has now
  crumbs([['Datasets', '/'], [d.title]]);
  const vs = d.versions || [], addr = location.origin + '/d/' + d.id;
  const frames = d.sessions.reduce((a, s) => a + s.frames, 0), secs = d.sessions.reduce((a, s) => a + (s.fps ? s.frames / s.fps : 0), 0);
  const vnow = d.version_now ? `version ${d.version_now}${d.version_now !== vs.length ? ' (an older one)' : ''}`
    : vs.length ? `changed since version ${vs.length}: not a declared version` : 'no version declared yet';
  const doi = d.doi ? `<a href="https://doi.org/${esc(encodeURI(d.doi))}" rel="noopener">${esc(d.doi)}</a>` : '<span class="muted">none yet</span>';
  const panel = (ic, title, o) => o && Object.keys(o).length ? `<div class="panel"><h3>${icon(ic)}${esc(title)}</h3><dl class="facts">${facts(o)}</dl></div>` : '';
  const about = (ic, kind, o) => o ? `<div class="panel"><h3>${icon(ic)}${kind}: ${kind === 'Campaign' ? `<a href="/c/${esc(o.id)}">${esc(o.title)}</a>` : esc(o.title)}</h3>${o.summary ? `<p class="lead">${esc(o.summary)}</p>` : ''}
    <dl class="facts">${facts(Object.fromEntries(Object.entries(o).filter(([k]) => !['id', 'title', 'summary'].includes(k))))}</dl></div>` : '';
  const cite = citation(d), first = d.sessions[0], T = d.thumbnail;
  const wget = `wget -x -nH --cut-dirs=1 -c -i "${location.origin}/api/manifest?d=${d.id}"`;   // puts every file in <dataset>/<session>/
  const thumbPanel = !admin() ? '' : !d.viewer ? `<h2>${icon('image', 'sm')}Thumbnail ${chip('admin', 'warn', 'shield-check')}</h2><div class="panel">
      <p class="note">The summary image the reader gives (${esc(d.reader.name)}): for RMS, the maxpixel image of the block with the most meteors. The viewer does not read this format, so it is not chosen there.</p></div>`
    : `<h2>${icon('image', 'sm')}Thumbnail ${chip('admin', 'warn', 'shield-check')}</h2><div class="panel">
      <p class="note">${T ? `Chosen on ${esc((T.utc || '').slice(0, 10))}: session ${esc(T.session)}, frames ${T.first + 1} to ${T.last + 1}, ${esc(T.mode)}${T.crop ? ', cropped' : ''}.`
        : CAT.composites ? 'The default one: the first meteor labelled in the ground truth with its whole trail, else the middle frame of the first session.'
        : 'The middle frame of the first session: composite images need numpy on the server.'}</p>
      <div class="actions">${first ? `<a class="btn" href="/d/${esc(d.id)}/${esc(T ? T.session : first.id)}${T ? '?g=' + T.first : ''}">${icon('image')}Choose it in the viewer</a>` : ''}
        ${T ? `<button class="btn" type="button" id="t_reset">${icon('rotate-ccw')}Back to the default</button>` : ''}</div></div>`;
  view().innerHTML = `<section class="dhead"><div>
      <span class="kicker">${icon('database', 'sm')}Dataset</span><h1 class="title">${esc(d.title)}</h1>
      ${d.summary ? `<p class="lead">${esc(d.summary)}</p>` : ''}
      <div class="chips">${d.event_info ? `<a class="chip link ev" href="/e/${esc(d.event)}" title="The page of the event">${icon('sparkles', 'sm')}${esc(d.event_info.title)}</a>` : ''}${d.campaign_info ? `<a class="chip link" href="/c/${esc(d.campaign)}" title="The page of the campaign">${icon('map-pin', 'sm')}${esc(d.campaign_info.title)}</a>` : ''}
        ${chip(d.platform, '', 'telescope')}${chip(d.license || 'licence not stated', '', 'file-text')}${verChip(d, vs.length)}</div>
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
    </div><div>
      <h2>${icon('file-text', 'sm')}How to cite</h2><div class="panel">
        <p class="cite">${esc(cite)}</p><div class="citebar">${copyBtn(cite, 'Copy the citation')}<span class="note">${d.cite ? 'as written by the owner of the dataset' : 'made from the description of the dataset'}</span></div>
        <h2>Identifiers</h2><dl class="ids">
          <dt>${icon('link', 'sm')}address</dt><dd class="mono"><a href="/d/${esc(d.id)}">${esc(addr)}</a></dd><dd>${copyBtn(addr)}</dd>
          ${(d.former_ids || []).length ? `<dt>${icon('history', 'sm')}formerly</dt><dd class="mono wrap" style="grid-column: span 2">${esc(d.former_ids.join(', '))}</dd>` : ''}
          <dt>${icon('shield-check', 'sm')}fingerprint</dt><dd>${fpLink(d.fingerprint)} <span class="muted">· ${esc(vnow)}</span></dd><dd>${d.fingerprint ? copyBtn(d.fingerprint) : ''}</dd>
          <dt>${icon('external-link', 'sm')}DOI</dt><dd>${doi}</dd><dd>${d.doi ? copyBtn(d.doi) : ''}</dd>
          <dt>${icon('file-text', 'sm')}licence</dt><dd class="wrap" style="grid-column: span 2">${esc(d.license || 'not stated')}</dd>
          ${d.owner ? `<dt>${icon('user', 'sm')}owner</dt><dd class="wrap" style="grid-column: span 2">${esc(d.owner)}</dd>` : ''}
        </dl></div>
      <h2>${icon('download', 'sm')}Download</h2><div class="panel">
        <p class="note">${esc(size(d.sessions.reduce((a, s) => a + s.bytes, 0)))} in ${plural(d.sessions.reduce((a, s) => a + s.files, 0), 'file')}: too heavy for one
          archive.${d.extract ? ' An extract of frames (an object, a range) is in the <b>Download</b> menu of the viewer;' : d.viewer ? ' A video of a range is in the <b>Download</b> menu of the viewer;' : ''} The files themselves, one by one, with a
          download tool that resumes where it stopped:</p>
        <div class="codebox"><pre class="code">${esc(wget)}</pre>${copyBtn(wget, 'Copy the command')}</div>
        <div class="actions"><a class="btn small" href="/api/manifest?d=${esc(d.id)}" download>${icon('file-text', 'sm')}Manifest</a>
          <a class="btn small" href="/api/manifest?d=${esc(d.id)}&amp;fmt=json" download>${icon('file-text', 'sm')}Manifest (JSON)</a></div></div>${thumbPanel}
    </div></div>
    ${[panel('camera', 'Sensor', d.sensor), panel('telescope', 'Optics', d.optics), panel('sliders-horizontal', 'Settings', d.settings),
       panel('map-pin', 'Position', d.position), about('sparkles', 'Event', d.event_info), about('map-pin', 'Campaign', d.campaign_info)].join('')
      .replace(/^(.+)$/s, `<h2>${icon('info', 'sm')}Instrument and context</h2><div class="panels">$1</div>`)}
    <h2>${icon('terminal', 'sm')}Reading the files</h2>
    <p class="lead">Format <b class="mono">${esc(d.reader.name)}</b>: ${esc(d.reader.description)}. With the MeteorLink Python package:</p>
    <div class="codebox"><pre class="code">${esc(d.reader.example)}</pre>${copyBtn(d.reader.example, 'Copy the code')}</div>`;
  const reset = $('#t_reset');
  if (reset) reset.addEventListener('click', async () => {
    try { await post('api/thumbnail', {d: d.id, reset: true}); THUMBV = Date.now(); route(); } catch (e) { reset.title = e.message; reset.classList.add('danger'); }
  });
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
  await viewer.open({d: d.id, s: sid, admin, headers: roleHeaders, post, composites: !!CAT.composites, video: CAT.video || null, proposals: !!CAT.proposals, extract: d.extract !== false, thumbnail: d.thumbnail, fps: s.fps,
                     onSaved: () => { THUMBV = Date.now(); }}, head, g0 == null ? null : Math.max(0, g0 | 0));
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
// published ground truth (the comparison of MeteorLink Campaign), the file for Proposal... of its Replay, a decision
const PROP_TONE = {waiting: 'warn', accepted: 'ok', refused: 'err', unreadable: 'err'};
const DECIDED = p => p.state === 'accepted' || p.state === 'refused';   // an unreadable file counts as waiting, as the server counts it
// the accounts (an admin's view): who has which role (roles.yaml, read again when it changes), what went wrong
function acctSection(S) {
  if (!S) return '';
  const rows = Object.entries(S.roles || {}).map(([r, e]) => `<tr><td><b>${esc(r)}</b></td><td class="wrap">${(e.users || []).map(esc).join(', ') || '<span class="muted">—</span>'}</td>
      <td class="wrap">${(e.groups || []).map(esc).join(', ') || '<span class="muted">—</span>'}</td></tr>`).join('');
  return `<h2>${icon('users', 'sm')}Accounts</h2>
    <p class="note">Signed in by the front server (the LDAP of the laboratory${S.ldap ? `, <span class="mono">${esc(S.ldap)}</span>` : ''}); roles from <span class="mono">${esc(S.roles_file)}</span> of the catalog folder, read again when it changes. An account in none is a reader.${S.rescue_admin ? ` Rescue admin (catalog.toml): <span class="mono">${esc(S.rescue_admin)}</span>.` : ''}</p>
    ${S.roles_error ? `<p class="note err">${esc(S.roles_error)}</p>` : ''}${S.ldap_error ? `<p class="note err">The directory did not answer the last time: ${esc(S.ldap_error)}. Accounts get their own roles only meanwhile.</p>` : ''}
    <div class="scroll"><table class="data"><thead><tr><th>role</th><th>accounts</th><th>groups</th></tr></thead><tbody>${rows || '<tr><td colspan="3" class="note">No role given yet.</td></tr>'}</tbody></table></div>`;
}
function propSection(A) {
  const P = A.proposals || [], decided = P.filter(DECIDED).length, bad = P.filter(p => p.state === 'unreadable').length;
  const full = A.proposals_files_max && P.length >= A.proposals_files_max;
  return `<h2>${icon('upload', 'sm')}Proposals of labels <span class="note">${num(P.length - decided)} waiting, at most ${num(A.proposals_max)} · ${num(P.length)} kept, at most ${num(A.proposals_files_max || 0)}</span></h2>
    ${full ? `<p class="note err">The queue keeps as many files as it can: visitors cannot propose any more until decided proposals are removed.</p>` : ''}
    ${bad ? `<p class="note err">${num(bad)} file${bad === 1 ? '' : 's'} of the queue cannot be read (damaged, or written by hand): only removing ${bad === 1 ? 'it' : 'them'} is possible.</p>` : ''}
    <p class="note">Labels that visitors made in the viewer and sent. Nobody else sees them. Accept them where the ground truth is written: download the file and open it with <b>Proposal…</b> in the Replay of MeteorLink Campaign (a new object accepted there keeps the name of who proposed it), then mark it here.</p>
    <div class="scroll"><table class="data"><thead><tr><th>sent (UTC)</th><th>session</th><th>by</th><th class="num">labels</th><th>state</th><th></th></tr></thead><tbody>
    ${P.map(p => `<tr><td class="mono">${esc(String(p.utc || '').slice(0, 10))}<br>${esc(String(p.utc || '').slice(11, 16))}</td>
        <td>${p.dataset ? `<a href="/d/${esc(p.dataset)}/${esc(p.session)}">${esc(p.dataset)} / ${esc(p.session)}</a>` : `<span class="mono muted">${esc(p.id)}.json</span>`}</td><td class="wrap">${esc(p.name)}</td>
        <td class="num mono">${num(+p.count || 0)}${+p.left_out ? `<br><span class="muted" title="objects of the file that could not be read">+${num(+p.left_out)} left out</span>` : ''}</td>
        <td>${chip(String(p.state || ''), PROP_TONE[p.state] || '')}${p.decided_by ? `<br><span class="muted">${esc(p.decided_by)}</span>` : ''}</td>
        <td><div class="pact">${p.state === 'unreadable' ? '' : `<button class="btn small" type="button" data-pdiff="${esc(p.id)}">${icon('layers', 'sm')}Differences</button>
          <button class="btn small" type="button" data-pfile="${esc(p.id)}" title="the file for Proposal… of MeteorLink Campaign">${icon('download', 'sm')}File</button>
          <button class="btn small" type="button" data-pstate="${esc(p.id)}" data-v="accepted"${p.state === 'accepted' ? ' disabled' : ''}>${icon('check', 'sm')}Accepted</button>
          <button class="btn small" type="button" data-pstate="${esc(p.id)}" data-v="refused"${p.state === 'refused' ? ' disabled' : ''}>${icon('x', 'sm')}Refused</button>`}
          <button class="btn small danger" type="button" data-premove="${esc(p.id)}" title="remove it from the queue">${icon('trash-2', 'sm')}</button></div></td></tr>
      <tr class="pdiff" data-pfor="${esc(p.id)}" hidden><td colspan="6"></td></tr>`).join('')
      || '<tr><td colspan="6" class="note">No proposal yet.</td></tr>'}</tbody></table></div>
    ${decided ? `<div class="actions"><button class="btn small" type="button" id="p_clean">${icon('trash-2', 'sm')}Remove the ${num(decided)} decided</button></div>` : ''}`;
}
function propDiff(j) {   // what the comparison of review/proposal.py found, the objects to decide first
  if (!j.diff) return `<span class="note err">${esc(j.diff_error || 'cannot be compared now')}</span>`;
  const D = j.diff, p = j.proposal, c = D.count, at = g => `/d/${esc(p.dataset)}/${esc(p.session)}?g=${+g || 0}`;
  const rows = D.rows.filter(r => r.status !== 'same').slice(0, 200).map(r => `<li>${chip(r.status, r.status === 'new' ? 'ok' : 'warn')}
      <b>${esc(r.entry.class)}</b> <a class="mono" href="${at(r.entry.gbeg)}">frames ${num(r.entry.gbeg)}–${num(r.entry.gend)}</a>
      ${r.status === 'changed' ? `<span class="muted">${esc((r.changes || []).join(', '))}</span>` : ''}${r.entry.note ? ` <span class="muted wrap">“${esc(r.entry.note)}”</span>` : ''}</li>`).join('');
  const skip = Object.entries(D.skipped || {}).map(([k, v]) => `${num(v)} ${esc(k)}`).join(', ');
  return `<div class="note">${num(c.new)} new · ${num(c.changed)} changed · ${num(c.same)} the same as published${D.missing.length ? ` · ${num(D.missing.length)} published label${D.missing.length === 1 ? '' : 's'} not in it` : ''}${skip ? ` · left out: ${skip}` : ''}</div>
    ${rows ? `<ul class="plist">${rows}</ul>` : '<div class="note">Nothing new: every object is already published.</div>'}`;
}
function propWire() {
  for (const b of document.querySelectorAll('[data-pdiff]')) b.onclick = async () => {
    const tr = document.querySelector(`tr[data-pfor="${CSS.escape(b.dataset.pdiff)}"]`);
    if (!tr.hidden) { tr.hidden = true; return; }
    tr.hidden = false; tr.firstElementChild.innerHTML = '<span class="note">comparing…</span>';
    try { tr.firstElementChild.innerHTML = propDiff(await api('api/admin/proposal?id=' + encodeURIComponent(b.dataset.pdiff))); }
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

async function adminView() {
  crumbs([['Datasets', '/'], ['Administration']]);
  if (!admin()) {
    const A = CAT.account;
    view().innerHTML = `<div class="empty">${icon('shield-check')}<b>For the team only.</b><span>${CAT.dev_roles ? 'Choose <b>Admin</b> in the header (development roles).'
      : A && A.login ? `Signed in as <b>${esc(A.login)}</b>, ${esc(A.role)}: the administration is for a validator or an admin (roles.yaml).`
      : `Sign in with the account of the laboratory${A && A.login_url ? ` (<a href="${esc(A.login_url)}">sign in</a>)` : ''}.`}</span>
      <a class="btn" href="/">${icon('arrow-left')}Back to the datasets</a></div>`;
    return;
  }
  const A = await api('api/admin'), waiting = A.requests.filter(r => r.state === 'waiting').length;
  const opt = (v, t, sel) => `<option value="${esc(v)}"${sel ? ' selected' : ''}>${esc(t)}</option>`;
  const dsel = id => A.datasets.map(d => opt(d.id, d.title + ' · ' + d.id, d.id === id)).join('');
  const what = x => Object.entries(x).filter(([k]) => !['utc', 'who', 'action'].includes(k))
    .map(([k, v]) => `<span class="muted">${esc(k)}</span> ${esc(typeof v === 'object' && v !== null ? JSON.stringify(v) : String(v ?? '—'))}`).join(' · ');
  view().innerHTML = `<div class="vhead"><h1 class="title">${icon('shield-check')}Administration</h1><span class="note">as ${esc(A.who)} · every action is written in the audit log below</span></div>
    <div class="grid kpis">${tile('Datasets', num(A.datasets.length))}${tile('Requests waiting', num(waiting), `at most ${A.queue_max}`)}
      ${tile('Downloaded', size(A.downloads.reduce((a, o) => a + o.bytes, 0)), plural(A.downloads.reduce((a, o) => a + o.extracts, 0), 'extract'))}${tile('Actions logged', num(A.audit.length))}</div>
    <div class="two"><div>
      <h2>${icon('file-text', 'sm')}Description of a dataset</h2><div class="panel adminform">
        <label class="wide">Dataset <select id="a_ds">${dsel()}</select></label>
        <div id="a_fields"></div>
        <p class="note">Written in <span class="mono">datasets/&lt;id&gt;.toml</span>, the rest of the file as it was (comments too). The other fields (sessions, versions, sensor…) are edited in the file.</p></div>
      <h2>${icon('cpu', 'sm')}Request a computation</h2><div class="panel adminform">
        ${A.role === 'admin' ? '' : `<p class="note err">Asking a computation is for an admin; you are ${esc(A.role)}.</p>`}
        <p class="note">FMDT again on a session, with other settings, on the frames as FMDT got them during the night. The site never runs a command: the request waits in a queue, and a separate runner takes them one at a time (<span class="mono">catalog.py run-requests</span>).</p>
        <div class="dlrow"><label>Dataset <select id="r_ds">${dsel()}</select></label><label>Session <select id="r_ss"></select></label></div>
        <div class="dlrow">${A.fmdt.map(p => `<label title="${esc(p.option)}: ${p.min} to ${p.max}${p.integer ? ', an integer' : ''}"><span class="mono">${esc(p.option)}</span>
          <input type="number" data-fmdt="${esc(p.key)}" min="${p.min}" max="${p.max}" step="${p.integer ? 1 : 0.1}" required></label>`).join('')}</div>
        <label class="wide">Note <input type="text" id="r_note" maxlength="300" placeholder="why (shown in the queue)"></label>
        <div class="actions"><button class="btn primary" type="button" id="r_send"${A.role === 'admin' ? '' : ' disabled'}>${icon('plus', 'sm')}Put in the queue</button><span class="note" id="r_msg"></span></div></div>
    </div><div>
      <h2>${icon('list', 'sm')}Queue of requests</h2><div class="scroll"><table class="data"><thead><tr><th>request</th><th>session</th><th>FMDT</th><th>state</th><th></th></tr></thead><tbody>
        ${A.requests.map(r => `<tr><td class="mono" title="${esc(r.note || '')}">${esc(String(r.utc || '').slice(0, 16).replace('T', ' '))}${r.note ? `<br><span class="muted">${esc(r.note)}</span>` : ''}</td>
          <td><a href="/d/${esc(r.dataset)}/${esc(r.session)}">${esc(r.dataset)} / ${esc(r.session)}</a></td><td class="mono nowrap" title="${esc(r.options)}">${r.fmdt ? `hyst ${esc(r.fmdt.hyst_lo)}/${esc(r.fmdt.hyst_hi)}<br>knn ${esc(r.fmdt.knn_d)} · ddev ${esc(r.fmdt.trk_ddev)}` : esc(r.options)}</td>
          <td>${runState(r)}</td><td>${r.state === 'waiting' && A.role === 'admin' ? `<button class="btn small" type="button" data-cancel="${esc(r.id)}">${icon('x', 'sm')}Cancel</button>` : ''}</td></tr>`).join('')
          || '<tr><td colspan="5" class="note">No request yet.</td></tr>'}</tbody></table></div>
      <h2>${icon('download', 'sm')}Downloads</h2><div class="scroll"><table class="data"><thead><tr><th>dataset</th><th class="num">extracts</th><th class="num">files</th><th class="num">bytes</th><th>last</th></tr></thead><tbody>
        ${A.downloads.map(o => `<tr><td>${esc(o.dataset)}</td><td class="num mono">${num(o.extracts)}</td><td class="num mono">${num(o.files)}</td><td class="num mono">${size(o.bytes)}</td><td class="mono">${esc((o.last || '').slice(0, 16).replace('T', ' '))}</td></tr>`).join('')
          || '<tr><td colspan="5" class="note">Nothing downloaded yet.</td></tr>'}</tbody></table></div>
    </div></div>
    ${propSection(A)}
    ${acctSection(A.accounts)}
    <h2>${icon('history', 'sm')}Audit log</h2><div class="scroll"><table class="data audit"><thead><tr><th>when (UTC)</th><th>who</th><th>action</th><th>what</th></tr></thead><tbody>
      ${A.audit.map(x => `<tr><td class="mono">${esc((x.utc || '').replace('T', ' ').replace('Z', ''))}</td><td>${esc(x.who)}</td><td class="mono">${esc(x.action)}</td><td class="wrap">${what(x)}</td></tr>`).join('')
        || '<tr><td colspan="4" class="note">Nothing yet.</td></tr>'}</tbody></table></div>`;
  const fields = () => {
    const d = A.datasets.find(x => x.id === $('#a_ds').value);
    $('#a_fields').innerHTML = Object.entries(A.fields).map(([k, f]) => `<div class="afield"><label class="wide">${esc(k)}${f.required ? ' *' : ''}
        ${k === 'summary' || k === 'cite' ? `<textarea data-field="${k}" maxlength="${f.max}" rows="3">${esc(d[k])}</textarea>` : `<input type="text" data-field="${k}" maxlength="${f.max}" value="${esc(d[k])}">`}</label>
        <span class="note">${esc(f.help)}</span><button class="btn small" type="button" data-save="${k}">${icon('check', 'sm')}Save</button><span class="note" data-said="${k}"></span></div>`).join('');
    for (const b of document.querySelectorAll('[data-save]')) b.onclick = async () => {
      const k = b.dataset.save, said = document.querySelector(`[data-said="${k}"]`), v = document.querySelector(`[data-field="${k}"]`).value;
      b.classList.add('busy');
      try {
        const r = await post('api/admin/dataset', {d: d.id, field: k, value: v});
        d[k] = r.after || ''; said.textContent = r.before === r.after ? 'unchanged' : 'saved'; said.classList.remove('err');
        CAT = await api('api/catalog');   // the list and the pages show the new text (the role stays: CAT is never empty)
      } catch (e) { said.textContent = e.message; said.classList.add('err'); } finally { b.classList.remove('busy'); }
    };
  };
  const sessions = () => { const d = A.datasets.find(x => x.id === $('#r_ds').value); $('#r_ss').innerHTML = d.sessions.map(s => opt(s, s)).join(''); };
  $('#a_ds').onchange = fields; $('#r_ds').onchange = sessions; fields(); sessions();
  $('#r_send').onclick = async () => {
    const fm = Object.fromEntries([...document.querySelectorAll('[data-fmdt]')].map(i => [i.dataset.fmdt, i.value]));
    try { await post('api/admin/request', {d: $('#r_ds').value, session: $('#r_ss').value, fmdt: fm, note: $('#r_note').value}); route(); }
    catch (e) { $('#r_msg').textContent = e.message; $('#r_msg').classList.add('err'); }
  };
  for (const b of document.querySelectorAll('[data-run]')) b.onclick = ev => { ev.preventDefault(); runFile(b).catch(e => { b.classList.add('err'); b.title = e.message; }); };
  chrome();   // the dialog and the toasts of the shared page (app/base/core.js)
  propWire();
  for (const b of document.querySelectorAll('[data-cancel]')) b.onclick = async () => {
    try { await post('api/admin/request/cancel', {id: b.dataset.cancel}); route(); } catch (e) { b.title = e.message; b.classList.add('danger'); }
  };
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
  pops(null);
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
      $('#homeT').textContent = CAT.title;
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
    else if (p[0] === 'admin' && p.length === 1 && (CAT.dev_roles || CAT.account)) await adminView();
    else if (p[0] === 'objects' && p.length === 1) await objectsView();
    else if (p.length) throw new Error('not found');
    else listView();
  } catch (e) {
    if (me !== route.seq) return;   // another page was asked since: this one shows nothing
    const missing = e.message === 'not found' || e instanceof URIError;
    crumbs([['Datasets', '/']]);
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
