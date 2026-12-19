// A proposal: a file of labels made by somebody else (a visitor of MeteorLink Catalog, with "My labels"; a ground
// truth of another machine), compared with the ground truth of the night shown. The server says what the file adds
// and what it changes (/api/gt/proposal, which writes nothing: meteorlink/review/proposal.py). The operator looks at
// each object (drawn dashed on the timeline and in the image), then accepts or refuses it, or accepts them all.
// An accepted object goes through the usual save of the ground truth: signed by the operator, in the history,
// undoable. A proposal never removes a label, and never writes into the ground truth by itself.
import {$, api, ask, esc, notify, setDis} from './base/core.js';
import {GTC} from './base/theme.js';
import {gtEntries, gtName, gtSave, gtSelect, rSrcValue} from './replay/groundtruth.js';
import {rDrawImage, rDrawTimeline} from './replay/draw.js';
import {rPause, rSeek} from './replay/overlays.js';
import {R, rFps, rIsDemo, rReadOnly, rWhere} from './replay/source.js';

// key: the night it was compared with; done: row -> 'accepted' | 'refused' | 'gone'; at: the row looked at
const P = {key: '', name: '', data: null, done: new Map(), at: -1, all: false};
const WHAT = {class: 'class', note: 'note', gbeg: 'start', gend: 'end', xbeg: 'start point', ybeg: 'start point', xend: 'end point', yend: 'end point'};
const NO_NIGHT = 'a proposal is compared with the ground truth of a recorded night';

const open = i => P.data && P.data.rows[i] && P.data.rows[i].status !== 'same' && !P.done.has(i);   // still to decide
const pending = () => P.data ? P.data.rows.map((r, i) => i).filter(open) : [];

function close() { P.key = ''; P.name = ''; P.data = null; P.done = new Map(); P.at = -1; P.all = false; render(); redraw(); }
function redraw() { if (R.info) { rDrawTimeline(); if (R.img && R.meta) rDrawImage(); } }
function still() {   // the night it was compared with is still the one shown: never accept into another one
  if (P.data && P.key === rSrcValue() && !rReadOnly()) return true;
  notify('warn', 'Another source is shown: the proposal was closed, nothing was saved.'); close(); return false;
}

// hook of replay/ (up.srcChanged): another source shown, the proposal of the previous one goes away
export function srcChanged() {
  setDis('#gt_prop', R.src && R.src.kind === 'night' && !rReadOnly() ? '' : NO_NIGHT);
  if (P.data && P.key !== rSrcValue()) close();
}

async function load(file) {
  if (!R.src || R.src.kind !== 'night' || rIsDemo()) { notify('warn', 'Pick a recorded night first: ' + NO_NIGHT + ' (a demo night shows the labels of the demo videos).'); return; }
  if (file.size > 20e6) { notify('error', `${file.name}: too big for a file of labels (${(file.size / 1e6).toFixed(0)} MB)`); return; }
  let j;
  try { j = JSON.parse(await file.text()); } catch (e) { notify('error', `${file.name}: not a JSON file (${e.message})`); return; }
  const key = rSrcValue(), r = await api('/api/gt/proposal', {...rWhere(), file: j});
  if (key !== rSrcValue()) return;
  if (r.error) { notify('error', `${file.name}: ${r.error}`); return; }
  P.key = key; P.name = file.name; P.data = r; P.done = new Map(); P.at = -1; P.all = false;
  const c = r.count;
  notify(c.new + c.changed ? 'info' : 'ok', `${file.name}: ${c.new} new object${c.new === 1 ? '' : 's'}, ${c.changed} changed, ${c.same} already in the ground truth.`, 6000);
  render(); redraw();
}

