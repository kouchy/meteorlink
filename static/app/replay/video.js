// A video (MP4) of frames of the source shown, as the viewer shows them: what both pages ask their server
// (/api/replay/video.mp4, meteorlink/recording/video.py). The frames of the object selected with a second before and
// after (else two seconds around the frame shown), the whole image or the part around the object, at the speed of
// the night or slowed. The page offers it its own way: MeteorLink Campaign its Download block
// (app/download.js), MeteorLink Catalog its Download menu.

import {$, fmtDur} from '../base/core.js';
import {store} from '../base/theme.js';
import {GT} from './groundtruth.js';
import {markedRange, videoMost} from './marks.js';
import {R, rFps, rGoneIn, rHolesIn, rWhere} from './source.js';

export const VIDEO_SPEEDS = [['1', '×1'], ['0.5', '×½'], ['0.25', '×¼']];
// what may be drawn over the frames (meteorlink/recording/overlay.py): needs numpy on the server
export const VIDEO_OVERLAYS = [['gt', 'Labels', 'The labels of the ground truth: a box, its name (G1...) and the way it went, in the colour of its class'],
  ['fmdt', 'FMDT', 'The meteors FMDT detected: a box and its name (T12...), in orange'], ['time', 'UTC time', 'The UTC time of each frame, in a corner']];
export const VIDEO_URL = '/api/replay/video.mp4';   // both servers answer it
export const META_URL = '/api/replay/video.json';    // what is known of its frames, in a file beside it: the same query
const MAX_PIXELS = 1920 * 1200;                     // as meteorlink/recording/video.py

// the reduction of the whole image: the smallest that fits in MAX_PIXELS (even sizes, as the server takes them)
export function videoScale(W, H) {
  for (let f = 1; f < 8; f++) if (((W / f | 0) & ~1) * ((H / f | 0) & ~1) <= MAX_PIXELS) return f;
  return 8;
}

// the object selected, when it has its two points (a part of the image can be taken around it)
export function videoObject() {
  const o = GT.sel || GT.trk;
  return o && o.xbeg != null && o.xend != null && o.ybeg != null && o.yend != null ? o : null;
}

// [first, last] frames: between the two marks of the timeline, else the object selected with a second before and after,
// else two seconds around the frame shown. rangeNote: which one, in words
export const rangeNote = () => markedRange() ? 'The passage between the two marks of the timeline.'
  : GT.sel || GT.trk ? 'The object selected, with a second before and after. Start and End, above the timeline, choose another passage.'
    : 'Two seconds around the frame shown. Select an object, or put Start and End in the timeline, to take another passage.';
export function videoRange(from = null, around = 1) {   // from: 'marks', 'object' or 'frame', when the page lets one choose; around: the seconds on each side
  const p = !from || from === 'marks' ? markedRange() : null; if (p) return p;   // (as it was chosen: the server says what it refuses)
  const f = Math.round(around * rFps()), total = R.info ? R.info.total : 0, o = from === 'frame' ? null : GT.sel || GT.trk;
  let [a, b] = o ? [o.gbeg - f, o.gend + f] : [R.g - f, R.g + f];
  a = Math.max(0, a); b = Math.max(0, Math.min(total - 1, b));
  // a video never spans a hole of the recording, nor frames that were not kept: the seconds before and
  // after stop there (the server refuses the rest)
  const c0 = Math.max(a, Math.min(b, o ? o.gbeg : R.g)), c1 = Math.max(c0, Math.min(b, o ? o.gend : R.g));
  for (const h of rHolesIn(a, c0)) if (h[1] >= 1) a = h[0];
  for (const h of rHolesIn(c1, b).reverse()) if (h[1] >= 1) b = h[0] - 1;
  for (const z of rGoneIn(a, c0)) if (z[1] < c0) a = z[1] + 1;   // (the frames that were not kept: up to the nearest one on each side)
  for (const z of rGoneIn(c1, b).reverse()) if (z[0] > c1) b = z[0] - 1;
  return [a, b];
}

// the margin around an object, in pixels on the four sides, as it was typed last in this browser (Download, the clips); null: none, the
// part of the image is chosen by videoCrop
export const MARGIN_MAX = 2000;
export const cropMargin = () => { const s = store('crop_margin'); return s && /^\d+$/.test(s) ? Math.min(MARGIN_MAX, +s) : null; };
export function cropMarginSet(v) { store('crop_margin', /^\d+$/.test(v.trim()) ? String(Math.min(MARGIN_MAX, +v)) : ''); document.dispatchEvent(new CustomEvent('crop-margin')); }   // (told to the document: the other field shows it)

