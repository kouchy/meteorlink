import {$, api, ask, esc, fmtDur, NET, notify, OV, setDis, ST} from '../base/core.js';
import {up} from '../base/hooks.js';
import {FKC, GTC, PAL, store} from '../base/theme.js';
import {rDrawImage, rDrawTimeline} from './draw.js';
import {rList, rListSel} from './list.js';
import {rLoadInfo} from './load.js';
import {marksClear} from './marks.js';
import {rMeteorNav} from './navigate.js';
import {rForget, rPause, rSeek} from './overlays.js';
import {R, rDet, rDetected, rDurOf, rExpected, rFixedRO, rLeadOf, rReadOnly, rRecorded, rSrcKey, rStillOn, rTotal, rWait, rWaiting, rWhere, utcStr} from './source.js';

// ---- ground truth: labels made by hand (bottom lane of the timeline)
// ONE colour per kind of object, used everywhere (image, timeline, list, legend, aiming cursor):
// labels (ground truth) by class; FMDT tracks by what FMDT says. A star is yellow, labelled or not; noise is grey;
// a meteor FMDT found but nobody reviewed yet is orange (green once labelled meteor).
export const GT = {data: null, raw: '', sel: null, trk: null, arm: null, busy: false, undo: [], redo: [], draft: null};
// The note being typed, {id: of its label, value}: kept when the editor is drawn again (the ground truth is read
// again every 5 s, and a change from another screen redraws it) and put into any save of that label until it is saved,
// so that a click on a class, Set here... while typing never brings the older note back.
const gtDraft = e => GT.draft && e && GT.draft.id === e.id ? GT.draft.value : null;
export const gtEntries = () => (GT.data && R.src && R.src.kind !== 'preview') ? GT.data.entries : [];
const gtQ = () => rWhere();
// The frames of a night are numbers of one state of its folder, which the machine names with each answer ("gen": the
// timeline in R.info, the labels in GT.gen). What changes a label names the states its numbers were read in: the
// machine refuses it when frames changed their numbers since (a segment came before others, or went away).
const gtGens = () => [R.info && R.info.gen, GT.gen, R.meta && R.meta.gen].filter(Boolean);   // (the timeline, the labels, the frame shown)
const gtW = () => ({...gtQ(), author: gtAuthor(), gen: gtGens()});
const gtRaw = r => JSON.stringify({...r, gen: undefined});   // what the labels are, whatever the state they are placed in
// every request of the ground truth: to the server, unless the page keeps it itself (up.gtApi: the visitor's labels in the Catalog)
const gtApi = (path, body) => up.gtApi(path, body) || api(path, body);   // a change: with the name that signs it in open mode (with roles the server puts the login name)
// Which label goes with which detection. Several objects can be in the sky at the same time (two meteors, a meteor and
// a plane...): a detection and a label are paired one to one, the closest pair first.
//  - a label made from a detection of this night stays tied to that detection (launch, run, track number);
//  - else both must overlap in time (5 frames of margin) and be at the same place at the same frames (GT_PX);
//  - a label or a detection without its two points can only be paired by time, after all the others.
const GT_PX = 100;
function gtPos(o, f) {   // where the object is at frame f, along the straight line between its two points
  const a = o.gend > o.gbeg ? Math.max(0, Math.min(1, (f - o.gbeg) / (o.gend - o.gbeg))) : 0;
  return [o.xbeg + (o.xend - o.xbeg) * a, o.ybeg + (o.yend - o.ybeg) * a];
}
function gtDist(t, e) {
  if (e.gend < t.gbeg - 5 || e.gbeg > t.gend + 5) return Infinity;
  const o = e.origin || {};
  if ((o.kind === 'fmdt' || o.kind === 'catalog-run') && rRecorded() && o.launch === t.launch && o.run === t.run && o.tid === t.tid) return -1;
  if (t.xbeg == null || t.xend == null || e.xbeg == null || e.xend == null) return 1e6;
  let f0 = Math.max(t.gbeg, e.gbeg), f1 = Math.min(t.gend, e.gend);
  if (f0 > f1) f0 = f1 = (f0 + f1) / 2;
  const d = f => { const a = gtPos(t, f), b = gtPos(e, f); return Math.hypot(a[0] - b[0], a[1] - b[1]); };
  const m = (d(f0) + d(f1)) / 2;
  return m <= GT_PX ? m : Infinity;
}
export const gtKey = t => t.video ? `v:${t.video}:${t.tid}` : `n:${t.launch}:${t.run}:${t.tid}`;   // what names an FMDT track in the links of a label
const gtNear = (t, e) => !t.video || (e.gend >= t.gbeg - 300 && e.gbeg <= t.gend + 300);     // a track of a video (old links): same pass only
export function gtPairs() {
  // which label each FMDT track belongs to. Links made by hand first (several tracks may belong to one object: a meteor
  // FMDT cut in pieces, a plane seen as a string of stars), then the automatic pairing, one track per label, closest first.
  if (GT.pk && GT.pk[0] === GT.data && GT.pk[1] === R.info) return GT.pairs;
  const t2e = new Map(), e2t = new Map(), hand = new Set(), E = gtEntries();
  const lists = !R.info ? [] : [R.info.detected || []];
  const tie = (t, e) => { t2e.set(t, e); e2t.set(e, [...(e2t.get(e) || []), t]); };
  lists.forEach(T => {   
    const usedE = new Set();
    // a night can hold ~20 000 tracks (stars & noise): index them instead of testing every (track, label) pair
    const byKey = new Map();
    if (E.some(e => (e.links || []).length)) T.forEach(t => { const k = gtKey(t); byKey.set(k, [...(byKey.get(k) || []), t]); });
    E.forEach(e => (e.links || []).forEach(k => (byKey.get(k) || []).forEach(t => {
      if (!t2e.has(t) && gtNear(t, e)) { tie(t, e); hand.add(t); }   // the automatic pairing may still add one track: unlink it if it is wrong
    })));
    const B = 3000, bucket = new Map();   // labels by time buckets of B frames (gtDist needs an overlap, 5 frames of margin)
    const anyTime = E.filter(e => !Number.isFinite(e.gbeg) || !Number.isFinite(e.gend));   // tested against every track, as before
    E.forEach(e => { if (anyTime.includes(e)) return; for (let k = Math.floor((e.gbeg - 5) / B); k <= Math.floor((e.gend + 5) / B); k++) bucket.set(k, [...(bucket.get(k) || []), e]); });
    const c = [];
    T.forEach(t => {
      if (t2e.has(t)) return;
      const seen = new Set();
      const cand = [...anyTime];
      for (let k = Math.floor(t.gbeg / B); k <= Math.floor(t.gend / B); k++) cand.push(...(bucket.get(k) || []));
      cand.forEach(e => {
        if (seen.has(e)) return; seen.add(e);
        if (usedE.has(e) || (e.unlinks || []).includes(gtKey(t))) return;
        const d = gtDist(t, e); if (d < Infinity) c.push([d, t, e]);
      });
    });
    c.sort((a, b) => a[0] - b[0]).forEach(([d, t, e]) => { if (t2e.has(t) || usedE.has(e)) return; tie(t, e); usedE.add(e); });
  });
  GT.pk = [GT.data, R.info]; GT.pairs = {t2e, e2t, hand};
  return GT.pairs;
}
export const gtOf = t => gtPairs().t2e.get(t);
export const gtHas = (e, T) => (gtPairs().e2t.get(e) || []).some(t => T.includes(t));   // is label e paired with one of T?
export function rRows(list) {   // markers that overlap in time are stacked in the lane: item -> [row, rows]
  const ends = [], row = new Map();
  [...list].sort((a, b) => a.gbeg - b.gbeg).forEach(o => {
    let r = ends.findIndex(g => g < o.gbeg); if (r < 0) r = ends.length;
    ends[r] = o.gend; row.set(o, r);
  });
  const n = Math.max(1, ends.length);
  return o => [row.get(o) || 0, n];
}
export function gtTracks() {   // what FMDT called a meteor on this timeline, during the night
  if (!R.info) return [];
  // memoized: called for every label at every drawing, on a list of ~20 000 tracks when stars & noise are loaded
  const kind = R.src.kind, m = R.gtTrkMemo;
  if (m && m.info === R.info && m.kind === kind) return m.list;
  const list = (R.info.detected || []).filter(t => t.type === 'meteor');
  R.gtTrkMemo = {info: R.info, kind, list};
  return list;
}
export function gtStats() {
  const T = gtTracks(), E = gtEntries();
  let tp = 0, fp = 0, un = 0, pieces = 0; const seen = new Set();
  T.forEach(t => { const e = gtOf(t); if (!e) un++; else if (e.class !== 'meteor') fp++; else if (seen.has(e)) pieces++; else { seen.add(e); tp++; } });
  const M = E.filter(e => e.class === 'meteor'), missed = M.filter(e => !gtHas(e, T)).length;
  const pct = (a, b) => b ? Math.round(100 * a / b) + ' %' : '—';
  return {tp, fp, un, missed, pieces, labels: E.length, meteors: M.length, precision: pct(tp, tp + fp), recall: pct(tp, tp + missed)};
}
export async function gtLoad() {
  if (!R.src || R.src.kind === 'preview') { GT.data = null; gtBar(); return; }
  const q = new URLSearchParams(gtQ());
  for (const g of gtGens()) q.append('gen', g);   // the states the page holds numbers of: the timeline shown, the labels held
  const key = rSrcValue(), era = R.era || 0, r = await gtApi('/api/gt?' + q);
  if (key !== rSrcValue() || GT.busy) return;
  if (era !== (R.era || 0)) return gtLoad();   // asked with the numbers of before: asked again with those of now
  if (r.error) {
    if (!r.offline && GT.err !== r.error) notify('error', 'Ground truth not available: ' + r.error);
    const was = rReadOnly();
    GT.err = r.error; GT.data = null; GT.raw = ''; GT.gen = null;
    if (rReadOnly() !== was) up.srcChanged();   // (not known to be read only any more: the proposal follows, as in gtSet)
    gtBar(); return;
  }
  GT.err = null;
  if (r.moved) return gtMoved();
  GT.gen = r.gen || null;
  if (gtRaw(r) !== GT.raw) gtSet(r);
}
// Labels that are placed with other numbers than the timeline shown: not taken, the timeline is read again first
// (rLoadInfo is then told the same, lets go of what the page holds and asks the labels again).
export function gtMoved() {
  gtRenumbered();   // at once: nothing of before is saved or shown while the night is read again
  if (GT.movedAsk) return;
  GT.movedAsk = true;
  rLoadInfo(false).finally(() => { GT.movedAsk = false; });
}
// The frames of the night changed their numbers: what the page holds with numbers of before is not of this timeline
// any more. The labels are asked again (by rLoadInfo, which calls this), the label selected or being placed is let
// go, the images kept are forgotten. Said once per night, and each time a label being placed is let go.
export function gtRenumbered() {
  const lost = !!(GT.arm || GT.draft);
  R.era = (R.era || 0) + 1;   // what was read before (a frame on its way, a label held by a field or a list) is not taken any more
  rPause();
  GT.data = null; GT.raw = ''; GT.gen = null; GT.sel = null; GT.trk = null; GT.arm = null; GT.draft = null;
  marksClear(); rForget(); R.img = null; R.meta = null; R.gone = null; R.shownG = null; gtBar();
  const cv = $('#r_img');   // (the image of before is not left on the screen under numbers that are not its own)
  if (cv && cv.getContext) cv.getContext('2d').clearRect(0, 0, cv.width, cv.height);
  GT.lost = true;   // (navigate.js: the labels are asked again even if the night could not be read again at once)
  up.renumbered();
  if (lost || GT.movedSaid !== rSrcKey()) {
    notify(lost ? 'warn' : 'info', 'The frames of this night were numbered again (a segment came or went): the timeline and the labels are read again.'
      + (lost ? ' The label being placed was let go: nothing was saved.' : ''), 15000);
  }
  GT.movedSaid = rSrcKey();
}
function gtSet(r, id, near) {
  if (r.moved) return gtMoved();   // (the answer to a change, made a moment after it: of a newer state than the timeline)
  GT.gen = r.gen || GT.gen;
  if (r.absent && GT.absentSaid !== rSrcKey() + ':' + r.absent) {   // said once per night and per count
    GT.absentSaid = rSrcKey() + ':' + r.absent;
    notify('warn', `${r.absent} label${r.absent === 1 ? '' : 's'} of the ground truth cannot be shown: ${rReadOnly() ? 'the frames they are on are not in these recordings.' : 'the frames they are on are not in this folder (night being copied or compressed, or segments missing). They stay in the file.'}`, 20000);
  }
  const was = rReadOnly();
  GT.data = r; GT.raw = gtRaw(r); GT.lost = false;
  for (const e of r.entries || []) e._era = R.era || 0;   // (gtSave: a label read before the frames changed their numbers is not saved)
  if (rReadOnly() !== was) {   // the folder of the night was marked read only, or opened again (Machine > Disks and folders)
    if (!was) { GT.arm = null; GT.draft = null; GT.undo = []; GT.redo = []; }
    up.srcChanged();   // (the proposal: compared with a ground truth that can be changed only)
  }
  const want = id || (GT.sel && GT.sel.id), at = near != null ? near : (GT.sel ? GT.sel.gbeg : 0);
  GT.sel = want ? r.entries.filter(e => e.id === want).sort((a, b) => Math.abs(a.gbeg - at) - Math.abs(b.gbeg - at))[0] || null : null;
  if (!GT.sel) GT.arm = null;
  gtBar(); if (R.info) { rList(); rDrawTimeline(); rDrawImage(); }
  rActions();
}
export function gtSelect(e, seek) {
  GT.sel = e; GT.trk = null; GT.arm = null;
  gtBar(); if (seek && e) rSeek(e.gbeg); else { rDrawTimeline(); rDrawImage(); }
}
// The same for who goes to the object right after (rSeek), a label or a detection: the image is not drawn again here. It
// still shows the frame being left: drawn now, the object left would show there for an instant as one that is not selected.
export function gtPick(t) {
  const e = t.class === undefined ? gtOf(t) : t;
  GT.sel = e || null; GT.trk = e ? null : t; GT.arm = null; gtBar(); rDrawTimeline();
}
export function gtSelectTrack(t) {   // a marker of FMDT: its label if it has one, else the verdict buttons
  const e = gtOf(t);
  GT.sel = e || null; GT.trk = e ? null : t; GT.arm = null; gtBar(); rDrawTimeline(); rDrawImage();
}
// Ctrl+Z / Ctrl+Shift+Z: only the changes made in this page since it was opened (or the source picked), the last
// GT_WINDOW of them: a Ctrl+Z too many never undoes older work. {seq: the change in the history, g: where it is}
const GT_WINDOW = 10;
function gtDid(seq, g) { if (seq == null) return; GT.undo.push({seq, g}); if (GT.undo.length > GT_WINDOW) GT.undo.shift(); GT.redo = []; }
// more: the states other numbers of this label were read in (a proposal compared with the night).
export async function gtSave(e, near, more = []) {
  const {_era, ...rest} = e;
  if (_era != null && _era !== (R.era || 0)) {   // held since before the frames changed their numbers (a field, a list, a drag)
    notify('warn', 'Label not saved: the frames of this night were numbered again since it was read. Do it again on the labels shown now.');
    return null;
  }
  e = rest;
  if (rReadOnly()) {   // a ground truth shown, not changed (MeteorLink Catalog; a night in a folder that is read only)
    if (!rFixedRO()) { GT.raw = ''; gtLoad(); }   // (marked while a label was being moved: shown again as it is kept)
    return null;
  }
  const d = gtDraft(e); if (d != null) e = {...e, note: d};
  GT.busy = true;
  try {
    const w = gtW(), era = R.era || 0;
    const r = await gtApi('/api/gt/save', {...w, gen: [...w.gen, ...more.filter(Boolean)], entry: e});
    if (gtOld(era)) { if (r.error) notify('error', 'Label not saved: ' + r.error); return r.error ? null : r.id; }
    if (r.error) {
      notify('error', 'Label not saved: ' + r.error);
      GT.raw = '';   // (what the page changed in place and did not save is shown again as it is kept)
      if (r.moved) rLoadInfo(false); else gtLoad();   // (moved: the night is read again, then its labels)
      return null;
    }
    if (d != null && gtDraft(e) === d) GT.draft = null;   // saved, and nothing typed since
    gtDid(r.seq, e.gbeg);
    GT.trk = null; gtSet(r.gt, r.id, near != null ? near : e.gbeg);
    return r.id;
  } finally { GT.busy = false; }
}
// Review of what FMDT detected: the detections without a verdict, in the order of the night
const gtToReview = () => gtTracks().filter(t => !gtOf(t)).sort((a, b) => a.gbeg - b.gbeg);
export function gtReviewNext(dir = 1, from = null) {   // the next (dir < 0: previous) one after the frame shown, or after the detection `from`; wraps around
  const L = gtToReview(); if (!L.length) { notify('ok', 'Every FMDT meteor of this timeline has a verdict.'); return; }
  const on = from || (GT.trk && L.includes(GT.trk) && rStillOn(GT.trk.gbeg, GT.trk.gend) ? GT.trk : null), g = on ? on.gbeg : R.g + 5;   // (the one that starts right after the frame shown is the current one)
  const t = dir > 0 ? L.find(x => x.gbeg > g) || L[0] : [...L].reverse().find(x => x.gbeg < g) || L[L.length - 1];
  rPause(); R.follow = false; gtPick(t); rSeek(rLeadOf(t));
}
const gtAuto = () => store('gt_auto') === '1';   // after a verdict, straight to the next detection to review
export async function gtLabelTrack(cls) {   // verdict on a detection: the label takes its time window and its two points
  const t = GT.trk; if (!t || rReadOnly()) return;
  if (gtAuto()) { await gtLabelTrackSave(t, cls); if (gtToReview().length) gtReviewNext(1, t); else gtBar(); return; }
  await gtLabelTrackSave(t, cls);
}
async function gtLabelTrackSave(t, cls) {
  await gtSave({class: cls, gbeg: t.gbeg, gend: t.gend, xbeg: t.xbeg, ybeg: t.ybeg, xend: t.xend, yend: t.yend,
    // a track of another run of FMDT on this night (Catalog: a run of the runner) is not a detection of the night
    origin: {kind: R.info.run ? 'catalog-run' : 'fmdt', launch: t.launch, run: t.run, tid: t.tid, night: R.info.name},
    fmdt: {type: t.type, gbeg: t.gbeg, gend: t.gend, xbeg: t.xbeg, ybeg: t.ybeg, xend: t.xend, yend: t.yend}});
}
// "This frame", for what makes or moves a label, is the frame of the image shown: the playhead (R.g) may be elsewhere
// (a frame asked that has not come or did not come, the newest frame of a night followed, counted before its image
// is there). The playhead is put on the image; with no image shown, nothing is done.
function gtHere() {
  if (R.gone != null && !R.img) { notify('info', 'This frame was not kept: a label is made or moved on a frame that is shown.', 5000); return false; }
  if (!R.img || !R.meta || R.meta.g == null) { notify('info', 'No image is shown yet: wait for it, then do it again.', 4000); return false; }
  if (R.meta.g !== R.g) { R.g = R.meta.g; rDrawTimeline(); }
  return true;
}
export const gtReady = () => !!GT.data;   // the labels of the night are read (not while they are read again)
export async function gtAdd() {
  if (!R.info || !rTotal() || R.src.kind === 'preview' || rReadOnly()) return;
  rPause(); R.follow = false;
  if (!gtReady() || !gtHere()) return;
  const id = await gtSave({class: 'meteor', gbeg: R.g, gend: R.g, origin: {kind: 'manual'}});
  if (id) { GT.arm = 'start'; gtBar(); }
}
// The answer of a change asked before the frames changed their numbers: its labels are numbered as before, they are
// not shown; those of now are read (the change itself was made or refused by the server, which knows the numbers).
function gtOld(era) {
  if (era === (R.era || 0)) return false;
  GT.raw = ''; setTimeout(gtLoad, 0);   // (after the change in progress lets go: gtLoad takes nothing while one is)
  return true;
}
export async function gtDelete() {
  const e = GT.sel; if (!e || rReadOnly()) return;
  const era = R.era || 0, r = await gtApi('/api/gt/delete', {...gtW(), id: e.id});
  if (gtOld(era)) return;
  if (r.error) return notify('error', 'Label not deleted: ' + r.error);
  notify('info', `Label deleted (${e.class}, frames ${e.gbeg}–${e.gend})` + (GT.data && GT.data.shared ? ': it is gone from every pass and every demo night' : '') + '. ↶ Undo brings it back.', 8000);
  gtDid(r.seq, e.gbeg);
  GT.sel = null; gtSet(r.gt);
}
const GT_WHAT = {undo: {add: 'the label that was added is removed', update: 'the label is back as it was', delete: 'the deleted label is back'},
  redo: {add: 'the label is added again', update: 'the change of the label is applied again', delete: 'the label is deleted again'}};
