// MeteorLink Catalog: the viewer of a session is the one of MeteorLink Campaign (app/replay/: image, timeline, list of
// the objects, ground truth, keys), on a session named by its ids ({kind: 'catalog', d, s}: the server finds the
// folder) and with the ground truth read only. What only the Catalog adds is here: the address of the frame shown (a
// publication may cite it), and, for an admin, the choice of the thumbnail of the dataset.
//
// The viewer is mounted once, in #tab-replay, and kept: going back to it keeps its settings and the panels where they
// were put. Its modules run their init() once, in the order of MeteorLink Campaign (static/app/main.js).
//
// For an admin, the tracks drawn may be those of a run of the runner (catalog.py run-requests: FMDT again on the
// session, with other settings) instead of the night's: chosen in the bar under the labels, never kept for the next
// session (a run is of one session).

import { icon } from '/ui/icons.js';
import { uiSettings } from '/ui/settings.js';
import { up } from '/app/base/hooks.js';
import { ask, init as core, NET, notify } from '/app/base/core.js';
import { palLoad, tok, US } from '/app/base/theme.js';
import { mountReplay } from '/app/replay/markup.js';
import { R, rFps, rUtcOf } from '/app/replay/source.js';
import * as layer from '/catalog/layer.js';
import { dockLayout, init as panels } from '/app/replay/panels.js';
import { GT, gtBar, gtLoad, init as groundtruth, rActions, rOpen } from '/app/replay/groundtruth.js';
import { rLoadInfo } from '/app/replay/load.js';
import { rList } from '/app/replay/list.js';
import { rDrawImage, rDrawTimeline } from '/app/replay/draw.js';
import { init as overlays, ovRows, rFitCanvas, rPause, rSeek } from '/app/replay/overlays.js';
import { init as navigate } from '/app/replay/navigate.js';
import { VIDEO_SPEEDS, VIDEO_URL, videoCheck, videoNote, videoObject, videoParams, videoRange } from '/app/replay/video.js';

const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const num = n => (n || 0).toLocaleString('en');
const dur = s => s >= 3600 ? (s / 3600).toFixed(1) + ' h' : s >= 60 ? Math.round(s / 60) + ' min' : Math.round(s) + ' s';
let started = false, CTX = null;   // CTX: what the page gave to open(): {d, s, admin(), headers(), post(), composites, onSaved()}
const RUN = {d: null, s: null, id: null, list: []};   // the run whose tracks are shown instead of the night's, for the session d/s

function start() {
  if (started) return;
  started = true;
  up.imageOver = thumbImage;          // the crop of the thumbnail over the image
  up.timelineOver = thumbTimeline;    // its frames over the timeline
  up.gtApi = (path, body) => mine() ? layer.answer(path, body || {}, lctx()) : null;   // my labels: kept in this browser
  up.gtExport = () => { if (!mine()) return false; myExport(); return true; };
  up.headers = () => CTX ? CTX.headers() : {};   // the role the page says (--dev-roles), on the requests of the viewer too
  up.infoQuery = () => runShown() ? '&run=' + encodeURIComponent(RUN.id) : '';
  NET.server = 'the site';   // in the messages of the viewer (MeteorLink Campaign says 'the dashboard')
  mountReplay($('#r_mount'));
  core(); palLoad(); panels(); groundtruth(); overlays(); navigate();
  cropPointer();
  let theme = document.documentElement.dataset.theme, scale = US(1);
  uiSettings.subscribe(() => {   // theme or size changed: what is drawn is drawn again, in the colours of now
    if (document.documentElement.dataset.theme === theme && US(1) === scale) return;
    theme = document.documentElement.dataset.theme; scale = US(1); palLoad();
    try { dockLayout(); rFitCanvas(); if (R.info) { rList(); rDrawTimeline(); rDrawImage(); ovRows(); } gtBar(); } catch (e) { console.error(e); }
  });
  setInterval(() => {   // the address says the frame shown (not while playing: the history of the browser would fill)
    if (!visible() || !R.info || R.playing || !R.src || R.src.kind !== 'catalog') return;
    const want = `/d/${R.src.d}/${R.src.s}` + (R.g ? '?g=' + R.g : '');
    if (location.pathname + location.search !== want && location.pathname === `/d/${R.src.d}/${R.src.s}`) history.replaceState(null, '', want);
  }, 800);
}

const visible = () => !$('#tab-replay').hidden;

