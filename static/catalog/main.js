// MeteorLink Catalog: the page of the site. It only reads: every request is a GET, nothing is sent to the server.
// Three views, chosen by the address after #:   #/   the datasets;   #/d/<dataset>   one dataset;
// #/d/<dataset>/<session>?g=<frame>   the viewer of one session.
// Everything shown comes from the server as data and is written with esc(): no text of a description is ever HTML.

const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const tok = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const utc = (t, ms) => t == null ? '' : new Date(t * 1000).toISOString().replace('T', ' ').slice(0, ms ? 23 : 19) + ' UTC';
const day = t => t == null ? '' : new Date(t * 1000).toISOString().slice(0, 10);
const size = b => b >= 1e12 ? (b / 1e12).toFixed(2) + ' TB' : b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b >= 1e6 ? (b / 1e6).toFixed(1) + ' MB' : Math.round(b / 1e3) + ' kB';
const dur = s => s >= 3600 ? (s / 3600).toFixed(1) + ' h' : s >= 60 ? Math.round(s / 60) + ' min' : Math.round(s) + ' s';
const GT_COLOR = {'meteor': '--c-meteor', 'false positive': '--c-false', 'plane': '--c-plane', 'satellite': '--c-satellite', 'star': '--c-star', 'other': '--c-other'};

async function api(path) {
  const r = await fetch(path, {headers: {Accept: 'application/json'}});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || 'error ' + r.status);
  return j;
}

let CAT = null;          // the list of datasets, events and campaigns
let V = null;            // the viewer of the session shown, null on the other views
const view = () => $('#view');

function crumbs(parts) {   // [[text, address]], the last one without address
  $('#crumbs').innerHTML = parts.map(([t, h]) => h ? `<a href="${esc(h)}">${esc(t)}</a>` : esc(t)).join(' › ');
  document.title = parts.length ? parts[parts.length - 1][0] + ' · MeteorLink Catalog' : 'MeteorLink Catalog';
}

// ---- the datasets ----
function listView() {
  const f = listView.filter;
  const opts = (o, all) => `<option value="">${all}</option>` + Object.values(o).map(x => `<option value="${esc(x.id)}">${esc(x.title)}</option>`).join('');
  crumbs([]);
  view().innerHTML = `<p class="lead">${esc(CAT.summary)}</p>
    <div class="filters">
      <label>Event<select id="f_event">${opts(CAT.events, 'All events')}</select></label>
      <label>Campaign<select id="f_campaign">${opts(CAT.campaigns, 'All campaigns')}</select></label>
      <label>Search<input id="f_text" type="search" placeholder="camera, place, format…"></label>
      <span class="note" id="f_count"></span>
    </div><div class="cards" id="cards"></div>`;
  $('#f_event').value = f.event; $('#f_campaign').value = f.campaign; $('#f_text').value = f.text;
  for (const id of ['f_event', 'f_campaign', 'f_text']) $('#' + id).addEventListener('input', () => {
    Object.assign(f, {event: $('#f_event').value, campaign: $('#f_campaign').value, text: $('#f_text').value}); cards(); });
  cards();
}
listView.filter = {event: '', campaign: '', text: ''};

function cards() {
  const f = listView.filter, words = f.text.toLowerCase().split(/\s+/).filter(Boolean);
  const hay = d => [d.id, d.title, d.summary, d.format, d.platform, (CAT.events[d.event] || {}).title, (CAT.campaigns[d.campaign] || {}).title].join(' ').toLowerCase();
  const ds = CAT.datasets.filter(d => (!f.event || d.event === f.event) && (!f.campaign || d.campaign === f.campaign) && words.every(w => hay(d).includes(w)));
  $('#f_count').textContent = ds.length + ' of ' + CAT.datasets.length + ' dataset(s)';
  $('#cards').innerHTML = ds.map(d => `<a class="card" href="#/d/${esc(d.id)}"><h3>${esc(d.title)}</h3>
    ${d.summary ? `<p>${esc(d.summary)}</p>` : ''}
    <p class="note">${day(d.start_utc)}${day(d.end_utc) !== day(d.start_utc) ? ' → ' + day(d.end_utc) : ''} · ${d.sessions} session(s) · ${d.frames.toLocaleString('en')} frames · ${size(d.bytes)}</p>
    <p class="note">${d.width || '?'}×${d.height || '?'} ${esc(d.pixel_format || '')} · ${esc(d.format)}${d.labels ? ' · ' + d.labels + ' labelled object(s)' : ''}</p>
    <div class="tags">${d.event ? `<span class="tag ev">${esc((CAT.events[d.event] || {}).title)}</span>` : ''}${d.campaign ? `<span class="tag">${esc((CAT.campaigns[d.campaign] || {}).title)}</span>` : ''}
      ${d.platform ? `<span class="tag">${esc(d.platform)}</span>` : ''}${d.license ? `<span class="tag">${esc(d.license)}</span>` : ''}</div></a>`).join('')
    || '<p class="note">No dataset matches.</p>';
}

