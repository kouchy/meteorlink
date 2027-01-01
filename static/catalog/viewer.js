// MeteorLink Catalog: the viewer of a session is the one of MeteorLink Campaign (app/replay/: image, timeline, list of
// the objects, ground truth, keys), on a session named by its ids ({kind: 'catalog', d, s}: the server finds the
// folder) and with the ground truth read only. What only the Catalog adds is here: the address of the frame shown (a
// publication may cite it), and, for a validator, the choice of the thumbnail of the dataset.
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
import { dockAdd, dockLayout, init as panels } from '/app/replay/panels.js';
import { GT, gtBar, gtLoad, init as groundtruth, rActions, rOpen } from '/app/replay/groundtruth.js';
import { rLoadInfo } from '/app/replay/load.js';
import { rList } from '/app/replay/list.js';
import { rDrawImage, rDrawTimeline } from '/app/replay/draw.js';
import { init as overlays, ovRows, rFitCanvas, rPause, rSeek } from '/app/replay/overlays.js';
import { init as navigate } from '/app/replay/navigate.js';
import {META_URL, VIDEO_OVERLAYS, VIDEO_SPEEDS, videoCheck, videoNote, videoObject, videoParams, videoRange} from '/app/replay/video.js';

const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const num = n => (n || 0).toLocaleString('en');
const dur = s => s >= 3600 ? (s / 3600).toFixed(1) + ' h' : s >= 60 ? Math.round(s / 60) + ' min' : Math.round(s) + ' s';
let started = false, CTX = null;   // CTX: what the page gave to open(): {d, s, admin(), headers(), post(), composites, onSaved()}
const RUN = {d: null, s: null, id: null, list: []};   // the run whose tracks are shown instead of the night's, for the session d/s

