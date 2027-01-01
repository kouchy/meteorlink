// Two marks in the timeline, Start and End (buttons of its head, keys i and o): the passage that is taken away, as a
// video, as frames, or its metadata (video.js, videoRange). They are of the source shown, and are let go with it; a mark is
// dragged by its flag, at the bottom of the timeline (navigate.js). The rules are in passage.js.

import {$, fmtDur, ROLE} from '../base/core.js';
import {PAL, US} from '../base/theme.js';
import {rDrawTimeline} from './draw.js';
import {drag, put, refusals, VIDEO_FRAMES, whole} from './passage.js';
import {R, rDurOf, rGoneIn, rHolesIn, rRecorded, rTotal} from './source.js';

const NONE = {a: null, b: null};
export const marks = () => R.marks || NONE;
export const markedRange = () => whole(marks()) ? [marks().a, marks().b] : null;
// frames of one video at most: no limit for an operator of Campaign (everybody in open mode), as its server says too; null then
export const videoMost = () => R.src && R.src.kind === 'night' && ROLE.p && (ROLE.p.mode === 'open' || (ROLE.p.me || {}).role === 'operator') ? null : VIDEO_FRAMES;
// what stops the passage from being taken, {video, frames} ('' for what can be); null without a passage
function stops() {
  const p = markedRange(); if (!p || !R.info) return null;
  return refusals(p[0], p[1], rHolesIn(p[0], p[1]), rGoneIn(p[0], p[1]).length > 0, R.info, R.src && R.src.kind === 'night' && videoMost() !== null, videoMost());
}
function change(M) { R.marks = M; marksShow(); rDrawTimeline(); }
export function markSet(which) { if (R.info && rRecorded() && rTotal()) change(put(marks(), which, Math.max(0, Math.min(rTotal() - 1, Math.round(R.g))))); }   // at the frame shown (a click leaves the playhead between two frames)
export function markDrag(which, g) { change(drag(marks(), which, g, rTotal())); }
export const marksClear = () => change(NONE);
export const marksPut = (a, b) => change({a: Math.max(0, Math.min(rTotal() - 1, a)), b: Math.max(0, Math.min(rTotal() - 1, b))});   // both at once (a <= b)

export function marksShow() {   // the head of the timeline
  const M = marks(), el = $('#tl_passage'); if (!el) return;
  const p = markedRange(), s = stops(), on = M.a != null || M.b != null;
  $('#tl_ma').setAttribute('aria-pressed', String(M.a != null)); $('#tl_mb').setAttribute('aria-pressed', String(M.b != null));
  $('#tl_mx').hidden = !on;
  const bad = s ? [s.video && `no video: ${s.video}`, s.frames && `no frames: ${s.frames}`].filter(Boolean) : [];
  el.className = 'note mono' + (bad.length ? ' warn' : '');
  const num = g => (g + 1).toLocaleString('en');
  el.textContent = !on ? '' : !p ? (M.a != null ? `from ${num(M.a)}: now End` : `to ${num(M.b)}: now Start`)
    : `${num(p[0])} – ${num(p[1])} · ${(p[1] - p[0] + 1).toLocaleString('en')} frames · ${(d => d < 60 ? d.toFixed(1) + ' s' : fmtDur(d))(rDurOf(...p))}` + (bad.length ? ' · ' + bad.join(' · ') : '');
}

const FLAG = 9;   // px
// The mark a press takes at x, y (pixels of the timeline, h high): its flag, a little larger than it is drawn
export function markAt(x, y, h, X) {
  const M = marks(); if (y < h - US(FLAG) - 8) return null;
  // (the flags are turned towards the inside: two marks on the same frame are still told apart)
  const at = [['a', M.a, 1], ['b', M.b, -1]].filter(m => m[1] != null).map(([k, g, d]) => [k, Math.abs(x - (X(g + (k === 'b' ? 1 : 0)) + d * US(FLAG) / 2)), Math.abs(x - X(g + (k === 'b' ? 1 : 0)))]);
  const best = at.filter(m => m[1] <= US(FLAG) / 2 + 6).sort((p, q) => p[1] + p[2] / 2 - q[1] - q[2] / 2)[0];   // (flags one over the other: the nearest line)
  return best ? best[0] : null;
}
export function marksDraw(x, X, w, h, lit) {   // lit: the mark under the pointer
  const M = marks(), s = stops(), col = s && (s.video || s.frames) ? PAL.markBad : PAL.mark, f = US(FLAG);
  const xa = M.a != null ? X(M.a) : null, xb = M.b != null ? X(M.b + 1) : null;
  x.save(); x.fillStyle = col;
  if (xa != null && xb != null && xb > 0 && xa < w) { x.globalAlpha = 0.2; x.fillRect(Math.max(0, xa), 0, Math.max(1, Math.min(w, xb) - Math.max(0, xa)), h); x.globalAlpha = 1; }
  for (const [k, px, d] of [['a', xa, 1], ['b', xb, -1]]) {
    if (px == null || px < -f || px > w + f) continue;
    const e = lit === k ? 1.3 : 1;
    x.fillRect(px - 1, 0, 2, h);
    x.beginPath(); x.moveTo(px, h); x.lineTo(px + d * f * e, h); x.lineTo(px + d * f * e, h - f * 0.55 * e); x.lineTo(px, h - f * 1.3 * e); x.fill();
  }
  x.restore();
}
export function init() {
  $('#tl_ma').onclick = () => markSet('a');
  $('#tl_mb').onclick = () => markSet('b');
  $('#tl_mx').onclick = marksClear;
  marksShow();
}
