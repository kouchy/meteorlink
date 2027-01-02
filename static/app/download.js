// MeteorLink Campaign: the Download block of the Viewer. At its top, what would be downloaded: the object selected, the passage between the
// two marks of the timeline, or the seconds around the frame shown. The last one that was chosen counts, and the list takes another.
// Then what of it: a video (campaign/making.py), the frames in a ZIP (recording/extract.py), its labels, or what is known of it
// (recording/metadata.py). At its bottom, what is being made (making.js).

import {$, DEF, esc, fmtDur, notify} from './base/core.js';
import {levelMark, std} from './base/level.js';
import {store} from './base/theme.js';
import {isMaking, making} from './making.js';
import {GT, gtKey, gtName, gtOf} from './replay/groundtruth.js';
import {markedRange, marksPut, videoMost} from './replay/marks.js';
import {dockAdd, foldAdd, foldSet} from './replay/panels.js';
import {R, rDurOf, rFps, rRecorded, rTotal, rUtcOf, rWaiting, rWhere, utcStr} from './replay/source.js';
import {codecOffered, codecPicked, drawCodec, notThis} from './start/codec.js';
import {cropMargin, cropMarginSet, download, MARGIN_MAX, VIDEO_OVERLAYS, VIDEO_SPEEDS, videoCheck, videoNote, videoObject, videoParams, videoRange, videoSize, videoWhy} from './replay/video.js';

const TABS = [['video', 'Video', 'To look at and to show: the frames as they are shown, in MP4'], ['frames', 'Frames', 'To measure and to keep: the frames themselves, in a ZIP'],
  ['labels', 'Labels', 'What the objects are: the ground truth'], ['meta', 'Metadata', 'What is known of the passage: times, camera, objects']];
const FORMATS = [['bin', 'Raw (.bin)', 'A session folder: the frames one after the other, read by meteorlink.recording.formats.open_session'],
  ['binz', 'Compressed (.binz)', 'The same, compressed without loss'], ['fits', 'FITS cube', 'One cube of 16 bits a pixel and the times of its frames, for astropy, ds9...'],
  ['mkv', 'Video (.mkv)', 'A session folder too, its frames encoded in gray as the codec of a night does: their values, not what the page shows; compared one by one with what was recorded']];
const D = {from: 'frame', object: '', track: null, marks: '', range: null, drawn: '', seq: 0, t: 0, ok: false, place: '', placeAt: 0, wrong: false, asking: false};   // track: the one that was selected; wrong: what was typed is not a passage
const AROUND_MAX = 600;
const around = () => { const s = store('dl_around'), v = s === null || s === '' ? 1 : +s; return v >= 0 && v <= AROUND_MAX ? v : 1; };   // (of this browser; one second when never chosen)
// Standard (base/level.js) shows the video, the labels and the metadata: the frames themselves, the numbers of the frames,
// the codec and the speed of the video, the margin in pixels, the file of fmdt-check and the position are of Advanced.
// A setting that is not at its default stays shown, as everywhere; the tab chosen is kept for Advanced.
const ADV_TAB = 'frames';
const tab = () => { const t = TABS.some(x => x[0] === store('dl_tab')) ? store('dl_tab') : 'video'; return std() && t === ADV_TAB ? 'video' : t; };
const val = name => (document.querySelector(`#dl_bar input[name="${name}"]:checked`) || {}).value;