// one step back (redo: forth) among the changes of this page; then the timeline goes to the object and selects it
export async function gtStep(redo) {
  const from = redo ? GT.redo : GT.undo, to = redo ? GT.undo : GT.redo, name = redo ? 'Redo' : 'Undo';
  if (GT.busy || rReadOnly()) return;
  if (!from.length) return notify('info', redo ? 'Nothing to redo' : `Nothing to undo: Ctrl+Z only undoes the last ${GT_WINDOW} changes made in this page`, 4000);
  const a = from[from.length - 1];
  GT.busy = true;
  try {
    const era = R.era || 0, r = await gtApi(redo ? '/api/gt/redo' : '/api/gt/undo', {...gtW(), seq: a.seq});
    if (gtOld(era)) { GT.undo = []; GT.redo = []; return; }
    if (r.error) { GT.undo = []; GT.redo = []; notify('error', name + ': ' + r.error); GT.raw = ''; gtLoad(); return; }
    from.pop(); to.push(a); if (GT.undo.length > GT_WINDOW) GT.undo.shift();
    notify('info', (redo ? 'Redone: ' : 'Undone: ') + (GT_WHAT[redo ? 'redo' : 'undo'][redo ? r.redone : r.undone] || ''), 4000);
    GT.sel = null; GT.trk = null; gtSet(r.gt, r.id, a.g);
    rSeek(GT.sel ? GT.sel.gbeg : a.g);   // the object as it is now, else where it was
  } finally { GT.busy = false; rActions(); }
}
// the button: the same step back; with no change made in this page yet, the older history of the file (asked first)
async function gtUndo() {
  if (rReadOnly()) return;
  if (GT.undo.length) return gtStep(false);
  if (!await ask({title: 'Undo an older change?', html: 'No change was made in this page yet. This undoes the <b>last change recorded in the ground truth file</b>, made before this page was opened.', yes: 'Undo it', danger: true})) return;
  const r = await gtApi('/api/gt/undo', gtW());
  if (r.error) return notify('error', 'Undo: ' + r.error);
  notify('info', 'Undone: ' + (GT_WHAT.undo[r.undone] || r.undone));
  GT.redo = []; GT.sel = null; gtSet(r.gt, r.id); if (GT.sel) rSeek(GT.sel.gbeg);
}
export function gtSetFrame(which) {   // first / last frame of the selected label = current frame
  const e = GT.sel; if (!e || !gtHere()) return;
  const n = {...e};
  if (which === 'beg') { n.gbeg = R.g; if (n.gend < n.gbeg) n.gend = n.gbeg; } else { n.gend = R.g; if (n.gbeg > n.gend) n.gbeg = n.gend; }
  gtSave(n);
}
export function gtName(e) {   // G3; a label shown twice on the timeline (old labels of looped videos): G3, then G3.2...
  if (!e || !e.num) return 'G?';
  const same = gtEntries().filter(x => x.id === e.id);
  if (same.length < 2) return 'G' + e.num;
  const k = same.map(x => x.gbeg).sort((a, b) => a - b).indexOf(e.gbeg);
  return 'G' + e.num + (k > 0 ? '.' + (k + 1) : '');
}
export const gtSame = (a, b) => !!a && !!b && a.id === b.id && a.gbeg === b.gbeg;
// who made a label: its author (who saved it last), who created it when it is somebody else, and when
export const gtByTip = e => (e.author ? 'last change by ' + e.author : 'last change: not signed') + (e.created_by && e.created_by !== e.author ? ', created by ' + e.created_by : '') + (e.modified_utc ? ' · ' + e.modified_utc.replace('T', ' ').replace('Z', ' UTC') : '');
export function gtBar() {
  rListSel();
  const bar = $('#gt_bar'), D = GT.data, ro = rReadOnly();
  if (!D && rWaiting.gt) return;   // (another source is being opened: the panel stays where it is, greyed, rather than going and coming back)
  bar.style.display = (D && R.src && R.src.kind !== 'preview') ? '' : 'none';
  bar.classList.toggle('ro', ro);   // read only: no button that changes it (ui/replay.css)
  if (!D || !R.info) return;
  if (ro) return gtBarRO(D);
  $('#gt_file').textContent = D.file + (D.backup ? '\ncopy: ' + D.backup : '');
  const ed = $('#gt_edit'), e = GT.sel, t = GT.trk;
  const ni = $('#gt_note'), typing = ni && document.activeElement === ni && e && ni.dataset.id === e.id ? [ni.selectionStart, ni.selectionEnd] : null;
  if (!e || (GT.draft && GT.draft.id !== e.id)) GT.draft = null;   // another label: its draft was saved when the field lost the focus
  // progress of the review: detections of FMDT with a verdict / all of them, and the way to the next one
  const RS = gtStats(), rvAll = RS.tp + RS.fp + RS.pieces + RS.un, rvDone = rvAll - RS.un;
  $('#gt_review').innerHTML = !rvAll ? '' : `<div class="rvline"><div class="rvbar${RS.un ? '' : ' done'}" title="${rvDone} of the ${rvAll} meteors detected by FMDT have a verdict"><i style="width:${(100 * rvDone / rvAll).toFixed(1)}%"></i></div>
    <span class="rvtxt"><b>${rvDone}</b> / ${rvAll} reviewed${RS.un ? '' : ' · all done'}</span></div>` + (RS.un ? `<div class="rvline">
    <button class="btn" type="button" id="gt_next" title="Go to the next FMDT meteor without a verdict (key u; Shift+u: the previous one)">Next to review<kbd>u</kbd></button>
    <label class="cb" title="After a verdict on a detection (keys 1-6 or a class button), go straight to the next one to review"><input type="checkbox" id="gt_auto"${gtAuto() ? ' checked' : ''}> auto-advance</label></div>` : '');
  if (RS.un) { $('#gt_next').onclick = () => gtReviewNext(1); $('#gt_auto').onchange = ev => store('gt_auto', ev.target.checked ? '1' : '0'); }
  // the classes: one chip each, in its colour, with its key
  const cls = (cur, attr) => `<div class="gtclasses">${D.classes.map((c, i) => `<button class="gtcls${c === cur ? ' on' : ''}" type="button" ${attr}="${esc(c)}" title="${esc(c)} (key ${i + 1})" style="--c:${GTC[c]}"><span class="dot"></span>${esc(c)}<kbd>${i + 1}</kbd></button>`).join('')}</div>`;
  const X = '<ui-icon name="x" size="sm"></ui-icon>', I = n => `<ui-icon name="${n}" size="sm"></ui-icon>`;
  if (e) {
    const n = e.gend - e.gbeg + 1, pos = v => v == null ? '?' : Math.round(v);
    const T = gtTracksOf(e), H = gtPairs().hand;
    // one line per end of the object: where it is, and the three ways to set it (go there, this frame, click the image)
    const endRow = (k, lbl, g, x, y, go, here, key, pt, arm, pkey) => `<span class="k">${lbl}</span><span class="mono f">${g}</span><span class="mono xy">${pos(x)}, ${pos(y)}</span><span class="acts">` +
      `<button class="btn" id="${go}" title="Show the ${k} frame of this label">${I(k === 'first' ? 'arrow-left' : 'arrow-right')}Go</button>` +
      `<button class="btn" id="${here}" title="The object ${k === 'first' ? 'starts' : 'ends'} at the current frame ( ${key} )">Set here<kbd>${key}</kbd></button>` +
      `<button class="btn ${GT.arm === arm ? 'primary' : ''}" id="${pt}" title="Then click the object in the image: ${k} frame = current frame, ${arm} point = the click (${pkey})">${I('crosshair')}Point<kbd>${pkey}</kbd></button></span>`;
    ed.innerHTML = `<div class="gtcard">` +
      `<div class="gthd" style="--c:${GTC[e.class] || GTC.plane}"><span class="dot"></span><b class="mono" title="Numbers follow the time: they shift when an earlier object is added or deleted. Fixed id of this label, for a durable reference: ${esc(e.id)}">${gtName(e)}</b><span class="what">${esc(e.class)}</span>` +
        `<span class="len mono">${n} frame${n > 1 ? 's' : ''} · ${rDurOf(e.gbeg, e.gend).toFixed(2)} s</span><button class="btn x" id="gt_close" title="Unselect (q, or Esc out of full screen)">${X}</button></div>` +
      `<div class="gtsec"><div class="gtk">Class</div>${cls(e.class, 'data-set')}</div>` +
      `<div class="gtsec"><div class="gtk">Start and end</div><div class="gtends">` +
        endRow('first', 'Start', e.gbeg, e.xbeg, e.ybeg, 'gt_go0', 'gt_f0', '[', 'gt_p0', 'start', 's') + endRow('last', 'End', e.gend, e.xend, e.yend, 'gt_go1', 'gt_f1', ']', 'gt_p1', 'end', 'e') + `</div></div>` +
      `<div class="gtsec"><div class="gtk">Same object for ${rDet()}</div><div class="gttracks">` +
        (T.length ? T.map((t, i) => `<span class="trk" style="--c:${FKC[t.type] || FKC.noise}" title="${H.has(t) ? 'linked by hand' : 'paired automatically'}"><span class="dot"></span><span class="mono">${esc(t.type)} #${t.tid}</span>${H.has(t) ? I('link') : ''}<a href="#" data-unl="${i}" title="This track is not this object">${X}</a></span>`).join('')
          : `<span class="lvl warn none">no track: ${rDet()} did not see it, or its track is not linked yet</span>`) +
        `<button class="btn ${GT.arm === 'link' ? 'primary' : ''}" id="gt_link" title="Then click the FMDT markers (timeline or image) that are this same object: a meteor cut in pieces, a plane seen as several stars... Click one again to take it away. q (or Esc) to finish (k)">${I('link')}Link tracks<kbd>k</kbd></button></div></div>` +
      `<div class="gtsec"><div class="gtk">Note</div><input id="gt_note" data-id="${esc(e.id)}" placeholder="free text" value="${esc(gtDraft(e) ?? (e.note || ''))}" maxlength="500"></div>` +
      `<div class="gtfoot">${e.author || e.created_by ? `<span class="muted" style="margin-right:auto;align-self:center;font-size:var(--fs-sm)" title="${esc(gtByTip(e))}">by ${esc(e.author || e.created_by)}</span>` : ''}<button class="btn danger" id="gt_del" data-op title="Delete this label (Delete)">${I('trash-2')}Delete label</button></div></div>`;
    ed.querySelectorAll('[data-unl]').forEach(a => a.onclick = ev => { ev.preventDefault(); gtToggleLink(gtTracksOf(e)[+a.dataset.unl]); });
    $('#gt_link').onclick = () => gtArm('link');
    ed.querySelectorAll('[data-set]').forEach(b => b.onclick = () => gtSave({...e, class: b.dataset.set}));
    $('#gt_go0').onclick = () => rSeek(e.gbeg); $('#gt_go1').onclick = () => rSeek(e.gend);
    $('#gt_f0').onclick = () => gtSetFrame('beg'); $('#gt_f1').onclick = () => gtSetFrame('end');
    $('#gt_p0').onclick = () => gtArm('start'); $('#gt_p1').onclick = () => gtArm('end');
    const note = $('#gt_note');
    note.oninput = () => { GT.draft = {id: e.id, value: note.value}; };
    note.onchange = () => { GT.draft = {id: e.id, value: note.value}; gtSave(e); };
    if (typing) { note.focus(); note.setSelectionRange(...typing); }   // drawn again while typing: the caret stays
    $('#gt_del').onclick = gtDelete; $('#gt_close').onclick = () => gtSelect(null);
  } else if (t) {
    const tn = t.gend - t.gbeg + 1;
    ed.innerHTML = `<div class="gtcard"><div class="gthd" style="--c:${FKC[t.type] || FKC.noise}"><span class="dot"></span><b class="mono">${esc(t.type)} #${t.tid}</b><span class="what">${rDet()} track, no label yet</span>` +
      `<span class="len mono">frames ${t.gbeg} → ${t.gend} · ${tn}</span><button class="btn x" id="gt_close" title="Unselect (q, or Esc out of full screen)">${X}</button></div>` +
      `<div class="gtsec"><div class="gtk">What is it really?</div>${cls(null, 'data-lab')}</div>` +
      `<div class="gtsec note">A piece of an object that already has a label? Select that label, then <b>Link tracks</b>, and click this marker.</div></div>`;
    ed.querySelectorAll('[data-lab]').forEach(b => b.onclick = () => gtLabelTrack(b.dataset.lab));
    $('#gt_close').onclick = () => { GT.trk = null; gtBar(); };
  } else ed.innerHTML = '<div class="gtempty"><ui-icon name="crosshair"></ui-icon><span>Click a marker of the timeline, or an object in the image, to label it. For an object FMDT missed: go to its first frame, then <b>Add object here</b>.</span></div>';
  $('#gt_hint').innerHTML = GT.arm === 'start' ? '<span class="lvl warn">Go to the FIRST frame where the object is visible (← →), then click it in the image.</span>'
    : GT.arm === 'link' ? `<span class="lvl warn">Click every FMDT marker that is ${e ? gtName(e) : 'this object'} (timeline or image; tick “Stars & noise” in Draw to see them all). Click one again to take it away. q (or Esc) when done.</span>`
    : GT.arm === 'end' ? '<span class="lvl warn">Go to the LAST frame where the object is visible (← →), then click it in the image.</span>'
    : e ? '<details class="gtmore"><summary>Adjusting with the mouse</summary><ul><li><b>Time window</b>: drag the ends of the label on the timeline (zoom in first).</li><li><b>Start / end</b>: on the frame where the object appears (disappears), drag the square (the round) in the image: it slides along the line of the object and takes this frame.</li><li><b>Shift + drag</b>: free move, position only.</li></ul></details>' : '';
  // aiming at an object: a tiny dot in the centre of a square for its start, of a ring for its end, the shapes the two
  // points have on the image (draw.js); the object stays visible inside. The start once placed, the square turns
  // into the ring: the end comes next.
  const aimCol = (GT.sel && GTC[GT.sel.class]) || (GT.trk && (FKC[GT.trk.type] || FKC.noise)) || PAL.aim;
  $('#r_img').style.cursor = GT.arm ? `url("${aimCursor(aimCol, GT.arm === 'start')}") 16 16, crosshair` : '';
}
// The ground truth shown, not changed: what each label is, where it starts and ends, which FMDT tracks are the same object.
function gtBarRO(D) {
  const ed = $('#gt_edit'), e = GT.sel, t = GT.trk, I = n => `<ui-icon name="${n}" size="sm"></ui-icon>`, X = I('x');
  // a published ground truth: what it is. A night in a folder that is read only: its files as always, and why its
  // labels are not changed where the operator looks (under the panel, in the tip of each button that is off)
  $('#gt_file').textContent = rFixedRO() ? D.note || 'the ground truth published with these recordings' : D.file + (D.backup ? '\ncopy: ' + D.backup : '');
  const RS = gtStats(), rvAll = RS.tp + RS.fp + RS.pieces + RS.un, rvDone = rvAll - RS.un;
  $('#gt_review').innerHTML = !rvAll ? '' : `<div class="rvline"><div class="rvbar${RS.un ? '' : ' done'}" title="${rvDone} of the ${rvAll} meteors detected by ${rDet()} have a label"><i style="width:${(100 * rvDone / rvAll).toFixed(1)}%"></i></div>
    <span class="rvtxt"><b>${rvDone}</b> / ${rvAll} ${rDet()} meteors labelled · ${RS.labels} label${RS.labels === 1 ? '' : 's'}</span></div>`;
  if (e) {
    const n = e.gend - e.gbeg + 1, pos = v => v == null ? '?' : Math.round(v), T = gtTracksOf(e);
    const end = (lbl, g, x, y, go, k) => `<span class="k">${lbl}</span><span class="mono f">${g}</span><span class="mono xy">${pos(x)}, ${pos(y)}</span><span class="acts">` +
      `<button class="btn" id="${go}" title="Show the ${k} frame of this label">${I(k === 'first' ? 'arrow-left' : 'arrow-right')}Go</button></span>`;
    ed.innerHTML = `<div class="gtcard">` +
      `<div class="gthd" style="--c:${GTC[e.class] || GTC.plane}"><span class="dot"></span><b class="mono">${gtName(e)}</b><span class="what">${esc(e.class)}</span>` +
        `<span class="len mono">${n} frame${n > 1 ? 's' : ''} · ${rDurOf(e.gbeg, e.gend).toFixed(2)} s</span><button class="btn x" id="gt_close" title="Unselect (q, or Esc out of full screen)">${X}</button></div>` +
      `<div class="gtsec"><div class="gtk">Start and end</div><div class="gtends">${end('Start', e.gbeg, e.xbeg, e.ybeg, 'gt_go0', 'first')}${end('End', e.gend, e.xend, e.yend, 'gt_go1', 'last')}</div></div>` +
      `<div class="gtsec"><div class="gtk">Same object for ${rDet()}</div><div class="gttracks">` +
        (T.length ? T.map(t => `<span class="trk" style="--c:${FKC[t.type] || FKC.noise}"><span class="dot"></span><span class="mono">${esc(t.type)} #${t.tid}</span></span>`).join('')
          : `<span class="lvl warn none">no track: ${rDet()} did not see it</span>`) + `</div></div>` +
      (e.note ? `<div class="gtsec"><div class="gtk">Note</div><span>${esc(e.note)}</span></div>` : '') +
      (e.author || e.created_by ? `<div class="gtfoot"><span class="muted" style="margin-right:auto;font-size:var(--fs-sm)" title="${esc(gtByTip(e))}">by ${esc(e.author || e.created_by)}</span></div>` : '') + `</div>`;
    $('#gt_go0').onclick = () => rSeek(e.gbeg); $('#gt_go1').onclick = () => rSeek(e.gend); $('#gt_close').onclick = () => gtSelect(null);
  } else if (t) {
    ed.innerHTML = `<div class="gtcard"><div class="gthd" style="--c:${FKC[t.type] || FKC.noise}"><span class="dot"></span><b class="mono">${esc(t.type)} #${t.tid}</b><span class="what">${rDet()} track, no label</span>` +
      `<span class="len mono">frames ${t.gbeg} → ${t.gend} · ${t.gend - t.gbeg + 1}</span><button class="btn x" id="gt_close" title="Unselect (q)">${X}</button></div>` +
      `<div class="gtsec note">${rDet()} detected this ${esc(t.type)}; the ground truth has no label for it.</div></div>`;
    $('#gt_close').onclick = () => { GT.trk = null; gtBar(); };
  } else ed.innerHTML = '<div class="gtempty"><ui-icon name="crosshair"></ui-icon><span>Click a marker of the timeline, or an object in the image, to see what it is.</span></div>';
  $('#gt_hint').innerHTML = rFixedRO() || !D.note ? '' : `<span class="lvl warn">${esc(D.note.charAt(0).toUpperCase() + D.note.slice(1))}.</span>`;
  $('#r_img').style.cursor = '';
}
// square (the start of an object) or ring + tiny centre dot, in the colour of the object being placed (black outline: seen on any sky)
function aimCursor(col, square) {
  const shape = square ? 'rect x="5.5" y="5.5" width="22" height="22"' : 'circle cx="16.5" cy="16.5" r="11"';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="33" height="33" viewBox="0 0 33 33">` +
    `<${shape} fill="none" stroke="#000" stroke-opacity="0.75" stroke-width="3.4"/>` +
    `<${shape} fill="none" stroke="${col}" stroke-width="1.6"/>` +
    `<circle cx="16.5" cy="16.5" r="1.5" fill="#000" fill-opacity="0.75"/><circle cx="16.5" cy="16.5" r="0.9" fill="${col}"/></svg>`;
  return 'data:image/svg+xml,' + encodeURIComponent(svg);
}
function gtTracksOf(e) { return gtPairs().e2t.get(gtEntries().find(x => gtSame(x, e))) || []; }
export async function gtToggleLink(t) {   // tie an FMDT track to the selected label, or take it away: what you decide always wins over the automatic pairing
  const e = GT.sel; if (!e || !t || rReadOnly()) return;
  const k = gtKey(t), mine = gtSame(gtOf(t), e), n = {...e, links: (e.links || []).filter(x => x !== k), unlinks: (e.unlinks || []).filter(x => x !== k)};
  let said;   // told once the label is saved
  if (mine) { n.unlinks.push(k); said = ['info', `${t.type} #${t.tid} is no longer part of ${gtName(e)}`]; }
  else {
    const o = gtOf(t);
    if (o) { notify('warn', `${t.type} #${t.tid} already belongs to ${gtName(o)}: unlink it there first`); return; }
    n.links.push(k);
    let grown = false;   // the object covers all its pieces: its window and its two points follow the first and the last one
    if (e.end_absent) ;   // (its last frame is not in the folder: its window is not known here, it is left as written)
    else if (t.gbeg < n.gbeg) { n.gbeg = t.gbeg; if (t.xbeg != null) { n.xbeg = t.xbeg; n.ybeg = t.ybeg; } grown = true; }
    if (!e.end_absent && t.gend > n.gend) { n.gend = t.gend; if (t.xend != null) { n.xend = t.xend; n.yend = t.yend; } grown = true; }
    said = ['ok', `${t.type} #${t.tid} is now part of ${gtName(e)}` + (grown ? ' (its time window was extended)' : '')];
  }
  if (await gtSave(n, e.gbeg)) notify(said[0], said[1], 4000);
}
export function gtArm(which) { if (rReadOnly()) return; GT.arm = GT.arm === which ? null : which; rPause(); gtBar(); }
  