// Show the session d/s of the catalog, at frame g. ctx: what the page knows (see CTX).
export async function open(ctx, head, g) {
  start();
  CTX = ctx;
  $('#v_head').innerHTML = head;
  $('#tab-replay').hidden = false; $('#tab-replay').classList.add('active');
  thumbPanel();
  if (R.src && R.src.kind === 'catalog' && R.src.d === ctx.d && R.src.s === ctx.s && R.info) {   // the same session: at the frame asked
    if (g != null && g !== R.g) rSeek(g);
    dockLayout(); rFitCanvas(); rDrawTimeline();
    if (!ctx.admin() && RUN.id) { RUN.id = null; rLoadInfo(false); }   // the role changed: the tracks of a run are an admin's
    runsBar(ctx);
    return;
  }
  RUN.d = ctx.d; RUN.s = ctx.s; RUN.id = null; RUN.list = []; $('#v_runs').hidden = true;   // a new session: its night's tracks
  await rOpen(source(ctx));
  if (CTX !== ctx || !R.info) return;   // another session was asked meanwhile
  layerBar();
  runsBar(ctx);
  if (g) rSeek(g);
  thumbPanel();
}

export function hide() {
  if (!started) return;
  rPause();
  $('#tab-replay').hidden = true; $('#tab-replay').classList.remove('active');
}

// ---- whose labels are shown: the published ground truth (read only), or mine (layer.js, kept in this browser) ----
const MODE = () => localStorage.getItem('catalog_labels') === 'mine' ? 'mine' : 'pub';
const source = ctx => ({kind: 'catalog', d: ctx.d, s: ctx.s, readonly: MODE() !== 'mine', layer: MODE() === 'mine'});
const mine = () => !!(R.src && R.src.kind === 'catalog' && R.src.layer);
const lctx = () => ({d: R.src.d, s: R.src.s, total: R.info ? R.info.total : 0, w: R.info ? R.info.w : 0, h: R.info ? R.info.h : 0,
                     utcOf: g => { const u = rUtcOf(g); return u == null ? null : Math.round(u * 1000) / 1000; }});

async function setMode(m) {
  localStorage.setItem('catalog_labels', m);
  if (!R.src || R.src.kind !== 'catalog') return;
  R.src = source(R.src);   // the same session, the other labels: the undo of the page starts again
  GT.undo = []; GT.redo = []; GT.sel = null; GT.trk = null; GT.arm = null; GT.raw = '';
  if (m === 'mine' && !(await layer.load(R.src.d, R.src.s).catch(() => null))) await myStart(true);
  await gtLoad(); rActions(); layerBar();
}

async function myStart(first) {   // a first set of labels: a copy of the published ones, or none
  const pub = await fetch(`/api/gt?d=${encodeURIComponent(R.src.d)}&s=${encodeURIComponent(R.src.s)}`).then(r => r.json()).catch(() => ({entries: []}));
  const n = (pub.entries || []).length;
  const copy = n && await ask({title: first ? 'Your own labels of this session' : 'Start again?',
    html: `<p>They are kept in this browser only, never sent to the site. Export them to keep them elsewhere or to send them to the team.</p>
           <p>Start from a copy of the <b>${n} published label${n === 1 ? '' : 's'}</b>, to correct and complete them, or from nothing?</p>`,
    yes: 'Copy the published labels', no: 'Start from nothing'});
  await layer.replace(lctx(), copy ? layer.fromFile({entries: pub.entries}, lctx()) : layer.empty());
}

async function myExport() {
  const L = (await layer.load(R.src.d, R.src.s)) || layer.empty();
  const j = layer.toFile(L, lctx(), {url: location.origin + `/d/${R.src.d}/${R.src.s}`, title: $('#v_head .title') ? $('#v_head .title').textContent : ''});
  const a = document.createElement('a');   // a file made here: an object URL is a link, not an image (the CSP allows it)
  a.href = URL.createObjectURL(new Blob([JSON.stringify(j, null, 1)], {type: 'application/json'}));
  a.download = `${R.src.d}_${R.src.s}_my_labels.json`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  notify('ok', `${L.entries.length} label${L.entries.length === 1 ? '' : 's'} exported`, 4000);
}

