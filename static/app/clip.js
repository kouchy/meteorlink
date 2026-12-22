import {$, esc, num, ST} from './base/core.js';
import {tabFromHash} from './shell.js';
import {loadDefaults} from './start/form.js';

// ---------------- meteor clip player (in the page, full screen possible) ----------------
const CLIP = {list: [], i: 0};
function clipOpen(list, i) {
  CLIP.list = list; CLIP.i = Math.max(0, Math.min(list.length - 1, i));
  const c = CLIP.list[CLIP.i], v = $('#clipVideo');
  $('#clipModal').hidden = false;
  $('#clipTitle').textContent = `${c.name}  (${CLIP.i + 1}/${CLIP.list.length})`;
  $('#clipNote').textContent = 'loading… (first view: converted for the browser, ~1 s)';
  $('#clipDl').href = '/api/clip?fmt=orig&path=' + encodeURIComponent(c.path);
  v.src = '/api/clip?path=' + encodeURIComponent(c.path) + '&_=' + Date.now();
  v.playbackRate = parseFloat($('#clipSpeed').value);
  $('#clipPrev').disabled = CLIP.i <= 0; $('#clipNext').disabled = CLIP.i >= CLIP.list.length - 1;
}
// full screen of the CLIP only: closing it must not leave the page's own full screen (header button / image ⛶)
const fsNow = () => document.fullscreenElement || document.webkitFullscreenElement || null;
const clipIsFs = () => { const f = fsNow(); return !!f && $('#clipModal').contains(f); };
function fsExit() { const d = document; const r = (d.exitFullscreen || d.webkitExitFullscreen).call(d); if (r && r.catch) r.catch(() => {}); }
function clipClose() {
  if (clipIsFs()) fsExit();   // back to the previous full screen (the page's), if there was one
  const v = $('#clipVideo'); v.pause(); v.removeAttribute('src'); v.load();
  $('#clipModal').hidden = true;
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#clipVideo').addEventListener('loadedmetadata', () => {
    const v = $('#clipVideo'); v.playbackRate = parseFloat($('#clipSpeed').value);
    $('#clipNote').textContent = `${v.videoWidth}x${v.videoHeight} · ${num(v.duration, 2)} s · played at ×${v.playbackRate} in a loop · ${CLIP.list[CLIP.i].path}`;
  });
  $('#clipVideo').addEventListener('error', async () => {
    if ($('#clipModal').hidden || !CLIP.list.length) return;
    const r = await fetch('/api/clip?path=' + encodeURIComponent(CLIP.list[CLIP.i].path)).catch(() => null);
    const j = r ? await r.json().catch(() => ({})) : {};
    $('#clipNote').innerHTML = `<span class="lvl error">cannot play this clip: ${esc(j.error || 'unsupported video')}</span>`;
  });
  $('#clipSpeed').onchange = () => { $('#clipVideo').playbackRate = parseFloat($('#clipSpeed').value); };
  $('#clipPrev').onclick = () => clipOpen(CLIP.list, CLIP.i - 1);
  $('#clipNext').onclick = () => clipOpen(CLIP.list, CLIP.i + 1);
  $('#clipClose').onclick = clipClose;
  $('#clipFull').onclick = () => {   // the clip in full screen and back; works from inside the page's full screen too
    if (clipIsFs()) return fsExit();
    const b = $('#clipBox'), r = (b.requestFullscreen || b.webkitRequestFullscreen).call(b); if (r && r.catch) r.catch(() => {});
  };
  $('#clipModal').addEventListener('click', e => { if (e.target === $('#clipModal')) clipClose(); });
  document.addEventListener('keydown', e => {   // while the player is open, its keys win over the tabs' keys
    if ($('#clipModal').hidden) return;
    const k = {Escape: () => { if (!clipIsFs()) clipClose(); }, x: () => clipClose(), ArrowLeft: () => CLIP.i > 0 && $('#clipPrev').click(),
      ArrowRight: () => CLIP.i < CLIP.list.length - 1 && $('#clipNext').click(), f: () => $('#clipFull').click(),
      ' ': () => { const v = $('#clipVideo'); v.paused ? v.play() : v.pause(); }}[e.key];
    if (k) { e.preventDefault(); e.stopImmediatePropagation(); k(); }
  }, true);
  document.addEventListener('click', e => {   // clip links of Monitor and of the Viewer
    const a = e.target.closest('a.cliplink'); if (!a) return;
    e.preventDefault(); e.stopPropagation();
    if (a.dataset.list === 'monitor') {
      const L = ((ST && ST.meteors && ST.meteors.latest) || []).map(c => ({name: c.name, path: c.path}));
      clipOpen(L, +a.dataset.i);
    } else {
      const L = [...document.querySelectorAll('#r_list a.cliplink')].map(x => ({path: x.dataset.path, name: x.dataset.path.split('/').pop()}));
      clipOpen(L, L.findIndex(x => x.path === a.dataset.path));
    }
  }, true);
  loadDefaults();
  tabFromHash();   // last: every tab's code is ready
}
