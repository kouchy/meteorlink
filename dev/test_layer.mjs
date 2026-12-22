// Tests of static/catalog/layer.js, the visitor's own labels of MeteorLink Catalog: its answers must be those the
// viewer of MeteorLink Campaign expects from the server (meteorlink/recording/review.py: gt_list, gt_save, gt_delete,
// gt_undo, gt_redo). Run: node dev/test_layer.mjs (a small IndexedDB in memory stands for the browser's).

// ---- a small IndexedDB: one database, one store, get / put / delete, transactions that complete at once ----
const DATA = new Map();
globalThis.indexedDB = {
  open() {
    const req = {};
    setTimeout(() => {
      req.result = {
        createObjectStore() {},
        transaction() {
          const t = {};
          const store = {
            get(k) { const r = {}; setTimeout(() => { r.result = DATA.has(k) ? structuredClone(DATA.get(k)) : undefined; setTimeout(() => t.oncomplete && t.oncomplete()); }); return r; },
            put(v, k) { DATA.set(k, structuredClone(v)); setTimeout(() => t.oncomplete && t.oncomplete()); return {}; },
            delete(k) { DATA.delete(k); setTimeout(() => t.oncomplete && t.oncomplete()); return {}; },
          };
          t.objectStore = () => store;
          return t;
        },
      };
      if (req.onupgradeneeded) req.onupgradeneeded();
      req.onsuccess();
    });
    return req;
  },
};

const L = await import('../static/catalog/layer.js');
let ok = 0, bad = 0;
const check = (what, cond, detail = '') => { cond ? ok++ : bad++; console.log(`  ${cond ? 'ok  ' : 'FAIL'}  ${what}${cond ? '' : '   ' + JSON.stringify(detail).slice(0, 300)}`); };
const ctx = {d: 'cam-a', s: '12', total: 100, w: 640, h: 480, utcOf: g => 1000 + g / 25};

console.log('answers of the ground truth, as the server gives them');
let r = await L.answer('/api/gt?d=cam-a&s=12', {}, ctx);
check('an empty layer: no label, nothing to undo', r.entries.length === 0 && !r.can_undo && !r.can_redo && r.classes.includes('meteor') && r.w === 640, r);
r = await L.answer('/api/gt/save', {entry: {class: 'meteor', gbeg: 10, gend: 20, xbeg: 5, ybeg: 6, xend: 9999, yend: -3, origin: {kind: 'manual'}}}, ctx);
const id1 = r.id;
check('save: a new label, numbered 1, its points kept inside the image', r.ok && r.gt.entries.length === 1 && r.gt.entries[0].num === 1
  && r.gt.entries[0].xend === 640 && r.gt.entries[0].yend === 0 && r.seq === 1 && r.gt.can_undo, r);
check('save: its time, from the frame', r.gt.entries[0].utc === 1000 + 10 / 25, r.gt.entries[0]);
r = await L.answer('/api/gt/save', {entry: {class: 'plane', gbeg: 30, gend: 40}}, ctx);
check('save: a second label, numbered 2', r.gt.entries.length === 2 && r.gt.entries.find(e => e.id === r.id).num === 2);
r = await L.answer('/api/gt/save', {entry: {id: id1, class: 'false positive', gbeg: 11, gend: 20}}, ctx);
check('save with an id: the label changed, its number kept', r.id === id1 && r.gt.entries.find(e => e.id === id1).class === 'false positive'
  && r.gt.entries.find(e => e.id === id1).num === 1 && r.gt.entries.length === 2, r);
for (const [what, e] of [['a class that does not exist', {class: 'ufo', gbeg: 1, gend: 2}], ['frames past the end', {class: 'meteor', gbeg: 1, gend: 100}],
                         ['the end before the start', {class: 'meteor', gbeg: 5, gend: 2}], ['no frames', {class: 'meteor'}], ['frames that are not numbers', {class: 'meteor', gbeg: 'a', gend: 'b'}]])
  check('save refused: ' + what, !!(await L.answer('/api/gt/save', {entry: e}, ctx)).error);
r = await L.answer('/api/gt/delete', {id: id1}, ctx);
check('delete: the label is gone', r.ok && r.gt.entries.length === 1 && !r.gt.entries.some(e => e.id === id1), r);
check('delete: an unknown label is refused', !!(await L.answer('/api/gt/delete', {id: 'nope'}, ctx)).error);

