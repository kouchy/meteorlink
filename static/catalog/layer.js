// MeteorLink Catalog: the visitor's own labels of a session ("my labels"), kept in this browser (IndexedDB), never
// sent to the server. The viewer of MeteorLink Campaign edits them as it edits a ground truth: its requests of the
// ground truth (/api/gt, /api/gt/save, /delete, /undo, /redo) are answered here, in the same form as the server of
// MeteorLink Campaign answers them (meteorlink/recording/review.py), through the hook up.gtApi. The visitor exports them as
// a file, imports one back, starts from a copy of the published labels or from nothing.

const DB = 'meteorlink-catalog', STORE = 'layers', CLASSES = ['meteor', 'false positive', 'plane', 'satellite', 'star', 'other'];
const HISTORY = 200;   // changes kept for undo / redo, per session
let dbp = null;

function db() {
  if (!dbp) dbp = new Promise((ok, ko) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore(STORE);
    r.onsuccess = () => ok(r.result); r.onerror = () => ko(r.error || new Error('this browser keeps nothing (private window?)'));
  });
  return dbp;
}
async function io(mode, fn) {
  const d = await db();
  return new Promise((ok, ko) => {
    const t = d.transaction(STORE, mode), s = t.objectStore(STORE), r = fn(s);
    t.oncomplete = () => ok(r && r.result); t.onerror = () => ko(t.error); t.onabort = () => ko(t.error || new Error('not kept'));
  });
}
const key = (d, s) => d + '/' + s;
const read = (d, s) => io('readonly', st => st.get(key(d, s)));
const save = (d, s, L) => io('readwrite', st => st.put(L, key(d, s)));
const drop_ = (d, s) => io('readwrite', st => st.delete(key(d, s)));
export const empty = () => ({format: 'meteorlink-catalog-labels', version: 1, next_num: 1, entries: [], history: [], seq: 0, done: 0});

// ---- the answers, as the server gives them ----
const clamp = (v, lim) => v == null || v === '' || !isFinite(+v) ? null : Math.round(Math.max(0, Math.min(lim, +v)) * 10) / 10;
const newId = () => 'v' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);

// ctx: {d, s, total, w, h, utcOf(g)}
function list(L, ctx) {
  const done = L.history.slice(0, L.done);
  return {kind: 'night', entries: L.entries.map(e => ({...e, utc: ctx.utcOf(e.gbeg)})), absent: 0, file: 'kept in this browser only (IndexedDB): export them to keep them', backup: null, history: null,
          note: 'your own labels, kept in this browser only', classes: CLASSES, can_undo: done.length > 0, can_redo: L.done < L.history.length,
          shared: false, w: ctx.w, h: ctx.h, mine: true};
}
function check(e, ctx) {
  if (!CLASSES.includes(e.class)) return 'class must be one of: ' + CLASSES.join(', ');
  const num = v => (typeof v === 'number' || (typeof v === 'string' && v.trim() !== '')) ? +v : NaN;   // null, '' are not frame 0
  const gb = num(e.gbeg), ge = num(e.gend);
  if (!Number.isInteger(gb) || !Number.isInteger(ge)) return 'gbeg and gend (frames of the timeline) are required';
  if (!(gb >= 0 && gb <= ge && ge < ctx.total)) return `frames out of the timeline: ${gb}-${ge} (0-${ctx.total - 1})`;
  return '';
}
const LINK_RE = /^(n:\d{8}_\d{6}:\d{1,4}:\d{1,9}|v:[\w.-]{1,120}:\d{1,9})$/;
function record(e, ctx, old) {
  const r = {id: old ? old.id : newId(), num: old ? old.num : 0, class: e.class, note: String(e.note || '').slice(0, 500),
             gbeg: +e.gbeg, gend: +e.gend, xbeg: clamp(e.xbeg, ctx.w), ybeg: clamp(e.ybeg, ctx.h), xend: clamp(e.xend, ctx.w), yend: clamp(e.yend, ctx.h),
             origin: e.origin && typeof e.origin === 'object' ? {kind: String(e.origin.kind || 'manual').slice(0, 20), launch: e.origin.launch, run: e.origin.run, tid: e.origin.tid} : {kind: 'manual'},
             modified_utc: new Date().toISOString().slice(0, 19) + 'Z'};   // as the server writes it (ISO, UTC)
  for (const k of ['links', 'unlinks']) if (Array.isArray(e[k])) r[k] = e[k].filter(x => typeof x === 'string' && LINK_RE.test(x)).slice(0, 500);
  if (e.fmdt && typeof e.fmdt === 'object' && !Array.isArray(e.fmdt)) {   // the settings of the detection it came from: numbers only
    const f = Object.entries(e.fmdt).filter(([k, v]) => /^[a-z_]{1,20}$/.test(k) && Number.isFinite(v)).slice(0, 12);
    if (f.length) r.fmdt = Object.fromEntries(f);
  }
  return r;
}
function did(L, action, before, after) {   // a change: what comes after the step undone is forgotten
  L.history = L.history.slice(0, L.done);
  L.seq += 1;
  L.history.push({seq: L.seq, action, before, after});
  if (L.history.length > HISTORY) L.history.shift();
  L.done = L.history.length;
}
function put(L, e) { const i = L.entries.findIndex(x => x.id === e.id); if (i < 0) L.entries.push(e); else L.entries[i] = e; }
function drop(L, id) { L.entries = L.entries.filter(x => x.id !== id); }