// the part of the image around the object, inside the image: from its first to its last position with the margin m on each side (32 pixels at
// least); no m: a margin of 80, then made 4:3. As crop_of (meteorlink/recording/clips.py)
export function videoCrop(o, m0 = null) {
  const W = R.info.w, H = R.info.h;
  if (m0 != null) {
    const side = (p, q, S) => { const c = (p + q) / 2, half = Math.max(Math.abs(p - q) + 2 * m0, 32) / 2, lo = Math.max(0, Math.min(S - 32, Math.floor(c - half)));
      return [lo, Math.min(S, Math.max(lo + 32, Math.ceil(c + half))) - lo]; };
    const [x, w] = side(o.xbeg, o.xend, W), [y, h] = side(o.ybeg, o.yend, H);
    return [x, y, w, h];
  }
  const m = 80, x0 = Math.min(o.xbeg, o.xend) - m, x1 = Math.max(o.xbeg, o.xend) + m, y0 = Math.min(o.ybeg, o.yend) - m, y1 = Math.max(o.ybeg, o.yend) + m;
  let w = Math.max(x1 - x0, (y1 - y0) * 4 / 3, 320), h = w * 3 / 4;   // 320 wide at least: a short object still has its sky
  if (w > W) { w = W; h = Math.min(H, w * 3 / 4); }
  if (h > H) { h = H; w = Math.min(W, h * 4 / 3); }
  const x = Math.max(0, Math.min(W - w, (x0 + x1) / 2 - w / 2)), y = Math.max(0, Math.min(H - h, (y0 + y1) / 2 - h / 2));
  return [Math.round(x), Math.round(y), Math.floor(w), Math.floor(h)];
}

// the query of /api/replay/video.mp4: the source, the frames, the display settings of Image, the part, the speed
export function videoParams(a, b, part, speed, ov = [], gen = R.info.gen, margin = null) {   // gen: the state of the night a and b were chosen in; margin: of videoCrop
  const o = part === 'object' ? videoObject() : null, c = o ? videoCrop(o, margin) : null;
  const p = new URLSearchParams({...rWhere(), a, b, gain: $('#r_gain').value, stretch: $('#r_stretch').value, auto: $('#r_auto').checked ? '1' : '0',
                                 speed, scale: String(c ? videoScale(c[2], c[3]) : videoScale(R.info.w, R.info.h))});
  if (c) { p.set('x', c[0]); p.set('y', c[1]); p.set('w', c[2]); p.set('h', c[3]); }
  if (ov.length) p.set('ov', ov.join(','));
  if (gen) p.set('gen', gen);   // (refused when the frames changed their numbers since: no video of other frames)
  return p;
}

// what the server says of it: {frames, width, height, codec} or {error}
export async function videoCheck(p, headers = {}) {
  const r = await fetch(VIDEO_URL + '?' + p + '&check=1', {headers}).catch(() => null);
  const j = r ? await r.json().catch(() => ({})) : {error: 'no answer'};
  return r && r.ok ? j : {error: j.error || 'cannot be made now'};
}

// a file the server gives as an attachment
export function download(url) {
  const link = document.createElement('a');
  link.href = url; link.download = '';
  document.body.appendChild(link); link.click(); link.remove();
}

// why there is no video of frames a to b, with what to do when it is their number; else what the server said
export function videoWhy(a, b, why) {
  const n = b - a + 1, most = videoMost(), t = k => { const s = k / rFps(); return s < 60 ? Math.round(s) + ' s' : fmtDur(s); };
  return most && n > most ? `Too long for a video: ${n.toLocaleString('en')} frames (${t(n)}), at most ${most.toLocaleString('en')} (${t(most)}). ` +
    (document.documentElement.dataset.level === 'standard'   // (Standard shows no frame numbers: base/level.js)
      ? (markedRange() ? 'Bring Start and End closer in the timeline.' : 'Take a smaller margin.')
      : markedRange() ? 'Bring Start and End closer in the timeline, or change the numbers above.' : 'Change the numbers above.') : why;
}
export const videoSize = b => b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b >= 1e6 ? Math.round(b / 1e6) + ' MB' : Math.max(1, Math.round(b / 1e3)) + ' kB';

export function videoNote(j, speed) {   // (bytes, seconds: what Campaign expects, about)
  const sp = +speed, s = j.frames / (rFps() * sp);
  const more = j.bytes ? ` · about ${videoSize(j.bytes)}, ready in about ${j.seconds < 90 ? Math.max(1, Math.round(j.seconds)) + ' s' : fmtDur(j.seconds)}` : '';
  return `${j.frames.toLocaleString('en')} frames · ${j.width}×${j.height} · ${s < 120 ? s.toFixed(1) + ' s' : fmtDur(s)} of video${sp < 1 ? ` (slowed ×${sp === 0.5 ? '½' : '¼'})` : ''}${more}`;
}