export function rActions() {   // buttons of the player and of the ground truth that cannot work now
  const I = R.info, none = !R.src ? 'pick a source first' : !I || !rTotal() ? 'no frame recorded yet' : '';
  ['#r_back', '#r_play', '#r_fwd'].forEach(k => setDis(k, none));
  rMeteorNav();
  const ro = rReadOnly() && !rFixedRO() ? 'this night is read only (Machine > Disks and folders)' : '';   // (a published one: no such button)
  setDis('#gt_add', none || ro || (NET.down ? 'no answer from ' + NET.server : ''));
  setDis('#gt_undo', ro || (GT.data && GT.data.can_undo ? '' : 'nothing to undo'));
  setDis('#gt_redo', ro || (GT.redo.length ? '' : 'nothing to redo'));
  const pts = gtEntries().filter(e => e.xbeg != null && e.xend != null);
  setDis('#gt_export', !gtEntries().length ? 'no label yet' : !pts.length ? 'no label has its two points yet' : '');
  const lg = (c, on) => document.querySelectorAll('#r_legend .' + c).forEach(e => e.style.display = on ? '' : 'none');
  lg('lg-night', rRecorded()); lg('lg-live', !!(I && I.live));
  lg('lg-stars', $('#r_stars').checked);
  // the tracks of another run of FMDT on this night (Catalog: a run of the runner, info.run), not those of the night
  const lgn = $('#r_lgNight');
  if (lgn) lgn.textContent = I && I.run ? `meteor detected by FMDT in the run ${I.run.id}` : `meteor detected by ${rDet()} during the night`;
  const lgt = $('#r_tracksName');
  if (lgt) lgt.textContent = `${rDet()} tracks`;
}
export async function rLoadSources(keep) {
  const S0 = await api('/api/replay/sources');
  if (S0.error) { if (!S0.offline) notify('error', 'Sources not listed: ' + S0.error); return; }
  R.sources = S0;
  const S = R.sources, opts = [];
  const nightTxt = rNightTxt;
  S.nights.filter(n => n.running).forEach(n => opts.push({grp: 'Current night (running now)', v: 'night:' + n.folder, t: `● ${n.simulated ? 'SIMULATED night' : 'Night'} ${nightTxt(n)}`}));   // a camera each
  S.nights.filter(n => !n.running && !n.simulated).forEach(n => opts.push({grp: 'Recorded nights', v: 'night:' + n.folder, t: 'Night ' + nightTxt(n)}));
  S.nights.filter(n => !n.running && n.simulated).forEach(n => opts.push({grp: 'Simulated nights (demo camera, emulator)', v: 'night:' + n.folder, t: 'Simulated night ' + nightTxt(n)}));
  opts.push({grp: 'Camera', v: 'preview', t: S.running ? '◉ Camera preview (live view of a camera that does not record)' : '◉ Camera preview (live view of the camera, no night running)'});
  const sel = $('#r_src'), grps = [...new Set(opts.map(o => o.grp))];
  sel.innerHTML = opts.length ? grps.map(g => `<optgroup label="${esc(g)}">` + opts.filter(o => o.grp === g).map(o => `<option value="${esc(o.v)}">${esc(o.t)}</option>`).join('') + '</optgroup>').join('') : '<option value="">(nothing recorded yet)</option>';
  const prevOn = ST && ST.preview && ST.preview.running;
  const shown = ST && ST.night && ST.night.running && ST.night.out, live = S.nights.find(n => n.running && n.folder === shown);   // the camera of Monitor
  const pick = keep && opts.find(o => o.v === keep) ? keep : (S.running ? 'night:' + (live ? live.folder : S.running) : (prevOn ? 'preview' : (opts[0] || {}).v));
  // the night shown, finished when it was opened, runs again (a night started in the same folder): opened again, live
  const again = R.src && R.src.kind === 'night' && R.info && !R.info.live && S.nights.some(n => n.running && n.folder === R.src.folder);
  if (pick) { sel.value = pick; if (!R.src || rSrcValue() !== pick || again) await rSelect(pick); }
}
// what the Source list says of a night (everything the old "Source:" bar said, + the disk holding it)
export function rNightTxt(n, total) {
  const fr = total != null ? total : n.frames;
  return `${n.name}` + (n.disk ? ` · on ${n.disk}` : '') + ` · ${utcStr(n.start).slice(0, 16)} → ${utcStr(n.end).slice(11, 16)}` +
    (total != null ? ` (${fmtDur(rDurOf(0, total - 1))})` : n.hours != null ? ` (${fmtDur(n.hours * 3600)})` : '') + (n.w ? ` · ${n.w}x${n.h} ${!n.encoded ? n.fmt : n.encoded >= n.segments - (n.removed || 0) ? n.encoded_as || 'video' : n.fmt + ' + ' + (n.encoded_as || 'video')}` : '') + (fr != null ? ` · ${fr} frames` : '') +
    ` · ${n.gb} GB` + (n.ratio ? ` (compressed ÷${n.ratio})` : '') + (n.clips ? ` · ${n.clips} clips of FMDT` : '') + (n.labels ? ` · ${n.labels} label${n.labels === 1 ? '' : 's'}` : '');
}
export function rSrcValue() { return R.src ? (R.src.kind === 'night' ? 'night:' + R.src.folder : R.src.kind === 'catalog' ? rSrcKey() : R.src.kind) : ''; }
export async function rSelect(v) {
  return rOpen(v === 'preview' ? {kind: 'preview'} : {kind: 'night', folder: v.slice(6)});
}
export async function rOpen(src) {   // show this source (see R.src in source.js): the choice of the Source list, or a page that names one
  rPause();
  for (const w of ['info', 'gt']) rWait(w, src.kind !== 'preview');
  R.src = src;
  marksClear(); R.info = null; R.img = null; R.meta = null; R.gone = null; R.shownG = null;   // (gone, shownG: what overlays.js showed last)
  R.era = (R.era || 0) + 1;   // (an answer on its way for the source of before is not taken for this one)
  rForget();   // (the frames kept are of the time before: a night opened again would be shown none of them, and nothing asked)
  GT.data = null; GT.raw = ''; GT.gen = null; GT.sel = null; GT.trk = null; GT.arm = null; GT.undo = []; GT.redo = []; gtBar();   // another ground truth file
  up.srcChanged();
  const pv = R.src.kind === 'preview';
  document.querySelectorAll('#tab-replay .rnav').forEach(e => e.style.display = pv ? 'none' : '');
  $('#r_tl').style.display = pv ? 'none' : '';
  $('#tl_bar').classList.toggle('notl', pv);   // (a camera: no timeline; the line under the image stays)
  $('#r_legend').style.display = pv ? 'none' : 'flex';
  $('#r_pvgrp').style.display = pv ? '' : 'none'; $('#r_pvMin').style.display = pv ? '' : 'none'; $('#r_camW').style.display = pv ? '' : 'none';   // the preview in the playback bar
  $('#r_left').style.display = pv ? 'none' : ''; $('#r_right').style.display = pv ? '' : 'none';
  $('#ol_bar').style.display = pv ? 'none' : '';   // the list may be docked beside the preview
  rActions();
  if (pv) { up.previewInfo(); return; }
  await rLoadInfo(true);
}
const gtAuthor = () => (store('op_name') || '').trim().slice(0, 24) || undefined;   // open mode only: with roles, the server signs with the login name

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#gt_add').onclick = gtAdd;
  $('#gt_undo').onclick = gtUndo;
  $('#gt_redo').onclick = () => gtStep(true);
  $('#gt_export').onclick = () => {
    if (!R.src || !GT.data || up.gtExport()) return;
    const q = new URLSearchParams(gtQ());
    location.href = '/api/gt/export?' + q;
  };
  (() => {   // image: click = point of the armed end; drag a handle = move a point
    const c = $('#r_img'); let drag = null, moved = false, line = null, finger = false;
    c.addEventListener('pointerdown', ev => { finger = ev.pointerType === 'touch'; });   // (said before the press the browser makes of a tap)
    // one finger across the image: to the left the next meteor (as a page is turned), to the right the one before. Quick, long enough and
    // mostly sideways (up and down the page scrolls); not while a point of an object waits for its place
    // A tap that follows such a swipe at once starts the playback of the meteor it went to: a browser gives no press
    // for a touch that comes so soon after another (it waits to see a gesture of several), so the tap is read here, from the touch
    // itself, and the press of it, should the browser give one after all, is left alone (jumped, tapped: when, ms)
    const TAP_AFTER = 700, fsFree = () => !$('#r_imgBox').querySelector('.pop:not([hidden])');   // (no bubble of the image is open: the touch would close it)
    let swipe = null, jumped = -1e9, tapped = -1e9;
    c.addEventListener('touchstart', e => { swipe = e.touches.length === 1 ? {x: e.touches[0].clientX, y: e.touches[0].clientY, t: performance.now()} : null; }, {passive: true});
    c.addEventListener('touchcancel', () => { swipe = null; }, {passive: true});
    c.addEventListener('touchend', e => {
      const s = swipe; swipe = null; if (!s || e.touches.length || GT.arm) return;
      const t = e.changedTouches[0], dx = t.clientX - s.x, dy = t.clientY - s.y, now = performance.now();
      if (now - s.t < 500 && Math.hypot(dx, dy) < 12) {   // a tap
        if (now - jumped < TAP_AFTER && fsFree() && R.src && R.src.kind !== 'preview') { jumped = -1e9; tapped = now; if (!R.playing) $('#r_play').click(); }
        return;
      }
      if (now - s.t > 1000 || Math.abs(dx) < 50 || Math.abs(dx) < 2 * Math.abs(dy)) return;
      const b = $(dx < 0 ? '#r_nextm' : '#r_prevm'); if (b && !b.disabled) { b.click(); jumped = now; }
    }, {passive: true});
    // in pixels of the image (the canvas may hold more: a small image is drawn larger, draw.js); k: of the image per pixel of the screen
    const IW = () => R.meta ? R.meta.w : c.width, IH = () => R.meta ? R.meta.h : c.height;
    const at = ev => { const r = c.getBoundingClientRect(); return [(ev.clientX - r.left) / r.width * IW(), (ev.clientY - r.top) / r.height * IH(), IW() / r.width]; };
    c.addEventListener('mousedown', ev => {
      if (!R.meta || !R.info || R.src.kind === 'preview') return;
      if (finger && performance.now() - tapped < TAP_AFTER) return;   // (the press of the tap that started the playback just now)
      const [x, y, k] = at(ev);
      const e = rReadOnly() ? null : GT.sel;   // read only: a click selects, nothing is moved
      const near = (px, py) => px != null && Math.hypot(px - x, py - y) <= 14 * k;
      if (e && !GT.arm && (near(e.xend, e.yend) || near(e.xbeg, e.ybeg))) {
        drag = near(e.xend, e.yend) ? 'end' : 'beg'; moved = false; GT.hold = drag; rDrawImage();
        document.documentElement.classList.add('nocursor');   // the mouse pointer would hide what is aimed at
        // the point slides along the line of the object (its direction is kept), from the other point outwards;
        // Shift, or an object without its two points: free move (position only, as before)
        const o = drag === 'end' ? 'beg' : 'end', ox = e['x' + o], oy = e['y' + o], dx = e['x' + drag] - ox, dy = e['y' + drag] - oy, l = Math.hypot(dx, dy);
        line = !ev.shiftKey && ox != null && l >= 1 ? {ox, oy, ux: dx / l, uy: dy / l} : null;
        ev.preventDefault(); return;
      }
      if (GT.arm === 'link' && !rReadOnly()) {   // the track under the click joins (or leaves) the selected label
        const dd = o => o.xbeg == null ? Infinity : Math.min(Math.hypot(o.xbeg - x, o.ybeg - y), Math.hypot((o.xend ?? o.xbeg) - x, (o.yend ?? o.ybeg) - y), Math.hypot((o.xbeg + (o.xend ?? o.xbeg)) / 2 - x, (o.ybeg + (o.yend ?? o.ybeg)) / 2 - y));
        const t = [...rDetected(), ...rExpected()].filter(o => R.g >= o.gbeg - 10 && R.g <= o.gend + 10).map(o => [dd(o), o]).filter(c => c[0] <= 40 * k).sort((a, b) => a[0] - b[0])[0];
        if (t) gtToggleLink(t[1]); else notify('info', 'No FMDT track under the click at this frame', 3000);
        ev.preventDefault(); return;
      }
      if (!GT.arm) {   // click on an object of the image: select it (the way to tell apart objects seen at the same time)
        const seg = o => {   // distance from the click to the line of the object
          if (o.xbeg == null || o.xend == null) return o.xbeg != null ? Math.hypot(o.xbeg - x, o.ybeg - y) : Infinity;
          const dx = o.xend - o.xbeg, dy = o.yend - o.ybeg, l2 = dx * dx + dy * dy;
          const a = l2 ? Math.max(0, Math.min(1, ((x - o.xbeg) * dx + (y - o.ybeg) * dy) / l2)) : 0;
          return Math.hypot(o.xbeg + a * dx - x, o.ybeg + a * dy - y);
        };
        const vis = o => R.g >= o.gbeg - 10 && R.g <= o.gend + 10;
        const best = lst => lst.filter(vis).map(o => [seg(o), o]).filter(c => c[0] <= 18 * k).sort((a, b) => a[0] - b[0])[0];
        const le = OV.hide || !$('#r_ovgt').checked ? null : best(gtEntries()), lt = !OV.hide && $('#r_tracks').checked ? best([...rDetected(), ...rExpected()]) : null;
        if (le && (!lt || le[0] <= lt[0] || gtOf(lt[1]) === le[1])) gtSelect(le[1]);
        else if (lt) { gtSelectTrack(lt[1]); rDrawTimeline(); rDrawImage(); }
        // a finger on the image, on no object: play, or pause (in full screen the toolbar may be hidden)
        else if (finger && !$('#r_imgBox').querySelector('.pop:not([hidden])')) $('#r_play').click();   // (not the touch that closes a bubble)
        return;
      }
      if (e && GT.arm) {
        if (!gtHere()) return;
        const n = {...e}, a = GT.arm;
        if (a === 'start') { n.gbeg = R.g; n.xbeg = x; n.ybeg = y; if (n.gend < n.gbeg) n.gend = n.gbeg; }
        else { n.gend = R.g; n.xend = x; n.yend = y; if (n.gbeg > n.gend) n.gbeg = n.gend; }
        GT.arm = a === 'start' && e.xend == null ? 'end' : null;   // a new object: its end comes next
        const arm = GT.arm; gtSave(n, R.g).then(() => { GT.arm = arm; gtBar(); });
        ev.preventDefault();
      }
    });
    window.addEventListener('mousemove', ev => {
      if (!drag || !GT.sel) return;
      const [x, y] = at(ev), cl = (v, m) => Math.max(0, Math.min(m, v));
      moved = true;
      if (line) {   // projection of the mouse on the line, kept inside the image and on its side of the other point
        const {ox, oy, ux, uy} = line;
        const lim = (o, u, m) => u > 0 ? (m - o) / u : u < 0 ? -o / u : Infinity;   // where the line leaves the image
        const t = Math.max(1, Math.min((x - ox) * ux + (y - oy) * uy, lim(ox, ux, IW()), lim(oy, uy, IH())));
        const r1 = v => Math.round(v * 10) / 10;
        GT.sel['x' + drag] = r1(cl(ox + t * ux, IW())); GT.sel['y' + drag] = r1(cl(oy + t * uy, IH()));
      } else { GT.sel['x' + drag] = cl(x, IW()); GT.sel['y' + drag] = cl(y, IH()); }
      rDrawImage();
    });
    window.addEventListener('mouseup', () => {
      if (drag && GT.sel && moved) {
        const n = {...GT.sel};
        if (line && gtHere()) {   // slid along the line: the object starts (square) or ends (round) at the frame shown
          if (drag === 'beg') { n.gbeg = R.g; if (n.gend < n.gbeg) n.gend = n.gbeg; } else { n.gend = R.g; if (n.gbeg > n.gend) n.gbeg = n.gend; }
        }
        gtSave(n, R.g);
      }
      if (GT.hold) { GT.hold = null; rDrawImage(); }
      document.documentElement.classList.remove('nocursor');
      drag = null; line = null;
    });
  })();
}
