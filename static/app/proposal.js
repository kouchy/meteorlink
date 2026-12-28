// A proposal: a file of labels made by somebody else (a visitor of MeteorLink Catalog, with "My labels"; a ground
// truth of another machine), compared with the ground truth of the night shown. The server says what the file adds
// and what it changes (/api/gt/proposal, which writes nothing: meteorlink/recording/proposal.py). The operator looks at
// each object (drawn dashed on the timeline and in the image), then accepts or refuses it, or accepts them all.
// An accepted object goes through the usual save of the ground truth: signed by the operator, in the history,
// undoable; only what the line says changes is changed. After each one the comparison is made again, so that an
// object never goes in twice. A proposal never removes a label, and never writes into the ground truth by itself.
import {$, api, ask, esc, notify, setDis} from './base/core.js';
import {GTC} from './base/theme.js';
import {gtEntries, gtName, gtReady, gtSave, gtSelect, rSrcValue} from './replay/groundtruth.js';
import {rDrawImage, rDrawTimeline} from './replay/draw.js';
import {rPause, rSeek} from './replay/overlays.js';
import {R, rDurOf, rReadOnly, rWhere} from './replay/source.js';

// key: the night it was compared with; file: the parsed file (compared again after each change); decided: object ->
// 'accepted' | 'refused' | 'gone'; saving: objects being saved; at: the object looked at; tok: changes at each load
// and close, so that an answer for a former proposal is dropped
const P = {key: '', name: '', file: null, data: null, decided: new Map(), saving: new Set(), at: '', all: false, tok: 0};
const WHAT = {class: 'class', note: 'note', gbeg: 'start', gend: 'end', xbeg: 'start point', ybeg: 'start point', xend: 'end point', yend: 'end point'};
const NO_NIGHT = 'a proposal is compared with the ground truth of a recorded night';
const READ_ONLY = 'this night is read only (Machine > Disks and folders): its labels are not changed';

// one object of the file: its place in the file, which stays when the frames of the night change their numbers (what
// was refused stays refused); what it says, for an answer that gives no place
const sig = row => row.index != null ? 'i' + row.index : JSON.stringify(['class', 'note', 'gbeg', 'gend', 'xbeg', 'ybeg', 'xend', 'yend'].map(k => row.entry[k]));
const open = row => row.status !== 'same' && !P.decided.has(sig(row)) && !P.saving.has(sig(row));   // still to decide
const shown = () => P.data ? P.data.rows.filter(r => r.status !== 'same' || P.decided.get(sig(r)) === 'accepted') : [];
const pending = () => P.data ? P.data.rows.filter(open) : [];
const rowOf = s => P.data && P.data.rows.find(r => sig(r) === s);

function close() { P.tok++; Object.assign(P, {key: '', name: '', file: null, data: null, decided: new Map(), saving: new Set(), at: '', all: false}); render(); redraw(); }
function redraw() { if (R.info) { rDrawTimeline(); if (R.img && R.meta) rDrawImage(); } }
function still() {   // the night it was compared with is still the one shown: never accept into another one
  if (P.data && P.key === rSrcValue() && !rReadOnly()) return true;
  notify('warn', (P.key === rSrcValue() ? 'This night is read only now' : 'Another source is shown') + ': the proposal was closed, nothing was saved.'); close(); return false;
}

// hook of replay/ (up.renumbered): the rows are numbered as the night was; compared again
export function renumbered() { if (P.data) refresh(); }
// hook of replay/ (up.srcChanged): another source shown, the proposal of the previous one goes away; the same night
// opened again (the page counts that as new numbers): compared again, without a word
export function srcChanged() {
  setDis('#gt_prop', !R.src || R.src.kind !== 'night' ? NO_NIGHT : rReadOnly() ? READ_ONLY : '');
  if (P.data && (P.key !== rSrcValue() || rReadOnly())) close();
  else if (P.data && P.era !== (R.era || 0)) refresh();
}

