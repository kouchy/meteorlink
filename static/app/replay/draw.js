import {$, fmtDur, OV} from '../base/core.js';
import {up} from '../base/hooks.js';
import {FKC, GTC, PAL, US} from '../base/theme.js';
import {GT, gtEntries, gtHas, gtName, gtOf, gtPairs, gtSame, gtTracks, rRows} from './groundtruth.js';
import {marks, marksDraw} from './marks.js';
import {rAim, rMeteorNav} from './navigate.js';
import {ovAlphaOf, ovSelAlpha, ovTxtSize, ovTypeOf, rFitCanvas, rPaint, rShownW} from './overlays.js';
import {R, rDet, rDetected, rExpected, rHoles, rRowsM, rSecs, tlList, utcStr} from './source.js';

const SN_H = () => US(34);   // height of the "stars & noise" lane, shown only when they are asked for
export function rOthers() {   // what FMDT called star or noise (memoized with rDetected)
  const D = rDetected(), m = R.detMemo;
  if (!m || m.list !== D) return [...rExpected(), ...D].filter(t => t.type !== 'meteor');
  return m.oth || (m.oth = [...rExpected(), ...D].filter(t => t.type !== 'meteor'));
}   // what FMDT called star or noise
export function tlGeo(c) {   // lanes of the timeline: FMDT, ground truth, then stars & noise
  // (a timeline made low: no room for the third lane, which is then left out)
  const h = c.clientHeight, L0 = (h - US(14) - 10) / 2, L1 = L0 - (SN_H() + 4) / 2;
  const sn = $('#r_stars').checked && L1 >= 8, L = sn ? L1 : L0;
  return {L, sn, snY: 4 + 2 * L + 4, snH: SN_H()};
}
let rTlRaf = 0;
export function rDrawTimeline() {   // at most one drawing per screen refresh: a drag sends many more mouse moves than that
  if (!rTlRaf) rTlRaf = requestAnimationFrame(() => { rTlRaf = 0; rDrawTimelineNow(); });
}
function rDrawTimelineNow() {
  const c = $('#r_tl'), I = R.info; if (!I) return;
  try { up.timelineDrawn(); } catch (e) { console.error(e); }   // (also when the timeline has no size: folded on a phone)
  rMeteorNav();
  const wantH = Math.round(US(84) + ($('#r_stars').checked ? SN_H() + 4 : 0)) + 'px';
  if (c.style.height !== wantH) c.style.height = wantH;
  const dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight;
  // not laid out yet (tab just shown, panels being docked): a drawing made now would be stretched over the whole
  // timeline (one flat colour) once the canvas gets its size; the ResizeObserver below draws it then
  if (w < 40 || h < 30) return;
  c.width = w * dpr; c.height = h * dpr;
  const x = c.getContext('2d'); x.scale(dpr, dpr); x.clearRect(0, 0, w, h);
  const span = Math.max(1, R.v1 - R.v0), X = g => (g - R.v0) / span * w;
  let lastLabel = -1e9;
  const hours = [];   // [text, x] of the times under the bands
  const gone = [];   // [x0, x1] of the segments whose images were not kept
  (I.bands || []).forEach((b, i, B) => {
    // the segment being written grows between two refreshes of the list: it is drawn up to the newest frame known
    const end = i === B.length - 1 ? Math.max(b[0] + b[1], I.total || 0) : b[0] + b[1];
    if (X(end) < 0 || X(b[0]) > w) return;
    x.fillStyle = i % 2 ? PAL.bandB : PAL.bandA; x.fillRect(X(b[0]), 0, Math.max(1, X(end) - X(b[0])), h);
    if (b[3]) {   // not kept, but for the frames an event holds (I.kept, in order)
      let a = b[0]; const K = I.kept || [], put = (p, q) => { if (q > p && X(q) > 0 && X(p) < w) gone.push([Math.max(0, X(p)), Math.min(w, X(q))]); };
      let lo = 0, hi = K.length;
      while (lo < hi) { const m = (lo + hi) >> 1; if (K[m][1] < a) lo = m + 1; else hi = m; }
      for (; lo < K.length && K[lo][0] < end; lo++) { put(a, K[lo][0]); a = Math.max(a, K[lo][1] + 1); }
      put(a, end);
    }
    if (X(b[0]) - lastLabel > 46 && b[2]) {
      hours.push([utcStr(b[2]).slice(11, 16), Math.max(0, X(b[0])) + 3]);
      lastLabel = X(b[0]);
    }
  });
  x.fillStyle = PAL.tlText; x.font = US(10) + 'px sans-serif';
  for (const [t, at] of hours) if (at + x.measureText(t).width <= w) x.fillText(t, at, h - 4);   // (over the bands: one may be narrower than its time)
  const mark = (t, color, y, hh, outline, rw) => {
    if (rw) { hh = hh / rw[1]; y += rw[0] * hh; hh = Math.max(2, hh - (rw[1] > 1 ? 1 : 0)); }
    const x0 = X(t.gbeg), ww = Math.max(4, X(t.gend + 1) - x0);
    if (x0 + ww < 0 || x0 > w) return;
    if (outline) { x.strokeStyle = color; x.lineWidth = 1.5; x.strokeRect(x0, y, ww, hh); } else { x.fillStyle = color; x.fillRect(x0, y, ww, hh); }
  };
  const {L, sn, snY, snH} = tlGeo(c);   // two lanes: FMDT (orange), ground truth (+ stars & noise)
  const EM = rExpected().filter(t => t.type === 'meteor'), DM = tlList('dm'), TG = tlList('gt');
  const rowE = rRows(EM), rowD = rRowsM(DM), rowG = rRows(TG);
  // names of the markers: placed once every marker is known, after the marker if the place is free, else before it,
  // else inside it (wide markers), else left out: a name never covers a marker or another name
  // boxes of each lane apart: a name is only tested against the markers of its own lane (the stars & noise lane
  // can hold ~20 000 markers), and only the markers on screen are kept
  const boxes = [], snBoxes = [], names = [];
  const box = (o, y, hh, rw, arr = boxes) => { const x0 = X(o.gbeg), ww = Math.max(4, X(o.gend + 1) - x0); hh = hh / rw[1]; y += rw[0] * hh; const b = {x0, x1: x0 + ww, y0: y, y1: y + hh, arr}; if (b.x1 > 0 && b.x0 < w) arr.push(b); return b; };
  const name = (b, text, color) => { if (b.x1 > 0 && b.x0 < w && b.y1 - b.y0 >= US(9)) names.push({b, text, color}); };
  const placeNames = () => {
    x.font = US(9) + 'px sans-serif';
    const hit = (r, own) => own.arr.some(o => o !== own && r.x0 < o.x1 && r.x1 > o.x0 && r.y0 < o.y1 && r.y1 > o.y0);
    names.forEach(({b, text, color}) => {
      const boxes = b.arr;
      const tw = x.measureText(text).width, y0 = b.y1 - US(10), at = x0 => ({x0, x1: x0 + tw, y0, y1: b.y1});
      const r = [at(b.x1 + 2), at(b.x0 - tw - 2)].find(r => r.x0 >= 0 && r.x1 <= w && !hit(r, b)) || (b.x1 - b.x0 >= tw + 6 ? at(b.x0 + 3) : null);
      if (!r) return;
      const inside = r.x0 > b.x0 && r.x1 < b.x1;
      x.fillStyle = inside ? PAL.onMark : color; x.fillText(text, r.x0, b.y1 - 2);
      if (!inside) boxes.push(r);
    });
  };
  const tag = (t, y, hh, rw) => {   // a track that belongs to a label: a strip in the colour of its class, and its name
    const e = gtOf(t); if (!e) return;
    const x0 = X(t.gbeg), ww = Math.max(4, X(t.gend + 1) - x0); if (x0 + ww < 0 || x0 > w) return;
    hh = hh / rw[1]; y += rw[0] * hh;
    x.fillStyle = GTC[e.class] || GTC.plane; x.fillRect(x0, y, ww, Math.min(4, hh / 2));
    return e;
  };
  DM.forEach(t => { mark(t, FKC.meteor, 4, L - 2, t.approx, rowD(t)); const b = box(t, 4, L - 2, rowD(t)); const e = tag(t, 4, L - 2, rowD(t)); if (e) name(b, gtName(e), GTC[e.class] || GTC.plane); });
  if (sn) {   // stars and noise: their own lane, clickable like the meteors
    const O = rOthers(), rowO = rRowsM(O);
    x.fillStyle = PAL.sep; x.fillRect(0, snY - 3, w, 1);
    // ~20 000 markers: drawn in two batches (one per colour) instead of one fillRect with its own fillStyle each
    const P = {star: new Path2D(), noise: new Path2D()}, tagged = [];
    O.forEach(t => {
      const x0 = X(t.gbeg), ww = Math.max(4, X(t.gend + 1) - x0);
      if (x0 + ww < 0 || x0 > w) return;   // off screen
      const rw = rowO(t), n = rw[1], hh0 = snH / n, y = snY + rw[0] * hh0;
      (t.type === 'star' ? P.star : P.noise).rect(x0, y, ww, Math.max(2, hh0 - (n > 1 ? 1 : 0)));
      snBoxes.push({x0, x1: x0 + ww, y0: y, y1: y + hh0, arr: snBoxes});
      if (gtOf(t)) tagged.push([t, rw, snBoxes[snBoxes.length - 1]]);
    });
    x.globalAlpha = 0.6; x.fillStyle = FKC.star; x.fill(P.star); x.fillStyle = FKC.noise; x.fill(P.noise); x.globalAlpha = 1;   // dimmed: a dense lane
    tagged.forEach(([t, rw, b]) => { const e = tag(t, snY, snH, rw); if (e) name(b, gtName(e), GTC[e.class] || GTC.plane); });
    if (GT.trk && GT.trk.type !== 'meteor' && O.includes(GT.trk)) mark(GT.trk, PAL.select, snY, snH, true, rowO(GT.trk));
  }
  if (GT.trk && DM.includes(GT.trk)) mark(GT.trk, PAL.select, 4, L - 2, true, rowD(GT.trk));   // detection being labelled
  x.fillStyle = PAL.sep; x.fillRect(0, 3 + L, w, 1);
  TG.forEach(e => {
    x.globalAlpha = e.xend == null ? 0.5 : 1;   // paler: its two points are not set yet
    mark(e, GTC[e.class] || GTC.plane, 5 + L, L - 3, false, rowG(e)); x.globalAlpha = 1;
    const sel = gtSame(e, GT.sel), x0 = X(e.gbeg), ww = Math.max(4, X(e.gend + 1) - x0), [r, n] = rowG(e);
    if (sel) mark(e, PAL.select, 5 + L, L - 3, true, rowG(e));
    // "missed": a labelled meteor no FMDT track was paired with, to judge FMDT in Campaign; not said in the Catalog,
    // where the label is the published truth and FMDT a layer among others
    name(box(e, 5 + L, L - 3, rowG(e)), gtName(e) + (e.class === 'meteor' && R.src.kind !== 'catalog' && !gtHas(e, gtTracks()) ? ' · missed' : ''), sel ? PAL.select : PAL.tlName);
  });
  placeNames();
  if (GT.sel) (gtPairs().e2t.get(gtEntries().find(e => gtSame(e, GT.sel))) || []).forEach(t => {   // what FMDT found for the selected label
    if (DM.includes(t)) mark(t, PAL.select, 4, L - 2, true, rowD(t));
    else if (sn) { const O = rOthers(); if (O.includes(t)) mark(t, PAL.select, snY, snH, true, rRowsM(O)(t)); }
  });
  if (I.live) { x.fillStyle = PAL.live; x.fillRect(X(I.total) - 1, 0, 2, h); }
  // the segments whose images were not kept: hatched over what is drawn there, and named when there is room
  for (const [x0, x1] of gone) {
    x.save(); x.beginPath(); x.rect(x0, 0, Math.max(1, x1 - x0), h); x.clip();
    x.fillStyle = PAL.tlGone; x.fillRect(x0, 0, x1 - x0, h);
    x.strokeStyle = PAL.tlText; x.globalAlpha = .45; x.lineWidth = 1; x.beginPath();
    for (let d = x0 - h; d < x1; d += 7) { x.moveTo(d, h); x.lineTo(d + h, 0); }
    x.stroke(); x.globalAlpha = 1;
    if (x1 - x0 > 60) { x.fillStyle = PAL.tlName; x.font = US(10) + 'px sans-serif'; x.fillText('not kept', x0 + 4, US(11)); }
    x.restore();
  }
  // the holes: a moment with no frame takes no room here, so a cut is drawn where it is (the time under it jumps)
  for (const [g, s, launch] of rHoles()) {
    const xh = X(g); if (xh < -2 || xh > w + 2 || (s < 0.05 && !launch)) continue;
    x.fillStyle = PAL.tlHoleBg; x.fillRect(xh - 2, 0, 4, h);
    x.strokeStyle = PAL.tlHole; x.lineWidth = 1.5; x.setLineDash(launch ? [] : [3, 3]); x.beginPath(); x.moveTo(xh, 0); x.lineTo(xh, h); x.stroke(); x.setLineDash([]);
    x.fillStyle = PAL.tlHole; x.beginPath(); x.moveTo(xh - 4, 0); x.lineTo(xh + 4, 0); x.lineTo(xh, 5); x.fill();
  }
  up.timelineOver(x, X, h);
  // what a click would take, under the pointer (navigate.js aim): its marker framed, in each lane that shows it, or its cut
  const H = R.hover = rAim();
  marksDraw(x, X, w, h, H && H.kind === 'mark' ? H.which : null);
  if (H && H.kind !== 'mark') {
    x.save(); x.strokeStyle = x.fillStyle = x.shadowColor = PAL.playhead; x.shadowBlur = 6; x.lineWidth = 2;
    const frame = (y, hh, rw) => {
      hh = hh / rw[1]; y += rw[0] * hh; hh = Math.max(2, hh - (rw[1] > 1 ? 1 : 0));
      const x0 = X(H.o.gbeg), ww = Math.max(4, X(H.o.gend + 1) - x0);
      if (H.which) x.fillRect((H.which === 'beg' ? x0 : x0 + ww) - 1.5, y - 1, 3, hh + 2); else x.strokeRect(x0 - 2, y - 1, ww + 4, hh + 2);
    };
    if (H.kind === 'cut') {
      if (rHoles().includes(H.o)) { const xh = X(H.o[0]); x.fillRect(xh - 1, 0, 2, h); x.beginPath(); x.moveTo(xh - 7, 0); x.lineTo(xh + 7, 0); x.lineTo(xh, 9); x.fill(); }
    } else {
      if (DM.includes(H.o)) frame(4, L - 2, rowD(H.o));
      if (TG.includes(H.o)) frame(5 + L, L - 3, rowG(H.o));
      if (sn && H.kind === 'sn') { const O = rOthers(); if (O.includes(H.o)) frame(snY, snH, rRowsM(O)(H.o)); }
    }
    x.restore();
  }
  x.fillStyle = PAL.playhead; x.fillRect(X(R.g) - 1, 0, 2, h);   // playhead
  rDrawMap(I, DM, TG);
  if (span < I.total && h >= US(60)) { x.fillStyle = PAL.tlText; x.font = US(10) + 'px sans-serif'; const zt = `zoom ${fmtDur(rSecs(Math.max(0, Math.round(R.v0)), Math.min(I.total - 1, Math.round(R.v1))))} · double-click or d: all`; x.fillText(zt, w - x.measureText(zt).width - 8, US(11)); }
}
// Under a timeline that is zoomed: the whole night on a thin strip (the meteors FMDT found above, the labels below,
// the playhead), and a frame around the part the timeline shows, which is dragged to move along the night
// (navigate.js). Hidden while the timeline shows everything.
export const MAP_MIN = 12;   // the frame is never narrower than that (px): it must be caught with a finger
export function mapWin(w, total) {   // [left, width] of the frame on a strip w wide
  const ww = Math.max(MAP_MIN, (R.v1 - R.v0) / total * w);
  return [Math.max(0, Math.min(w - ww, R.v0 / total * w - (ww - (R.v1 - R.v0) / total * w) / 2)), ww];
}
function rDrawMap(I, DM, TG) {
  const c = $('#r_map'); if (!c) return;
  const total = Math.max(1, I.total), zoomed = R.v1 - R.v0 < total - 0.5;
  if (c.hidden === zoomed) c.hidden = !zoomed;
  if (!zoomed) return;
  const dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight;
  if (w < 40 || h < 6) return;
  c.width = w * dpr; c.height = h * dpr;
  const x = c.getContext('2d'); x.scale(dpr, dpr);
  x.fillStyle = PAL.bandA; x.fillRect(0, 0, w, h);
  const X = g => g / total * w, half = Math.floor(h / 2);
  x.fillStyle = FKC.meteor; DM.forEach(t => x.fillRect(X(t.gbeg), 1, Math.max(1.5, X(t.gend + 1) - X(t.gbeg)), half - 1));
  TG.forEach(e => { x.fillStyle = GTC[e.class] || GTC.plane; x.fillRect(X(e.gbeg), half, Math.max(1.5, X(e.gend + 1) - X(e.gbeg)), h - half - 1); });
  const M = marks();
  x.fillStyle = PAL.mark;
  if (M.a != null && M.b != null) { x.globalAlpha = 0.45; x.fillRect(X(M.a), 0, Math.max(2, X(M.b + 1) - X(M.a)), h); x.globalAlpha = 1; }
  else if (M.a != null || M.b != null) x.fillRect(X(M.a != null ? M.a : M.b) - 1, 0, 2, h);
  x.fillStyle = PAL.playhead; x.fillRect(X(R.g) - 0.75, 0, 1.5, h);
  const [x0, ww] = mapWin(w, total);
  x.fillStyle = 'rgba(128, 160, 255, .22)'; x.fillRect(x0, 0, ww, h);
  x.strokeStyle = PAL.select; x.lineWidth = 1.5; x.strokeRect(x0 + 0.75, 0.75, ww - 1.5, h - 1.5);
}
// In place of a frame whose images were not kept (R.gone: its number): a picture that says so, of the size of the
// images of the night, so that nobody takes the image of before for this frame.
function rDrawGone(c) {
  const I = R.info || {}, W = I.w || 640, H = I.h || 480, u = Math.max(12, W / 28);
  if (c.width !== W || c.height !== H) { c.width = W; c.height = H; rFitCanvas(); }
  const x = c.getContext('2d'); x.setTransform(1, 0, 0, 1, 0, 0);
  x.fillStyle = '#05070c'; x.fillRect(0, 0, W, H);
  x.strokeStyle = '#ffffff14'; x.lineWidth = Math.max(1, u / 10); x.beginPath();
  for (let d = -H; d < W; d += u * 1.6) { x.moveTo(d, H); x.lineTo(d + H, 0); }
  x.stroke();
  x.fillStyle = '#c9d2e4'; x.textAlign = 'center'; x.textBaseline = 'middle';
  x.font = `600 ${u * 1.6}px sans-serif`; x.fillText('not kept', W / 2, H / 2 - u);
  x.font = `${u * .8}px sans-serif`; x.fillStyle = '#8b96ad';
  x.fillText(`frame ${R.gone + 1}: only the frames around the meteors`, W / 2, H / 2 + u * .7);
  x.fillText('of this night were kept', W / 2, H / 2 + u * 1.8);
  x.textAlign = 'start'; x.textBaseline = 'alphabetic';
}
export function rDrawImage() {
  const c = $('#r_img'); if (R.gone != null && !R.img) return rDrawGone(c);
  if (!R.img || !R.meta) return;
  const m = R.meta;
  // An image smaller than it is shown (64×48 on a 1000 px wide panel) is drawn S times larger, its pixels kept square,
  // so that the names and lines drawn over it are sharp; everything is drawn in pixels of the image (setTransform).
  // A large image (the camera: 1920 px) keeps S = 1. k: pixels of the image per pixel of the screen, so that the
  // sizes of the drawings (text, lines, margins) are those of the screen, whatever the resolution of the image.
  const shown = rShownW(c) || m.w;
  const S = Math.max(1, Math.min(8, Math.floor(2048 / m.w), Math.round(shown * (window.devicePixelRatio || 1) / m.w)));
  if (c.width !== m.w * S || c.height !== m.h * S) { c.width = m.w * S; c.height = m.h * S; rFitCanvas(); }
  const k = m.w / Math.max(1, rShownW(c) || shown);
  const x = c.getContext('2d');
  x.setTransform(S, 0, 0, S, 0, 0); x.imageSmoothingEnabled = false; rPaint(x, R.img, m.w, m.h); x.imageSmoothingEnabled = true;
  if (OV.hide) return up.imageOver(x, c);   // key h: the bare image (and what the page draws)
  const box = $('#r_ovstyle').value === 'box', txt = $('#r_ovtxt').checked, pad = 19 * k;
  const thin = 1.1 * k;   // the opacity: per type of object (ovAlphaOf), light: the object stays visible   // light drawings: the object stays visible through them
  const frame = (pts, on) => {   // dashed rectangle around the points, with a margin: nothing is drawn on the object itself
    const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
    const x0 = Math.min(...xs) - pad, y0 = Math.min(...ys) - pad, x1 = Math.max(...xs) + pad, y1 = Math.max(...ys) + pad;
    x.lineWidth = thin; x.strokeRect(x0, y0, x1 - x0, y1 - y0);
    return [x0, y0 > ovTxtSize() * k + 5 * k ? y0 - 5 * k : y1 + ovTxtSize() * k + k];   // where the name goes
  };
  // names of the objects: always inside the image, never on top of another name. Tried in this order: the usual place,
  // left of the object, right of it, above, below (first one fully inside the image and free), then the same places
  // pushed inside the image, then moved up / down line by line
  const TXT = [];
  const putName = (text, tx, ty, pts, color, alpha) => {
    const h = ovTxtSize() * k;   // the size chosen, in pixels of the screen
    x.font = h + 'px sans-serif';
    const w = x.measureText(text).width, W = m.w, H = m.h, M = 3 * k;
    const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
    const bx0 = Math.min(...xs), bx1 = Math.max(...xs), by0 = Math.min(...ys), by1 = Math.max(...ys), cx = (bx0 + bx1) / 2, cy = (by0 + by1) / 2;
    const cand = [[tx, ty], [bx0 - 20 * k - w, cy + 6 * k], [bx1 + 20 * k, cy + 6 * k], [cx - w / 2, by0 - 20 * k], [cx - w / 2, by1 + 20 * k + h]];
    const inside = ([a, b]) => a >= M && a + w <= W - M && b - h >= M && b <= H - M;
    const fit = ([a, b]) => [Math.max(M, Math.min(W - w - M, a)), Math.max(h + M, Math.min(H - M, b))];
    const free = ([a, b]) => !TXT.some(r => a < r[2] && a + w > r[0] && b - h < r[3] && b + 3 * k > r[1]);
    let at = cand.find(q => inside(q) && free(q)) || cand.map(fit).find(free);
    for (let k = 1; !at && k <= 10; k++) for (const d of [k, -k]) {
      const q = fit([cand[0][0], cand[0][1] + d * (h + 3 * k)]); if (!at && free(q)) at = q;
    }
    at = at || fit(cand[0]);
    TXT.push([at[0], at[1] - h, at[0] + w, at[1] + 3 * k]);
    x.globalAlpha = alpha; x.fillStyle = color; x.fillText(text, at[0], at[1]);
  };
  const draw = (t, color) => {
    if (!$('#r_tracks').checked) return;
    // a star still followed by FMDT (ongoing) is known up to a few seconds before the live image: kept at its last place
    if (t.xbeg == null || R.g < t.gbeg - 10 || (R.g > t.gend + 10 && !t.ongoing)) return;
    const on = R.g >= t.gbeg && (R.g <= t.gend || !!t.ongoing);
    const lab = gtOf(t);   // labelled by hand: what it really is wins over what FMDT said (name and colour)
    const selT = t === GT.trk || (lab && GT.sel && gtSame(lab, GT.sel));
    let A = ovAlphaOf(ovTypeOf(t, false));
    if (selT) A = ovSelAlpha(); else if (A <= 0) return;   // the selected object: its own level (never hidden); 0 % hides
    if (lab) color = GTC[lab.class] || color;
    if (t === GT.trk) color = PAL.select;   // detection being labelled
    x.strokeStyle = color; x.globalAlpha = on ? A : A * 0.5; x.lineWidth = thin; x.setLineDash(on ? [] : [6 * k, 5 * k]);
    let tx = t.xend + 17 * k, ty = t.yend;
    if (box) {
      [tx, ty] = frame(t.pts && t.pts.length > 1 ? t.pts.map(p => [p[1], p[2]]) : [[t.xbeg, t.ybeg], [t.xend, t.yend]], on);
    } else {
      x.beginPath();
      if (t.pts && t.pts.length > 1) {   // real trajectory from the per-frame logs (centre of the RoI at each frame)
        t.pts.forEach((p, i) => i ? x.lineTo(p[1], p[2]) : x.moveTo(p[1], p[2]));
      } else { x.moveTo(t.xbeg, t.ybeg); x.lineTo(t.xend, t.yend); }
      x.stroke();
      const cur = t.pts && t.pts.length ? (t.pts.filter(p => p[0] <= R.g).pop() || t.pts[0]) : [0, t.xend, t.yend];
      x.beginPath(); x.arc(cur[1], cur[2], 14 * k, 0, 2 * Math.PI); x.stroke();
    }
    x.setLineDash([]);
    if (txt) putName(lab ? `${lab.class} ${gtName(lab)} (${rDet()} ${t.type} #${t.tid})` : `${t.type} #${t.tid}`, tx, ty,
      t.pts && t.pts.length > 1 ? t.pts.map(p => [p[1], p[2]]) : [[t.xbeg, t.ybeg], [t.xend, t.yend]], color, Math.min(1, x.globalAlpha + 0.25));
    x.globalAlpha = 1;
  };
  rExpected().forEach(t => draw(t, t.type === 'meteor' ? PAL.expected : PAL.expectedDim));
  rDetected().forEach(t => draw(t, FKC[t.type] || FKC.noise));
  gtEntries().forEach(e => {   // ground truth: square = start point, round = end point
    const sel = GT.sel && e.id === GT.sel.id && e.gbeg === GT.sel.gbeg, m = sel ? 25 : 10;
    if (!sel && !$('#r_ovgt').checked) return;   // the label being edited always shows: its handles are needed
    if (R.g < e.gbeg - m || R.g > e.gend + m) return;
    let A = ovAlphaOf(ovTypeOf(e, true));
    if (sel) A = ovSelAlpha(); else if (A <= 0) return;
    const E = sel ? GT.sel : e, col = sel ? PAL.select : (GTC[E.class] || GTC.plane), s = 7.5 * k;
    x.strokeStyle = col; x.fillStyle = col; x.lineWidth = thin; x.globalAlpha = (R.g >= e.gbeg && R.g <= e.gend) || sel ? A : A * 0.5;
    const lx = E.xbeg != null ? E.xbeg : E.xend;
    let tx = lx + s + 4 * k, ty = (E.xbeg != null ? E.ybeg : E.yend) - s - 4 * k;
    if (box && !sel && lx != null) {
      x.setLineDash([2 * k, 4 * k]);
      [tx, ty] = frame([[E.xbeg, E.ybeg], [E.xend, E.yend]].filter(q => q[0] != null), true);
      x.setLineDash([]); ty = ty < E.ybeg ? ty - 18 * k : ty + 18 * k;   // one line further than the FMDT name
    } else {
      // the point held with the mouse: a small dot in its middle to aim (the line stops at its edge, the dot stands alone)
      const hold = sel ? GT.hold : null, ga = x.globalAlpha;
      if (E.xbeg != null && E.xend != null && !box) {
        const dx = E.xend - E.xbeg, dy = E.yend - E.ybeg, l = Math.hypot(dx, dy) || 1, cut = Math.min(s * 1.5, l / 2);
        const kb = hold === 'beg' ? cut / l : 0, ke = hold === 'end' ? cut / l : 0;
        x.beginPath(); x.moveTo(E.xbeg + dx * kb, E.ybeg + dy * kb); x.lineTo(E.xend - dx * ke, E.yend - dy * ke); x.stroke();
      }
      // the held point stands out by its colour only: the colour of the class of the object (the selected label is white)
      // ...lit up: a bit lighter than that colour (25 % towards white; 60 % was too flashy, 35 % still a bit much, 15 % too dim), fully opaque; no glow, no thicker line
      const lit = h => { const n = parseInt(h.slice(1), 16); return 'rgb(' + [n >> 16, (n >> 8) & 255, n & 255].map(v => Math.round(v + (255 - v) * 0.25)).join(',') + ')'; };
      const cc = GTC[E.class] || GTC.plane;
      const pen = h => { const on = hold === h; x.strokeStyle = x.fillStyle = on ? lit(cc) : col; x.lineWidth = thin;   // same very thin line: nothing must hide the object
        x.globalAlpha = on ? 1 : ga; };
      const twice = f => f();   // (not held: exactly as the other drawings)
      if (E.xbeg != null) { pen('beg'); twice(() => x.strokeRect(E.xbeg - s, E.ybeg - s, 2 * s, 2 * s)); }
      if (E.xend != null) { pen('end'); twice(() => { x.beginPath(); x.arc(E.xend, E.yend, s, 0, 2 * Math.PI); x.stroke(); }); }
      if (hold && E['x' + hold] != null) { pen(hold); x.beginPath(); x.arc(E['x' + hold], E['y' + hold], Math.max(.75 * k, s / 7), 0, 2 * Math.PI); x.fill(); }
      pen(null); x.lineWidth = thin; x.globalAlpha = ga;
    }
    if (lx != null && txt) putName(gtName(E) + ' ' + E.class, tx, ty, [[E.xbeg, E.ybeg], [E.xend, E.yend]].filter(q => q[0] != null), col, Math.min(1, x.globalAlpha + 0.25));
    x.globalAlpha = 1;
  });
  up.imageOver(x, c);
}
