// MeteorLink Catalog: the page of the site. It only reads: every request is a GET, nothing is sent to the server.
// Five views, chosen by the address (stable: a publication may cite it):   /   the datasets and their timeline;
// /c/<campaign>   one campaign;   /d/<dataset>   one dataset;   /d/<dataset>/v<n>   one of its versions;
// /d/<dataset>/<session>?g=<frame>   the viewer of one session. The timelines are in timeline.js.
// /h/<fingerprint> is answered by the server, which leads to what has it. The old addresses #/d/... still work.
// Everything shown comes from the server as data and is written with esc(): no text of a description is ever HTML.
// The look is that of MeteorLink Campaign: ui/base.css (header, buttons, tiles, tables, bubbles), ui/icons.js, and
// ui/settings.js for the theme and the interface size.

import { icon } from '/ui/icons.js';
import { uiSettings } from '/ui/settings.js';
import { overview, lanes, period, campaignSpan, hide as hideTip } from '/catalog/timeline.js';

const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const tok = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const utc = (t, ms) => t == null || !isFinite(t) ? '' : new Date(t * 1000).toISOString().replace('T', ' ').slice(0, ms ? 23 : 19) + ' UTC';
const day = t => t == null || !isFinite(t) ? '' : new Date(t * 1000).toISOString().slice(0, 10);
const days = (a, b) => day(a) + (day(b) && day(b) !== day(a) ? ' → ' + day(b) : '');
const size = b => b >= 1e12 ? (b / 1e12).toFixed(2) + ' TB' : b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b >= 1e6 ? (b / 1e6).toFixed(1) + ' MB' : Math.round(b / 1e3) + ' kB';
const dur = s => s >= 3600 ? (s / 3600).toFixed(1) + ' h' : s >= 60 ? Math.round(s / 60) + ' min' : Math.round(s) + ' s';
const num = n => (n || 0).toLocaleString('en');
const plural = (n, w) => num(n) + ' ' + w + (n === 1 ? '' : 's');
const GT_COLOR = {'meteor': '--c-meteor', 'false positive': '--c-false', 'plane': '--c-plane', 'satellite': '--c-satellite', 'star': '--c-star', 'other': '--c-other'};
const fpShort = fp => fp ? fp.slice(7, 19) : '';

// the role of the page: chosen in the header while the server runs with --dev-roles (development, before LDAP)
let ROLE = localStorage.getItem('catalog_role') === 'admin' ? 'admin' : 'visitor';
const admin = () => !!(CAT && CAT.dev_roles && ROLE === 'admin');
const roleHeaders = () => admin() ? {'X-Catalog-Role': 'admin'} : {};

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
  $('#roleW').hidden = !(CAT && CAT.dev_roles);
  $('#roleT').textContent = ROLE === 'admin' ? 'Admin' : 'Visitor';
  $('#roleI').setAttribute('name', ROLE === 'admin' ? 'shield-check' : 'user');
  $('#roleW [data-pop]').classList.toggle('adminrole', ROLE === 'admin');
  for (const b of document.querySelectorAll('[data-role]')) b.setAttribute('aria-pressed', String(b.dataset.role === ROLE));
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-role]');
  if (!b || b.dataset.role === ROLE) return;
  ROLE = b.dataset.role; localStorage.setItem('catalog_role', ROLE); roleUi(); route();
});