// my labels sent to the team (proposals.py): kept in a queue that only the admins see, compared there with the
// published ones, accepted where the ground truth is written; the name typed is kept in this browser for the next time
async function myPropose() {
  const L = (await layer.load(R.src.d, R.src.s)) || layer.empty();
  if (!L.entries.length) { notify('warn', 'No label to propose: make some first.'); return; }
  const name0 = localStorage.getItem('catalog_name') || '';
  const yes = await ask({title: 'Propose your labels to the team', yes: 'Send them', html: `
    <p>Your <b>${L.entries.length} label${L.entries.length === 1 ? '' : 's'}</b> of this session go to the team of these recordings. Nobody else sees them:
      the team compares them with the published ones and decides, object by object. They stay in this browser too.</p>
    <label class="wide">Your name or a pseudonym <input type="text" id="l_name" maxlength="40" value="${esc(name0)}" placeholder="shown with the labels that are accepted" autocomplete="nickname"></label>
    <p class="note">The name is published with the labels the team accepts (you may ask for it to be removed). No address is asked; of your connection, only a keyed fingerprint is kept, to limit abuse.</p>`});
  if (!yes) return;
  const name = ($('#l_name') ? $('#l_name').value : '').trim();
  if (!name) { notify('warn', 'A name or a pseudonym is needed: nothing sent.'); return; }
  localStorage.setItem('catalog_name', name);
  const j = layer.toFile(L, lctx(), {url: location.origin + `/d/${R.src.d}/${R.src.s}`, title: $('#v_head .title') ? $('#v_head .title').textContent : ''});
  try {
    const r = await CTX.post('api/proposal', {d: R.src.d, s: R.src.s, name, file: j});
    const p = r.proposal || {};
    notify('ok', `Sent: ${p.count} label${p.count === 1 ? '' : 's'}${p.left_out ? `, ${p.left_out} left out (not readable for this session)` : ''}. Thank you!`, 6000);
  } catch (e) { notify('error', 'Not sent: ' + e.message); }
}

async function myImport(file) {
  try {
    if (file.size > 5e6) throw new Error('this file is too large for labels');
    const L = layer.fromFile(JSON.parse(await file.text()), lctx());
    const had = ((await layer.load(R.src.d, R.src.s)) || layer.empty()).entries.length;
    if (had && !await ask({title: 'Replace your labels?', html: `<p>Your <b>${had}</b> label${had === 1 ? '' : 's'} of this session will be replaced by the <b>${L.entries.length}</b> of the file.</p>`,
                           yes: 'Replace them', danger: true})) return;
    await layer.replace(lctx(), L);
    GT.undo = []; GT.redo = []; GT.raw = ''; await gtLoad(); rActions();
    notify('ok', `${L.entries.length} label${L.entries.length === 1 ? '' : 's'} imported`, 4000);
  } catch (e) { notify('error', 'Not imported: ' + e.message); }
}

function layerBar() {
  const box = $('#v_layer'), m = MODE(), I = (n, s) => icon(n, s);
  box.innerHTML = `<span class="l">${I('tag', 'sm')}Labels</span>
    <span class="seg" role="group" aria-label="Which labels"><button type="button" data-lmode="pub" aria-pressed="${m === 'pub'}" title="The ground truth published with these recordings, read only">${I('shield-check', 'sm')}Published</button><button type="button" data-lmode="mine" aria-pressed="${m === 'mine'}" title="Your own labels, kept in this browser: to add, correct, export">${I('pencil', 'sm')}Mine</button></span>
    ${m === 'mine' ? `<span class="note">kept in this browser only</span><span class="spacer"></span>
      <button class="btn small" type="button" id="l_export" title="Download them as a file">${I('download', 'sm')}Export</button>
      <button class="btn small" type="button" id="l_import" title="Load a file exported here">${I('upload', 'sm')}Import</button>
      <button class="btn small" type="button" id="l_restart" title="A copy of the published labels, or nothing">${I('rotate-ccw', 'sm')}Start again</button>
      ${CTX && CTX.proposals ? `<button class="btn small primary" type="button" id="l_propose" title="Send them to the team of these recordings, who look at them before anything is published">${I('upload', 'sm')}Propose…</button>` : ''}
      <input type="file" id="l_file" accept=".json,application/json" hidden>`
    : `<span class="note">read only · switch to <b>Mine</b> to make your own</span>`}`;
  for (const b of box.querySelectorAll('[data-lmode]')) b.onclick = () => { if (b.dataset.lmode !== MODE()) setMode(b.dataset.lmode); };
  if (m !== 'mine') return;
  $('#l_export').onclick = myExport;
  if ($('#l_propose')) $('#l_propose').onclick = myPropose;
  $('#l_import').onclick = () => $('#l_file').click();
  $('#l_file').onchange = e => { const f = e.target.files[0]; e.target.value = ''; if (f) myImport(f); };
  $('#l_restart').onclick = async () => { await myStart(false); GT.undo = []; GT.redo = []; GT.sel = null; GT.raw = ''; await gtLoad(); rActions(); };
}