const radios = (name, L, on) => L.map(([v, t, h]) => `<label class="cb" title="${esc(h)}"><input type="radio" name="${name}" value="${v}"${v === on ? ' checked' : ''}> ${t}</label>`).join('');
// a line of the block: its name at the left, what sets it at the right
const row = (name, what, of, attr = '') => `<div class="dl-row"${attr}>${of ? `<label class="dl-k" ${of}>${name}</label>` : `<span class="dl-k">${name}</span>`}<div class="dl-v"${of ? '' : ` role="group" aria-label="${name}"`}>${what}</div></div>`;
const html = () => `
  <div class="dl-head">
    <span class="gt-grip" title="Drag this panel to the left or the right of the image (or under it, before or after another block); with two panels at the same side, drop it in the upper or the lower half to put it above or below the other.">⠿</span>
    <b>Download</b><span class="fold-sum" id="dl_sum"></span><button class="btn foldbtn" type="button" data-fold="dl" aria-expanded="true" title="Fold this block to one line, or unfold it (or click the title)" aria-label="Fold or unfold this block"><ui-icon name="chevron-up"></ui-icon></button>
    <span class="gt-docks" title="Where this panel goes (stored in this browser)"><button class="btn" type="button" data-dock="left" title="left of the image">◧</button><button class="btn" type="button" data-dock="below" title="under the timeline">⬓</button><button class="btn" type="button" data-dock="right" title="right of the image">◨</button></span>
  </div>
  <div class="dl-body">
    <div class="dl-sel">
      ${row('Selected', '<select id="dl_from" title="What is downloaded: the last one chosen counts"></select><p class="dl-what"><span id="dl_what"></span><span class="mono" id="dl_when"></span></p>', 'for="dl_from"')}
      <div class="dl-row" id="dl_aroundL" title="The seconds taken before and after: 0 for the object alone. They stop at a hole of the recording, and at frames that were not kept"><label class="dl-k" for="dl_around">Margin</label><div class="dl-v"><input type="number" id="dl_around" min="0" max="${AROUND_MAX}" step="0.5"><span class="dl-u">s before and after</span></div></div>
      <div class="dl-row" data-adv="only" title="The first and the last frame: typing here puts the two marks in the timeline"><label class="dl-k" for="dl_a">Frames</label><div class="dl-v"><input type="number" id="dl_a" min="1" aria-label="First frame"><span class="dl-u">to</span><input type="number" id="dl_b" min="1" aria-label="Last frame"></div></div>
    </div>
    <div class="dl-get">
      <span class="seg dl-tabs" role="tablist" aria-label="What to download">${TABS.map(([k, t, h]) => `<button type="button" role="tab" id="dl_t_${k}" data-dl="${k}"${k === ADV_TAB ? ' data-adv="only"' : ''} title="${h}">${t}</button>`).join('')}</span>
      <div class="dl-pane" data-pane="video">
        <p class="note" title="With the gain, the levels and the curve of Image">MP4 of the frames as shown: to look at, not to measure.</p>
        ${row('Area', radios('dl_part', [['whole', 'whole image', 'The whole image'], ['object', 'around the object', 'A part of the image around the object selected']], 'whole') + `<label class="cb" id="dl_cropL" data-adv title="Pixels kept on each side of the object (top, bottom, left, right), from its first to its last position. Empty: 80, made wider to 4:3">margin <input type="number" id="dl_crop" min="0" max="${MARGIN_MAX}" step="10" placeholder="auto" inputmode="numeric"> px</label>`)}
        ${row('Codec', radios('dl_vcodec', [['h264', 'H.264', 'Played everywhere'], ['h265', 'H.265', 'About 3 times smaller, 4 times as long to make. The faintest meteors lose up to a quarter of their light, and some browsers and players do not read it']], store('dl_vcodec') === 'h265' ? 'h265' : 'h264'), '', ' id="dl_vcodecL" data-adv="state"')}
        ${row('Speed', `<select id="dl_speed">${VIDEO_SPEEDS.map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}</select>`, 'for="dl_speed"', ' data-adv')}
        ${row('Overlay', VIDEO_OVERLAYS.map(([v, t, h]) => `<label class="cb" title="${esc(h)}"><input type="checkbox" name="dl_ov" value="${v}"> ${t}</label>`).join(''))}
      </div>
      <div class="dl-pane" data-pane="frames">
        <p class="note" title="metadata.json: the camera, the objects labelled and detected">ZIP of the frames themselves, with their times and metadata: to measure and to keep.</p>
        ${row('Format', radios('dl_fmt', FORMATS, FORMATS.some(f => f[0] === store('extract_fmt')) ? store('extract_fmt') : 'bin'))}
        <div id="dl_mkv" class="dl-pane" hidden>
          ${row('Codec', '<select id="dl_codecName"></select>', 'for="dl_codecName"')}
          ${row('Bits', '<select id="dl_codecBits" title="How many of the bits of each pixel are kept, the high ones"></select><select id="dl_codecLoss" aria-label="Quality" title="Lossless: these bits come back exactly. High quality: a few gray levels away at most, and smaller"></select>', 'for="dl_codecBits"')}
          <div class="dl-row" id="dl_codecSpeedL" title="The time taken for each frame: ultrafast makes the largest files, fast the smallest"><label class="dl-k" for="dl_codecSpeed">Effort</label><div class="dl-v"><select id="dl_codecSpeed"></select></div></div>
        </div>
      </div>
      <div class="dl-pane" data-pane="labels">
        <p class="note">JSON of the ground truth: what each object is, its frames, its times, where it goes.</p>
        ${row('Labels', radios('dl_lab', [['passage', 'of the passage', 'The labels that are in the passage, even in part'], ['night', 'of the whole night', 'Every label of the night']], 'passage'))}
        ${row('Other file', '<span id="dl_gtfile" title="The labels of the whole night, for fmdt-check and fmdt-visu"></span>', '', ' data-adv="only"')}
      </div>
      <div class="dl-pane" data-pane="meta">
        <p class="note" title="And, when a video can be made of the passage, how that video, as set in Video, shows the frames">JSON of the passage: the time of each frame, the camera, the objects labelled and detected.</p>
      </div>
      <div class="dl-row dl-place" data-adv><span class="dl-k">Position</span><div class="dl-v"><label class="cb" title="The position of the camera (GPS of the night) is written in the metadata: useful to triangulate a meteor, and private. Nothing else of what you download says where the camera was"><input type="checkbox" id="dl_place" disabled> write where the camera was</label></div></div>
    </div>
    <div class="dl-foot"><p class="note mono" id="dl_note" role="status"></p><button class="btn primary" type="button" id="dl_go">Download</button></div>
    <div id="dl_jobs"></div>
  </div>`;