// ---- one dataset ----
const facts = o => Object.entries(o || {}).map(([k, v]) => `<dt>${esc(k.replace(/_/g, ' '))}</dt><dd>${esc(Array.isArray(v) ? v.join(', ') : typeof v === 'object' ? JSON.stringify(v) : v)}</dd>`).join('');

async function datasetView(id) {
  const d = await api('api/dataset?id=' + encodeURIComponent(id));
  crumbs([['Datasets', '#/'], [d.title]]);
  const doi = d.doi ? `<a href="https://doi.org/${esc(encodeURI(d.doi))}" rel="noopener">${esc(d.doi)}</a>` : '<span class="muted">none yet</span>';
  const block = (title, o) => o && Object.keys(o).length ? `<h2>${title}</h2><dl class="facts">${facts(o)}</dl>` : '';
  const about = (title, o) => o ? `<h2>${title}: ${esc(o.title)}</h2>${o.summary ? `<p class="lead">${esc(o.summary)}</p>` : ''}<dl class="facts">${facts(Object.fromEntries(Object.entries(o).filter(([k]) => !['id', 'title', 'summary'].includes(k))))}</dl>` : '';
  view().innerHTML = `<h2>Dataset</h2><p class="lead"><b>${esc(d.title)}</b>${d.summary ? ' — ' + esc(d.summary) : ''}</p>
    <dl class="facts"><dt>identifier</dt><dd class="mono">${esc(d.id)}</dd><dt>DOI</dt><dd>${doi}</dd><dt>licence</dt><dd>${esc(d.license || 'not stated')}</dd>
      ${d.cite ? `<dt>how to cite</dt><dd>${esc(d.cite)}</dd>` : ''}${d.owner ? `<dt>owner</dt><dd>${esc(d.owner)}</dd>` : ''}${d.platform ? `<dt>platform</dt><dd>${esc(d.platform)}</dd>` : ''}</dl>
    <h2>Sessions</h2><table class="sessions"><thead><tr><th>session</th><th>start</th><th>duration</th><th>frames</th><th>image</th><th>size</th><th>labelled</th></tr></thead><tbody>
    ${d.sessions.map(s => `<tr><td><a href="#/d/${esc(d.id)}/${esc(s.id)}">${esc(s.title || s.id)}</a></td><td class="mono">${utc(s.start_utc)}</td><td>${dur(s.end_utc - s.start_utc)}</td>
      <td class="mono">${s.frames.toLocaleString('en')}</td><td class="mono">${s.width}×${s.height} ${esc(s.pixel_format)} · ${s.fps} fps</td><td class="mono">${size(s.bytes)}</td><td class="mono">${s.labels}</td></tr>`).join('')}
    </tbody></table>
    ${block('Sensor', d.sensor)}${block('Optics', d.optics)}${block('Settings', d.settings)}${block('Position', d.position)}
    ${about('Event', d.event_info)}${about('Campaign', d.campaign_info)}
    <h2>Reading the files</h2><p class="lead">Format: <b class="mono">${esc(d.reader.name)}</b> — ${esc(d.reader.description)}. With the MeteorLink Python package:</p>
    <pre class="code">${esc(d.reader.example)}</pre>`;
}