function start() {
  if (started) return;
  started = true;
  up.imageOver = (x, c) => { thumbImage(x, c); liveImage(x, c); propImage(x, c); };   // the crop of the thumbnail, the tracks FMDT finds now, a proposal
  up.timelineOver = (x, X, h) => { thumbTimeline(x, X, h); liveTimeline(x, X, h); propTimeline(x, X, h); };   // its frames; how far FMDT went; a proposal
  up.gtApi = (path, body) => mine() ? layer.answer(path, body || {}, lctx()) : null;   // my labels: kept in this browser
  up.gtExport = () => { if (!mine()) return false; myExport(); return true; };
  up.headers = () => CTX ? CTX.headers() : {};   // the role the page says (--dev-roles), on the requests of the viewer too
  up.infoQuery = () => runShown() ? '&run=' + encodeURIComponent(RUN.id) : '';
  NET.server = 'the site';   // in the messages of the viewer (MeteorLink Campaign says 'the dashboard')
  mountReplay($('#r_mount'));
  core(); palLoad(); panels(); groundtruth(); overlays(); navigate();
  // the panels of the team go where the panels of the viewer go (app/replay/panels.js)
  dockAdd('fm', {bar: '#v_fmdt', home: '#v_fmdtB', key: 'fm_dock', w: 360});
  dockAdd('th', {bar: '#v_thumb', home: '#v_thumbB', key: 'th_dock', w: 340});
  setInterval(livePoll, LIVE_EVERY);
  cropPointer();
  let theme = document.documentElement.dataset.theme, scale = US(1);
  uiSettings.subscribe(() => {   // theme or size changed: what is drawn is drawn again, in the colours of now
    if (document.documentElement.dataset.theme === theme && US(1) === scale) return;
    theme = document.documentElement.dataset.theme; scale = US(1); palLoad();
    try { dockLayout(); rFitCanvas(); if (R.info) { rList(); rDrawTimeline(); rDrawImage(); ovRows(); } gtBar(); } catch (e) { console.error(e); }
  });
  setInterval(() => {   // the address says the frame shown (not while playing: the history of the browser would fill)
    if (!visible() || !R.info || R.playing || !R.src || R.src.kind !== 'catalog') return;
    const qs = [R.g ? 'g=' + R.g : '', PROP.j ? 'proposal=' + encodeURIComponent(PROP.j.proposal.id) : ''].filter(Boolean).join('&');
    const want = `/d/${R.src.d}/${R.src.s}` + (qs ? '?' + qs : '');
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
  LIVE.j = null; livePoll();
  propOpen(ctx);
  if (R.src && R.src.kind === 'catalog' && R.src.d === ctx.d && R.src.s === ctx.s && R.info) {   // the same session: at the frame asked
    if (g != null && g !== R.g) rSeek(g);
    dockLayout(); rFitCanvas(); rDrawTimeline();
    if (!ctx.admin() && RUN.id) { RUN.id = null; rLoadInfo(false); }   // the role changed: the tracks of a run are an admin's
    runsBar(ctx);
    fmdtPanel();
    return;
  }
  RUN.d = ctx.d; RUN.s = ctx.s; RUN.id = null; RUN.list = []; $('#v_runs').hidden = true;   // a new session: its night's tracks
  await rOpen(source(ctx));
  if (CTX !== ctx || !R.info) return;   // another session was asked meanwhile
  layerBar();
  runsBar(ctx);
  if (g) rSeek(g);
  thumbPanel();
  fmdtPanel();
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
  const q = await CTX.quota(true, true), P = q ? q.proposals : null, left = P ? Math.max(0, P.limit - P.used) : null;
  if (P && P.queue_full) {   // said before the dialog: nothing would be kept
    notify('warn', `None can be sent now: ${P.queue_full}. Your labels stay in this browser `
      + '(Export saves them to a file): propose them again in a few days.', 10000);
    return;
  }
  if (P && left <= 0) { notify('warn', `${P.limit ? `${P.limit} proposals a day at most${q.signed ? '' : ' from one address'}: thank you! It starts again at 00:00 UTC.` : 'Proposals are closed on this site for now.'}`, 8000); return; }
  const A = CTX.account, login = A && A.login && CTX.can('propose_signed') ? A.login : null;   // an account proposes under its login
  const name0 = login || localStorage.getItem('catalog_name') || '', mail0 = localStorage.getItem('catalog_email') || '';
  const credit = !P || P.credit !== false;   // the site shows the names of who proposed (Administration > Settings)
  const signedAs = login ? A.name || login : null;   // an account: the name it gave itself (people.py), else its login
  const shown = credit ? `<span class="note">Shown with each <b>new object</b> the team accepts from your proposal: “(proposed by ${login ? esc(signedAs) : 'your name'})” in its note,
      on this site and in the files it gives. You may ask the team to remove it at any time.</span>`
    : '<span class="note">Kept with your proposal for the team; this site does not show the names of who proposed for now.</span>';
  const yes = await ask({title: 'Propose your labels to the team', yes: 'Send them', html: `
    <p>Your <b>${L.entries.length} label${L.entries.length === 1 ? '' : 's'}</b> of this session go to the team of these recordings. Nobody else sees them:
      the team compares them with the published ones and decides, object by object. They stay in this browser too.</p>
    ${login && A.name ? `<p>Sent as <b>${esc(A.name)}</b> (<span class="mono">${esc(login)}</span>) ${CTX.roleBadge(A.role)}.<br>${shown}</p>`
      : login ? `<p>Sent by <b class="mono">${esc(login)}</b> ${CTX.roleBadge(A.role)}.</p>
        <label class="wide">Your name on the labels <span class="muted">(kept for your account)</span>
          <input type="text" id="l_myname" maxlength="40" value="" placeholder="${esc(login)}" autocomplete="name">
          <span class="note warn">You have not given a name: without one, your login <b class="mono">${esc(login)}</b> is written in the ground truth with each
            new object the team accepts. Your first and last name, or a pseudonym, if you prefer.</span></label>` : `<label class="wide">Your name or a pseudonym <input type="text" id="l_name" maxlength="40" value="${esc(name0)}" placeholder="e.g. Jane D. or starwatcher" autocomplete="nickname">${shown}</label>`}
    <label class="wide">What you added or changed, and why <span class="muted">(optional)</span>
      <textarea id="l_comment" rows="3" maxlength="1000" placeholder="e.g. a faint meteor at 21:14, near the edge; the plane at 22:03 was labelled as a meteor"></textarea></label>
    <label class="wide">Your e-mail address <span class="muted">(optional)</span> <input type="email" id="l_email" maxlength="254" value="${esc(mail0)}" placeholder="name@example.org" autocomplete="email"></label>
    <p class="note">If you give your e-mail address, we can thank you :-) We will never share it: only the team sees it, and it goes with your proposal.</p>
    <p class="note">${login ? '' : 'Of your connection, only a keyed fingerprint is kept, to limit abuse. '}${P && P.limit ? `You can send <b>${left}</b> more proposal${left === 1 ? '' : 's'} today.` : ''}</p>`});
  if (!yes) return;
  const mine = $('#l_myname') ? $('#l_myname').value.trim() : '';
  if (login && mine) {   // the name of the account, saved first: the proposal goes under it
    try { await CTX.setName(mine); } catch (e) { notify('error', 'Your name was not saved: ' + e.message + '. Nothing sent.', 9000); return; }
  }
  const name = login || ($('#l_name') ? $('#l_name').value : '').trim();
  const email = ($('#l_email') ? $('#l_email').value : '').trim(), comment = ($('#l_comment') ? $('#l_comment').value : '').trim();
  if (!name) { notify('warn', 'A name or a pseudonym is needed: nothing sent.'); return; }
  if (!login) localStorage.setItem('catalog_name', name);
  if (email) localStorage.setItem('catalog_email', email); else localStorage.removeItem('catalog_email');
  const j = layer.toFile(L, lctx(), {url: location.origin + `/d/${R.src.d}/${R.src.s}`, title: $('#v_head .title') ? $('#v_head .title').textContent : ''});
  try {
    const r = await CTX.post('api/proposal', {d: R.src.d, s: R.src.s, name, file: j, email, comment});
    const p = r.proposal || {};
    notify('ok', `Sent: ${p.count} label${p.count === 1 ? '' : 's'}${p.left_out ? `, ${p.left_out} left out (not readable for this session)` : ''}. Thank you!`
      + (r.left != null ? ` ${r.left} more today.` : ''), 7000);
  } catch (e) { notify('error', 'Not sent: ' + e.message, 9000); }
}

async function myImport(file) {
  try {
    if (file.size > 12e6) throw new Error('this file is too large for labels');   // 10 000 labels exported with their notes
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
    ${CTX.roleBadge(CTX.need('review'))}<span class="note" id="v_runnote"></span>`;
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

// ---- the thumbnail of the dataset, chosen by a validator: a stretch of frames, a crop, a composite ----
const TMODES = {max: 'Max', trail: 'Trail', time: 'Time colours'};
const TMODE_HELP = {max: 'every pixel at its brightest: the classic stack', trail: 'the sky, with what got brighter on top: the trail stands out',
                    time: 'the colour of the trail tells when it passed (blue first, red last)'};
let T = null;   // {d, s, a, b, crop, mode, drawing}: the thumbnail being chosen, for the session shown

function thumbPanel() {
  const panel = $('#v_thumb'), box = $('#v_thumbBody');
  if (!CTX || !CTX.can('describe') || !R.info) { panel.hidden = true; T = null; rDrawImage(); rDrawTimeline(); return; }
  const need = CTX.need('describe');
  panel.className = `panel cpanel thumbtool rolep r-${need}` + (panel.classList.contains('side') ? ' side' : '');
  $('#v_thumbBadge').innerHTML = CTX.roleBadge(need);
  panel.hidden = false;
  if (!T || T.d !== CTX.d || T.s !== CTX.s) {
    const t0 = CTX.thumbnail && CTX.thumbnail.session === CTX.s ? CTX.thumbnail : null;
    T = {d: CTX.d, s: CTX.s, a: t0 ? t0.first : R.g, b: t0 ? t0.last : Math.min(R.info.total - 1, R.g + 24), crop: t0 ? t0.crop : null,
         mode: t0 ? t0.mode : 'trail', drawing: false};
  }
  if (!CTX.composites) {
    box.innerHTML = `<p class="note">Composite images need numpy on the server (requirements.txt): the thumbnail is the middle frame of the first session.</p>`;
    return;
  }
  box.innerHTML = `<div class="trows">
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
// The canvas of the image may hold more pixels than the image (a small image is drawn larger, replay/draw.js): what is
// drawn over it is in pixels of the image (IW × IH), its sizes in pixels of the screen (IK: pixels of the image per pixel)
const IW = () => R.meta ? R.meta.w : $('#r_img').width, IH = () => R.meta ? R.meta.h : $('#r_img').height;
const IK = c => IW() / Math.max(1, c.getBoundingClientRect().width || c.clientWidth);
function cropPointer() {
  const c = $('#r_img');
  const at = e => { const r = c.getBoundingClientRect(); return [(e.clientX - r.left) * IW() / r.width, (e.clientY - r.top) * IH() / r.height]; };
  let p0 = null, before = null;
  c.addEventListener('pointerdown', e => {
    if (!T || !T.drawing) return;
    p0 = at(e); before = T.crop; c.setPointerCapture(e.pointerId); e.preventDefault(); e.stopImmediatePropagation();
  }, true);
  c.addEventListener('pointermove', e => {
    if (!T || !T.drawing || !p0) return;
    const [x1, y1] = at(e);
    if (Math.hypot(x1 - p0[0], y1 - p0[1]) / IK(c) < 24) { T.crop = before; rDrawImage(); return; }   // a click, not a frame
    let w = Math.abs(x1 - p0[0]), h = Math.abs(y1 - p0[1]);
    if (w > h * 4 / 3) h = w * 3 / 4; else w = h * 4 / 3;
    w = Math.min(w, IW(), IH() * 4 / 3); h = w * 3 / 4;
    const x = Math.max(0, Math.min(IW() - w, x1 < p0[0] ? p0[0] - w : p0[0])), y = Math.max(0, Math.min(IH() - h, y1 < p0[1] ? p0[1] - h : p0[1]));
    T.crop = [Math.round(x), Math.round(y), Math.max(16, Math.round(w)), Math.max(16, Math.round(h))];
    rDrawImage();
  });
  c.addEventListener('pointerup', () => { if (!p0) return; p0 = null; T.drawing = false; c.style.touchAction = ''; thumbState(); });
}

function thumbImage(x, c) {   // up.imageOver: the crop, the rest dimmed
  const cr = T && T.crop;
  if (!cr) return;
  const k = IK(c), W = IW(), H = IH();
  x.save();
  x.fillStyle = 'rgba(0, 0, 0, .5)';
  x.fillRect(0, 0, W, cr[1]); x.fillRect(0, cr[1] + cr[3], W, H - cr[1] - cr[3]);
  x.fillRect(0, cr[1], cr[0], cr[3]); x.fillRect(cr[0] + cr[2], cr[1], W - cr[0] - cr[2], cr[3]);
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
const DL = {fmt: 'bin', t: 0, seq: 0, crop: 'whole', speed: '1', vseq: 0, vt: 0, job: null, poll: 0,
  ov: []};   // ov: what is drawn over a video, nothing unless it is asked

function dlRange() {   // the object selected, with a second before and after; else two seconds around the frame shown
  return [...videoRange(), GT.sel || GT.trk];
}

function dlFill() {
  if (!CTX || !R.info) return;
  const [a, b, o] = dlRange(), q = `d=${encodeURIComponent(CTX.d)}&s=${encodeURIComponent(CTX.s)}`, origin = location.origin;
  const link = (href, ic, text, title) => `<a class="btn small" href="${href}" download title="${esc(title)}">${icon(ic, 'sm')}${text}</a>`;
  // the command of this system: wget, else curl.exe on Windows (10 and 11 have it; in PowerShell 5 "curl" is another
  // command); the tool chosen on the page of the dataset, when one was (catalog_dltool)
  const tool = localStorage.getItem('catalog_dltool') || (/Windows/.test(navigator.userAgent) ? 'windows' : 'wget');
  const exe = tool === 'windows' ? 'curl.exe' : tool === 'curl' ? 'curl' : null;
  const wget = exe ? `${exe} -s "${origin}/api/manifest?${q}&fmt=curl" | ${exe} -K -` : `wget -x -nH --cut-dirs=1 -c -i "${origin}/api/manifest?${q}"`;
  const toolName = exe ? 'curl' : 'wget', toolFor = tool === 'windows' ? ' (Windows: PowerShell or the command prompt)' : '';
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
      <div class="vov"><span class="muted">Drawn over the frames</span><span class="seg" role="group" aria-label="Drawn over the frames">${VIDEO_OVERLAYS.map(([v, t, h]) =>
        `<button type="button" data-vov="${v}" title="${esc(h)}">${esc(t)}</button>`).join('')}</span></div>
      <p class="note" id="dlv_note">…</p>
      <p class="note" id="dlv_queue"></p>
      <div class="dlrow"><button class="btn" type="button" id="dlv_go">${icon('film')}Make the video</button><a class="btn" id="dlv_meta" download title="A file beside the video: the UTC time of each frame, the camera, the objects labelled and detected and where they are">${icon('file-text')}Metadata (.json)</a><span id="dlv_job"></span></div></div>` : ''}
    <div class="setgrp"><span class="t">The whole session</span>
      <p class="note">Too heavy for one file: its segments one by one, for a download tool that resumes where it stopped. The ${toolName} command${toolFor}
        is all you need: it reads the manifest (the list of the addresses of the files) itself. Another system: the page of the dataset gives each command.</p>
      <div class="dlrow">${link(`/api/manifest?${q}`, 'file-text', 'Manifest', 'The addresses of every file of the session, one per line')}${link(`/api/manifest?${q}&fmt=json`, 'file-text', 'Manifest (JSON)', 'The same, with the size of every file')}
        <button class="btn small" type="button" data-copy="${esc(wget)}" title="${esc(wget)}">${icon('terminal', 'sm')}Copy the ${toolName} command</button></div></div>
    <div class="setgrp"><span class="t">Detections and labels</span>
      <div class="dlrow">${link(`/api/detections.csv?${q}`, 'table', CTX.extract === false ? 'Detections (CSV)' : 'FMDT detections (CSV)', 'Every track found during the night (FMDT, or the meteors of RMS): kind, frames, positions')}
        ${link(`/api/ground_truth.json?${q}`, 'tag', 'Ground truth (JSON)', 'The published labels, frames of the session')}
        ${link(`/api/gt/export?${q}`, 'file-text', 'fmdt-check file', 'The ground truth as fmdt-check / fmdt-visu --gt-path read it')}</div></div>
    <p class="note quota" id="dl_quota"></p>`;
  CTX.quota(true).then(j => { const el = $('#dl_quota'); if (el && j) { el.innerHTML = icon('gauge', 'sm') + esc(CTX.quotaText(j)); el.classList.toggle('err', j.downloads.limit != null && j.downloads.used >= j.downloads.limit); } });
  for (const b of document.querySelectorAll('[data-dlfmt]')) b.onclick = () => { DL.fmt = b.dataset.dlfmt; dlCheck(); };
  for (const id of ['#dl_a', '#dl_b']) $(id).oninput = () => { clearTimeout(DL.t); DL.t = setTimeout(() => { dlCheck(); vidCheck(); }, 250); };
  for (const b of document.querySelectorAll('[data-vcrop]')) b.onclick = () => { DL.crop = b.dataset.vcrop; vidCheck(); };
  for (const b of document.querySelectorAll('[data-vspeed]')) b.onclick = () => { DL.speed = b.dataset.vspeed; vidCheck(); };
  for (const b of document.querySelectorAll('[data-vov]')) b.onclick = () => {   // what is drawn
    const v = b.dataset.vov;
    DL.ov = DL.ov.includes(v) ? DL.ov.filter(x => x !== v) : [...DL.ov, v];
    vidCheck();
  };
  if ($('#dlv_go')) $('#dlv_go').onclick = vidAsk;
  vidJobShow();   // the menu made again: the video being made, or made (its link), still there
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
  for (const x of document.querySelectorAll('[data-vov]')) x.setAttribute('aria-pressed', String(DL.ov.includes(x.dataset.vov)));
  const p = videoParams(a, b, DL.crop, DL.speed, DL.ov);
  go.disabled = true;
  const mj = $('#dlv_meta'); mj.removeAttribute('href'); mj.classList.add('disabled');
  if (b < a || a < 0) { note.textContent = 'The end comes before the start.'; note.classList.add('err'); return; }
  const j = await videoCheck(p, CTX.headers());
  if (my !== DL.vseq) return;
  note.classList.toggle('err', !!j.error);
  if (j.error) { note.textContent = j.error; return; }
  note.textContent = videoNote(j, DL.speed);
  mj.href = `${META_URL}?${p}`; mj.classList.remove('disabled');
  if (j.over_daily) { note.textContent += ' · nothing left of the downloads of today (starts again at 00:00 UTC)'; note.classList.add('err'); return; }
  const Q = j.queue || {};
  if (!Q.overlays) for (const x of document.querySelectorAll('[data-vov]')) { x.disabled = true; x.title = 'Needs numpy on the server'; }
  vidQueue(Q);
  const left = Q.daily ? Q.daily - Q.daily_used : 0;
  go.disabled = !Q.daily || left <= 0 || Q.full || vidBusy();
  DL.params = p;
}

// the queue of the videos of the site (catalog/videojobs.py): free (it starts at once) or busy (its place), what is
// left today; and the video being made for this visitor, followed until it can be downloaded
function vidQueue(Q) {
  const el = $('#dlv_queue');
  if (!el || !Q) return;
  const left = Q.daily ? Math.max(0, Q.daily - Q.daily_used) : 0;
  el.innerHTML = `${icon(Q.start_now ? 'circle-check' : 'clock', 'sm')} ${Q.full ? `The queue is full (${Q.waiting} waiting): try again in a few minutes.`
    : Q.start_now ? 'The server is free: a video starts at once.' : `The server is busy: ${Q.making} being made, ${Q.waiting} waiting before a new one.`}
    ${Q.daily ? `${left} video${left === 1 ? '' : 's'} left today.` : 'No video for a visitor on this site.'}`;
}

// a video being made (waiting or making) holds the button; a video made does not (its link stays, another may be asked)
const vidBusy = () => !!DL.job && ['waiting', 'making'].includes(DL.job.state);

async function vidAsk() {
  const p = DL.params;
  if (!p || vidBusy()) return;
  $('#dlv_go').disabled = true;
  try {
    const r = await CTX.post('api/video/job', Object.fromEntries(p));
    DL.job = r.job; DL.jobOf = CTX.d + '/' + CTX.s; vidFollow();
  } catch (e) { notify('error', 'No video: ' + e.message, 8000); $('#dlv_go').disabled = false; }
}

function vidJobShow() {
  const el = $('#dlv_job'), J = DL.job;
  if (!el) return;
  if (!J || DL.jobOf !== CTX.d + '/' + CTX.s) { el.innerHTML = ''; return; }   // none, or of another session
  const pct = J.total ? Math.round(100 * J.done / J.total) : 0;
  el.innerHTML = J.state === 'waiting' ? `<span class="note">${icon('clock', 'sm')} waiting: ${J.position === 1 ? 'next' : `${J.position}th in the queue`}</span> <button class="btn small" type="button" id="dlv_cancel">Cancel</button>`
    : J.state === 'making' ? `<span class="note">${icon('refresh-cw', 'sm')} being made: ${pct} %</span> <button class="btn small" type="button" id="dlv_cancel">Cancel</button>`
    : J.state === 'done' ? `<a class="btn small primary" href="/api/video/file?id=${esc(J.id)}" download>${icon('download', 'sm')}Download (${size(J.bytes || 0)})</a>`
    : `<span class="note err">${esc(J.error || J.state)}</span>`;
  const c = $('#dlv_cancel');
  if (c) c.onclick = async () => { try { await CTX.post('api/video/job/cancel', {id: J.id}); } catch (e) { /* gone already */ } DL.job = null; vidJobShow(); vidCheck(); };
}

async function vidFollow() {   // asked again every second and a half until made (or failed); then downloaded once
  const my = ++DL.poll;
  vidJobShow();
  while (DL.job && my === DL.poll && ['waiting', 'making'].includes(DL.job.state)) {
    await new Promise(r => setTimeout(r, 1500));
    try {
      const r = await fetch('/api/video/job?id=' + encodeURIComponent(DL.job.id), {headers: CTX.headers()});
      if (!r.ok) { DL.job = null; break; }
      const j = await r.json();
      DL.job = j.job; vidQueue(j.queue); vidJobShow();
    } catch (e) { /* the next try */ }
  }
  const J = DL.job;
  if (J && J.state === 'done') {
    notify('ok', 'The video is ready: it is downloading (it stays an hour in the Download menu).', 6000);
    const a = document.createElement('a');
    a.href = '/api/video/file?id=' + encodeURIComponent(J.id); a.download = '';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => { if (DL.job === J) { DL.job = null; vidJobShow(); vidCheck(); } }, 3600e3);
  } else if (J && J.state !== 'done') { notify('error', 'No video: ' + (J.error || J.state), 8000); DL.job = null; vidCheck(); }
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
  note.textContent = `${j.frames.toLocaleString('en')} frames (${(j.frames / (CTX.fps || 25)).toFixed(1)} s) · ${size(j.bytes)} of frames${DL.fmt === 'binz' ? ', less once compressed' : ''} · at most ${size(j.max_bytes)}${j.kept ? ` · kept in a video (${j.kept}): given decoded` : ''}`;
  if (j.over_daily) {   // more than this address may still download today: said before it is asked
    note.textContent += ` · more than the ${size(j.daily_left)} left today (starts again at 00:00 UTC)`; note.classList.add('err'); return;
  }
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

// ---- FMDT again on this session (the team: CTX.can('fmdt')): its settings, the queue of this session ----
// The request goes to the queue of the catalog; a separate runner (catalog.py run-requests) takes them one at a time.
// While it runs, every visitor of the session sees it here (livebar) and its tracks appear (liveImage, liveTimeline).
const FM = {seq: 0};
const LIVE_TRACKS_FRAMES = 90000;   // up to an hour at 25 fps: its tracks drawn live by default (a log per frame beyond is slow)
const ago = s => s == null ? '' : s < 90 ? `${s} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;

function runnerLine(rn, running) {   // which FMDT will run, and whether a runner is there to run it
  if (!rn) return `<p class="note warn">${icon('triangle-alert', 'sm')}No runner has started on this catalog yet: the FMDT that will run is not known, and a request waits
    until one starts (<span class="mono">catalog.py run-requests</span>). FMDT_EXTRA needs it.</p>`;
  const v = rn.tag ? `${esc(rn.tag)}${rn.since_tag ? ` + ${num(rn.since_tag)} commit${rn.since_tag === 1 ? '' : 's'}` : ''}${rn.commit ? ` · commit <span class="mono">${esc(rn.commit)}</span>` : ''}`
    : '<span class="muted">its version is not said (--version)</span>';
  const late = !running && rn.age_s != null && rn.age_s > 180;
  return `<div class="fmver"><span>${icon('cpu', 'sm')}<b>${esc(rn.program || 'FMDT')}</b> ${v}</span>
      <span class="mono muted" title="sha256 of the program">${esc((rn.sha256 || '').slice(0, 12))}</span>
      <span class="${late ? 'warn' : 'muted'}">${running ? 'the runner is running a request' : late ? `the runner last looked at the queue ${ago(rn.age_s)}: is it still running?` : `runner seen ${ago(rn.age_s)}`}</span></div>
    ${rn.version_line ? `<p class="note mono fmvl">${esc(rn.version_line)}</p>` : ''}`;
}

async function fmdtPanel() {
  const panel = $('#v_fmdt'), box = $('#v_fmdtBody');
  if (!CTX || !CTX.can('fmdt') || !R.info || CTX.extract === false) { panel.hidden = true; return; }
  const my = ++FM.seq, ctx = CTX, need = CTX.need('fmdt');
  panel.className = `panel cpanel fmdtp rolep r-${need}` + (panel.classList.contains('side') ? ' side' : '');
  $('#v_fmdtBadge').innerHTML = CTX.roleBadge(need);
  panel.hidden = false;
  fmdtForm(box, {d: ctx.d, s: ctx.s, post: ctx.post, headers: ctx.headers, alive: () => my === FM.seq && CTX === ctx,
                 onSent: () => { fmdtPanel(); livePoll(); }});
}

// The form of a request of FMDT on one session (the panel of the viewer, and Administration > Computations): its
// settings, FMDT_EXTRA, the FMDT the runner will run, the command it will run (asked to the server as it is typed),
// the requests of this session. o: {d, s, post(path, body), headers(), alive(): still shown, onSent(), list: show the
// requests of the session (default true)}.
export async function fmdtForm(box, o) {
  const {d, s, post} = o, alive = o.alive || (() => box.isConnected);
  const A = await fetch(`/api/admin/fmdt?d=${encodeURIComponent(d)}&s=${encodeURIComponent(s)}`, {headers: o.headers()}).then(r => r.ok ? r.json() : null).catch(() => null);
  if (!alive()) return;
  if (!A) { box.innerHTML = '<p class="note err">The queue of the computations cannot be read now.</p>'; return; }
  const spec = {fmdt: A.fmdt, more: A.fmdt_more || []}, list = A.requests;
  const last = list.find(r => r.fmdt);   // the settings of the last request of this session, to start from
  const v0 = last ? last.fmdt : {}, m0 = last && last.fmdt_more ? last.fmdt_more : {}, x0 = last && last.fmdt_extra ? last.fmdt_extra : '';
  const lt0 = last && typeof last.live_tracks === 'boolean' ? last.live_tracks : (A.frames || 0) <= LIVE_TRACKS_FRAMES;
  const running = list.some(r => r.state === 'running'), rn = A.runner;
  const inp = (p, v) => `<label title="${esc(p.option)}: ${p.min} to ${p.max}${p.integer ? ', an integer' : ''}${p.help ? '. ' + esc(p.help) : ''}"><span class="mono">${esc(p.option)}</span>
      <input type="number" data-fm="${esc(p.key)}" min="${p.min}" max="${p.max}" step="${p.integer ? 1 : 'any'}" value="${esc(v ?? '')}" placeholder="${p.min}–${p.max}"></label>`;
  const known = rn && rn.options ? Object.keys(rn.options).filter(x => x.startsWith('--')).sort() : [];
  const STATE = {waiting: 'warn', running: 'ok', done: 'ok', failed: 'err', cancelled: ''};
  const uid = 'fm' + Math.random().toString(36).slice(2, 8);   // two forms may be in one page: ids of their own
  box.innerHTML = `${runnerLine(rn, running)}
    <p class="note">FMDT again on the frames of this session, as FMDT got them during the night, with these settings. The request waits in the queue of
      the site; the runner takes them one at a time. While it runs, everyone who looks at this session sees how far it went.${last ? ' Filled with the settings of the last request.' : ''}</p>
    <div class="fmgrid">${spec.fmdt.map(p => inp(p, v0[p.key])).join('')}</div>
    <details class="fmmore"${Object.keys(m0).length || x0 ? ' open' : ''}><summary>More settings <span class="muted">(empty: as during the night)</span></summary>
      <div class="fmgrid">${spec.more.map(p => inp(p, m0[p.key])).join('')}</div>
      <label class="wide"><span class="mono">FMDT_EXTRA</span> <span class="muted">(more FMDT options, checked against the --help of the FMDT that will run)</span>
        <input type="text" data-fmx maxlength="${A.extra_max || 300}" value="${esc(x0)}" placeholder="e.g. --trk-ext-d 5 --knn-s 0.2" spellcheck="false" autocomplete="off" list="${uid}_opts"></label>
      <datalist id="${uid}_opts">${known.map(x => `<option value="${esc(x)}">`).join('')}</datalist>
      <p class="note">Not here: the options of the acquisition (FMDT_SHIFT, FMDT_BLACK: the frames are those of the night), what reads or writes files
        (paths, videos), what changes which frames FMDT reads, and the options that have a field above. Only the options of this FMDT get through.</p></details>
    <label class="fmlive"><input type="checkbox" data-fml${lt0 ? ' checked' : ''}> Draw its tracks live for the visitors
      <span class="muted">(FMDT then writes a log per frame: slower on a long session; without it, how far it went and how many meteors)</span></label>
    <label class="wide">Note <input type="text" data-fmn maxlength="300" placeholder="why (shown in the queue)"></label>
    <div class="fmcmdh"><span class="t">The command the runner will run</span><button class="btn small" type="button" data-fmcopy title="Copy the command">${icon('copy', 'sm')}Copy</button></div>
    <pre class="fmcmd mono" data-fmcmd>…</pre>
    <p class="note">An option given twice: FMDT keeps the first, so the settings of the request come before the fixed options of the runner.
      <span class="mono">runs/&lt;request&gt;/</span> is the folder of the run, named when it is asked.</p>
    <div class="actions"><button class="btn primary" type="button" data-fmgo>${icon('play', 'sm')}Run FMDT on this session</button><span class="note" data-fmmsg></span></div>
    ${o.list !== false && list.length ? `<div class="fmlist">${list.slice(0, 8).map(r => `<div class="fmrow"><span class="chip ${STATE[r.state] || ''}">${esc(r.state)}</span>
        <span class="mono">${esc(String(r.utc || '').slice(0, 16).replace('T', ' '))}</span><span class="muted mono">${esc(r.options || '')}</span>
        ${r.state === 'running' ? `<span class="mono">${+r.progress || 0} %</span>` : r.state === 'done' ? `<span>${num(+r.meteors || 0)} meteors</span>` : r.state === 'failed' ? `<span class="err">${esc(r.error || '')}</span>` : ''}
        ${r.state === 'waiting' ? `<button class="btn small" type="button" data-fmcancel="${esc(r.id)}">${icon('x', 'sm')}Cancel</button>` : ''}</div>`).join('')}</div>` : ''}`;
  const q = sel => box.querySelector(sel), cmd = q('[data-fmcmd]'), go = q('[data-fmgo]'), msg = q('[data-fmmsg]');
  const form = () => {
    const vals = k => Object.fromEntries([...box.querySelectorAll('[data-fm]')].filter(i => spec[k].some(p => p.key === i.dataset.fm)).map(i => [i.dataset.fm, i.value.trim()]));
    return {d, session: s, fmdt: vals('fmdt'), more: Object.fromEntries(Object.entries(vals('more')).filter(([, v]) => v !== '')),
            extra: q('[data-fmx]').value.trim(), live_tracks: q('[data-fml]').checked};
  };
  let seq = 0, timer = null;
  const preview = async () => {   // the exact command, from the server (as the runner builds it), or what is wrong
    const n = ++seq;
    let j = null;
    try { j = await post('api/admin/fmdt/preview', form()); } catch (e) { j = {error: e.message}; }
    if (n !== seq || !cmd.isConnected) return;
    cmd.textContent = j.command || j.error || '';
    cmd.classList.toggle('err', !j.command);
    go.disabled = !j.command;
  };
  const later = () => { clearTimeout(timer); timer = setTimeout(preview, 250); };
  box.querySelectorAll('input').forEach(i => i.addEventListener(i.type === 'checkbox' ? 'change' : 'input', later));
  preview();
  q('[data-fmcopy]').onclick = () => navigator.clipboard.writeText(cmd.textContent).then(() => notify('ok', 'Copied', 1500), () => {});
  go.onclick = async () => {
    go.classList.add('busy');
    try {
      await post('api/admin/request', Object.assign(form(), {note: q('[data-fmn]').value}));
      notify('ok', rn && !(rn.age_s > 180) || running ? 'In the queue: it starts when the runner takes it' : 'In the queue: it waits for a runner', 5000);
      if (o.onSent) o.onSent();
    } catch (e) { msg.textContent = e.message; msg.classList.add('err'); }
    finally { go.classList.remove('busy'); }
  };
  for (const b of box.querySelectorAll('[data-fmcancel]')) b.onclick = async () => {
    try { await post('api/admin/request/cancel', {id: b.dataset.fmcancel}); if (o.onSent) o.onSent(); } catch (e) { notify('error', e.message); }
  };
}

// ---- FMDT running on this session, for everyone: a bar with a green dot, the tracks found so far on the image and
// the timeline (/api/run/live, read every few seconds while the viewer is shown) ----
const LIVE_EVERY = 3000;
const LIVE = {j: null, busy: false, was: null};
async function livePoll() {
  if (!visible() || !CTX || !R.src || R.src.kind !== 'catalog' || LIVE.busy) return;
  const ctx = CTX;
  LIVE.busy = true;
  let j = null;
  try { j = await fetch(`/api/run/live?d=${encodeURIComponent(ctx.d)}&s=${encodeURIComponent(ctx.s)}`).then(r => r.ok ? r.json() : null); } catch (e) {}
  LIVE.busy = false;
  if (CTX !== ctx) return;
  const before = LIVE.j && LIVE.j.running ? LIVE.j.running.id : null;
  LIVE.j = j;
  const run = j && j.running, bar = $('#v_live');
  if (before && (!run || run.id !== before)) {   // it ended: its tracks are a run of the session now
    notify('ok', 'FMDT finished on this session' + (ctx.can('review') ? ': its tracks are in the Tracks bar' : ''), 6000);
    runsBar(ctx); if (ctx.can('fmdt')) fmdtPanel();
  }
  if (!run) {
    bar.hidden = !(j && j.waiting);
    if (j && j.waiting) bar.innerHTML = `<span class="ldot wait"></span><b>FMDT</b><span class="note">${j.waiting} request${j.waiting === 1 ? '' : 's'} of the team waiting for this session</span>`;
  } else {
    const at = run.frame != null ? run.frame : null, tot = run.total || (R.info ? R.info.total : 0);
    const pct = tot && at != null ? Math.min(100, 100 * (at + 1) / tot) : +run.progress || 0;
    const f = run.fmdt || {}, more = run.fmdt_more || {};
    bar.hidden = false;
    bar.innerHTML = `<span class="ldot"></span><b>FMDT is running on this session</b>
      <span class="lprog"><span style="width:${pct.toFixed(1)}%"></span></span><span class="mono">${pct.toFixed(0)} %</span>
      <span>${num(run.meteors || 0)} meteor${run.meteors === 1 ? '' : 's'} so far</span>
      ${at != null ? `<button class="btn small" type="button" id="lv_go" title="Show the frame FMDT reads now">${icon('crosshair', 'sm')}frame ${num(at + 1)}</button>` : ''}
      <span class="note mono" title="the settings of this run">hyst ${esc(f.hyst_lo)}/${esc(f.hyst_hi)} · knn ${esc(f.knn_d)} · ddev ${esc(f.trk_ddev)}${Object.entries(more).map(([k, v]) => ` · ${esc(k.replace(/_/g, ' '))} ${esc(v)}`).join('')}${run.fmdt_extra ? ' · ' + esc(run.fmdt_extra) : ''}</span>
      ${run.live_tracks ? '' : '<span class="note">its tracks are drawn once it ends</span>'}`;
    if ($('#lv_go')) $('#lv_go').onclick = () => rSeek(Math.max(0, at));
  }
  rDrawTimeline(); rDrawImage();
}
const liveRun = () => LIVE.j && LIVE.j.running && R.src && CTX && R.src.d === CTX.d && R.src.s === CTX.s ? LIVE.j.running : null;

function liveTimeline(x, X, h) {   // up.timelineOver: where FMDT is, what it found (dashed, above the night's tracks)
  const run = liveRun();
  if (!run) return;
  x.save();
  if (run.frame != null) {
    x.fillStyle = tok('--ok'); x.globalAlpha = .12; x.fillRect(X(0), 0, Math.max(0, X(run.frame + 1) - X(0)), h);
    x.globalAlpha = 1; x.fillRect(X(run.frame + 1) - 1, 0, 2, h);
  }
  x.strokeStyle = tok('--ok'); x.lineWidth = 2; x.setLineDash([3, 2]);
  for (const t of run.tracks || []) if (t.type === 'meteor') x.strokeRect(X(t.fbeg), 2, Math.max(3, X(t.fend + 1) - X(t.fbeg)), Math.max(6, h * .22));
  x.restore();
}

function liveImage(x, c) {   // up.imageOver: the meteors FMDT found around the frame shown, a dashed line from begin to end
  const run = liveRun();
  if (!run || !R.info) return;
  const g = R.g, k = IK(c), sx = IW() / R.info.w, sy = IH() / R.info.h;
  x.save(); x.strokeStyle = tok('--ok'); x.fillStyle = tok('--ok'); x.lineWidth = 2 * k; x.setLineDash([6 * k, 4 * k]);
  x.font = `${12 * k}px sans-serif`;
  for (const t of run.tracks || []) {
    if (t.type !== 'meteor' || g < t.fbeg - 10 || g > t.fend + 25) continue;
    x.beginPath(); x.moveTo(t.xbeg * sx, t.ybeg * sy); x.lineTo(t.xend * sx, t.yend * sy); x.stroke();
    x.fillText('FMDT now', t.xend * sx + 6 * k, t.yend * sy - 6 * k);
  }
  x.restore();
}

// ---- a proposal of labels seen in the viewer (the team: CTX.can('review')): /d/<d>/<s>?proposal=<id> ----
// Its objects on the image and the timeline, in the colour of what they are to the published ground truth (new,
// changed: the published one dashed beside it, the same), a bar to go from one to the next and to decide.
const PROP = {j: null, i: 0, seq: 0};
const PCOL = {new: '--ok', changed: '--warn', same: '--text-muted'};
document.addEventListener('keydown', e => {   // y: accept the object shown, x: refuse it (not while typing; a is "add a label")
  if (!PROP.j || $('#v_prop').hidden || e.ctrlKey || e.metaKey || e.altKey || e.target.closest('input, textarea, select, [contenteditable]')) return;
  if (e.key === 'y' || e.key === 'x') { e.preventDefault(); propDecide(e.key === 'y' ? 'accepted' : 'refused'); }
});
async function propOpen(ctx) {
  const Q = new URLSearchParams(location.search), id = Q.get('proposal'), bar = $('#v_prop'), my = ++PROP.seq;
  const g = Q.has('g') ? +Q.get('g') : null;   // a link to one of its objects (Differences on /admin): that one
  const at = rows => { let b = 0; rows.forEach((r, i) => { if (Math.abs(r.entry.gbeg - g) < Math.abs(rows[b].entry.gbeg - g)) b = i; }); return b; };
  if (!id || !ctx.can('review')) { PROP.j = null; bar.hidden = true; return; }
  if (PROP.j && PROP.j.proposal.id === id) { if (g != null && PROP.j.diff.rows.length) PROP.i = at(PROP.j.diff.rows); propBar(); return; }
  PROP.j = null; bar.hidden = false; bar.innerHTML = '<span class="note">comparing the proposal with the published labels…</span>';
  let j = null;
  try { j = await fetch('/api/admin/proposal?id=' + encodeURIComponent(id), {headers: ctx.headers()}).then(r => r.ok ? r.json() : Promise.reject(new Error('not available (' + r.status + ')'))); }
  catch (e) { bar.innerHTML = `<span class="note err">${esc(e.message)}</span>`; return; }
  if (my !== PROP.seq || CTX !== ctx) return;
  if (j.proposal.dataset !== ctx.d || j.proposal.session !== ctx.s) { bar.innerHTML = '<span class="note err">This proposal is of another session.</span>'; return; }
  if (!j.diff) { bar.innerHTML = `<span class="note err">${esc(j.diff_error || 'cannot be compared now')}</span>`; return; }
  for (let t = 0; t < 100 && !(R.info && R.src && R.src.d === ctx.d && R.src.s === ctx.s); t++) await new Promise(ok => setTimeout(ok, 100));   // the session loaded: then to its first object
  if (my !== PROP.seq || CTX !== ctx) return;
  PROP.j = j;
  if (g != null && j.diff.rows.length) { PROP.i = at(j.diff.rows); propBar(); return; }   // the viewer is at it already
  const firsts = j.diff.rows.findIndex(r => r.status !== 'same');   // else the first one to decide
  PROP.i = Math.max(0, firsts);
  propBar(true);
}
function propBar(go) {
  const j = PROP.j, bar = $('#v_prop');
  if (!j) { bar.hidden = true; return; }
  const p = j.proposal, D = j.diff, rows = D.rows, r = rows[PROP.i], c = D.count, need = CTX.need('review');
  bar.hidden = false;
  bar.className = `propbar panel rolep r-${need}`;
  bar.innerHTML = `<div class="row"><b>${icon('upload', 'sm')}Proposal of ${esc(p.name || '?')}</b>${CTX.roleBadge(need)}
      <span class="chip ${p.state === 'accepted' ? 'ok' : p.state === 'refused' ? 'err' : 'warn'}">${esc(p.state)}</span>
      <span class="note">${num(c.new)} new · ${num(c.changed)} changed · ${num(c.same)} the same${D.missing.length ? ` · ${num(D.missing.length)} published not in it` : ''}</span>
      <span class="spacer"></span>
      <button class="btn small" type="button" data-pv="-1" title="The object before"${rows.length ? '' : ' disabled'}>${icon('chevron-left', 'sm')}</button>
      <span class="mono">${rows.length ? `${PROP.i + 1} / ${rows.length}` : '0'}</span>
      <button class="btn small" type="button" data-pv="1" title="The next object"${rows.length ? '' : ' disabled'}>${icon('chevron-right', 'sm')}</button>
      <button class="btn small" type="button" data-pst="accepted" title="Every object of the proposal accepted">${icon('circle-check', 'sm')}Accept all</button>
      <button class="btn small" type="button" data-pst="refused" title="Every object of the proposal refused">${icon('x', 'sm')}Refuse all</button>
      <a class="btn small" href="/admin/proposals" title="The queue of the proposals">${icon('list', 'sm')}Queue</a>
      <button class="btn small hicon" type="button" data-pclose title="Close the proposal">${icon('x', 'sm')}</button></div>
    ${p.comment ? `<p class="note wrap">“${esc(p.comment)}”</p>` : ''}
    <div class="note">${propCounts(rows)}</div>
    ${r ? `<div class="pcur"><span class="chip ${r.status === 'new' ? 'ok' : r.status === 'changed' ? 'warn' : ''}">${esc(r.status)}</span>
      <b>${esc(r.entry.class)}</b> <span class="mono">frames ${num(r.entry.gbeg)}–${num(r.entry.gend)}</span>
      ${r.status === 'changed' ? `<span class="muted">${esc((r.changes || []).join(', '))}${r.num != null ? ` · published as G${esc(r.num)}` : ''}</span>` : ''}
      ${r.entry.note ? `<span class="muted wrap">“${esc(r.entry.note)}”</span>` : ''}
      <span class="spacer"></span>${r.decision ? `<span class="chip ${r.decision === 'accepted' ? 'ok' : 'err'}">${esc(r.decision)}</span>` : r.status === 'same' ? '<span class="muted">already published</span>' : ''}
      <button class="btn small" type="button" data-pobj="accepted"${r.decision === 'accepted' ? ' disabled' : ''} title="Accept this object, then the next one (y)">${icon('check', 'sm')}Accept</button>
      <button class="btn small" type="button" data-pobj="refused"${r.decision === 'refused' ? ' disabled' : ''} title="Refuse this object, then the next one (x)">${icon('x', 'sm')}Refuse</button>
      ${r.decision ? `<button class="btn small" type="button" data-pobj="" title="To decide again">${icon('undo-2', 'sm')}</button>` : ''}</div>` : ''}
    <p class="note">To accept objects into the ground truth: download the file from the queue and open it with <b>Proposal…</b> in the Viewer of MeteorLink Campaign; then mark it here.</p>`;
  for (const b of bar.querySelectorAll('[data-pv]')) b.onclick = () => { PROP.i = (PROP.i + +b.dataset.pv + rows.length) % rows.length; propBar(true); };
  for (const b of bar.querySelectorAll('[data-pst]')) b.onclick = async () => {
    try {
      await CTX.post('api/admin/proposal/state', {id: p.id, state: b.dataset.pst});
      p.state = b.dataset.pst; for (const x of rows) x.decision = b.dataset.pst;
      propBar(); notify('ok', `Every object ${b.dataset.pst}`, 2500);
    } catch (e) { notify('error', e.message); }
  };
  for (const b of bar.querySelectorAll('[data-pobj]')) b.onclick = () => propDecide(b.dataset.pobj || null);
  bar.querySelector('[data-pclose]').onclick = () => { PROP.j = null; PROP.seq++; bar.hidden = true; rDrawTimeline(); rDrawImage(); };
  if (go && r) rSeek(r.entry.gbeg); else { rDrawTimeline(); rDrawImage(); }
}
function propCounts(rows) {   // where the merge stands
  const a = rows.filter(r => r.decision === 'accepted').length, f = rows.filter(r => r.decision === 'refused').length;
  const left = rows.filter(r => !r.decision && r.status !== 'same').length;
  return `${num(a)} accepted · ${num(f)} refused · <b>${num(left)} to decide</b>${left ? '' : ' · all decided'}`;
}
async function propDecide(v) {   // the object shown: accepted, refused or to decide again; then the next one to decide
  const j = PROP.j, rows = j.diff.rows, r = rows[PROP.i];
  try {
    const got = await CTX.post('api/admin/proposal/decide', {id: j.proposal.id, decisions: {[r.index]: v},
      skip: rows.filter(x => x.status === 'same').map(x => x.index)});
    r.decision = v; j.proposal.state = got.proposal.state;
  } catch (e) { notify('error', e.message); return; }
  if (v) {
    const k = rows.findIndex((x, i) => i > PROP.i && !x.decision && x.status !== 'same');
    const k2 = k >= 0 ? k : rows.findIndex(x => !x.decision && x.status !== 'same');
    if (k2 >= 0) { PROP.i = k2; propBar(true); return; }
  }
  propBar();
}
function propTimeline(x, X, h) {   // up.timelineOver: every proposed object, a band at the bottom of the timeline
  if (!PROP.j) return;
  x.save();
  PROP.j.diff.rows.forEach((r, i) => {
    x.fillStyle = tok(PCOL[r.status]); x.globalAlpha = i === PROP.i ? .9 : .45;
    const a = X(r.entry.gbeg), w = Math.max(3, X(r.entry.gend + 1) - a);
    x.fillRect(a, h - Math.max(5, h * .14), w, Math.max(5, h * .14));
    if (i === PROP.i) { x.globalAlpha = 1; x.strokeStyle = tok(PCOL[r.status]); x.lineWidth = 2; x.strokeRect(a - 1, 1, w + 2, h - 2); }
  });
  x.restore();
}
function propImage(x, c) {   // up.imageOver: the proposed objects around the frame shown, and what is published for a changed one
  if (!PROP.j || !R.info) return;
  const g = R.g, k = IK(c), sx = IW() / R.info.w, sy = IH() / R.info.h;
  const line = (o, col, dash, label) => {
    if (o.xbeg == null || o.xend == null) return;
    x.strokeStyle = col; x.fillStyle = col; x.lineWidth = 2 * k; x.setLineDash(dash.map(d => d * k));
    x.beginPath(); x.moveTo(o.xbeg * sx, o.ybeg * sy); x.lineTo(o.xend * sx, o.yend * sy); x.stroke();
    x.beginPath(); x.arc(o.xbeg * sx, o.ybeg * sy, 3 * k, 0, 7); x.fill();
    if (label) x.fillText(label, o.xend * sx + 6 * k, o.yend * sy - 6 * k);
  };
  x.save(); x.font = `${12 * k}px sans-serif`;
  PROP.j.diff.rows.forEach((r, i) => {
    const e = r.entry;
    if (g < e.gbeg - 10 || g > e.gend + 25) return;
    if (r.status === 'changed' && r.was) line(r.was, tok('--text-muted'), [4, 4], 'published');
    line(e, tok(PCOL[r.status]), i === PROP.i ? [] : [6, 4], `${r.status} ${e.class}`);
  });
  x.restore();
}