// ---- the tracks of a run of the runner, for an admin ----
const runShown = () => !!(RUN.id && R.src && R.src.kind === 'catalog' && R.src.d === RUN.d && R.src.s === RUN.s);
const runTxt = r => `${esc(String(r.utc || '').slice(0, 16).replace('T', ' '))} · hyst ${r.fmdt ? `${esc(r.fmdt.hyst_lo)}/${esc(r.fmdt.hyst_hi)} knn ${esc(r.fmdt.knn_d)} ddev ${esc(r.fmdt.trk_ddev)}` : '?'}`
  + ` · ${num(+r.meteors || 0)} meteor${+r.meteors === 1 ? '' : 's'} of ${num(+r.tracks || 0)} track${+r.tracks === 1 ? '' : 's'}`;

async function runsBar(ctx) {
  const box = $('#v_runs');
  if (!ctx.admin()) { box.hidden = true; return; }
  const j = await fetch(`/api/admin/runs?d=${encodeURIComponent(ctx.d)}&s=${encodeURIComponent(ctx.s)}`, {headers: ctx.headers()})
    .then(r => r.ok ? r.json() : null).catch(() => null);
  if (CTX !== ctx) return;
  RUN.list = j && Array.isArray(j.runs) ? j.runs : [];
  if (!RUN.list.length) { box.hidden = true; return; }
  box.hidden = false;
  box.innerHTML = `<span class="l">${icon('activity', 'sm')}Tracks</span>
    <select id="v_run" aria-label="Whose tracks are drawn">
      <option value="">of the night (FMDT during the acquisition)</option>
      ${RUN.list.map(r => `<option value="${esc(r.id)}">run ${runTxt(r)}${r.note ? ' · ' + esc(r.note) : ''}</option>`).join('')}
    </select>
    <span class="chip warn">${icon('shield-check', 'sm')}admin</span><span class="note" id="v_runnote"></span>`;
  $('#v_run').value = RUN.id || '';
  $('#v_run').onchange = () => showRun($('#v_run').value || null);
  runNote();
}

function runNote() {
  const n = $('#v_runnote');
  if (!n) return;
  const r = R.info && R.info.run;
  n.textContent = !runShown() ? 'a run of the runner draws its tracks instead of these' :
    r ? `begin and end of each track (tracks.txt of the run)${/^median/.test(r.black || '') ? ' · black level: the median of each frame, not the input of the night' : ''}` : 'reading the run…';
  n.title = r && runShown() ? [r.black && 'Black level: ' + r.black, r.shift_from && 'Shift: ' + r.shift_from].filter(Boolean).join('\n') : '';
}

async function showRun(id) {
  RUN.id = id;
  GT.trk = null;   // a track of the other set is not one of these
  $('#v_run').disabled = true;
  const at = R.src;
  try {
    await rLoadInfo(false);
    if (R.src !== at || RUN.id !== id) return;   // another session or another run was asked meanwhile
    if (id && !(R.info && R.info.run && R.info.run.id === id)) {   // refused or gone: back to the night's
      notify('error', 'The tracks of this run cannot be read');
      RUN.id = null; $('#v_run').value = ''; await rLoadInfo(false);
    }
  } finally { if ($('#v_run')) $('#v_run').disabled = false; runNote(); }
}

// ---- the thumbnail of the dataset, chosen by an admin: a stretch of frames, a crop, a composite ----
const TMODES = {max: 'Max', trail: 'Trail', time: 'Time colours'};
const TMODE_HELP = {max: 'every pixel at its brightest: the classic stack', trail: 'the sky, with what got brighter on top: the trail stands out',
                    time: 'the colour of the trail tells when it passed (blue first, red last)'};
let T = null;   // {d, s, a, b, crop, mode, drawing}: the thumbnail being chosen, for the session shown