// ---- what is selected ----
const objKey = () => GT.sel ? 'l:' + GT.sel.id : GT.trk ? gtKey(GT.trk) : '';
function objName() {
  const t = GT.trk, e = GT.sel || (t && gtOf(t));
  return e ? `${gtName(e)} · ${e.class}` : t ? `#${t.tid} · ${t.type}, no label` : '';
}
const FROM = {object: () => 'object ' + objName(), marks: () => 'between Start and End', frame: () => 'around the frame shown'};
const there = k => k === 'frame' || (k === 'object' ? !!(GT.sel || GT.trk) : !!markedRange());
function follow() {   // the last one chosen: an object that was selected, marks that were put or moved
  const o = objKey(), m = (markedRange() || []).join('-');
  // (a track that was just labelled is the same object: nothing was chosen anew)
  const same = o === D.object || (D.track && GT.sel && (gtOf(D.track) || {}).id === GT.sel.id);
  D.track = GT.trk || (same ? D.track : null);
  if (o && !same) D.from = 'object';
  if (m && m !== D.marks) { D.from = 'marks'; if (!D.marks) foldSet('dl', false); }   // (the two are there now: what they are for)
  D.object = o; D.marks = m;
  if (!there(D.from)) D.from = there('marks') ? 'marks' : there('object') ? 'object' : 'frame';
}
// At each drawing of the timeline (hooks.js timelineDrawn): all that changes a selection draws it again
export function downloadShow() {
  if (!$('#dl_bar') || rWaiting.info) return;   // (another night is being opened: what is held is of the one before)
  if (!R.info || !rRecorded() || !rTotal()) {   // (one that could not be opened, or without a frame: nothing of the one before stays)
    if (D.range) { D.range = null; D.drawn = ''; for (const s of ['#dl_what', '#dl_when', '#dl_sum']) $(s).textContent = ''; say('No frame is shown.', true); }
    return;
  }
  follow();
  const k_ = GT.data ? GT.data.entries : null;
  const moving = D.from === 'frame' && (R.playing || R.follow);   // (the frame shown changes all the time: said, not followed)
  // (gen changes with each frame of a night that runs: not in the key; what is asked names the one of that moment)
  const [a, b] = D.range = moving && D.range ? D.range : videoRange(D.from, around()), key = [R.era || 0, R.src.folder, D.from, a, b, D.object, objName(), D.marks, moving, videoMost()].join('|');
  if (k_ !== D.labels) { D.labels = k_; if (tab() === 'labels') later(); }   // (they came, or changed)
  if (key === D.drawn) return;
  D.drawn = key; D.wrong = false;
  const num = g => (g + 1).toLocaleString('en'), n = b - a + 1, s = rDurOf(a, b), dur = s < 60 ? s.toFixed(1) + ' s' : fmtDur(s), u = rUtcOf(a);
  $('#dl_from').innerHTML = ['object', 'marks', 'frame'].map(k => `<option value="${k}"${k === D.from ? ' selected' : ''}${there(k) ? '' : ' disabled'}>${esc(there(k) ? FROM[k]() : k === 'object' ? 'no object selected' : 'no Start and End in the timeline')}</option>`).join('');
  $('#dl_what').innerHTML = moving ? 'Around the frame shown: stop on the one you want.' : `<b>${num(a)} – ${num(b)}</b> · ${n.toLocaleString('en')} frame${n === 1 ? '' : 's'} · ${dur}`;
  $('#dl_when').textContent = moving ? '' : u == null ? '' : utcStr(u).slice(0, 19) + ' UTC';
  $('#dl_sum').textContent = moving ? '' : `${D.from === 'object' ? objName() : FROM[D.from]()} · ${n.toLocaleString('en')} frames · ${dur}`;
  $('#dl_aroundL').hidden = D.from === 'marks'; if (document.activeElement !== $('#dl_around')) $('#dl_around').value = around();
  for (const [s, v] of [['#dl_a', a + 1], ['#dl_b', b + 1]]) { const el = $(s); el.max = rTotal(); if (document.activeElement !== el) el.value = v; }
  const part = document.querySelector('#dl_bar input[name="dl_part"][value="object"]'); part.disabled = !videoObject();
  if (part.disabled && part.checked) document.querySelector('#dl_bar input[name="dl_part"][value="whole"]').checked = true;
  if (D.place !== R.src.folder) placeKnown(true);
  later();
}
async function placeKnown(anew) {   // the box can be ticked when the night holds a position; never ticked beforehand
  const at = D.place = R.src.folder, el = $('#dl_place'); D.placeAt = performance.now();
  if (anew) { el.checked = false; el.disabled = true; }
  const r = await fetch('/api/replay/place?' + new URLSearchParams(rWhere())).catch(() => null), j = r && r.ok ? await r.json().catch(() => ({})) : {};
  if (D.place === at && r && r.ok) { el.disabled = !j.known; el.closest('label').classList.toggle('muted', !j.known); }
}