function entryOf(row) {   // what is saved when the row is accepted (null: its label is gone meanwhile)
  const p = row.entry;
  if (row.status === 'new') return {...p, origin: {kind: 'proposal'}};
  const cur = gtEntries().find(x => x.id === row.id);
  if (!cur) return null;
  const e = {...cur, class: p.class, gbeg: p.gbeg, gend: p.gend};
  if (p.note) e.note = p.note;   // an empty note in the file is not a wish to remove the note of the label
  for (const k of ['xbeg', 'ybeg', 'xend', 'yend']) if (p[k] != null) e[k] = p[k];
  return e;
}
async function accept(i) {
  if (!still() || !open(i)) return false;
  const row = P.data.rows[i], e = entryOf(row);
  if (!e) { P.done.set(i, 'gone'); notify('warn', `${labelOf(row)}: its label was deleted meanwhile, nothing saved.`); render(); return false; }
  const id = await gtSave(e, e.gbeg);
  if (!id) return false;   // gtSave said why
  P.done.set(i, 'accepted'); render(); redraw();
  return true;
}
function refuse(i) { if (open(i)) { P.done.set(i, 'refused'); render(); redraw(); } }
async function acceptAll() {
  if (!still()) return;
  const L = pending(); if (!L.length) return;
  const night = (R.src.folder || '').split('/').filter(Boolean).pop() || 'this night';
  if (!await ask({title: 'Accept the proposal', yes: `Accept ${L.length}`,
    html: `<p>${L.length} object${L.length === 1 ? '' : 's'} of <b>${esc(P.name)}</b> go into the ground truth of <b>${esc(night)}</b>, signed with your name.</p><p>Each one is a change of the history: Undo takes them back one by one. No label is removed.</p>`})) return;
  P.all = true; render();
  let n = 0;
  try { for (const i of L) { if (!await accept(i)) break; n++; } } finally { P.all = false; render(); }
  notify(n === L.length ? 'ok' : 'warn', `${n} of ${L.length} object${L.length === 1 ? '' : 's'} accepted` + (n === L.length ? '.' : ': stopped at the first one not saved.'), 6000);
}
function go(i) {
  if (!P.data || !P.data.rows[i]) return;
  const row = P.data.rows[i], cur = row.id ? gtEntries().find(x => x.id === row.id) : null;
  P.at = i; rPause(); R.follow = false;
  if (cur) gtSelect(cur); else gtSelect(null);
  rSeek(row.entry.gbeg); render();
}

const fr = (a, b) => a === b ? String(a) : `${a} → ${b}`;
function labelOf(row) { const cur = row.id ? gtEntries().find(x => x.id === row.id) : null; return cur ? gtName(cur) : row.num ? 'G' + row.num : 'new object'; }
function change(row) {   // "class plane → meteor, start, end point"
  const w = row.was || {}, p = row.entry, seen = new Set(), out = [];
  for (const k of row.changes) {
    const t = WHAT[k]; if (seen.has(t)) continue; seen.add(t);
    out.push(k === 'class' ? `class ${esc(w.class)} → <b>${esc(p.class)}</b>` : k === 'gbeg' || k === 'gend' ? `${t} ${fr(w[k], p[k])}` : esc(t));
  }
  return out.join(', ');
}
function rowHtml(row, i) {
  const p = row.entry, st = P.done.get(i), n = p.gend - p.gbeg + 1, col = GTC[p.class] || GTC.other;
  const what = row.status === 'new' ? `<span class="pst new">new</span> <b>${esc(p.class)}</b>` : `<span class="pst chg">${esc(labelOf(row))}</span> ${change(row)}`;
  const acts = st ? `<span class="pdone ${st}">${st === 'accepted' ? 'accepted' : st === 'refused' ? 'refused' : 'label gone'}</span>`
    : `<button class="btn" data-pacc="${i}" data-op title="Save it into the ground truth (signed, undoable)"${P.all ? ' disabled' : ''}><ui-icon name="check" size="sm"></ui-icon>Accept</button>` +
      `<button class="btn" data-pref="${i}" title="Leave the ground truth as it is"${P.all ? ' disabled' : ''}><ui-icon name="x" size="sm"></ui-icon>Refuse</button>`;
  return `<div class="gtprow${i === P.at ? ' on' : ''}${st ? ' done' : ''}" style="--c:${col}"><span class="dot"></span>` +
    `<a href="#" class="mono pfr" data-pgo="${i}" title="Show this object (it is drawn dashed)">${p.gbeg}–${p.gend}</a>` +
    `<span class="pwhat">${what}${p.note && (row.status === 'new' || row.changes.includes('note')) ? ` <span class="muted">“${esc(p.note)}”</span>` : ''} <span class="muted mono">${n} fr · ${(n / rFps()).toFixed(2)} s</span></span>` +
    `<span class="acts">${acts}</span></div>`;
}
function render() {
  let box = $('#gt_prop_box');
  if (!P.data) { if (box) box.remove(); return; }
  if (!box) { box = document.createElement('div'); box.id = 'gt_prop_box'; $('#gt_bar .gt-body').prepend(box); }
  const D = P.data, c = D.count, A = D.about || {}, L = pending();
  const from = A.dataset ? `labels of a visitor of MeteorLink Catalog, ${esc(A.title || A.dataset)} / ${esc(A.session || '')}` : A.night ? `ground truth of ${esc(A.night)}` : 'a file of labels';
  const skip = Object.entries(D.skipped || {}).map(([k, v]) => `${v} ${esc(k)}`).join(', ');
  const rows = D.rows.map((r, i) => r.status === 'same' ? '' : rowHtml(r, i)).join('');
  box.innerHTML = `<div class="gtcard gtprop"><div class="gthd" style="--c:var(--accent)"><ui-icon name="upload" size="sm"></ui-icon><b>Proposal</b><span class="what mono" title="${esc(P.name)}">${esc(P.name)}</span>` +
      `<span class="len">${c.new} new · ${c.changed} changed · ${c.same} same</span><button class="btn x" id="gt_prop_x" title="Close the proposal (what was accepted stays in the ground truth)"><ui-icon name="x" size="sm"></ui-icon></button></div>` +
    `<div class="gtsec note">From ${from}${A.exported_utc ? ', exported ' + esc(A.exported_utc.replace('T', ' ').replace('Z', ' UTC')) : ''}.` +
      `${skip ? ` Left out: ${skip}.` : ''} A proposal never removes a label${D.missing.length ? `: ${D.missing.length} label${D.missing.length === 1 ? ' of the ground truth is' : 's of the ground truth are'} not in it` : ''}.</div>` +
    (rows ? `<div class="gtprows">${rows}</div>` : `<div class="gtsec note">Nothing to decide: every object of the file is already in the ground truth.</div>`) +
    `<div class="gtfoot">${L.length ? `<button class="btn primary" id="gt_prop_all" data-op${P.all ? ' disabled' : ''}><ui-icon name="check" size="sm"></ui-icon>Accept the ${L.length} left</button>` : '<span class="muted">all decided</span>'}</div></div>`;
  box.querySelectorAll('[data-pacc]').forEach(b => b.onclick = () => accept(+b.dataset.pacc));
  box.querySelectorAll('[data-pref]').forEach(b => b.onclick = () => refuse(+b.dataset.pref));
  box.querySelectorAll('[data-pgo]').forEach(a => a.onclick = ev => { ev.preventDefault(); go(+a.dataset.pgo); });
  $('#gt_prop_x').onclick = close;
  if ($('#gt_prop_all')) $('#gt_prop_all').onclick = acceptAll;
}