async function load(file) {
  if (!R.src || R.src.kind !== 'night') { notify('warn', 'Pick a recorded night first: ' + NO_NIGHT + '.'); return; }
  if (file.size > 20e6) { notify('error', `${file.name}: too big for a file of labels (${(file.size / 1e6).toFixed(0)} MB)`); return; }
  const tok = ++P.tok, key = rSrcValue();
  let j;
  try { j = JSON.parse(await file.text()); } catch (e) { if (tok === P.tok) notify('error', `${file.name}: not a JSON file (${e.message})`); return; }
  const era = R.era || 0, r = await api('/api/gt/proposal', {...rWhere(), file: j});
  if (tok !== P.tok || key !== rSrcValue()) return;   // another file picked, or another night shown, meanwhile
  if (r.error) { notify('error', `${file.name}: ${r.error}`); return; }
  Object.assign(P, {key, name: file.name, file: j, data: r, era, decided: new Map(), saving: new Set(), at: '', all: false});
  // what the team of MeteorLink Catalog decided (row.decision): a refused object starts refused here; the accepted
  // ones are still to accept here, where the ground truth is written ("Accept the N left" takes them)
  for (const row of r.rows) if (row.status !== 'same' && row.decision === 'refused') P.decided.set(sig(row), 'refused');
  const c = r.count;
  notify(c.new + c.changed ? 'info' : 'ok', `${file.name}: ${c.new} new object${c.new === 1 ? '' : 's'}, ${c.changed} changed, ${c.same} already in the ground truth.`, 6000);
  render(); redraw();
}
// Compare again with the ground truth as it is now (after an accept, an undo, a change made elsewhere).
// An object accepted then undone is no longer "same": it is to decide again.
async function refresh() {
  if (!P.data) return false;
  const seq = P.rseq = (P.rseq || 0) + 1;   // two asked at once: the answer of the last one asked is the one taken
  const tok = P.tok, key = P.key, era = R.era || 0, r = await api('/api/gt/proposal', {...rWhere(), file: P.file});
  if (tok !== P.tok || key !== rSrcValue() || seq !== P.rseq) return false;
  if (r.error) { notify('error', `${P.name}: ${r.error}`); return false; }
  P.data = r; P.era = era;   // (the numbers of its rows are those of the state r.gen names)
  for (const row of r.rows) if (row.status !== 'same' && P.decided.get(sig(row)) === 'accepted') P.decided.delete(sig(row));
  for (const row of r.rows) if (row.status !== 'same' && row.decision === 'refused' && !P.decided.has(sig(row))) P.decided.set(sig(row), 'refused');   // (as when the file is loaded)
  render(); redraw();
  return true;
}

