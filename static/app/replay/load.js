import {$, api, fmtDur, notify} from '../base/core.js';
import {up} from '../base/hooks.js';
import {rDrawImage, rDrawTimeline} from './draw.js';
import {GT, gtBar, gtKey, gtLoad, rActions, rNightTxt} from './groundtruth.js';
import {rList, rWantOthers} from './list.js';
import {rFetch} from './overlays.js';
import {R, rFps, rQuery, rRecorded} from './source.js';

// The loading bar of a night being opened: shown only if the answer takes more than 0.4 s (the first opening since the
// dashboard started reads the times of every frame); the server tells how far it is. Returns the function that ends it.
function rLoadBar() {
  const el = $('#r_load'), fill = el.querySelector('i'), txt = el.querySelector('span');
  let on = true, busy = false;
  const show = setTimeout(() => { if (on) { fill.style.width = '0'; el.classList.add('wait'); txt.textContent = 'Opening the night…'; el.style.display = ''; } }, 400);
  const poll = setInterval(async () => {
    if (busy) return; busy = true;
    const p = await fetch('/api/replay/progress?' + rQuery()).then(r => r.json()).catch(() => null);
    busy = false;
    if (!on || !p || p.frac == null) return;
    el.classList.remove('wait'); fill.style.width = Math.round(p.frac * 100) + '%';
    txt.textContent = `Opening the night: ${Math.round(p.frac * 100)} % · ${p.what}`;
  }, 200);
  return () => { on = false; clearTimeout(show); clearInterval(poll); el.style.display = 'none'; el.classList.remove('wait'); };
}
export async function rLoadInfo(reset) {
  if (!R.src) return;
  const src = R.src;   // the source asked: another one may be opened before the answer comes
  let I;
  if (R.src.kind === 'demo') {
    const dp = up.demoParams(), dq = dp ? '?' + new URLSearchParams(dp) : '';
    I = await api('/api/demo/info' + dq);
    I.bands = I.videos.map(v => [v.start, v.frames, v.utc]); I.live = false;
  } else {
    // stars & noise are loaded when the image / timeline shows them ("other objects") OR when the list asks for them
    const all = rWantOthers();
    const bar = reset ? rLoadBar() : null;   // opening a night: several seconds the first time
    try { I = await api(`/api/replay/info?${rQuery()}&all=${all ? 1 : 0}${up.infoQuery()}`); }
    finally { if (bar) bar(); }
    if (!I.error) I.allLoaded = all;
  }
  if (R.src !== src) return;   // an answer for a source no longer shown: it must not replace the one of the source shown
  if (I.error) { $('#r_info').textContent = 'error: ' + I.error; if (reset && !I.offline) notify('error', 'This night cannot be opened: ' + I.error); return; }
  const grew = R.info && I.total > R.info.total;
  R.info = I;
  // the list is rebuilt from the server (every 5 s during a night): the FMDT track being selected is a NEW object now,
  // find it again by its name (launch, run, track id), else it would look unselected after a few seconds
  if (GT.trk && !reset) {
    const k = gtKey(GT.trk), L = R.src.kind === 'demo' ? I.tracks || [] : I.detected || [];
    GT.trk = L.find(t => gtKey(t) === k && Math.abs(t.gbeg - GT.trk.gbeg) < 300) || GT.trk;
  }
  if (reset) {
    R.v0 = 0; R.v1 = Math.max(1, I.total); R.follow = !!I.live; R.g = I.live ? I.total - 1 : 0;
  } else if (R.v1 >= (grew ? R.info.total : I.total) - 1 || R.follow) {
    R.v1 = Math.max(R.v1, I.total);   // keep the newest frames in view
  }
  $('#r_live').style.display = I.live ? '' : 'none';
  $('#r_periodL').style.display = I.live ? '' : 'none';
  $('#r_live').className = 'btn ' + (R.follow ? 'danger' : '');
  $('#r_demoPanel').style.display = R.src.kind === 'demo' ? '' : 'none';
  if (R.src.kind === 'demo') { up.demoPanel(I); up.markDemoUse(); } else if (I.demo) up.markDemoUse();
  const kind = R.src.kind === 'demo' ? 'demo videos (offline): the original recordings, not a night'
    : `${I.live ? 'RUNNING ' : ''}${I.demo ? 'demo night' : 'night'} ${I.name} · ${I.w}x${I.h} ${I.fmt} · ${I.total} frames (${fmtDur(I.total / rFps())})`;
  $('#r_srcbar').textContent = 'Source: ' + kind;
  $('#r_srcbar').className = 'srcbar ' + (R.src.kind === 'demo' || I.demo ? 'demo' : 'night');
  // a night, real or demo: everything is in the Source list (kept up to date for the running night); the bar stays
  // for the demo videos (and the camera preview), which no list describes
  $('#r_srcbar').style.display = rRecorded() ? 'none' : '';
  if (R.src.kind === 'night' && R.sources) {
    const n = R.sources.nights.find(x => x.folder === R.src.folder), o = $('#r_src').selectedOptions[0];
    if (n && o) o.textContent = (n.running ? `● ${I.live ? 'RUNNING ' : ''}${I.demo ? 'DEMO night' : 'Night'} ` : (I.demo ? 'Demo night ' : 'Night ')) + rNightTxt(n, I.total);
  }
  rList();
  if (R.follow) R.g = I.total - 1;
  rDrawTimeline();
  if (reset || !R.img) rFetch(R.follow ? -1 : R.g); else rDrawImage();   // new tracks drawn on the image shown
  gtBar(); gtLoad(); rActions();
}