let CAT = null;          // the list of datasets, events and campaigns
let V = null;            // the viewer of the session shown, null on the other views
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
    const on = b.dataset.pop === open;
    $('#' + b.dataset.pop).hidden = !on; b.setAttribute('aria-expanded', String(on));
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
      <h1 class="title">${esc(CAT.title)}</h1>${CAT.summary ? `<p class="lead">${esc(CAT.summary)}</p>` : ''}</div>
      <div class="stats">${tile('Datasets', num(ds.length))}${tile('Sessions', num(ds.reduce((a, d) => a + d.sessions, 0)))}
        ${tile('Recorded', dur(hours * 3600))}${tile('Frames', num(ds.reduce((a, d) => a + d.frames, 0)), '', 'small')}
        ${tile('Volume', size(ds.reduce((a, d) => a + d.bytes, 0)), '', 'small')}</div></section>
    <div class="filters" role="search">
      <label class="search">${icon('search')}<input id="f_text" type="search" placeholder="Search: camera, place, format…" aria-label="Search the datasets"></label>
      ${Object.keys(CAT.events).length ? `<select id="f_event" aria-label="Event">${opts(CAT.events, 'All events')}</select>` : ''}
      ${Object.keys(CAT.campaigns).length ? `<select id="f_campaign" aria-label="Campaign">${opts(CAT.campaigns, 'All campaigns')}</select>` : ''}
      <span class="count" id="f_count"></span>
    </div><div class="cards" id="cards"></div>`;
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

function cards() {
  const f = listView.filter, words = f.text.toLowerCase().split(/\s+/).filter(Boolean);
  const hay = d => [d.id, d.title, d.summary, d.format, d.platform, d.license, evTitle(d.event), caTitle(d.campaign)].join(' ').toLowerCase();
  const keep = d => (!f.event || d.event === f.event) && (!f.campaign || d.campaign === f.campaign) && words.every(w => hay(d).includes(w));
  const ds = CAT.datasets.filter(keep);
  if (listView.tl) listView.tl.dim(keep);   // the timeline fades what the filters leave out
  $('#f_count').textContent = ds.length === CAT.datasets.length ? plural(ds.length, 'dataset') : `${ds.length} of ${plural(CAT.datasets.length, 'dataset')}`;
  $('#cards').innerHTML = ds.map(card).join('')
    || `<div class="empty">${icon('search')}<b>No dataset matches.</b><span>Try fewer words, or all the events and campaigns.</span></div>`;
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
async function campaignView(id) {
  const c = await api('api/campaign?id=' + encodeURIComponent(id)), ds = c.datasets;
  crumbs([['Datasets', '/'], [c.title]]);
  const [a, b] = campaignSpan(c, ds);   // as on the timelines: its dates, stretched to its recordings
  const hours = ds.reduce((x, d) => x + hoursOf(d), 0), addr = location.origin + '/c/' + c.id;
  const evs = Object.values(c.events || {});
  const list = (ic, title, xs) => xs && xs.length ? `<div class="panel"><h3>${icon(ic)}${esc(title)}</h3><ul class="plain">${xs.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : '';
  view().innerHTML = `<section class="dhead"><div>
      <span class="kicker">${icon('map-pin', 'sm')}Campaign</span><h1 class="title">${esc(c.title)}</h1>
      ${c.summary ? `<p class="lead">${esc(c.summary)}</p>` : ''}
      <div class="chips">${chip(period(a, b), '', 'calendar')}${chip(c.place, '', 'map-pin')}${evs.map(e => chip(e.title, 'ev', 'sparkles')).join('')}</div>
      <div class="actions"><button class="btn" type="button" data-copy="${esc(addr)}">${icon('link')}Copy the address</button></div>
    </div></section>
    <div class="grid kpis">${tile('Datasets', num(ds.length))}${tile('Sessions', num(ds.reduce((x, d) => x + d.sessions, 0)))}
      ${tile('Recorded', dur(hours * 3600))}${tile('Frames', num(ds.reduce((x, d) => x + d.frames, 0)))}
      ${tile('Size', size(ds.reduce((x, d) => x + d.bytes, 0)))}${tile('Labelled objects', num(ds.reduce((x, d) => x + d.labels, 0)))}</div>
    <section class="tlh panel" id="tlc" aria-label="Nights of the campaign"></section>
    ${[list('users', 'Team', c.team), list('file-text', 'Publications', c.publications)].join('').replace(/^(.+)$/s, '<div class="panels">$1</div>')}
    <h2>${icon('database', 'sm')}Datasets</h2><div class="cards">${ds.map(card).join('')}</div>`;
  lanes($('#tlc'), c);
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
  const thumbPanel = !admin() ? '' : `<h2>${icon('image', 'sm')}Thumbnail ${chip('admin', 'warn', 'shield-check')}</h2><div class="panel">
      <p class="note">${T ? `Chosen on ${esc((T.utc || '').slice(0, 10))}: session ${esc(T.session)}, frames ${T.first + 1} to ${T.last + 1}, ${esc(T.mode)}${T.crop ? ', cropped' : ''}.`
        : CAT.composites ? 'The default one: the first meteor labelled in the ground truth with its whole trail, else the middle frame of the first session.'
        : 'The middle frame of the first session: composite images need numpy on the server.'}</p>
      <div class="actions">${first ? `<a class="btn" href="/d/${esc(d.id)}/${esc(T ? T.session : first.id)}${T ? '?g=' + T.first : ''}">${icon('image')}Choose it in the viewer</a>` : ''}
        ${T ? `<button class="btn" type="button" id="t_reset">${icon('rotate-ccw')}Back to the default</button>` : ''}</div></div>`;
  view().innerHTML = `<section class="dhead"><div>
      <span class="kicker">${icon('database', 'sm')}Dataset</span><h1 class="title">${esc(d.title)}</h1>
      ${d.summary ? `<p class="lead">${esc(d.summary)}</p>` : ''}
      <div class="chips">${chip(evTitle(d.event) || (d.event_info || {}).title, 'ev', 'sparkles')}${d.campaign_info ? `<a class="chip link" href="/c/${esc(d.campaign)}" title="The page of the campaign">${icon('map-pin', 'sm')}${esc(d.campaign_info.title)}</a>` : ''}
        ${chip(d.platform, '', 'telescope')}${chip(d.license || 'licence not stated', '', 'file-text')}${verChip(d, vs.length)}</div>
      <div class="actions">${first ? `<a class="btn primary" href="/d/${esc(d.id)}/${esc(first.id)}">${icon('play')}Open the viewer</a>` : ''}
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
      ${d.sessions.map(s => `<tr><td><a class="open" href="/d/${esc(d.id)}/${esc(s.id)}">${icon('circle-play', 'sm')}${esc(s.title || s.id)}</a></td>
        <td class="mono opt">${utc(s.start_utc)}</td><td class="num">${dur(s.end_utc - s.start_utc)}</td><td class="mono num">${num(s.frames)}</td>
        <td class="mono opt">${s.width}×${s.height} ${esc(s.pixel_format)} · ${s.fps} fps</td><td class="mono num opt">${size(s.bytes)}</td><td class="mono num">${num(s.labels)}</td></tr>`).join('')}
      </tbody></table></div>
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
        </dl></div>${thumbPanel}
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

// ---- one session: image, timeline, objects ----
async function sessionView(did, sid, g0) {
  const [d, s] = await Promise.all([api('api/dataset?id=' + encodeURIComponent(did)), api(`api/session?d=${encodeURIComponent(did)}&s=${encodeURIComponent(sid)}`)]);
  crumbs([['Datasets', '/'], [d.title, '/d/' + d.id], [s.title]]);
  const nDet = s.detected.filter(t => t.type === 'meteor').length, nAll = s.detected.length - nDet;
  view().innerHTML = `<div class="vhead"><h1 class="title">${esc(s.title)}</h1><span class="note">${esc(d.title)} · ${utc(s.start_utc)} · ${dur(s.end_utc - s.start_utc)}
      · ${s.w}×${s.h} ${esc(s.fmt)} · ${s.fps} fps</span></div>
    <div class="viewer"><div class="stagebox">
      <div class="stage"><canvas id="img" width="${s.w}" height="${s.h}" role="img" aria-label="Frame of the session"></canvas></div>
      <div class="transport">
        <button class="btn hicon" id="b_first" title="First frame (Home)">${icon('skip-back')}</button>
        <button class="btn hicon" id="b_prev" title="Previous frame (←, Shift+← 1 s)">${icon('step-back')}</button>
        <button class="btn primary" id="b_play" title="Play / pause (space)">${icon('play')}<span>Play</span></button>
        <button class="btn hicon" id="b_next" title="Next frame (→, Shift+→ 1 s)">${icon('step-forward')}</button>
        <button class="btn hicon" id="b_last" title="Last frame (End)">${icon('skip-forward')}</button>
        <span class="grow"><input type="range" id="pos" min="0" max="${Math.max(0, s.total - 1)}" value="0" aria-label="Frame"></span>
        <span class="where" id="where"></span></div>
      <canvas id="tl" height="48" title="The whole session: recording bands, labelled objects (top), FMDT detections (bottom). Click to go there."></canvas>
      <div class="tb"><label>${icon('sun', 'sm')}Gain <select id="gain"><option value="0">×1</option><option value="1">×2</option><option value="2">×4</option><option value="3">×8</option><option value="4">×16</option></select></label>
        <label>${icon('zoom-in', 'sm')}Size <select id="scale"><option value="1">full</option><option value="2" selected>1/2</option><option value="4">1/4</option></select></label>
        <span class="sep"></span><span class="note" id="meta"></span></div>
    </div><aside class="side">${admin() ? thumbTool() : ''}
      <div class="panel"><h2>${icon('layers', 'sm')}Layers</h2><div class="layers">
        <label><input type="checkbox" id="l_gt" checked><span class="dot" style="background:var(--c-meteor)"></span>Ground truth (${s.ground_truth.length})</label>
        <label><input type="checkbox" id="l_det"><span class="dot" style="background:var(--c-fmdt-meteor)"></span>FMDT meteors (${nDet})</label>
        <label><input type="checkbox" id="l_all"><span class="dot" style="background:var(--c-star)"></span>FMDT stars and noise (${nAll})</label></div></div>
      <div class="panel"><h2>${icon('list', 'sm')}Objects</h2><ul class="objs" id="objs"></ul></div>
      <div class="panel keys-panel"><h2>${icon('keyboard', 'sm')}Keys</h2><ul class="keys"><li><kbd>space</kbd></li><li>play / pause</li>
        <li><kbd>←</kbd> <kbd>→</kbd></li><li>one frame</li><li><kbd>Shift</kbd>+<kbd>←</kbd> <kbd>→</kbd></li><li>one second</li>
        <li><kbd>Home</kbd> <kbd>End</kbd></li><li>first / last frame</li>${admin() && CAT.composites ? '<li><kbd>[</kbd> <kbd>]</kbd></li><li>thumbnail from / to</li>' : ''}</ul></div>
    </aside></div>`;
  V = {did: d.id, sid, s, g: Math.max(0, Math.min(s.total - 1, g0 | 0)), playing: false, img: null, seq: 0};
  if (admin()) {
    const T0 = d.thumbnail && d.thumbnail.session === sid ? d.thumbnail : null;
    V.t = {a: T0 ? T0.first : V.g, b: T0 ? T0.last : Math.min(s.total - 1, V.g + 24), crop: T0 ? T0.crop : null, mode: T0 ? T0.mode : 'trail', drawing: false};
    wireThumbTool();
  }
  $('#pos').addEventListener('input', e => show(+e.target.value));
  $('#b_first').addEventListener('click', () => show(0));
  $('#b_prev').addEventListener('click', () => show(V.g - 1));
  $('#b_next').addEventListener('click', () => show(V.g + 1));
  $('#b_last').addEventListener('click', () => show(s.total - 1));
  $('#b_play').addEventListener('click', play);
  for (const id of ['gain', 'scale']) $('#' + id).addEventListener('change', () => show(V.g));
  for (const id of ['l_gt', 'l_det', 'l_all']) $('#' + id).addEventListener('change', () => { objects(); paint(); timeline(); });
  swipe($('#img'));
  $('#tl').addEventListener('click', e => { const r = e.target.getBoundingClientRect(); show(Math.round((e.clientX - r.left) / r.width * (s.total - 1))); });
  objects(); timeline(); await show(V.g);
}

// ---- the thumbnail of the dataset, chosen by an admin: a stretch of frames, a crop, a composite ----
const TMODES = {max: 'Max', trail: 'Trail', time: 'Time colours'};
const TMODE_HELP = {max: 'every pixel at its brightest: the classic stack', trail: 'the sky, with what got brighter on top: the trail stands out',
                    time: 'the colour of the trail tells when it passed (blue first, red last)'};

function thumbTool() {
  return `<div class="panel thumbtool"><h2>${icon('image', 'sm')}Thumbnail ${chip('admin', 'warn', 'shield-check')}</h2>
    ${CAT.composites ? `<div class="trow"><span class="l">From</span><span class="mono" id="t_a"></span><button class="btn small" type="button" id="t_seta" title="The frame shown ([)">${icon('arrow-down', 'sm')}Here</button></div>
    <div class="trow"><span class="l">To</span><span class="mono" id="t_b"></span><button class="btn small" type="button" id="t_setb" title="The frame shown (])">${icon('arrow-down', 'sm')}Here</button></div>
    <div class="trow"><span class="l">Crop</span><span class="mono" id="t_c"></span><button class="btn small" type="button" id="t_draw" title="Draw a frame on the image (4:3)">${icon('crosshair', 'sm')}Draw</button>
      <button class="btn small" type="button" id="t_whole" title="The whole image">${icon('maximize', 'sm')}Whole</button></div>
    <span class="seg" role="group" aria-label="Composite">${Object.entries(TMODES).map(([m, t]) => `<button type="button" data-tmode="${m}" title="${esc(TMODE_HELP[m])}">${t}</button>`).join('')}</span>
    <div class="tprev" id="t_box" hidden><canvas id="t_prev"></canvas></div><p class="note" id="t_note"></p>
    <div class="actions"><button class="btn" type="button" id="t_show">${icon('eye')}Preview</button><button class="btn primary" type="button" id="t_save">${icon('check')}Use as thumbnail</button></div>`
    : '<p class="note">Composite images need numpy on the server (requirements.txt): the thumbnail is the middle frame of the first session.</p>'}</div>`;
}

function thumbState() {
  const t = V.t, s = V.s;
  $('#t_a').textContent = num(t.a + 1); $('#t_b').textContent = num(t.b + 1);
  $('#t_c').textContent = t.crop ? `${t.crop[2]}×${t.crop[3]}` : 'whole';
  $('#t_c').title = t.crop ? `${t.crop[2]}×${t.crop[3]} pixels from ${t.crop[0]}, ${t.crop[1]}` : `the whole image, ${s.w}×${s.h}`;
  $('#t_draw').classList.toggle('primary', t.drawing);
  for (const b of document.querySelectorAll('[data-tmode]')) b.setAttribute('aria-pressed', String(b.dataset.tmode === t.mode));
  const n = t.b - t.a + 1;
  $('#t_note').textContent = n < 1 ? 'The end comes before the start.' : `${num(n)} frames (${dur(n / (s.fps || 25))}): ${TMODE_HELP[t.mode]}.`;
  $('#t_note').classList.toggle('err', n < 1);
  paint(); timeline();
}

function wireThumbTool() {
  if (!CAT.composites) return;
  const t = V.t;
  $('#t_seta').addEventListener('click', () => { t.a = V.g; if (t.b < t.a) t.b = t.a; thumbState(); });
  $('#t_setb').addEventListener('click', () => { t.b = V.g; if (t.a > t.b) t.a = t.b; thumbState(); });
  $('#t_draw').addEventListener('click', () => { t.drawing = !t.drawing; $('#img').style.touchAction = t.drawing ? 'none' : 'pan-y'; thumbState(); });
  $('#t_whole').addEventListener('click', () => { t.crop = null; t.drawing = false; $('#img').style.touchAction = 'pan-y'; thumbState(); });
  for (const b of document.querySelectorAll('[data-tmode]')) b.addEventListener('click', () => { t.mode = b.dataset.tmode; thumbState(); });
  let seq = 0;   // the last preview asked is the one shown
  const q = () => `d=${encodeURIComponent(V.did)}&s=${encodeURIComponent(V.sid)}&a=${t.a}&b=${t.b}&m=${t.mode}` + (t.crop ? `&x=${t.crop[0]}&y=${t.crop[1]}&w=${t.crop[2]}&h=${t.crop[3]}` : '');
  $('#t_show').addEventListener('click', async () => {
    const btn = $('#t_show'), me = V, t0 = performance.now(), my = ++seq;
    btn.classList.add('busy'); $('#t_note').textContent = 'Reading the frames…';
    try {
      const r = await fetch('/api/composite.png?' + q(), {headers: roleHeaders()});
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || 'error ' + r.status);
      const img = await createImageBitmap(await r.blob());
      if (V !== me || my !== seq) return;
      const c = $('#t_prev'); c.width = img.width; c.height = img.height; c.getContext('2d').drawImage(img, 0, 0);
      $('#t_box').hidden = false;
      $('#t_note').classList.remove('err');
      $('#t_note').textContent = `The thumbnail would be this one: ${img.width}×${img.height}, made in ${((performance.now() - t0) / 1000).toFixed(1)} s.`;
    } catch (e) { if (V === me && my === seq) { $('#t_note').textContent = e.message; $('#t_note').classList.add('err'); } }
    finally { if (my === seq) btn.classList.remove('busy'); }
  });
  $('#t_save').addEventListener('click', async () => {
    const btn = $('#t_save'), me = V;
    if (btn.classList.contains('busy')) return;   // a double click keeps it once
    btn.classList.add('busy');
    try {
      await post('api/thumbnail', {d: V.did, session: V.sid, first: t.a, last: t.b, crop: t.crop, mode: t.mode});
      THUMBV = Date.now();
      if (V !== me) return;
      $('#t_note').classList.remove('err'); $('#t_note').textContent = 'Kept: the card and the page of the dataset show it now.';
    } catch (e) { if (V === me) { $('#t_note').textContent = e.message; $('#t_note').classList.add('err'); } }
    finally { btn.classList.remove('busy'); }
  });
  // a frame drawn on the image, 4:3, from the point pressed to the point released
  const c = $('#img');
  const at = e => { const r = c.getBoundingClientRect(); return [(e.clientX - r.left) * c.width / r.width, (e.clientY - r.top) * c.height / r.height]; };
  let p0 = null, before = null;
  c.addEventListener('pointerdown', e => { if (!t.drawing) return; p0 = at(e); before = t.crop; c.setPointerCapture(e.pointerId); e.preventDefault(); });
  c.addEventListener('pointermove', e => {
    if (!t.drawing || !p0) return;
    const [x1, y1] = at(e);
    if (Math.hypot(x1 - p0[0], y1 - p0[1]) * c.clientWidth / c.width < 24) { t.crop = before; paint(); return; }   // a click, not a frame
    let w = Math.abs(x1 - p0[0]), h = Math.abs(y1 - p0[1]);
    if (w > h * 4 / 3) h = w * 3 / 4; else w = h * 4 / 3;
    w = Math.min(w, c.width, c.height * 4 / 3); h = w * 3 / 4;
    const x = Math.max(0, Math.min(c.width - w, x1 < p0[0] ? p0[0] - w : p0[0])), y = Math.max(0, Math.min(c.height - h, y1 < p0[1] ? p0[1] - h : p0[1]));
    t.crop = [Math.round(x), Math.round(y), Math.max(16, Math.round(w)), Math.max(16, Math.round(h))];
    paint();
  });
  c.addEventListener('pointerup', () => { if (!p0) return; p0 = null; t.drawing = false; c.style.touchAction = 'pan-y'; thumbState(); });
  thumbState();
}

// on a phone: a horizontal swipe on the image moves through the frames (a short one: one frame)
function swipe(el) {
  let x0 = null, g0 = 0;
  el.style.touchAction = 'pan-y';   // the page still scrolls up and down
  el.addEventListener('pointerdown', e => { if (V.t && V.t.drawing) return; x0 = e.clientX; g0 = V.g; });
  el.addEventListener('pointermove', e => {
    if (x0 === null || !V || (V.t && V.t.drawing)) return;
    const n = Math.round((x0 - e.clientX) / 12);
    if (n && V.g !== g0 + n) show(g0 + n);
  });
  for (const t of ['pointerup', 'pointercancel', 'pointerleave']) el.addEventListener(t, () => { x0 = null; });
}

function shown() {   // the objects of the layers that are ticked: [{g0, g1, x0, y0, x1, y1, color, text, pts}]
  const s = V.s, out = [];
  if ($('#l_gt').checked) for (const m of s.ground_truth) out.push({g0: m.gbeg, g1: m.gend, x0: m.xbeg, y0: m.ybeg, x1: m.xend, y1: m.yend,
    tk: GT_COLOR[m.class] || '--c-other', text: 'G' + m.num + ' ' + m.class + (m.note ? ' · ' + m.note : ''), gt: true});
  for (const t of s.detected) if (t.type === 'meteor' ? $('#l_det').checked : $('#l_all').checked) out.push({g0: t.gbeg, g1: t.gend, x0: t.xbeg, y0: t.ybeg,
    x1: t.xend, y1: t.yend, pts: t.pts, tk: t.type === 'meteor' ? '--c-fmdt-meteor' : t.type === 'star' ? '--c-star' : '--c-noise', text: 'FMDT ' + t.type + ' #' + t.tid});
  for (const o of out) o.color = tok(o.tk);   // the canvases need the value, in the theme of now
  return out.sort((a, b) => a.g0 - b.g0);
}

function objects() {
  const o = shown().filter(x => x.gt || x.text.startsWith('FMDT meteor'));
  $('#objs').innerHTML = o.map(x => `<li><button data-g="${x.g0}" aria-current="false"><span class="dot" style="background:var(${esc(x.tk)})"></span>${esc(x.text)} <span class="muted mono">${x.g1 - x.g0 + 1} fr</span></button></li>`).join('')
    || '<li class="note">Nothing in the layers that are ticked.</li>';
  $('#objs').onclick = e => { const b = e.target.closest('button'); if (b) show(+b.dataset.g); };
}

function timeline() {
  const c = $('#tl'), s = V.s, w = c.width = c.clientWidth * devicePixelRatio, h = c.height = c.clientHeight * devicePixelRatio, x = c.getContext('2d');
  const px = g => g / Math.max(1, s.total - 1) * w;
  x.clearRect(0, 0, w, h);
  s.bands.forEach(([g, n], i) => { x.fillStyle = tok(i % 2 ? '--tl-band-b' : '--tl-band-a'); x.fillRect(px(g), 0, Math.max(1, px(g + n) - px(g)), h); });
  for (const o of shown()) { x.fillStyle = o.color; x.fillRect(px(o.g0), o.gt ? 2 : h / 2 + 2, Math.max(2 * devicePixelRatio, px(o.g1) - px(o.g0)), h / 2 - 4); }
  if (V.t && CAT.composites) {   // the stretch of the thumbnail
    x.globalAlpha = .3; x.fillStyle = tok('--warn'); x.fillRect(px(V.t.a), 0, Math.max(2 * devicePixelRatio, px(V.t.b) - px(V.t.a)), h); x.globalAlpha = 1;
  }
  x.fillStyle = tok('--tl-playhead'); x.fillRect(px(V.g) - devicePixelRatio, 0, 2 * devicePixelRatio, h);
}

function paint() {
  if (!V || !V.img) return;
  const c = $('#img'), x = c.getContext('2d');
  x.drawImage(V.img, 0, 0, c.width, c.height);
  const k = c.width / Math.max(1, c.clientWidth);   // canvas pixels per pixel on the screen: lines and text the same size whatever the camera
  x.lineWidth = 2 * k; x.font = `600 ${uiSettings.px(12) * k}px system-ui, sans-serif`;
  for (const o of shown()) {
    if (V.g < o.g0 || V.g > o.g1 || o.x0 == null) continue;
    x.strokeStyle = x.fillStyle = o.color; x.beginPath();
    const p = o.pts && o.pts.length > 1 ? o.pts.map(q => [q[1], q[2]]) : [[o.x0, o.y0], [o.x1 ?? o.x0, o.y1 ?? o.y0]];
    p.forEach(([a, b], i) => i ? x.lineTo(a, b) : x.moveTo(a, b)); x.stroke();
    x.fillText(o.text, Math.min(c.width - x.measureText(o.text).width - 4 * k, p[0][0] + 6 * k), Math.max(14 * k, p[0][1] - 6 * k));
  }
  const cr = V.t && V.t.crop;
  if (cr) {   // the crop of the thumbnail: the rest dimmed
    x.fillStyle = 'rgba(0, 0, 0, .5)';
    x.fillRect(0, 0, c.width, cr[1]); x.fillRect(0, cr[1] + cr[3], c.width, c.height - cr[1] - cr[3]);
    x.fillRect(0, cr[1], cr[0], cr[3]); x.fillRect(cr[0] + cr[2], cr[1], c.width - cr[0] - cr[2], cr[3]);
    x.setLineDash([6 * k, 4 * k]); x.strokeStyle = tok('--warn'); x.lineWidth = 2 * k; x.strokeRect(cr[0], cr[1], cr[2], cr[3]); x.setLineDash([]);
  }
}

async function show(g) {
  if (!V) return;
  const me = V, s = V.s, seq = ++V.seq;
  V.g = g = Math.max(0, Math.min(s.total - 1, g | 0));
  $('#pos').value = g;
  const r = await fetch(`/api/frame.png?d=${encodeURIComponent(V.did)}&s=${encodeURIComponent(V.sid)}&g=${g}&gain=${$('#gain').value}&scale=${$('#scale').value}`);
  if (V !== me || seq !== V.seq) return null;   // a newer frame was asked meanwhile, or another session opened
  if (!r.ok) { $('#meta').innerHTML = '<span class="err">This frame cannot be shown now.</span>'; return false; }
  const meta = JSON.parse(r.headers.get('X-Frame-Meta') || '{}'), img = await createImageBitmap(await r.blob());
  if (V !== me || seq !== V.seq) return null;
  V.img = img;
  $('#where').textContent = `${utc(meta.utc, true)} · ${num(g + 1)} / ${num(s.total)}`;
  $('#meta').textContent = `shown from ${meta.black} to ${meta.white} (of 255)`;
  for (const b of document.querySelectorAll('#objs button')) b.setAttribute('aria-current', String(+b.dataset.g === g));
  history.replaceState(null, '', `/d/${V.did}/${V.sid}?g=${g}`);
  paint(); timeline();
  return true;
}

function playButton() { $('#b_play').innerHTML = V.playing ? icon('pause') + '<span>Pause</span>' : icon('play') + '<span>Play</span>'; }

async function play() {
  V.playing = !V.playing; playButton();
  if (!V.playing) return;
  const me = V, token = V.playTok = {};   // a newer play (pause then play at once) takes over: this loop leaves quietly
  while (V === me && me.playTok === token && V.playing && V.g < V.s.total - 1) {
    if (await show(V.g + 1) === false) break;   // a frame that fails stops the play (null: another one was asked, go on)
  }
  if (V === me && me.playTok === token) { V.playing = false; playButton(); }
}

addEventListener('keydown', e => {
  const t = e.target instanceof Element ? e.target : document.body;
  // [ and ]: the start and the end of the thumbnail; before the test of the modifiers (AltGr or Option on an AZERTY keyboard)
  if (V && V.t && CAT.composites && (e.key === '[' || e.key === ']') && !e.metaKey && !t.closest('header, .pop') && !/^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName)) {
    e.preventDefault(); $(e.key === '[' ? '#t_seta' : '#t_setb').click(); return;
  }
  if (!V || e.ctrlKey || e.metaKey || e.altKey || t.closest('header, .pop') || (/^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName) && t.id !== 'pos')) return;
  if (e.key === ' ' && /^(BUTTON|A)$/.test(t.tagName)) return;   // space on a button presses it
  const step = e.shiftKey ? Math.max(1, Math.round(V.s.fps || 25)) : 1;
  if (e.key === 'ArrowLeft') { e.preventDefault(); show(V.g - step); }
  else if (e.key === 'ArrowRight') { e.preventDefault(); show(V.g + step); }
  else if (e.key === 'Home') { e.preventDefault(); show(0); }
  else if (e.key === 'End') { e.preventDefault(); show(V.s.total - 1); }
  else if (e.key === ' ') { e.preventDefault(); play(); }
});
addEventListener('resize', () => { if (V) { paint(); timeline(); } });
uiSettings.subscribe(() => { if (V) { paint(); timeline(); } });   // the colours of the canvases follow the theme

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
    ${v.sessions.map(s => `<tr><td>${now[s.id] ? `<a class="open" href="/d/${esc(d.id)}/${esc(s.id)}">${icon('circle-play', 'sm')}${esc(now[s.id].title || s.id)}</a>` : esc(s.id)}</td>
      <td class="mono" title="${esc(s.fingerprint)}">${esc(fpShort(s.fingerprint))}</td>
      <td>${s.still ? chip('unchanged, served', 'ok') : now[s.id] ? chip('changed since', 'warn') : chip('no longer served')}</td></tr>`).join('')}
    </tbody></table></div>
    <p class="note">A fingerprint is a SHA-256 of the frames as the camera gave them and of their times: the same recordings
    give the same fingerprint, raw or compressed. <a href="/h/${esc(fpShort(v.fingerprint))}">/h/${esc(fpShort(v.fingerprint))}</a> leads here.</p>`;
}

// ---- which view ----
const OLD_RE = /^\/(d\/[a-z0-9][a-z0-9-]{0,63}(\/[a-z0-9][a-z0-9-]{0,63})?)?$/;   // #/  #/d/<id>  #/d/<id>/<session>

async function route() {
  if (V) V.playing = false;
  V = null;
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
    else if (p[0] === 'd' && p[2]) await sessionView(p[1], p[2], +new URLSearchParams(location.search).get('g') || 0);
    else if (p[0] === 'd' && p[1]) await datasetView(p[1]);
    else if (p[0] === 'c' && p[1] && !p[2]) await campaignView(p[1]);
    else if (p.length) throw new Error('not found');
    else listView();
  } catch (e) {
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