// The frames of the night changed their numbers since the file was compared: its rows name other frames now. It is
// compared again, and nothing is accepted from the rows of before.
function stale() {
  if (!P.data || P.era === (R.era || 0)) return false;
  notify('warn', `${P.name}: the frames of this night were numbered again, the file is compared again. Nothing was accepted: look at the rows and accept again.`);
  refresh();
  return true;
}
function entryOf(row) {   // what is saved when the row is accepted (null: its label is gone meanwhile)
  const p = row.entry;
  if (row.status === 'new') {   // a new object keeps the name of who proposed it (MeteorLink Catalog), in its note
    const by = P.data && P.data.about && P.data.about.proposed_by;
    const credit = by ? `(proposed by ${by})` : '', room = 500 - credit.length - 1;   // the note is cut, never the credit
    const note = by ? [Array.from(p.note || '').slice(0, Math.max(0, room)).join(''), credit].filter(Boolean).join(' ') : p.note;
    return {...p, note, origin: {kind: 'proposal'}};
  }
  const cur = gtEntries().find(x => x.id === row.id);
  if (!cur) return null;
  const e = {...cur};
  for (const k of row.changes) e[k] = p[k];   // only what the line says changes: a frame of rounding, a pixel, stay as they were
  if (e.gend < e.gbeg) { e.gbeg = p.gbeg; e.gend = p.gend; }
  return e;
}
async function accept(s) {
  if (!still()) return false;
  if (stale()) return false;
  if (!gtReady()) { notify('info', 'The labels of the night are being read again: accept in a moment.', 4000); return false; }
  const row = rowOf(s);
  if (!row || !open(row)) return false;
  const e = entryOf(row);
  if (!e) { P.decided.set(s, 'gone'); notify('warn', `${labelOf(row)}: its label was deleted meanwhile, nothing saved.`); render(); return false; }
  const tok = P.tok;
  P.saving.add(s); render();
  let id = null;
  try { id = await gtSave(e, e.gbeg, [P.data.gen]); } finally { P.saving.delete(s); }
  if (tok !== P.tok) return false;   // closed meanwhile
  if (id) P.decided.set(s, 'accepted');
  await refresh();
  return !!id;
}
function refuse(s) { const row = rowOf(s); if (row && open(row)) { P.decided.set(s, 'refused'); render(); redraw(); } }
async function acceptAll() {
  if (!still() || !await refresh()) return;
  const L = pending().map(sig); if (!L.length) return;
  const night = (R.src.folder || '').split('/').filter(Boolean).pop() || 'this night';
  if (!await ask({title: 'Accept the proposal', yes: `Accept ${L.length}`,
    html: `<p>${L.length} object${L.length === 1 ? '' : 's'} of <b>${esc(P.name)}</b> go into the ground truth of <b>${esc(night)}</b>, signed with your name.</p><p>Each one is a change of the history: Undo takes them back one by one. No label is removed.</p>`})) return;
  const tok = P.tok;
  P.all = true; render();
  let n = 0, stop = false;
  try {
    for (const s of L) {   // compared again after each one: an object already in (a twin, a change made elsewhere) is skipped
      if (tok !== P.tok) { stop = true; break; }
      const row = rowOf(s);
      if (!row || !open(row)) continue;
      if (!await accept(s)) { stop = true; break; }
      n++;
    }
  } finally { if (tok === P.tok) { P.all = false; render(); } }
  notify(stop ? 'warn' : 'ok', `${n} object${n === 1 ? '' : 's'} accepted` + (stop ? ': stopped at the first one not saved.' : '.'), 6000);
}
function go(s) {
  const row = rowOf(s); if (!row) return;
  const cur = row.id ? gtEntries().find(x => x.id === row.id) : null;
  P.at = s; rPause(); R.follow = false;
  gtSelect(cur || null);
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
  const s = sig(row), p = row.entry, st = P.saving.has(s) ? 'saving' : P.decided.get(s), n = p.gend - p.gbeg + 1, col = GTC[p.class] || GTC.other;
  const what = row.status === 'new' ? `<span class="pst new">new</span> <b>${esc(p.class)}</b>` : row.status === 'same' ? `<span class="pst">${esc(labelOf(row))}</span> <b>${esc(p.class)}</b>`
    : `<span class="pst chg">${esc(labelOf(row))}</span> ${change(row)}`;
  const acts = st ? `<span class="pdone ${st}">${st === 'gone' ? 'label gone' : st}</span>`
    : (row.decision === 'accepted' ? '<span class="muted" title="Accepted by the team of MeteorLink Catalog">catalog: accepted</span>' : '') +
      `<button class="btn" data-pacc="${i}" data-op title="Save it into the ground truth (signed, undoable)"${P.all ? ' disabled' : ''}><ui-icon name="check" size="sm"></ui-icon>Accept</button>` +
      `<button class="btn" data-pref="${i}" title="Leave the ground truth as it is"${P.all ? ' disabled' : ''}><ui-icon name="x" size="sm"></ui-icon>Refuse</button>`;
  return `<div class="gtprow${s === P.at ? ' on' : ''}${st ? ' done' : ''}" style="--c:${col}"><span class="dot"></span>` +
    `<a href="#" class="mono pfr" data-pgo="${i}" title="Show this object (it is drawn dashed)">${p.gbeg}–${p.gend}</a>` +
    `<span class="pwhat">${what}${p.note && (row.status === 'new' || row.changes.includes('note')) ? ` <span class="muted">“${esc(p.note)}”</span>` : ''} <span class="muted mono">${n} fr · ${rDurOf(p.gbeg, p.gend).toFixed(2)} s</span></span>` +
    `<span class="acts">${acts}</span></div>`;
}
function catalogSaid(D) {   // what the team of MeteorLink Catalog already decided, said once
  const a = D.rows.filter(r => r.decision === 'accepted').length, f = D.rows.filter(r => r.decision === 'refused').length;
  return a + f ? ` The team of the catalog accepted ${a} and refused ${f} of its objects: the refused ones are refused here.` : '';
}
function render() {
  let box = $('#gt_prop_box');
  if (!P.data) { if (box) box.remove(); return; }
  if (!box) { box = document.createElement('div'); box.id = 'gt_prop_box'; $('#gt_bar .gt-body').prepend(box); }
  const D = P.data, c = D.count, A = D.about || {}, L = pending(), S = shown();
  const from = A.dataset ? `labels of a visitor of MeteorLink Catalog, ${esc(A.title || A.dataset)} / ${esc(A.session || '')}` : A.night ? `ground truth of ${esc(A.night)}` : 'a file of labels';
  const skip = Object.entries(D.skipped || {}).map(([k, v]) => `${v} ${esc(k)}`).join(', ');
  const rows = S.map(r => rowHtml(r, D.rows.indexOf(r))).join('');
  box.innerHTML = `<div class="gtcard gtprop"><div class="gthd" style="--c:var(--accent)"><ui-icon name="upload" size="sm"></ui-icon><b>Proposal</b><span class="what mono" title="${esc(P.name)}">${esc(P.name)}</span>` +
      `<span class="len">${c.new} new · ${c.changed} changed · ${c.same} same</span>` +
      `<button class="btn x" id="gt_prop_again" title="Compare again with the ground truth as it is now (after an undo, or a change made elsewhere)"${P.all ? ' disabled' : ''}><ui-icon name="refresh-cw" size="sm"></ui-icon></button>` +
      `<button class="btn x" id="gt_prop_x" title="Close the proposal (what was accepted stays in the ground truth)"><ui-icon name="x" size="sm"></ui-icon></button></div>` +
    `<div class="gtsec note">From ${from}${A.proposed_by ? `, proposed by <b>${esc(A.proposed_by)}</b> (named in the note of each new object accepted)` : ''}${A.exported_utc ? ', exported ' + esc(A.exported_utc.replace('T', ' ').replace('Z', ' UTC')) : ''}.` +
      `${skip ? ` Left out: ${skip}.` : ''}${catalogSaid(D)} A proposal never removes a label${D.missing.length ? `: ${D.missing.length} label${D.missing.length === 1 ? ' of the ground truth is' : 's of the ground truth are'} not in it` : ''}.</div>` +
    (rows ? `<div class="gtprows">${rows}</div>` : `<div class="gtsec note">Nothing to decide: every object of the file is already in the ground truth.</div>`) +
    `<div class="gtfoot">${L.length ? `<button class="btn primary" id="gt_prop_all" data-op${P.all ? ' disabled' : ''}><ui-icon name="check" size="sm"></ui-icon>Accept the ${L.length} left</button>` : '<span class="muted">all decided</span>'}</div></div>`;
  const at = i => sig(D.rows[i]);
  box.querySelectorAll('[data-pacc]').forEach(b => b.onclick = () => accept(at(+b.dataset.pacc)));
  box.querySelectorAll('[data-pref]').forEach(b => b.onclick = () => refuse(at(+b.dataset.pref)));
  box.querySelectorAll('[data-pgo]').forEach(a => a.onclick = ev => { ev.preventDefault(); go(at(+a.dataset.pgo)); });
  $('#gt_prop_x').onclick = close;
  $('#gt_prop_again').onclick = () => { if (!P.all) refresh(); };
  if ($('#gt_prop_all')) $('#gt_prop_all').onclick = acceptAll;
}