// ---- drawn over the timeline and the image (hooks up.timelineOver, up.imageOver) ----
export function propTimeline(x, X, h) {
  if (!P.data || P.key !== rSrcValue()) return;
  x.save(); x.setLineDash([3, 2]); x.lineWidth = 1.5;
  for (const i of pending()) {
    const p = P.data.rows[i].entry, x0 = X(p.gbeg), w = Math.max(3, X(p.gend + 1) - x0);
    x.strokeStyle = GTC[p.class] || GTC.other; x.globalAlpha = i === P.at ? 1 : 0.7;
    x.strokeRect(x0 + 0.5, 1.5, w - 1, h - 3);
  }
  x.restore();
}
export function propImage(x, c) {
  if (!P.data || P.key !== rSrcValue()) return;
  const k = c.width / Math.max(1, c.clientWidth), lw = Math.max(1.5, 2 * k);
  x.save(); x.setLineDash([6 * k, 4 * k]); x.lineWidth = lw; x.font = `${Math.round(12 * k)}px sans-serif`;
  for (const i of pending()) {
    const p = P.data.rows[i].entry;
    if (R.g < p.gbeg - 10 || R.g > p.gend + 10 || p.xbeg == null) continue;
    const col = GTC[p.class] || GTC.other, xe = p.xend ?? p.xbeg, ye = p.yend ?? p.ybeg;
    x.strokeStyle = col; x.fillStyle = col; x.globalAlpha = i === P.at ? 1 : 0.75;
    x.beginPath(); x.moveTo(p.xbeg, p.ybeg); x.lineTo(xe, ye); x.stroke();
    x.strokeRect(p.xbeg - 6 * k, p.ybeg - 6 * k, 12 * k, 12 * k);
    x.beginPath(); x.arc(xe, ye, 6 * k, 0, 2 * Math.PI); x.stroke();
    x.fillText('proposed ' + p.class, Math.max(p.xbeg, xe) + 10 * k, Math.min(p.ybeg, ye) - 6 * k);
  }
  x.restore();
}

export function init() {
  const pick = document.createElement('input');
  pick.type = 'file'; pick.accept = '.json,application/json'; pick.hidden = true; pick.id = 'gt_prop_file';
  const b = document.createElement('button');
  b.className = 'btn'; b.id = 'gt_prop'; b.dataset.op = '';
  b.title = 'Compare a file of labels with this ground truth (the labels of a visitor of MeteorLink Catalog, or a ground truth of another machine): see what it adds and changes, accept or refuse each object';
  b.innerHTML = '<ui-icon name="upload" size="sm"></ui-icon> Proposal…';
  $('#gt_export').after(b, pick);
  b.onclick = () => {
    if (b.disabled) return;
    if (rIsDemo()) { notify('warn', 'A demo night shows the labels of the demo videos: ' + NO_NIGHT + '.'); return; }
    pick.click();
  };
  pick.onchange = () => { const f = pick.files && pick.files[0]; pick.value = ''; if (f) load(f); };
  srcChanged();
}