console.log('undo and redo, step by step');
r = await L.answer('/api/gt/undo', {seq: 4}, ctx);
check('undo of the delete: the label is back, as it was', r.ok && r.undone === 'delete' && r.id === id1 && r.gt.entries.find(e => e.id === id1).class === 'false positive', r);
check('undo with a step that is not the next one is refused', !!(await L.answer('/api/gt/undo', {seq: 4}, ctx)).error);
r = await L.answer('/api/gt/undo', {seq: 3}, ctx);
check('undo of a change: the label as before', r.undone === 'update' && r.gt.entries.find(e => e.id === id1).class === 'meteor' && r.gt.can_redo, r);
r = await L.answer('/api/gt/redo', {seq: 3}, ctx);
check('redo: the change again', r.redone === 'update' && r.gt.entries.find(e => e.id === id1).class === 'false positive', r);
r = await L.answer('/api/gt/undo', {}, ctx);
r = await L.answer('/api/gt/undo', {}, ctx);
r = await L.answer('/api/gt/undo', {}, ctx);
check('undo of the two additions: nothing left', r.undone === 'add' && r.gt.entries.length === 0 && !r.gt.can_undo && r.gt.can_redo, r);
check('nothing more to undo', !!(await L.answer('/api/gt/undo', {}, ctx)).error);
r = await L.answer('/api/gt/redo', {}, ctx);
check('redo after undoing everything: the first label again', r.redone === 'add' && r.gt.entries.length === 1);
r = await L.answer('/api/gt/save', {entry: {class: 'star', gbeg: 50, gend: 51}}, ctx);
check('a change after an undo: what was undone cannot be redone any more', !r.gt.can_redo && !!(await L.answer('/api/gt/redo', {}, ctx)).error);
check('an unknown request is refused', !!(await L.answer('/api/gt/export', {}, ctx)).error);
const other = await L.answer('/api/gt', {}, {...ctx, s: '13'});
check('another session has its own labels', other.entries.length === 0);

console.log('the file of the labels');
const file = L.toFile(await L.load('cam-a', '12'), ctx, {url: 'http://site/d/cam-a/12', title: 'Camera A'});
check('export: format, dataset, session, the labels with their times', file.format === 'meteorlink-catalog-labels' && file.dataset === 'cam-a'
  && file.session === '12' && file.entries.length === 2 && file.entries.every(e => e.utc_beg === 1000 + e.gbeg / 25), file);
const back = L.fromFile(JSON.parse(JSON.stringify(file)), ctx);
check('import of an export: the same labels, numbered again', back.entries.length === 2 && back.entries.map(e => e.num).join() === '1,2'
  && back.entries.map(e => e.class).sort().join() === file.entries.map(e => e.class).sort().join());
let err = '';
try { L.fromFile({...file, session: '13'}, ctx); } catch (e) { err = e.message; }
check('import of the labels of another session is refused', err.includes('not of this session'), err);
err = '';
try { L.fromFile({entries: 'x'}, ctx); } catch (e) { err = e.message; }
check('import of a file without labels is refused', err.includes('no "entries"'), err);
const evil = JSON.parse('{"entries": [{"class": "meteor", "gbeg": 1, "gend": 2, "__proto__": {"polluted": 1}, "note": "<img src=x onerror=alert(1)>", "origin": {"kind": "<b>x</b>", "night": "/etc/passwd"}, "links": ["n:20261213_200000:1:2", "../x"]}]}');
const got = L.fromFile(evil, ctx).entries[0];
check('import: only the known fields are kept (no prototype, no other key of origin, links checked)', ({}).polluted === undefined && got.polluted === undefined
  && !('night' in got.origin) && got.links.length === 1 && got.note === '<img src=x onerror=alert(1)>', got);
check('import: what does not fit the session is left out', L.fromFile({entries: [{class: 'meteor', gbeg: 0, gend: 500}, {class: 'x', gbeg: 1, gend: 2}, {class: 'plane', gbeg: 1, gend: 2}]}, ctx).entries.length === 1);
err = '';
try { L.fromFile({entries: Array(5001).fill({class: 'meteor', gbeg: 1, gend: 2})}, ctx); } catch (e) { err = e.message; }
check('import: too many labels refused', err.includes('too many'), err);

console.log('changes sent together');
const c2 = {...ctx, s: '20'};
const [p1, p2] = await Promise.all([L.answer('/api/gt/save', {entry: {class: 'meteor', gbeg: 1, gend: 2}}, c2), L.answer('/api/gt/save', {entry: {class: 'plane', gbeg: 3, gend: 4}}, c2)]);
check('two saves sent together: both kept, numbered 1 and 2, two steps', p2.gt.entries.length === 2 && p1.seq === 1 && p2.seq === 2
  && p2.gt.entries.map(e => e.num).sort().join() === '1,2', [p1.seq, p2.seq, p2.gt.entries.length]);
check('the time of a change is written as the server writes it', /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(p2.gt.entries[0].modified_utc), p2.gt.entries[0].modified_utc);
check('import: an empty entry is left out, the others kept', L.fromFile({entries: [null, 3, {class: 'meteor', gbeg: 1, gend: 2, fmdt: {knn_d: 10, x: 'a'}}]}, ctx).entries.length === 1
  && JSON.stringify(L.fromFile({entries: [{class: 'meteor', gbeg: 1, gend: 2, fmdt: {knn_d: 10, x: 'a'}}]}, ctx).entries[0].fmdt) === '{"knn_d":10}');

console.log(`${ok + bad} checks, ${bad} failed`);
process.exit(bad ? 1 : 0);