// ---- one session: image, timeline, objects ----
async function sessionView(did, sid, g0) {
  const [d, s] = await Promise.all([api('api/dataset?id=' + encodeURIComponent(did)), api(`api/session?d=${encodeURIComponent(did)}&s=${encodeURIComponent(sid)}`)]);
  crumbs([['Datasets', '#/'], [d.title, '#/d/' + did], [s.title]]);
  view().innerHTML = `<div class="viewer"><div>
      <div class="stage"><canvas id="img" width="${s.w}" height="${s.h}" role="img" aria-label="Frame of the session"></canvas></div>
      <div class="bar"><button class="btn" id="b_prev" title="Previous frame (←)">◀</button><button class="btn" id="b_play" title="Play / pause (space)">▶</button>
        <button class="btn" id="b_next" title="Next frame (→)">▶▏</button>
        <span class="grow"><input type="range" id="pos" min="0" max="${Math.max(0, s.total - 1)}" value="0" aria-label="Frame"></span>
        <span class="mono" id="where"></span></div>
      <canvas id="tl" height="48" title="The whole session: recording bands, labelled objects (top), FMDT detections (bottom). Click to go there."></canvas>
      <div class="bar"><label>Gain <select id="gain"><option value="0">×1</option><option value="1">×2</option><option value="2">×4</option><option value="3">×8</option><option value="4">×16</option></select></label>
        <label>Size <select id="scale"><option value="1">full</option><option value="2" selected>1/2</option><option value="4">1/4</option></select></label>
        <span class="note" id="meta"></span></div>
    </div><aside class="side">
      <h2>Layers</h2><div class="layers">
        <label><input type="checkbox" id="l_gt" checked> Ground truth (${s.ground_truth.length})</label>
        <label><input type="checkbox" id="l_det"> FMDT detections, meteors (${s.detected.filter(t => t.type === 'meteor').length})</label>
        <label><input type="checkbox" id="l_all"> FMDT stars and noise (${s.detected.filter(t => t.type !== 'meteor').length})</label></div>
      <h2>Objects</h2><ul class="objs" id="objs"></ul>
    </aside></div>`;
  V = {did, sid, s, g: Math.max(0, Math.min(s.total - 1, g0 | 0)), playing: false, img: null, seq: 0};
  $('#pos').addEventListener('input', e => show(+e.target.value));
  $('#b_prev').addEventListener('click', () => show(V.g - 1));
  $('#b_next').addEventListener('click', () => show(V.g + 1));
  $('#b_play').addEventListener('click', play);
  for (const id of ['gain', 'scale']) $('#' + id).addEventListener('change', () => show(V.g));
  for (const id of ['l_gt', 'l_det', 'l_all']) $('#' + id).addEventListener('change', () => { objects(); paint(); timeline(); });
  $('#tl').addEventListener('click', e => { const r = e.target.getBoundingClientRect(); show(Math.round((e.clientX - r.left) / r.width * (s.total - 1))); });
  objects(); timeline(); await show(V.g);
}

function shown() {   // the objects of the layers that are ticked: [{g0, g1, x0, y0, x1, y1, color, text, pts}]
  const s = V.s, out = [];
  if ($('#l_gt').checked) for (const m of s.ground_truth) out.push({g0: m.gbeg, g1: m.gend, x0: m.xbeg, y0: m.ybeg, x1: m.xend, y1: m.yend,
    color: tok(GT_COLOR[m.class] || '--c-other'), text: 'G' + m.num + ' ' + m.class + (m.note ? ' · ' + m.note : ''), gt: true});
  for (const t of s.detected) if (t.type === 'meteor' ? $('#l_det').checked : $('#l_all').checked) out.push({g0: t.gbeg, g1: t.gend, x0: t.xbeg, y0: t.ybeg,
    x1: t.xend, y1: t.yend, pts: t.pts, color: tok(t.type === 'meteor' ? '--c-fmdt-meteor' : t.type === 'star' ? '--c-star' : '--c-noise'), text: 'FMDT ' + t.type + ' #' + t.tid});
  return out.sort((a, b) => a.g0 - b.g0);
}

function objects() {
  const o = shown().filter(x => x.gt || x.text.startsWith('FMDT meteor'));
  $('#objs').innerHTML = o.map((x, i) => `<li><button data-g="${x.g0}" aria-current="false"><span class="dot" style="background:${esc(x.color)}"></span>${esc(x.text)} <span class="muted mono">· ${x.g1 - x.g0 + 1} fr</span></button></li>`).join('')
    || '<li class="note">Nothing in the layers that are ticked.</li>';
  $('#objs').onclick = e => { const b = e.target.closest('button'); if (b) show(+b.dataset.g); };
}

function timeline() {
  const c = $('#tl'), s = V.s, w = c.width = c.clientWidth * devicePixelRatio, h = c.height = 48 * devicePixelRatio, x = c.getContext('2d');
  const px = g => g / Math.max(1, s.total - 1) * w;
  x.clearRect(0, 0, w, h);
  s.bands.forEach(([g, n], i) => { x.fillStyle = tok(i % 2 ? '--tl-band-b' : '--tl-band-a'); x.fillRect(px(g), 0, Math.max(1, px(g + n) - px(g)), h); });
  for (const o of shown()) { x.fillStyle = o.color; x.fillRect(px(o.g0), o.gt ? 2 : h / 2 + 2, Math.max(2 * devicePixelRatio, px(o.g1) - px(o.g0)), h / 2 - 4); }
  x.fillStyle = tok('--tl-playhead'); x.fillRect(px(V.g) - devicePixelRatio / 2, 0, devicePixelRatio, h);
}

