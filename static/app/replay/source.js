import {$, fmtDur} from '../base/core.js';
import {GT, gtEntries, gtHas, gtOf, gtSame, rRows} from './groundtruth.js';

// ---------------- replay: running night / recorded nights / camera preview ----------------
// R.src, the source shown: {kind: 'night', folder} (MeteorLink Campaign: a night of this machine), {kind: 'catalog',
// d, s, readonly} (MeteorLink Catalog: a session of a dataset, named by ids, never by a path), {kind: 'preview'} (the
// camera).
export const R = {src: null, info: null, g: 0, playing: false, loading: false, meta: null, img: null, t0: 0, g0: 0, req: 0,
           v0: 0, v1: 1, follow: false, sources: null};
export const utcStr = t => t == null ? '—' : new Date(t * 1000).toISOString().replace('T', ' ').slice(0, 23) + 'Z';
export const rRecorded = () => !!R.src && (R.src.kind === 'night' || R.src.kind === 'catalog');   // a recorded night
// its ground truth is shown, not changed: a source published so (rFixedRO), or a night the server says is in a folder
// that is read only (the answer of /api/gt, GT.data.readonly: asked again every 2 s, the operator may change the mark)
export const rFixedRO = () => !!(R.src && R.src.readonly);
export const rReadOnly = () => rFixedRO() || !!(R.src && GT.data && GT.data.readonly);
// what names the source in a request (the server finds the night from it)
export const rWhere = () => !R.src ? {} : R.src.kind === 'catalog' ? {d: R.src.d, s: R.src.s} : {folder: R.src.folder};
export const rQuery = (o = rWhere()) => Object.entries(o).map(([k, v]) => k + '=' + encodeURIComponent(v)).join('&');
export const rSrcKey = () => R.src ? R.src.kind + ':' + (R.src.kind === 'catalog' ? R.src.d + '/' + R.src.s : R.src.folder || '') : '';
export const rSimulated = () => !!(R.info && R.info.simulated);   // recorded by a simulated camera (demo driver, emulator)
export function rTotal() { return R.info ? R.info.total : 0; }
export function rFps() { return (R.info && R.info.fps) || 25; }
// what found the tracks of the night: FMDT, or the software of another recording (RMS: its FTPdetectinfo)
export function rDet() { return (R.info && R.info.detector) || 'FMDT'; }
// UTC of a frame of the timeline, from the start time of its segment (null: unknown)
export function rUtcOf(g) {
  const B = (R.info && R.info.bands) || []; let lo = 0, hi = B.length - 1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (B[m][0] <= g) lo = m; else hi = m - 1; }
  const b = B[lo]; return b && b[2] != null && g >= b[0] && g < b[0] + b[1] ? b[2] + (g - b[0]) / rFps() : null;
}
// The moments of the night with no frame (info.holes of a night of Campaign: [g, seconds, new], g the first frame
// after the hole, in the order of the frames; new: another launch starts there). The timeline is linear in frames:
// a hole takes no room on it, so it is drawn, said when it is crossed, and counted in every duration.
export const rHoles = () => (R.info && R.info.holes) || [];
export function rHolesIn(a, b) { const out = []; for (const h of rHoles()) { if (h[0] > b) break; if (h[0] > a) out.push(h); } return out; }   // holes after frame a, up to b
export const rHoleSecs = (a, b) => rHolesIn(a, b).reduce((s, h) => s + Math.max(0, h[1]), 0);
// the real time an object of frames a..b lasts, and the one from frame a to frame b
export const rDurOf = (a, b) => (b - a + 1) / rFps() + rHoleSecs(a, b);
export const rSecs = (a, b) => (b - a) / rFps() + rHoleSecs(a, b);
export const rSpan = s => s < 60 ? `${s.toFixed(1)} s` : fmtDur(s);   // a time missing, in words
// [first, last] frames of the segment of frame g when its images were not kept (info.bands, fourth item), else null
export function rGone(g) {
  const B = (R.info && R.info.bands) || []; let lo = 0, hi = B.length - 1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (B[m][0] <= g) lo = m; else hi = m - 1; }
  const b = B[lo]; return b && b[3] && g >= b[0] && g < b[0] + b[1] ? [b[0], b[0] + b[1] - 1] : null;
}
export function rDetected() {   // orange: what FMDT detected during the night
  if (!R.info || !R.src || R.src.kind === 'preview') return [];
  // memoized: with stars & noise a night has ~20 000 tracks, and the timeline is redrawn at every mouse move
  const all = $('#r_stars').checked, kind = R.src.kind, m = R.detMemo;
  if (m && m.info === R.info && m.all === all && m.kind === kind) return m.list;
  const src = R.info.detected || [];
  const list = src.filter(t => t.type === 'meteor' || all);
  R.detMemo = {info: R.info, all, kind, list, dm: null, oth: null};
  return list;
}
function rDM() {   // the FMDT meteors of rDetected() (memoized with it)
  const D = rDetected(), m = R.detMemo;
  if (!m || m.list !== D) return D.filter(t => t.type === 'meteor');
  return m.dm || (m.dm = D.filter(t => t.type === 'meteor'));
}
const ROWS = new WeakMap();   // list -> rRows(list), for the lists that never change once built (rDM, rOthers)
// What the timeline shows of the FMDT meteors ('dm') and of the labels ('gt'): everything, or without the false
// positives when Draw says to hide them. The one selected is kept, so that a selection made in the list or in the
// image is never invisible. The same array is given back as long as nothing changed (the lanes memoize on it).
const TLF = {};
export function tlList(kind) {
  const src = kind === 'gt' ? gtEntries() : rDM();
  if (!$('#r_hidefp').checked) return src;
  const c = TLF[kind], sel = GT.sel ? GT.sel.id + ':' + GT.sel.gbeg : '';
  if (c && c.src === src && c.data === GT.data && c.sel === sel && c.trk === GT.trk) return c.out;
  const fp = e => !!e && e.class === 'false positive';
  const out = kind === 'gt' ? src.filter(e => !fp(e) || gtSame(e, GT.sel))
    : src.filter(t => { const e = gtOf(t); return !fp(e) || t === GT.trk || gtSame(e, GT.sel); });
  TLF[kind] = {src, data: GT.data, sel, trk: GT.trk, out};
  return out;
}
export function rRowsM(list) { let f = ROWS.get(list); if (!f) { f = rRows(list); ROWS.set(list, f); } return f; }
export const rExpected = () => [];   // the offline analysis is no longer shown next to a demo night: the ground truth is the reference
export function rMeteors() {   // stops of the "meteor" buttons: FMDT meteors + the labels that match none of them
  const T = [...rDetected(), ...rExpected()].filter(t => t.type === 'meteor');
  return [...T, ...gtEntries().filter(e => !gtHas(e, T))].sort((a, b) => a.gbeg - b.gbeg);
}
