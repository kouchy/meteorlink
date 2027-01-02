import {$, api, fmtDur, notify} from '../base/core.js';
import {up} from '../base/hooks.js';
import {rDrawImage, rDrawTimeline} from './draw.js';
import {GT, gtBar, gtKey, gtLoad, gtRenumbered, rActions, rNightTxt} from './groundtruth.js';
import {rList, rWantOthers} from './list.js';
import {marksClear, marksShow} from './marks.js';
import {rHeld, rMerge} from './merge.js';
import {rFetch} from './overlays.js';
import {R, rDurOf, rQuery, rRecorded, rWait} from './source.js';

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
  const src = rQuery();   // the source asked: another one may be opened before the answer comes (the same one may be named anew: the Catalog, its labels switched)
  let I;
  // stars & noise are loaded when the image / timeline shows them ("other objects") OR when the list asks for them
  const all = rWantOthers();
  const bar = reset ? rLoadBar() : null;   // opening a night: several seconds the first time
  // the answer held is named (its stamp; 0: none): the machine then sends only the tracks that changed since (merge.js)
  const held = rHeld(R.info, reset);
  // ... and so is the state of the night its frame numbers were read in (gen): the machine says when frames changed
  // their numbers since (moved), and what the page holds with numbers of before is let go
  const gen = !reset && R.info && R.info.gen ? '&gen=' + encodeURIComponent(R.info.gen) : '';
  try { I = await api(`/api/replay/info?${rQuery()}&all=${all ? 1 : 0}&since=${held ? encodeURIComponent(held.stamp) : 0}${gen}${up.infoQuery()}`); }
  finally { if (bar) bar(); }
  if (!I.error) I.allLoaded = all;
  if (!R.src || rQuery() !== src) return;   // an answer for a source no longer shown: it must not replace the one of the source shown
  if (reset) for (const c of [$('#r_img'), $('#r_tl')]) c.width = c.width;   // (emptied: the image comes a moment later, or never)
  if (I.error && reset) {   // nothing of the source of before stays in the place of the one that cannot be opened
    rWait('info', false); rWait('gt', false);
    rList(); gtBar(); up.timelineDrawn();
  }
  if (I.error) { $('#r_info').classList.add('err'); $('#r_info').textContent = 'error: ' + I.error; if (reset && !I.offline) notify('error', 'This night cannot be opened: ' + I.error); return; }
  if (I.delta) {
    const m = rMerge(held, I, R.info);
    if (!m) return;   // another answer came meanwhile: these changes are not made from what is held now
    Object.assign(I, m);
  }
  if (I.moved && !reset) gtRenumbered();
  const was = R.info ? R.info.total : 0;   // (where the night ended for the page until now)
  R.info = I;
  // the list is rebuilt from the server (every 5 s during a night): the FMDT track being selected is a NEW object now,
  // find it again by its name (launch, run, track id), else it would look unselected after a few seconds
  if (GT.trk && !reset) {
    const k = gtKey(GT.trk), L = I.detected || [];
    GT.trk = L.find(t => gtKey(t) === k && Math.abs(t.gbeg - GT.trk.gbeg) < 300) || GT.trk;
  }
  if (reset) marksClear(); else marksShow();   // (a hole may have come inside the passage)
  if (reset) {
    R.v0 = 0; R.v1 = Math.max(1, I.total); R.follow = !!I.live; R.g = I.live ? I.total - 1 : 0;
  } else if (R.v1 >= was - 1) {
    // keep the newest frames in view, when the part shown reached the end of the night: one moved elsewhere (the
    // strip under the timeline) stays where it is, the night followed or not
    R.v1 = Math.max(R.v1, I.total);
  }
  $('#r_live').style.display = I.live ? '' : 'none';
  $('#r_periodL').style.display = '';   // live (the newest frame) or playback (a frame every that long): overlays.js rPeriod
  $('#r_live').className = 'btn ' + (R.follow ? 'danger' : '');
  const kind = `${I.live ? 'RUNNING ' : ''}${I.simulated ? 'simulated night' : 'night'} ${I.name} · ${I.w}x${I.h} ${I.fmt_shown || I.fmt} · ${I.total} frames (${fmtDur(rDurOf(0, I.total - 1))})`;
  $('#r_srcbar').textContent = 'Source: ' + kind;
  $('#r_srcbar').className = 'srcbar ' + (I.simulated ? 'demo' : 'night');
  // a night: everything is in the Source list (kept up to date for the running night); the bar stays for the camera
  // preview, which no list describes
  $('#r_srcbar').style.display = rRecorded() ? 'none' : '';
  if (R.src.kind === 'night' && R.sources) {
    const n = R.sources.nights.find(x => x.folder === R.src.folder), o = $('#r_src').selectedOptions[0];
    if (n && o) o.textContent = (n.running ? `● ${I.live ? 'RUNNING ' : ''}${I.simulated ? 'SIMULATED night' : 'Night'} ` : (I.simulated ? 'Simulated night ' : 'Night ')) + rNightTxt(n, I.total);
  }
  if (reset) rWait('info', false);
  rList();
  if (R.follow) R.g = I.total - 1;
  rDrawTimeline();
  // (a playback going over frames that were not kept has no image, and needs none asked: it draws its own picture)
  if (reset || (!R.img && !(R.playing && R.gone != null))) rFetch(R.follow ? -1 : R.g); else rDrawImage();   // new tracks drawn on the image shown
  gtBar(); rActions();
  const gt = gtLoad();
  if (reset) gt.finally(() => { if (R.src && rQuery() === src) { rWait('gt', false); gtBar(); } });
}