function paint() {
  if (!V || !V.img) return;
  const c = $('#img'), x = c.getContext('2d'), s = V.s;
  x.drawImage(V.img, 0, 0, c.width, c.height);
  x.lineWidth = Math.max(1.5, c.width / 900); x.font = `${Math.max(12, c.width / 80)}px system-ui, sans-serif`;
  for (const o of shown()) {
    if (V.g < o.g0 || V.g > o.g1 || o.x0 == null) continue;
    x.strokeStyle = x.fillStyle = o.color; x.beginPath();
    const p = o.pts && o.pts.length > 1 ? o.pts.map(q => [q[1], q[2]]) : [[o.x0, o.y0], [o.x1 ?? o.x0, o.y1 ?? o.y0]];
    p.forEach(([a, b], i) => i ? x.lineTo(a, b) : x.moveTo(a, b)); x.stroke();
    x.fillText(o.text, Math.min(c.width - 10, p[0][0] + 6), Math.max(14, p[0][1] - 6));
  }
}

async function show(g) {
  if (!V) return;
  const s = V.s, seq = ++V.seq;
  V.g = g = Math.max(0, Math.min(s.total - 1, g | 0));
  $('#pos').value = g;
  const r = await fetch(`api/frame.png?d=${encodeURIComponent(V.did)}&s=${encodeURIComponent(V.sid)}&g=${g}&gain=${$('#gain').value}&scale=${$('#scale').value}`);
  if (!V || seq !== V.seq) return false;   // a newer frame was asked meanwhile
  if (!r.ok) { $('#meta').innerHTML = '<span class="err">This frame cannot be shown now.</span>'; return false; }
  const meta = JSON.parse(r.headers.get('X-Frame-Meta') || '{}'), img = await createImageBitmap(await r.blob());
  if (!V || seq !== V.seq) return false;
  V.img = img;
  $('#where').textContent = `${utc(meta.utc, true)} · frame ${g + 1}/${s.total}`;
  $('#meta').textContent = `${s.w}×${s.h} ${s.fmt} · shown from ${meta.black} to ${meta.white} (of 255)`;
  for (const b of document.querySelectorAll('#objs button')) b.setAttribute('aria-current', String(+b.dataset.g === g));
  history.replaceState(null, '', `#/d/${V.did}/${V.sid}?g=${g}`);
  paint(); timeline();
  return true;
}

async function play() {
  V.playing = !V.playing; $('#b_play').textContent = V.playing ? '❚❚' : '▶';
  const me = V;
  while (V === me && V.playing && V.g < V.s.total - 1) if (!await show(V.g + 1)) break;   // a frame that fails stops the play
  if (V === me) { V.playing = false; $('#b_play').textContent = '▶'; }
}

addEventListener('keydown', e => {
  if (!V || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName) && e.target.type !== 'range') return;
  if (e.key === 'ArrowLeft') { e.preventDefault(); show(V.g - (e.shiftKey ? 25 : 1)); }
  else if (e.key === 'ArrowRight') { e.preventDefault(); show(V.g + (e.shiftKey ? 25 : 1)); }
  else if (e.key === ' ') { e.preventDefault(); play(); }
});
addEventListener('resize', () => { if (V) timeline(); });

// ---- which view ----
async function route() {
  if (V) V.playing = false;
  V = null;
  const [path, query] = location.hash.replace(/^#/, '').split('?'), p = path.split('/').filter(Boolean).map(decodeURIComponent);
  try {
    if (!CAT) { CAT = await api('api/catalog'); $('#home').textContent = CAT.title; }
    if (p[0] === 'd' && p[2]) await sessionView(p[1], p[2], +new URLSearchParams(query || '').get('g') || 0);
    else if (p[0] === 'd' && p[1]) await datasetView(p[1]);
    else listView();
  } catch (e) {
    crumbs([['Datasets', '#/']]);
    view().innerHTML = `<p class="err">${esc(e.message === 'not found' ? 'This page does not exist (or is not public).' : 'The catalogue cannot be read now: ' + e.message)}</p><p><a href="#/">Back to the datasets</a></p>`;
  }
}
addEventListener('hashchange', route);
route();