// One change at a time: two requests sent together (a note typed, then a class clicked) would both read the same labels
// and the first change would be lost. Each waits for the one before, as the server does with its lock.
let queue = Promise.resolve();
const inTurn = f => (queue = queue.then(f, f));

// One request of the viewer: path and body as it sends them to the server. Returns the answer of the server.
export function answer(path, body, ctx) { return inTurn(() => answerNow(path, body, ctx)); }
export const load = (d, s) => inTurn(() => read(d, s));     // after the changes sent before (an export sees them all)
export const remove = (d, s) => inTurn(() => drop_(d, s));
async function answerNow(path, body, ctx) {
  const L = (await read(ctx.d, ctx.s)) || empty();
  const p = path.split('?')[0];
  if (p === '/api/gt') return list(L, ctx);
  if (p === '/api/gt/save') {
    const e = body.entry || {}, err = check(e, ctx);
    if (err) return {error: err};
    const old = e.id ? L.entries.find(x => x.id === e.id) : null;
    const r = record(e, ctx, old);
    if (!old) { r.num = L.next_num; L.next_num += 1; }
    put(L, r); did(L, old ? 'update' : 'add', old || null, r);
    await save(ctx.d, ctx.s, L);
    return {ok: true, id: r.id, seq: L.seq, gt: list(L, ctx)};
  }
  if (p === '/api/gt/delete') {
    const old = L.entries.find(x => x.id === body.id);
    if (!old) return {error: 'no label ' + body.id};
    drop(L, old.id); did(L, 'delete', old, null);
    await save(ctx.d, ctx.s, L);
    return {ok: true, seq: L.seq, gt: list(L, ctx)};
  }
  if (p === '/api/gt/undo' || p === '/api/gt/redo') {
    const redo = p.endsWith('redo'), h = redo ? L.history[L.done] : L.history[L.done - 1];
    if (!h) return {error: redo ? 'nothing to redo' : 'nothing to undo'};
    if (body.seq != null && body.seq !== h.seq) return {error: 'the labels changed since: this step is not the next one'};
    const now = redo ? h.after : h.before;
    if (now) put(L, now); else drop(L, (h.before || h.after).id);
    L.done += redo ? 1 : -1;
    await save(ctx.d, ctx.s, L);
    return {ok: true, [redo ? 'redone' : 'undone']: h.action, seq: h.seq, id: now ? now.id : null, gt: list(L, ctx)};
  }
  return {error: 'not available for your own labels'};
}

// ---- a file of them: to keep, to send, to import back ----
// The frames of a session count from its first frame; utc says the same frame without the index of this site.
export function toFile(L, ctx, about) {
  return {format: 'meteorlink-catalog-labels', version: 1, dataset: ctx.d, session: ctx.s, url: about.url, title: about.title,
          exported_utc: new Date().toISOString().slice(0, 19) + 'Z', classes: CLASSES,
          note: 'labels made by a visitor of MeteorLink Catalog, not the published ground truth. gbeg and gend: frames of the session (0 = its first frame); utc_beg and utc_end: their times',
          entries: L.entries.map(e => ({...e, utc_beg: ctx.utcOf(e.gbeg), utc_end: ctx.utcOf(e.gend)}))};
}

// A file exported here (of this session), or a ground truth of MeteorLink (its entries with gbeg/gend), back into labels.
export function fromFile(j, ctx) {
  if (!j || typeof j !== 'object' || !Array.isArray(j.entries)) throw new Error('not a file of labels: no "entries"');
  if (j.format === 'meteorlink-catalog-labels' && (j.dataset !== ctx.d || j.session !== ctx.s))
    throw new Error(`these labels are of ${j.dataset} / ${j.session}, not of this session`);
  if (j.entries.length > 5000) throw new Error('too many labels in this file');
  const L = empty();
  for (const e of j.entries) {
    if (!e || typeof e !== 'object' || check(e, ctx)) continue;   // what does not fit this session is left out
    const r = record(e, ctx, null);
    r.num = L.next_num++; L.entries.push(r);
  }
  return L;
}

export function replace(ctx, L) {   // a new set of labels (a copy, an import, nothing): their history starts again
  return inTurn(() => save(ctx.d, ctx.s, L));
}