function thumbPanel() {
  const box = $('#v_thumb');
  if (!CTX || !CTX.admin() || !R.info) { box.hidden = true; T = null; rDrawImage(); rDrawTimeline(); return; }
  box.hidden = false;
  if (!T || T.d !== CTX.d || T.s !== CTX.s) {
    const t0 = CTX.thumbnail && CTX.thumbnail.session === CTX.s ? CTX.thumbnail : null;
    T = {d: CTX.d, s: CTX.s, a: t0 ? t0.first : R.g, b: t0 ? t0.last : Math.min(R.info.total - 1, R.g + 24), crop: t0 ? t0.crop : null,
         mode: t0 ? t0.mode : 'trail', drawing: false};
  }
  if (!CTX.composites) {
    box.innerHTML = `<h3>${icon('image', 'sm')}Thumbnail of the dataset <span class="chip warn">${icon('shield-check', 'sm')}admin</span></h3>
      <p class="note">Composite images need numpy on the server (requirements.txt): the thumbnail is the middle frame of the first session.</p>`;
    return;
  }
  box.innerHTML = `<h3>${icon('image', 'sm')}Thumbnail of the dataset <span class="chip warn">${icon('shield-check', 'sm')}admin</span></h3>
    <div class="trows">
      <div class="trow"><span class="l">From</span><span class="mono" id="t_a"></span><button class="btn small" type="button" id="t_seta" title="The frame shown (Shift+[)">${icon('arrow-down', 'sm')}Here</button></div>
      <div class="trow"><span class="l">To</span><span class="mono" id="t_b"></span><button class="btn small" type="button" id="t_setb" title="The frame shown (Shift+])">${icon('arrow-down', 'sm')}Here</button></div>
      <div class="trow"><span class="l">Crop</span><span class="mono" id="t_c"></span><button class="btn small" type="button" id="t_draw" title="Draw a frame on the image (4:3)">${icon('crosshair', 'sm')}Draw</button>
        <button class="btn small" type="button" id="t_whole" title="The whole image">${icon('maximize', 'sm')}Whole</button></div>
    </div>
    <span class="seg" role="group" aria-label="Composite">${Object.entries(TMODES).map(([m, t]) => `<button type="button" data-tmode="${m}" title="${esc(TMODE_HELP[m])}">${t}</button>`).join('')}</span>
    <div class="tprev" id="t_box" hidden><canvas id="t_prev"></canvas></div><p class="note" id="t_note"></p>
    <div class="actions"><button class="btn" type="button" id="t_show">${icon('eye')}Preview</button><button class="btn primary" type="button" id="t_save">${icon('check')}Use as thumbnail</button></div>`;
  wireThumb();
}

function thumbState() {
  if (!T || !$('#t_a')) return;
  const info = R.info;
  $('#t_a').textContent = num(T.a + 1); $('#t_b').textContent = num(T.b + 1);
  $('#t_c').textContent = T.crop ? `${T.crop[2]}×${T.crop[3]}` : 'whole';
  $('#t_c').title = T.crop ? `${T.crop[2]}×${T.crop[3]} pixels from ${T.crop[0]}, ${T.crop[1]}` : `the whole image, ${info.w}×${info.h}`;
  $('#t_draw').classList.toggle('primary', T.drawing);
  for (const b of document.querySelectorAll('[data-tmode]')) b.setAttribute('aria-pressed', String(b.dataset.tmode === T.mode));
  const n = T.b - T.a + 1;
  $('#t_note').textContent = n < 1 ? 'The end comes before the start.' : `${num(n)} frames (${dur(n / rFps())}): ${TMODE_HELP[T.mode]}.`;
  $('#t_note').classList.toggle('err', n < 1);
  rDrawImage(); rDrawTimeline();
}

let seq = 0;
function wireThumb() {
  const t = T;
  $('#t_seta').onclick = () => { t.a = R.g; if (t.b < t.a) t.b = t.a; thumbState(); };
  $('#t_setb').onclick = () => { t.b = R.g; if (t.a > t.b) t.a = t.b; thumbState(); };
  $('#t_draw').onclick = () => { t.drawing = !t.drawing; $('#r_img').style.touchAction = t.drawing ? 'none' : ''; thumbState(); };
  $('#t_whole').onclick = () => { t.crop = null; t.drawing = false; $('#r_img').style.touchAction = ''; thumbState(); };
  for (const b of document.querySelectorAll('[data-tmode]')) b.onclick = () => { t.mode = b.dataset.tmode; thumbState(); };
  const q = () => `d=${encodeURIComponent(t.d)}&s=${encodeURIComponent(t.s)}&a=${t.a}&b=${t.b}&m=${t.mode}` + (t.crop ? `&x=${t.crop[0]}&y=${t.crop[1]}&w=${t.crop[2]}&h=${t.crop[3]}` : '');
  $('#t_show').onclick = async () => {
    const btn = $('#t_show'), me = t, t0 = performance.now(), my = ++seq;
    btn.classList.add('busy'); $('#t_note').textContent = 'Reading the frames…';
    try {
      const r = await fetch('/api/composite.png?' + q(), {headers: CTX.headers()});
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || 'error ' + r.status);
      const img = await createImageBitmap(await r.blob());
      if (T !== me || my !== seq) return;
      const c = $('#t_prev'); c.width = img.width; c.height = img.height; c.getContext('2d').drawImage(img, 0, 0);
      $('#t_box').hidden = false;
      $('#t_note').classList.remove('err');
      $('#t_note').textContent = `The thumbnail would be this one: ${img.width}×${img.height}, made in ${((performance.now() - t0) / 1000).toFixed(1)} s.`;
    } catch (e) { if (T === me && my === seq) { $('#t_note').textContent = e.message; $('#t_note').classList.add('err'); } }
    finally { if (my === seq) btn.classList.remove('busy'); }
  };
  $('#t_save').onclick = async () => {
    const btn = $('#t_save'), me = t;
    if (btn.classList.contains('busy')) return;   // a double click keeps it once
    btn.classList.add('busy');
    try {
      await CTX.post('api/thumbnail', {d: t.d, session: t.s, first: t.a, last: t.b, crop: t.crop, mode: t.mode});
      CTX.onSaved({session: t.s, first: t.a, last: t.b, crop: t.crop, mode: t.mode});
      if (T !== me) return;
      $('#t_note').classList.remove('err'); $('#t_note').textContent = 'Kept: the card and the page of the dataset show it now.';
      notify('ok', 'Thumbnail of the dataset kept', 4000);
    } catch (e) { if (T === me) { $('#t_note').textContent = e.message; $('#t_note').classList.add('err'); } }
    finally { btn.classList.remove('busy'); }
  };
  thumbState();
}