// ---- drawn over the timeline and the image (hooks up.timelineOver, up.imageOver) ----
export function propTimeline(x, X, h) {
  if (!P.data || P.key !== rSrcValue()) return;
  x.save(); x.setLineDash([3, 2]); x.lineWidth = 1.5;
  for (const row of pending()) {
    const p = row.entry, x0 = X(p.gbeg), w = Math.max(3, X(p.gend + 1) - x0);
    x.strokeStyle = GTC[p.class] || GTC.other; x.globalAlpha = sig(row) === P.at ? 1 : 0.7;
    x.strokeRect(x0 + 0.5, 1.5, w - 1, h - 3);
  }
  x.restore();
}
export function propImage(x, c) {
  if (!P.data || P.key !== rSrcValue()) return;
  const k = c.width / Math.max(1, c.clientWidth), lw = Math.max(1.5, 2 * k);
  x.save(); x.setLineDash([6 * k, 4 * k]); x.lineWidth = lw; x.font = `${Math.round(12 * k)}px sans-serif`;
  for (const row of pending()) {
    const p = row.entry;
    if (R.g < p.gbeg - 10 || R.g > p.gend + 10 || p.xbeg == null) continue;
    const col = GTC[p.class] || GTC.other, xe = p.xend ?? p.xbeg, ye = p.yend ?? p.ybeg;
    x.strokeStyle = col; x.fillStyle = col; x.globalAlpha = sig(row) === P.at ? 1 : 0.75;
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
    pick.click();
  };
  pick.onchange = () => { const f = pick.files && pick.files[0]; pick.value = ''; if (f) load(f); };
  srcChanged();
}
