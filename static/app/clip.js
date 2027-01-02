import {$, esc, notify, num} from './base/core.js';
import {rLoadInfo} from './replay/load.js';
import {rLoadSources, rSelect, rSrcValue} from './replay/groundtruth.js';
import {rSeek} from './replay/overlays.js';
import {R, rFps, rGone, rLeadOf, rTotal} from './replay/source.js';
import {cropMargin, cropMarginSet} from './replay/video.js';
import {tabFromHash} from './shell.js';
import {loadDefaults} from './start/form.js';

// ---------------- meteor clip player (in the page, full screen possible) ----------------
// A clip is made by the server when it is opened (/api/replay/clip.mp4, recording/clips.py) and kept there. What is played:
// {f: folder of the night, a, b: first and last frames of the object, gen: the state they are numbered in, box: its first
// and last points or null, n: its name, o: the clip FMDT made of it, in the nights of before, or null}.
const CLIP = {list: [], i: 0, t: 0, old: false, tries: 0};   // tries: how many times it was asked again; old: the clip of FMDT is played, ours could not be made
export const clipAttr = c => `data-clip="${esc(JSON.stringify(c))}"`;
const of = el => JSON.parse(el.dataset.clip);
const cur = () => CLIP.list[CLIP.i];
function url(c, more = {}) {
  const ov = [['#clipGt', 'gt'], ['#clipFmdt', 'fmdt'], ['#clipTime', 'time']].filter(([s]) => $(s).checked).map(x => x[1]).join(',');
  const p = new URLSearchParams({folder: c.f, g0: c.a, g1: c.b, ...more});
  if (c.gen) p.set('gen', c.gen);
  if (c.box && $('#clipObj').checked) { p.set('part', 'object'); p.set('box', c.box.join(',')); if (cropMargin() != null) p.set('margin', cropMargin()); }
  if (ov) p.set('ov', ov);
  return '/api/replay/clip.mp4?' + p;
}
function clipOpen(list, i) {
  CLIP.list = list; CLIP.i = Math.max(0, Math.min(list.length - 1, i));
  $('#clipModal').hidden = false;
  $('#clipPrev').disabled = CLIP.i <= 0; $('#clipNext').disabled = CLIP.i >= CLIP.list.length - 1;
  show();
}
function show() {
  const c = cur(), v = $('#clipVideo'); CLIP.old = false; CLIP.tries = 0;
  $('#clipTitle').textContent = `${c.n}  (${CLIP.i + 1}/${CLIP.list.length})`;
  $('#clipNote').textContent = 'loading… (the first time it is made from the frames: a few seconds)';
  $('#clipObj').disabled = !c.box;
  $('#clipCropL').hidden = !c.box || !$('#clipObj').checked; $('#clipCrop').value = cropMargin() ?? '';   // (the one of Download)
  $('#clipDl').href = url(c, {dl: 1});
  $('#clipOrig').hidden = !c.o; $('#clipOrig').href = c.o ? '/api/clip?fmt=orig&path=' + encodeURIComponent(c.o) : '#';
  v.pause(); v.removeAttribute('src'); v.load();
  clearTimeout(CLIP.t);
  CLIP.t = setTimeout(() => play(url(c)), 200);   // (clips gone through quickly: only the one where one stops is made)
}
function play(src) { const v = $('#clipVideo'); v.src = src; v.playbackRate = parseFloat($('#clipSpeed').value); }
// full screen of the CLIP only: closing it must not leave the page's own full screen (settings / image ⛶)
const fsNow = () => document.fullscreenElement || document.webkitFullscreenElement || null;
const clipIsFs = () => { const f = fsNow(); return !!f && $('#clipModal').contains(f); };
function fsExit() { const d = document; const r = (d.exitFullscreen || d.webkitExitFullscreen).call(d); if (r && r.catch) r.catch(() => {}); }
function clipClose() {
  if (clipIsFs()) fsExit();   // back to the previous full screen (the page's), if there was one
  clearTimeout(CLIP.t);
  const v = $('#clipVideo'); v.pause(); v.removeAttribute('src'); v.load();
  $('#clipModal').hidden = true;
}
async function toViewer(c) {   // the Viewer, on this night, a few frames before the object
  if (!$('#clipModal').hidden) clipClose();
  const v = 'night:' + c.f, tab = document.querySelector('nav button[data-tab=replay]');
  if (rSrcValue() !== v) await rLoadSources(v);
  if (!tab.classList.contains('active')) tab.click();   // (it lists the sources again, and keeps the one shown)
  if (rSrcValue() !== v) await rSelect(v);
  if (rSrcValue() === v && R.info && c.b >= rTotal()) await rLoadInfo(false);   // (a night that runs grew since the Viewer was looked at)
  if (rSrcValue() !== v || !R.info) return;
  const moved = c.gen !== R.info.gen && ((await fetch('/api/replay/latest?' + new URLSearchParams({folder: c.f, n: 1, gen: c.gen})).then(r => r.json()).catch(() => ({}))).moved);
  if (rSrcValue() !== v || !R.info) return;
  if (!moved && c.b < rTotal()) rSeek(rLeadOf({gbeg: c.a, gend: c.b}));
  else notify('warn', 'The frames of this night were numbered again: choose the object in the list of the Viewer.');
}
// The Viewer on this night, at this time (an event of Monitor: its first frame, by the times of the segments)
async function toViewerAt(c) {
  const v = 'night:' + c.f, tab = document.querySelector('nav button[data-tab=replay]');
  if (rSrcValue() !== v) await rLoadSources(v);
  if (!tab.classList.contains('active')) tab.click();
  if (rSrcValue() !== v) await rSelect(v);
  if (rSrcValue() === v && R.info) await rLoadInfo(false);   // (a night that runs grew since)
  if (rSrcValue() !== v || !R.info) return;
  const B = (R.info.bands || []).filter(b => b[2] != null), fps = rFps(), holds = b => c.t < b[2] + b[1] / fps + 1; let at = null;
  for (const b of B) if (b[2] <= c.t + 0.5 / fps && (!at || (holds(b) && !holds(at)) || (holds(b) === holds(at) && b[2] >= at[2]))) at = b;   // the segment that holds it, the latest one
  if (!at || !holds(at)) return notify('warn', 'This moment is not in the frames of the night as the Viewer has them: choose it in the timeline.');
  let g = Math.max(0, Math.min(rTotal() - 1, at[0] + at[1] - 1, at[0] + Math.round((c.t - at[2]) * fps)));
  // (a time counted from the start of a segment is a few frames off: beside the event, in what was not kept, its first or last frame is taken)
  const gone = rGone(g), near = 5 * fps;
  if (gone) g = gone[1] + 1 < rTotal() && gone[1] + 1 - g <= near && !rGone(gone[1] + 1) ? gone[1] + 1 : gone[0] > 0 && g - (gone[0] - 1) <= near && !rGone(gone[0] - 1) ? gone[0] - 1 : g;
  rSeek(g);
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#clipVideo').addEventListener('loadedmetadata', () => {
    const v = $('#clipVideo'); v.playbackRate = parseFloat($('#clipSpeed').value);
    $('#clipNote').textContent = `${v.videoWidth}x${v.videoHeight} · ${num(v.duration, 2)} s · played at ×${v.playbackRate} in a loop` + (CLIP.old ? ' · the clip FMDT made: the frames of this one cannot be read any more' : '');
  });
  $('#clipVideo').addEventListener('error', async () => {
    const v = $('#clipVideo'), c = cur(); if ($('#clipModal').hidden || !c || !v.getAttribute('src')) return;
    const src = v.getAttribute('src'), still = () => cur() === c && v.getAttribute('src') === src && !$('#clipModal').hidden;   // (no other one was opened meanwhile)
    const r = await fetch(src, {headers: {Range: 'bytes=0-0'}}).catch(() => null), ok = r && r.ok, j = ok || !r ? {error: r ? '' : 'no answer'} : await r.json().catch(() => ({}));
    if (!still()) return;
    if (ok ? CLIP.tries < 1 : j.busy && CLIP.tries < 8) {   // ready now, or others are being made before it: asked again
      CLIP.tries++; if (!ok) { $('#clipNote').textContent = 'waiting: other clips are being made…'; await new Promise(w => setTimeout(w, 2500)); }
      if (still()) play(src);
      return;
    }
    if (c.o && !CLIP.old) { CLIP.old = true; return play('/api/clip?path=' + encodeURIComponent(c.o)); }
    $('#clipNote').innerHTML = `<span class="lvl error">cannot play this clip: ${esc(j.error || 'unsupported video')}</span>`;
  });
  $('#clipSpeed').onchange = () => { $('#clipVideo').playbackRate = parseFloat($('#clipSpeed').value); };
  for (const s of ['#clipObj', '#clipGt', '#clipFmdt', '#clipTime']) $(s).onchange = () => { $(s).blur(); show(); };
  $('#clipCrop').onchange = () => { cropMarginSet($('#clipCrop').value); $('#clipCrop').blur(); show(); };
  $('#clipPrev').onclick = () => clipOpen(CLIP.list, CLIP.i - 1);
  $('#clipNext').onclick = () => clipOpen(CLIP.list, CLIP.i + 1);
  $('#clipView').onclick = () => toViewer(cur());
  $('#clipClose').onclick = clipClose;
  $('#clipFull').onclick = () => {   // the clip in full screen and back; works from inside the page's full screen too
    if (clipIsFs()) return fsExit();
    const b = $('#clipBox'), r = (b.requestFullscreen || b.webkitRequestFullscreen).call(b); if (r && r.catch) r.catch(() => {});
  };
  $('#clipModal').addEventListener('click', e => { if (e.target === $('#clipModal')) clipClose(); });
  document.addEventListener('keydown', e => {   // while the player is open, its keys win over the tabs' keys
    if ($('#clipModal').hidden || (e.target === $('#clipCrop') && e.key !== 'Escape')) return;
    const k = {Escape: () => { if (!clipIsFs()) clipClose(); }, x: () => clipClose(), ArrowLeft: () => CLIP.i > 0 && $('#clipPrev').click(),
      ArrowRight: () => CLIP.i < CLIP.list.length - 1 && $('#clipNext').click(), f: () => $('#clipFull').click(),
      ' ': () => { const v = $('#clipVideo'); v.paused ? v.play() : v.pause(); }}[e.key];
    if (k) { e.preventDefault(); e.stopImmediatePropagation(); k(); }
  }, true);
  document.addEventListener('click', e => {   // clip links of Monitor and of the Viewer: the clips of the same list follow
    const b = e.target.closest('[data-viewer][data-clip]'); if (b) { e.preventDefault(); toViewer(of(b)); return; }
    const ev = e.target.closest('[data-evview]'); if (ev) { e.preventDefault(); toViewerAt(JSON.parse(ev.dataset.evview)); return; }
    const a = e.target.closest('a.cliplink'); if (!a) return;
    e.preventDefault(); e.stopPropagation();
    const L = [...a.closest('table').querySelectorAll('a.cliplink')];
    clipOpen(L.map(of), L.indexOf(a));
  }, true);
  loadDefaults();
  tabFromHash();   // last: every tab's code is ready
}