// the crop drawn on the image, 4:3, from the point pressed to the point released. A pointer that goes down while
// drawing is the page's: the viewer does not see it (no selection, no drag of a label).
function cropPointer() {
  const c = $('#r_img');
  const at = e => { const r = c.getBoundingClientRect(); return [(e.clientX - r.left) * c.width / r.width, (e.clientY - r.top) * c.height / r.height]; };
  let p0 = null, before = null;
  c.addEventListener('pointerdown', e => {
    if (!T || !T.drawing) return;
    p0 = at(e); before = T.crop; c.setPointerCapture(e.pointerId); e.preventDefault(); e.stopImmediatePropagation();
  }, true);
  c.addEventListener('pointermove', e => {
    if (!T || !T.drawing || !p0) return;
    const [x1, y1] = at(e);
    if (Math.hypot(x1 - p0[0], y1 - p0[1]) * c.clientWidth / c.width < 24) { T.crop = before; rDrawImage(); return; }   // a click, not a frame
    let w = Math.abs(x1 - p0[0]), h = Math.abs(y1 - p0[1]);
    if (w > h * 4 / 3) h = w * 3 / 4; else w = h * 4 / 3;
    w = Math.min(w, c.width, c.height * 4 / 3); h = w * 3 / 4;
    const x = Math.max(0, Math.min(c.width - w, x1 < p0[0] ? p0[0] - w : p0[0])), y = Math.max(0, Math.min(c.height - h, y1 < p0[1] ? p0[1] - h : p0[1]));
    T.crop = [Math.round(x), Math.round(y), Math.max(16, Math.round(w)), Math.max(16, Math.round(h))];
    rDrawImage();
  });
  c.addEventListener('pointerup', () => { if (!p0) return; p0 = null; T.drawing = false; c.style.touchAction = ''; thumbState(); });
}

function thumbImage(x, c) {   // up.imageOver: the crop, the rest dimmed
  const cr = T && T.crop;
  if (!cr) return;
  const k = c.width / Math.max(1, c.clientWidth);
  x.save();
  x.fillStyle = 'rgba(0, 0, 0, .5)';
  x.fillRect(0, 0, c.width, cr[1]); x.fillRect(0, cr[1] + cr[3], c.width, c.height - cr[1] - cr[3]);
  x.fillRect(0, cr[1], cr[0], cr[3]); x.fillRect(cr[0] + cr[2], cr[1], c.width - cr[0] - cr[2], cr[3]);
  x.setLineDash([6 * k, 4 * k]); x.strokeStyle = tok('--warn'); x.lineWidth = 2 * k; x.strokeRect(cr[0], cr[1], cr[2], cr[3]);
  x.restore();
}

function thumbTimeline(x, X, h) {   // up.timelineOver: the stretch of the thumbnail
  if (!T || !CTX || !CTX.composites) return;
  x.save(); x.globalAlpha = .28; x.fillStyle = tok('--warn');
  x.fillRect(X(T.a), 0, Math.max(2, X(T.b + 1) - X(T.a)), h); x.restore();
}