// ---- what of it ----
function pix() {   // the pixels of these frames: of the camera, or the bits of the video that keeps them ('' when there are both: the server says it)
  const I = R.info || {}, kept = /^(\d+) bits \([^+]*$/.exec(I.fmt_shown || '');
  return kept ? 'Mono' + kept[1] : I.fmt_shown ? '' : I.fmt || '';
}
function mkv() {   // the last one chosen in this browser, when these frames and this machine take it
  const ok = q => codecOffered(q) && !notThis(q, pix());
  return [store('dl_mkv'), 'h264_10_high', 'high', 'lossless', 'ffv1_8'].find(ok) || store('dl_mkv') || 'high';
}
function mkvShow() {   // the lists of the codec, as in Start
  $('#dl_mkv').hidden = val('dl_fmt') !== 'mkv'; if ($('#dl_mkv').hidden) return;
  if (!codecOffered(mkv())) { clearTimeout(D.def); D.def = setTimeout(check, 1000); return; }   // (the page has just been opened: what the machine offers is on its way)
  drawCodec(mkv(), pix(), ((DEF || {}).codec || {}).why, 'dl_codec');
  const L = codecOffered(mkv()).speeds, v = store('dl_mkv_speed'), html = L.map(s => `<option value="${s}">${s}</option>`).join(''), el = $('#dl_codecSpeed');
  if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
  el.value = L.includes(v) ? v : L.includes(DEF.codec.speed) ? DEF.codec.speed : L[0]; $('#dl_codecSpeedL').hidden = L.length < 2;
}
const frames = () => { const fmt = val('dl_fmt') || 'bin'; return passage(fmt === 'mkv' ? {fmt, quality: mkv(), speed: $('#dl_codecSpeed').value} : {fmt}); };
const video = () => { const p = videoParams(...D.range, val('dl_part') || 'whole', $('#dl_speed').value, [...document.querySelectorAll('#dl_bar input[name="dl_ov"]:checked')].map(x => x.value), R.info.gen, cropMargin());
  if (val('dl_vcodec') === 'h265') p.set('codec', 'h265'); return p; };
function passage(more) {
  const p = new URLSearchParams({...rWhere(), a: D.range[0], b: D.range[1], ...more});
  if (R.info.gen) p.set('gen', R.info.gen);   // (refused when the frames changed their numbers since)
  if ($('#dl_place').checked) p.set('place', '1');
  return p;
}
function say(text, why = false, long = false) {   // why: it cannot be made, and that is why
  const n = $('#dl_note'), go = $('#dl_go');
  n.textContent = text; n.classList.toggle('warn', !!why); n.classList.toggle('long', long);
  go.title = why ? text : ''; D.ok = !why; goShow();
}
const GO = {video: 'Download the video', frames: 'Download the frames', labels: 'Download the labels', meta: 'Download the metadata'};
function goShow() {   // the button: not to be asked again while this very file is being made; any other may be, it waits for its turn
  const k = tab(), go = $('#dl_go'), on = !!(R.info && D.range) && (k === 'video' ? isMaking('video', video()) : k === 'frames' && isMaking('zip', frames()));
  go.disabled = !D.ok || on || D.asking; go.textContent = on ? 'Being made…' : GO[k];
  if (on) go.title = 'This file is being made: it is downloaded when it is ready. Change something to ask for another one'; else if (D.ok) go.title = '';
}
function later() { clearTimeout(D.t); D.t = setTimeout(check, 250); }
async function check() {   // what it would be: asked once the block is in sight
  clearTimeout(D.t);
  const k = tab(), my = ++D.seq, [a, b] = D.range || [0, 0];
  $('#dl_bar').dataset.tab = k; $('#dl_cropL').hidden = val('dl_part') !== 'object'; mkvShow(); store('dl_vcodec', val('dl_vcodec'));
  if (val('dl_vcodec') === 'h265' || !$('#dl_vcodecL').contains(document.activeElement)) $('#dl_vcodecL').toggleAttribute('data-changed', val('dl_vcodec') === 'h265');   // (not taken from under the hand)
  levelMark($('#dl_bar'));   // (Standard: what is not at its default stays shown)
  for (const t of document.querySelectorAll('[data-dl]')) { const on = t.dataset.dl === k; t.setAttribute('aria-pressed', String(on)); t.setAttribute('aria-selected', String(on)); }
  for (const p of document.querySelectorAll('#dl_bar [data-pane]')) p.hidden = p.dataset.pane !== k;
  $('.dl-place').hidden = !['frames', 'meta'].includes(k);
  goShow();
  if (!R.info || !D.range || rWaiting.info || !$('#dl_note').offsetParent) return;
  if (!$('.dl-place').hidden && $('#dl_place').disabled && performance.now() - D.placeAt > 60e3) placeKnown();   // (its GPS may have begun since)
  const all = k === 'labels' && val('dl_lab') === 'night';
  if (D.wrong && !all) return say(D.wrong, true);
  if (!all && D.from === 'frame' && (R.playing || R.follow)) return say('Stop on a frame first.', true);
  if (k === 'labels') {
    const L = GT.data ? (GT.data.entries || []).filter(e => all || (e.gend >= a && e.gbeg <= b)) : [];
    return say(L.length ? `${L.length} label${L.length === 1 ? '' : 's'}${all ? ' in the night' : ' in the passage'}` : all ? 'No label in this night yet.' : 'No label in this passage.', !L.length);
  }
  if (k === 'meta') {
    const n = b - a + 1, r = await fetch(`/api/replay/passage.json?${passage({})}&check=1`).catch(() => null), j = r ? await r.json().catch(() => ({})) : {error: 'no answer'};
    if (my !== D.seq) return;
    return say(r && r.ok ? `${n.toLocaleString('en')} frames · about ${videoSize(700 + 34 * n)}` : j.error || 'cannot be given now', !(r && r.ok));
  }
  if (k === 'video') {
    const j = await videoCheck(video());
    if (my !== D.seq) return;
    if (j.error || j.room === false) return say(j.error ? videoWhy(a, b, j.error) : `About ${videoSize(j.bytes)}: there is not that much room on the disks of the machine. Take fewer frames, or a part of the image.`, true);
    const long = j.seconds > 600;
    return say(videoNote(j, $('#dl_speed').value) + (long ? '. It is long: you may close the page meanwhile; a camera that records goes first.' : ''), false, long);
  }
  const fmt = val('dl_fmt') || 'bin'; store('extract_fmt', fmt);
  if (fmt === 'mkv' && !codecOffered(mkv())) return say('The codecs of this machine are not known yet.', true);
  const r = await fetch(`/api/replay/extract.zip?${frames()}&check=1`).catch(() => null), j = r ? await r.json().catch(() => ({})) : {error: 'no answer'};
  if (my !== D.seq) return;
  if (!r || !r.ok) return say(j.error || 'cannot be made now', true);
  const long = (j.packed || j.bytes) > 4e9 || j.seconds > 600, soon = j.seconds ? `, ready in about ${j.seconds < 90 ? Math.max(1, Math.round(j.seconds)) + ' s' : fmtDur(j.seconds)}` : '';
  say(`${j.frames.toLocaleString('en')} frames · ${j.packed && j.packed < j.bytes ? `about ${videoSize(j.packed)} (${videoSize(j.bytes)} ${fmt === 'mkv' ? 'as recorded' : 'once decompressed'})` : videoSize(j.bytes)}${fmt === 'binz' && !(j.packed < j.bytes) ? ', less once compressed' : ''}${soon}${j.max_bytes ? ` · at most ${videoSize(j.max_bytes)}` : ''}` +
    (j.kept ? `. They were kept in a video (${j.kept}): they are given decoded, on its bits; the README says what that means for a measure` : '') +
    (long ? '. It is large: you may close the page meanwhile; a camera that records goes first.' : ''), false, long);
}
async function go() {
  if (!D.ok || rWaiting.info || !R.info || !D.range || D.asking) return;
  const k = tab(), n = D.range[1] - D.range[0] + 1, of = D.from === 'object' ? objName().split(' · ')[0] : `${n.toLocaleString('en')} frames`;
  if (k === 'labels') return download('/api/replay/labels.json?' + (val('dl_lab') === 'night' ? new URLSearchParams(rWhere()) : passage({})));
  if (k === 'meta') { const p = video(); if ($('#dl_place').checked) p.set('place', '1'); return download('/api/replay/passage.json?' + p); }
  const b = $('#dl_go'), my = D.seq; D.asking = b.disabled = true;
  let why = '';
  try { why = k === 'video' ? await making('video', video(), `Video, ${of}`) : await making('zip', frames(), `Frames, ${of}`); } finally { D.asking = false; }
  if (!why) foldSet('dl', false);
  else if (my === D.seq) { say(why, true); clearTimeout(D.t); D.t = setTimeout(check, 8000); }   // (looked at again: a place may have been freed)
  else notify('error', why, 10000);
  goShow();   // (what was asked of it meanwhile may have refused)
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  const bar = Object.assign(document.createElement('div'), {id: 'dl_bar', className: 'rnav', innerHTML: html()});
  $('#dl_dockB').append(bar);
  const file = $('#gt_export'); file.removeAttribute('data-adv'); file.textContent = '⤓ fmdt-check file (whole night)'; $('#dl_gtfile').append(file);   // (groundtruth.js knows it by its id)
  dockAdd('dl', {bar: '#dl_bar', home: '#dl_dockB', key: 'dl_dock', w: 360});
  foldAdd('dl', '#dl_bar');
  $('#dl_from').onchange = e => { D.from = e.target.value; e.target.blur(); D.drawn = ''; downloadShow(); };
  $('#dl_around').onchange = e => {
    const v = e.target.value === '' ? 1 : +e.target.value;
    store('dl_around', String(Math.max(0, Math.min(AROUND_MAX, v || 0)))); e.target.value = around(); D.drawn = ''; downloadShow();
  };
  const crop = () => { $('#dl_crop').value = cropMargin() ?? ''; }; crop();
  $('#dl_crop').onchange = e => cropMarginSet(e.target.value);
  document.addEventListener('crop-margin', () => { crop(); later(); });   // (typed here, or beside a clip, or in another tab)
  addEventListener('storage', e => { if (e.key === 'crop_margin') { crop(); later(); } });
  for (const what of ['Name', 'Bits', 'Loss']) $('#dl_codec' + what).onchange = () => {
    const q = codecPicked({Name: 'name', Bits: 'bits', Loss: 'loss'}[what], mkv(), pix(), 'dl_codec');
    if (q !== 'raw') store('dl_mkv', q);
    mkvShow();   // (the block asks again what it would be: its own listener)
  };
  $('#dl_codecSpeed').onchange = e => store('dl_mkv_speed', e.target.value);
  const typed = () => {
    const a = Math.round(+$('#dl_a').value) - 1, b = Math.round(+$('#dl_b').value) - 1;
    D.wrong = !(a >= 0 && b >= 0 && a < rTotal() && b < rTotal()) ? `A frame of this night: 1 to ${rTotal().toLocaleString('en')}.` : b < a ? 'The end comes before the start.' : false;
    if (D.wrong) return check();
    D.drawn = ''; marksPut(a, b); downloadShow(); later();
  };
  for (const s of ['#dl_a', '#dl_b']) $(s).onchange = typed;
  for (const t of document.querySelectorAll('[data-dl]')) t.onclick = () => { store('dl_tab', t.dataset.dl); check(); };
  bar.addEventListener('change', e => { if (!['dl_a', 'dl_b', 'dl_from', 'dl_around'].includes(e.target.id)) check(); });
  for (const s of ['#r_gain', '#r_stretch', '#r_auto']) $(s).addEventListener('change', later);
  new MutationObserver(() => { if (!bar.classList.contains('folded')) later(); }).observe(bar, {attributes: true, attributeFilter: ['class']});
  new IntersectionObserver(L => { if (L.some(x => x.isIntersecting)) later(); }).observe($('#dl_go'));   // (in sight again: the tab opened, the block scrolled)
  document.addEventListener('making-changed', goShow);
  // Standard has no Frames tab (the video then) and no frame numbers: a passage typed wrong there is forgotten
  document.addEventListener('ui-level', () => { if (std() && D.wrong) { D.wrong = false; D.drawn = ''; downloadShow(); } check(); });
  $('#dl_go').onclick = () => go().catch(e => notify('error', 'Download: ' + e.message));
  check();
}