// ---- downloads: an extract of frames (download.py on the server), the files of the session, its small files ----
const size = b => b >= 1e9 ? (b / 1e9).toFixed(2) + ' GB' : b >= 1e6 ? (b / 1e6).toFixed(1) + ' MB' : Math.max(1, Math.round(b / 1e3)) + ' kB';
const DL = {fmt: 'bin', t: 0, seq: 0, crop: 'whole', speed: '1', vseq: 0, vt: 0};

function dlRange() {   // the object selected, with a second before and after; else two seconds around the frame shown
  return [...videoRange(), GT.sel || GT.trk];
}

function dlFill() {
  if (!CTX || !R.info) return;
  const [a, b, o] = dlRange(), q = `d=${encodeURIComponent(CTX.d)}&s=${encodeURIComponent(CTX.s)}`, origin = location.origin;
  const link = (href, ic, text, title) => `<a class="btn small" href="${href}" download title="${esc(title)}">${icon(ic, 'sm')}${text}</a>`;
  const wget = `wget -x -nH --cut-dirs=1 -c -i "${origin}/api/manifest?${q}"`;
  $('#v_dlPop').innerHTML = `<div class="setgrp"><span class="t">Frames</span>
      <p class="note">${o ? 'The object selected, with a second before and after.' : 'Two seconds around the frame shown; select an object to take it.'}
        ${CTX.extract === false ? 'The frames of this recording are its own files (below): no extract is made of them; the range is the one of the video.'
          : 'A ZIP: a session folder as the camera gave the frames (read by <span class="mono">formats.open_session</span>), a FITS cube, or the FF files and FTPdetectinfo of RMS.'}</p>
      <div class="dlrow"><label>From <input type="number" id="dl_a" min="1" max="${R.info.total}" value="${a + 1}"></label>
        <label>to <input type="number" id="dl_b" min="1" max="${R.info.total}" value="${b + 1}"></label></div>
      ${CTX.extract === false ? '' : `<span class="seg" role="group" aria-label="Format"><button type="button" data-dlfmt="bin" title="The frames as the camera gave them, one after the other">Raw .bin</button><button type="button" data-dlfmt="binz" title="The same, compressed without loss (docs/segment-format.md)">Compressed .binz</button><button type="button" data-dlfmt="fits" title="One FITS cube (16 bits a pixel) and the times of its frames, for astropy, ds9...">FITS cube</button><button type="button" data-dlfmt="rms" title="FF files (256 frames each, 8 bits) and the published meteors as an FTPdetectinfo: the formats of RMS (Global Meteor Network)">RMS</button></span>
      <p class="note" id="dl_note">…</p>
      <a class="btn primary" id="dl_go" download>${icon('download')}Download the extract</a>`}</div>
    ${CTX.video ? `<div class="setgrp"><span class="t">Video</span>
      <p class="note">The same frames as the viewer shows them (gain, levels and curve of <b>Image</b>), in MP4 (${esc(CTX.video)}): to look at
        and to show, not to measure.</p>
      <span class="seg" role="group" aria-label="Part of the image"><button type="button" data-vcrop="whole" title="The whole image">Whole image</button><button type="button" data-vcrop="object" title="Around the object selected"${videoObject() ? '' : ' disabled'}>Around the object</button></span>
      <span class="seg" role="group" aria-label="Speed">${VIDEO_SPEEDS.map(([v, t]) => `<button type="button" data-vspeed="${v}">${t}</button>`).join('')}</span>
      <p class="note" id="dlv_note">…</p>
      <a class="btn" id="dlv_go" download>${icon('film')}Download the video</a></div>` : ''}
    <div class="setgrp"><span class="t">The whole session</span>
      <p class="note">Too heavy for one file: its segments one by one, for a download tool that resumes where it stopped.</p>
      <div class="dlrow">${link(`/api/manifest?${q}`, 'file-text', 'Manifest', 'The addresses of every file of the session, one per line')}${link(`/api/manifest?${q}&fmt=json`, 'file-text', 'Manifest (JSON)', 'The same, with the size of every file')}
        <button class="btn small" type="button" data-copy="${esc(wget)}" title="${esc(wget)}">${icon('terminal', 'sm')}Copy the wget command</button></div></div>
    <div class="setgrp"><span class="t">Detections and labels</span>
      <div class="dlrow">${link(`/api/detections.csv?${q}`, 'table', CTX.extract === false ? 'Detections (CSV)' : 'FMDT detections (CSV)', 'Every track found during the night (FMDT, or the meteors of RMS): kind, frames, positions')}
        ${link(`/api/ground_truth.json?${q}`, 'tag', 'Ground truth (JSON)', 'The published labels, frames of the session')}
        ${link(`/api/gt/export?${q}`, 'file-text', 'fmdt-check file', 'The ground truth as fmdt-check / fmdt-visu --gt-path read it')}</div></div>`;
  for (const b of document.querySelectorAll('[data-dlfmt]')) b.onclick = () => { DL.fmt = b.dataset.dlfmt; dlCheck(); };
  for (const id of ['#dl_a', '#dl_b']) $(id).oninput = () => { clearTimeout(DL.t); DL.t = setTimeout(() => { dlCheck(); vidCheck(); }, 250); };
  for (const b of document.querySelectorAll('[data-vcrop]')) b.onclick = () => { DL.crop = b.dataset.vcrop; vidCheck(); };
  for (const b of document.querySelectorAll('[data-vspeed]')) b.onclick = () => { DL.speed = b.dataset.vspeed; vidCheck(); };
  if (DL.crop === 'object' && !videoObject()) DL.crop = 'whole';
  dlCheck(); vidCheck();
}

// what the video would be: the server says it, or why it cannot be made (the request: app/replay/video.js, shared
// with MeteorLink Campaign)
async function vidCheck() {
  const go = $('#dlv_go'), note = $('#dlv_note');
  if (!go || !CTX.video) return;
  const a = (+$('#dl_a').value | 0) - 1, b = (+$('#dl_b').value | 0) - 1, my = ++DL.vseq;
  for (const x of document.querySelectorAll('[data-vcrop]')) x.setAttribute('aria-pressed', String(x.dataset.vcrop === DL.crop));
  for (const x of document.querySelectorAll('[data-vspeed]')) x.setAttribute('aria-pressed', String(x.dataset.vspeed === DL.speed));
  const p = videoParams(a, b, DL.crop, DL.speed);
  go.removeAttribute('href'); go.classList.add('disabled');
  if (b < a || a < 0) { note.textContent = 'The end comes before the start.'; note.classList.add('err'); return; }
  const j = await videoCheck(p);
  if (my !== DL.vseq) return;
  note.classList.toggle('err', !!j.error);
  if (j.error) { note.textContent = j.error; return; }
  note.textContent = videoNote(j, DL.speed);
  go.href = VIDEO_URL + '?' + p; go.classList.remove('disabled');
}

async function dlCheck() {   // what the extract weighs, asked to the server (which also says when it is too heavy)
  const a = (+$('#dl_a').value | 0) - 1, b = (+$('#dl_b').value | 0) - 1, go = $('#dl_go'), note = $('#dl_note'), my = ++DL.seq;
  if (!go) return;   // a recording whose frames are its own files: no extract
  for (const x of document.querySelectorAll('[data-dlfmt]')) x.setAttribute('aria-pressed', String(x.dataset.dlfmt === DL.fmt));
  const q = `d=${encodeURIComponent(CTX.d)}&s=${encodeURIComponent(CTX.s)}&a=${a}&b=${b}&fmt=${DL.fmt}`;
  go.removeAttribute('href'); go.classList.add('disabled');
  if (b < a || a < 0) { note.textContent = 'The end comes before the start.'; note.classList.add('err'); return; }
  const r = await fetch('/api/extract?' + q + '&check=1').catch(() => null), j = r ? await r.json().catch(() => ({})) : {error: 'no answer'};
  if (my !== DL.seq) return;
  note.classList.toggle('err', !r || !r.ok);
  if (!r || !r.ok) { note.textContent = j.error || 'cannot be made now'; return; }
  note.textContent = `${j.frames.toLocaleString('en')} frames (${(j.frames / (CTX.fps || 25)).toFixed(1)} s) · ${size(j.bytes)} of frames${DL.fmt === 'binz' ? ', less once compressed' : ''} · at most ${size(j.max_bytes)}`;
  go.href = '/api/extract?' + q; go.classList.remove('disabled');
}

// the bubble is filled when it opens: the object selected and the frame shown are those of now
document.addEventListener('click', e => { if (e.target.closest('[data-pop="v_dlPop"]') && $('#v_dlPop').hidden) dlFill(); }, true);

// Shift+[ and Shift+]: the start and the end of the thumbnail ([ and ] alone set the ends of a label in MeteorLink Campaign)
document.addEventListener('keydown', e => {
  if (!T || !visible() || !CTX || !CTX.composites || !$('#t_seta')) return;
  const t = e.target;
  if (t instanceof Element && (t.closest('header, .pop') || /^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName))) return;
  if (e.key === '{' || e.key === '}') { e.preventDefault(); $(e.key === '{' ? '#t_seta' : '#t_setb').click(); }
});
