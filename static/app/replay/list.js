import {$, esc} from '../base/core.js';
import {std} from '../base/level.js';
import {FKC, GTC, RCATS, store} from '../base/theme.js';
import {
  GT, gtByTip, gtEntries, gtHas, gtName, gtOf, gtPairs, gtPick, gtSame, gtStats,
} from './groundtruth.js';
import {rLoadInfo} from './load.js';
import {rSeek} from './overlays.js';
import {R, rDet, rDurOf, rLeadOf, rRecorded, rUtcOf, utcStr} from './source.js';

function rCat(t, c) {
  const e = c === 'gt' ? t : gtOf(t);
  // no "missed" in the Catalog (draw.js): a meteor of the ground truth is a meteor there
  if (e) return e.class === 'meteor' ? (c === 'gt' && R.src.kind !== 'catalog' ? 'missed' : 'meteor') : e.class === 'false positive' ? 'fp' : ['plane', 'satellite', 'star'].includes(e.class) ? e.class : 'other';
  return t.type === 'meteor' ? 'unrev' : t.type === 'star' ? 'star' : 'noise';
}
function rFilt() { let f = null; try { f = JSON.parse(store('r_filt') || 'null'); } catch (e) {} return f && typeof f === 'object' ? f : {}; }
function gtTrackRate(e) {   // frames of a ground truth label covered by its FMDT tracks / frames of the label
  const T = gtPairs().e2t.get(e) || [], n = e.gend - e.gbeg + 1;
  const iv = T.map(t => [Math.max(t.gbeg, e.gbeg), Math.min(t.gend, e.gend)]).filter(([a, b]) => b >= a).sort((x, y) => x[0] - y[0]);
  let cov = 0, cur = null;
  iv.forEach(([a, b]) => { if (!cur || a > cur[1] + 1) { if (cur) cov += cur[1] - cur[0] + 1; cur = [a, b]; } else cur[1] = Math.max(cur[1], b); });
  if (cur) cov += cur[1] - cur[0] + 1;
  return {rate: n > 0 ? Math.min(1, cov / n) : 0, approx: T.some(t => t.approx), n: T.length};
}
// Standard (base/level.js): the stars and the noise are left out, and four columns are enough
const rShown = () => std() ? {...rFilt(), star: false, noise: false} : rFilt();
export function rWantOthers() { const F = rShown(); return $('#r_stars').checked || F.star !== false || F.noise !== false; }
function rAllTracks() {   // every FMDT track loaded, whatever "other objects" (that box is for the image and the timeline only)
  if (!R.info || !R.src || R.src.kind === 'preview') return [];
  return R.info.detected || [];
}
export function rList() {
  const DA = rAllTracks(), E = [];   // the list has its own filters (Show:), independent of "other objects"
  const TT = DA, G = gtEntries().filter(e => !gtHas(e, TT));   // labels that match no listed track
  const all = [...DA.map(t => ({t, c: 'det'})), ...G.map(t => ({t, c: 'gt'}))];
  all.forEach(r => r.k = rCat(r.t, r.c));
  const cnt = {}; all.forEach(r => cnt[r.k] = (cnt[r.k] || 0) + 1);
  const oth = !!(R.info && R.info.allLoaded), F = rShown(), on = k => F[k] !== false;
  // summary: precision / recall as in the ground truth panel, tracking rate of each labelled meteor detected by FMDT
  const S = gtStats(), M = gtEntries().filter(e => e.class === 'meteor');
  const TR = new Map(M.map(e => [e, gtTrackRate(e)])), det = M.filter(e => TR.get(e).n);
  const mean = det.length ? det.reduce((a, e) => a + TR.get(e).rate, 0) / det.length : null;
  const minr = det.length ? Math.min(...det.map(e => TR.get(e).rate)) : null;
  const pc = v => v == null ? '—' : Math.round(100 * v) + ' %';
  const lab = c => gtEntries().filter(e => e.class === c).length;
  $('#r_sum').innerHTML = `<div><b>Meteors</b> · ${rDet()} ${S.tp + S.fp + S.un + S.pieces} · <span style="color:var(--c-meteor)">✔ ${S.tp} true</span> · <span style="color:var(--c-false)">✖ ${S.fp} false positive${S.fp === 1 ? '' : 's'}</span> · ${S.un} not reviewed · ${S.missed} missed by ${rDet()}${S.pieces ? ` · ${S.pieces} extra piece${S.pieces > 1 ? 's' : ''}` : ''} · precision <b>${S.precision}</b> · recall <b>${S.recall}</b></div>` +
    `<div title="Tracking rate of a meteor = frames of its ground truth label covered by its FMDT track(s) / frames of the label. Mean over the ${det.length} labelled meteors FMDT detected (the missed ones are counted in the recall).">` +
    `<b>Tracking rate</b> · mean <b>${pc(mean)}</b>${det.length ? ` over ${det.length} meteor${det.length === 1 ? '' : 's'} · lowest ${pc(minr)}` : ''}</div>` +
    `<div><b>Other objects</b> · labels: ${lab('plane')} plane${lab('plane') === 1 ? '' : 's'} · ${lab('satellite')} satellite${lab('satellite') === 1 ? '' : 's'} · ${lab('star')} star${lab('star') === 1 ? '' : 's'} · ${lab('other')} other` +
    (oth ? ` · FMDT: ${cnt.star || 0} star${cnt.star === 1 ? '' : 's'} · ${cnt.noise || 0} noise` : ' · <span class="muted">tick stars / noise below to count them</span>') + '</div>';
  $('#r_filt').innerHTML = RCATS.filter(c => !std() || !['star', 'noise'].includes(c[0])).map(([k, l, col, tip]) =>
    `<label class="cb" title="${esc(tip)}"><input type="checkbox" data-f="${k}" ${on(k) ? 'checked' : ''}><span style="color:${col}">■</span> ${l} (${!oth && ['star', 'noise'].includes(k) ? (on(k) ? '…' : '?') : cnt[k] || 0})</label>`).join('') +
    '<span><a href="#" id="r_fAll" title="Every category">all</a> · <a href="#" id="r_fMet" title="Only the meteors (true, not reviewed, missed)">meteors only</a></span>';
  // stars / noise asked by the list but not loaded yet: load them (the image and the timeline still follow "other objects")
  const refresh = () => { if (rWantOthers() && R.info && !R.info.allLoaded && rRecorded()) rLoadInfo(false); else rList(); };
  $('#r_filt').querySelectorAll('[data-f]').forEach(cb => cb.onchange = () => { const f = rFilt(); f[cb.dataset.f] = cb.checked; store('r_filt', JSON.stringify(f)); refresh(); });
  $('#r_fAll').onclick = ev => { ev.preventDefault(); store('r_filt', '{}'); refresh(); };
  $('#r_fMet').onclick = ev => { ev.preventDefault(); const f = {}; RCATS.forEach(([k]) => f[k] = ['meteor', 'unrev', 'missed'].includes(k)); store('r_filt', JSON.stringify(f)); refresh(); };
  // a whole night has ~20 000 stars & noise: the table lists only the LIST_SN nearest to the image shown
  const shown = all.filter(r => on(r.k));
  const LIST_SN = 300, SN = shown.filter(r => r.k === 'star' || r.k === 'noise');
  const dist = t => R.g < t.gbeg ? t.gbeg - R.g : (R.g > t.gend ? R.g - t.gend : 0);
  const near = SN.length > LIST_SN ? new Set(SN.map(r => [dist(r.t), r]).sort((a, b) => a[0] - b[0]).slice(0, LIST_SN).map(x => x[1])) : null;
  const rows = (near ? shown.filter(r => !(r.k === 'star' || r.k === 'noise') || near.has(r)) : shown);
  const FC = FKC;
  const truth = (t, c) => { const e = c === 'gt' ? t : gtOf(t); return e ? `<span style="color:${GTC[e.class]}"><b class="mono">${gtName(e)}</b> ${esc(e.class)}${c === 'gt' ? (e.origin && e.origin.kind === 'manual' ? ' <span class="byhand" title="Added by hand"><ui-icon name="hand"></ui-icon></span>' : '') : ''}</span>` : '<span class="muted">not reviewed</span>'; };
  const track = (t, c) => { const e = c === 'gt' ? t : gtOf(t); if (!e || e.class !== 'meteor') return '';
    const r = TR.get(e) || gtTrackRate(e); return `<span title="frames of ${esc(gtName(e))} covered by FMDT (${r.n} track${r.n === 1 ? '' : 's'})">${r.approx ? '≈' : ''}${pc(r.rate)}</span>`; };
  const olSide = $('#ol_bar').classList.contains('side');   // at a side: a short note, the rest in its tooltip
  $('#r_listNote').title = olSide ? 'click a column header to sort (again: reverse order) · click a row to select it, then “↑ view” to see it' : '';
  $('#r_listNote').textContent = (GT.data && GT.data.absent ? `⚠ ${GT.data.absent} label${GT.data.absent === 1 ? '' : 's'} not shown: their frames are not in this folder (night being copied, or segments missing) · ` : '') +
    `${rows.length} of ${all.length} object${all.length === 1 ? '' : 's'} listed` + (near ? ` (the ${LIST_SN} stars / noise nearest to this image)` : '') + (olSide ? '' : ' · click a column header to sort (again: reverse order) · click a row to select it, then “↑ view” to see it');
  // columns: [key, header, tooltip, cell (HTML), sort value (number or string, null = empty: always last)]
  const gtE = (t, c) => c === 'gt' ? t : gtOf(t), cat = Object.fromEntries(RCATS.map(([k, , col]) => [k, col]));
  const dur = (t, c) => { const e = gtE(t, c) || t; return e.gend - e.gbeg + 1; };   // the label when there is one, else FMDT
  const durs = (t, c) => { const e = gtE(t, c) || t; return rDurOf(e.gbeg, e.gend); };
  const rate = (t, c) => { const e = gtE(t, c); return e && e.class === 'meteor' ? (TR.get(e) || gtTrackRate(e)).rate : null; };
  const num = v => v == null ? '' : String(v);
  // geometry: from the label when the object has one, else from the FMDT track (straight line first point -> last point)
  const geo = (t, c) => { const o = gtE(t, c) || t; return o.xbeg == null || o.xend == null ? null : o; };
  const len = (t, c) => { const o = geo(t, c); return o ? Math.hypot(o.xend - o.xbeg, o.yend - o.ybeg) : null; };
  const spd = (t, c) => { const l = len(t, c), n = dur(t, c) - 1; return l == null || n < 1 ? null : l / n; };
  // direction on the image: 0° = to the right, 90° = up, 180° = left, 270° = down (null: the object does not move)
  const dir = (t, c) => { const o = geo(t, c); if (!o || Math.hypot(o.xend - o.xbeg, o.yend - o.ybeg) < 0.5) return null;
    return (Math.atan2(o.ybeg - o.yend, o.xend - o.xbeg) * 180 / Math.PI + 360) % 360; };
  const ntrk = (t, c) => { const e = gtE(t, c); return e ? (gtPairs().e2t.get(e) || []).length : 1; };
  const xy = (x, y) => x == null || y == null ? '' : `${Math.round(x)}, ${Math.round(y)}`;
  const fx = (v, d) => v == null ? '' : v.toFixed(d);
  const old = ((((R.sources || {}).nights || []).find(n => R.src && n.folder === R.src.folder)) || {}).clips_dir || (R.src && R.src.folder) + '/fmdt/meteor_clips';   // the clips FMDT made, in the nights of before
  const COLS = [
    ['utc', 'UTC', 'time of the first frame of the object', (t, c) => { const u = rUtcOf(t.gbeg) ?? t.utc; return esc(u == null ? '' : utcStr(u).slice(11, 23)); }, t => t.gbeg, 'mono'],
    ['frame', 'where', 'first frame of the object on this timeline', t => `frame ${t.gbeg}${t.approx ? ' (≈)' : ''}`, t => t.gbeg, 'mono'],
    ['dur', 'frames', 'duration in number of frames: from the ground truth label when the object has one, else from the FMDT track', (t, c) => `<span title="${gtE(t, c) ? 'from the ground truth label' : 'from the FMDT track'}">${dur(t, c)}</span>`, dur, 'mono'],
    ['durs', 'duration', 'duration in seconds (number of frames / frames per second, plus the time of a hole in the recording inside it): from the ground truth label when the object has one, else from the FMDT track', (t, c) => durs(t, c).toFixed(2) + ' s', durs, 'mono'],
    ['track', 'track', '', (t, c) => c === 'gt' ? '' : (t.launch ? esc(t.launch) + ' run ' + (t.run || '') + ' ' : '') + '#' + t.tid, (t, c) => c === 'gt' ? null : `${t.launch || ''} ${String(t.run || 0).padStart(6, '0')} ${String(t.tid).padStart(8, '0')}`, 'mono'],
    ['fmdt', rDet(), `What ${rDet()} says the object is`, (t, c) => c === 'gt' ? '<span class="lvl warn">not detected</span>' : `<span style="color:${FC[t.type] || FKC.noise}">${esc(t.type)}</span>`, (t, c) => c === 'gt' ? null : t.type, ''],
    ['gt', 'GT', 'Ground truth: what the object really is', truth, (t, c) => { const e = gtE(t, c); return e ? e.class + ' ' + gtName(e) : null; }, ''],
    ['note', 'note', 'note of the ground truth label', (t, c) => { const e = gtE(t, c); return e && e.note ? `<span title="${esc(e.note)}">${esc(e.note.length > 40 ? e.note.slice(0, 39) + '…' : e.note)}</span>` : ''; }, (t, c) => { const e = gtE(t, c); return e && e.note ? e.note.toLowerCase() : null; }, ''],
    ['by', 'by', 'who made the ground truth label or changed it last: the name of the operator (empty: not signed)', (t, c) => { const e = gtE(t, c); return e && e.author ? `<span title="${esc(gtByTip(e))}">${esc(e.author)}</span>` : ''; }, (t, c) => { const e = gtE(t, c); return e && e.author ? e.author.toLowerCase() : null; }, ''],
    ['rate', 'tracking', 'tracking rate: frames of the label covered by FMDT', track, rate, 'mono'],
    ['ntrk', 'tracks', 'number of FMDT tracks of the object (a label can be covered by several tracks: a meteor cut in pieces; 0: not detected)', ntrk, ntrk, 'mono'],
    ['len', 'length', 'distance from the first to the last position, in pixels (label when there is one, else FMDT track)', (t, c) => fx(len(t, c), 0), len, 'mono'],
    ['speed', 'speed', 'length / (duration - 1), in pixels per frame', (t, c) => fx(spd(t, c), 1), spd, 'mono'],
    ['dir', 'direction', 'direction on the image, in degrees: 0 = to the right, 90 = up, 180 = to the left, 270 = down', (t, c) => { const a = dir(t, c); return a == null ? '' : '→↗↑↖←↙↓↘'[Math.round(a / 45) % 8] + ' ' + Math.round(a) + '°'; }, dir, 'mono'],
    ['start', 'start x, y', 'first position, in pixels (sorted by x)', (t, c) => { const o = geo(t, c) || gtE(t, c) || t; return xy(o.xbeg, o.ybeg); }, (t, c) => (geo(t, c) || gtE(t, c) || t).xbeg ?? null, 'mono'],
    ['end', 'end x, y', 'last position, in pixels (sorted by x)', (t, c) => { const o = geo(t, c) || gtE(t, c) || t; return xy(o.xend, o.yend); }, (t, c) => (geo(t, c) || gtE(t, c) || t).xend ?? null, 'mono'],
    ['smax', 'max S', 'largest surface of the FMDT track, in pixels (on the frame where the object is the biggest)', (t, c) => c === 'gt' ? '' : num(t.smax), (t, c) => c === 'gt' ? null : t.smax, 'mono'],
    ['smin', 'min S', 'smallest surface of the FMDT track, in pixels', (t, c) => c === 'gt' ? '' : num(t.smin), (t, c) => c === 'gt' ? null : t.smin, 'mono'],
    ...(all.some(r => r.c === 'det' && r.t.mag != null) ? [['mag', 'magnitude', 'largest magnitude computed by FMDT over the track', (t, c) => c === 'gt' ? '' : num(t.mag), (t, c) => c === 'gt' ? null : t.mag, 'mono']] : []),
    ...(R.src && R.src.kind === 'night' ? [['clip', 'clip', 'a video of the object, a second before and after', (t, c) => {   // made by the machine when it is opened (app/clip.js)
      const e = gtE(t, c), o = e || t; if (!e && t.type !== 'meteor') return '';
      const u = rUtcOf(o.gbeg), at = u == null ? '' : utcStr(u).slice(0, 19) + ' UTC · ';
      const box = [o.xbeg, o.ybeg, o.xend, o.yend], d = {f: R.src.folder, a: o.gbeg, b: o.gend, gen: R.info.gen, box: box.every(Number.isFinite) ? box : null,
        n: at + (e ? `${e.class} ${gtName(e)}` : `${t.type} #${t.tid}`), o: t.clip ? old + '/' + t.clip : null};
      return `<a href="#" class="cliplink" data-clip="${esc(JSON.stringify(d))}">▶ clip</a>`;
    }, (t, c) => gtE(t, c) || t.type === 'meteor' ? 1 : null, '']] : [])];
  // columns shown: one choice for the panel under the timeline (default: all), another one at a side (default: a few)
  const side = $('#ol_bar').classList.contains('side'), ck = side ? 'ol_cols_side' : 'ol_cols_below';
  let sel = null; try { sel = JSON.parse(store(ck) || 'null'); } catch (e) {}
  if (!Array.isArray(sel)) sel = side ? ['utc', 'dur', 'fmdt', 'gt'] : null;   // null: every column
  const VIS = COLS.filter(C => std() ? ['utc', 'durs', 'fmdt', 'gt', 'clip'].includes(C[0]) : !sel || sel.includes(C[0]));
  $('#ol_colsPop').innerHTML = `<b>Columns shown</b><span class="note">${side ? 'panel at a side of the preview' : 'panel under the timeline'}</span>` +
    COLS.map(C => `<label class="cb" title="${esc(C[2])}"><input type="checkbox" data-c="${C[0]}" ${!sel || sel.includes(C[0]) ? 'checked' : ''}> ${C[1]}</label>`).join('') +
    '<span><a href="#" data-set="all" title="Every column">all</a> · <a href="#" data-set="def" title="The default choice for this place">default</a></span>';
  $('#ol_colsPop').querySelectorAll('[data-c]').forEach(cb => cb.onchange = () => {
    store(ck, JSON.stringify([...$('#ol_colsPop').querySelectorAll('[data-c]')].filter(x => x.checked).map(x => x.dataset.c))); rList(); });
  $('#ol_colsPop').querySelectorAll('[data-set]').forEach(a => a.onclick = ev => { ev.preventDefault();
    store(ck, a.dataset.set === 'all' ? JSON.stringify(COLS.map(C => C[0])) : 'null'); rList(); });
  // sort: click a header (again: the other way round); empty cells always last; ties keep the time order
  let so = null; try { so = JSON.parse(store('r_sort') || 'null'); } catch (e) {}
  const sc = COLS.find(C => so && C[0] === so.k) || COLS[1], sd = so && so.d === -1 ? -1 : 1;
  const empty = v => v == null || v === '' || (typeof v === 'number' && isNaN(v));
  rows.forEach(r => r.v = sc[4](r.t, r.c));
  rows.sort((x, y) => empty(x.v) || empty(y.v) ? (empty(x.v) ? 1 : 0) - (empty(y.v) ? 1 : 0) || x.t.gbeg - y.t.gbeg
    : (typeof x.v === 'number' ? x.v - y.v : String(x.v).localeCompare(String(y.v))) * sd || x.t.gbeg - y.t.gbeg);
  $('#r_list').innerHTML = rows.length ? '<tr><th></th>' + VIS.map(C => `<th data-sort="${C[0]}" style="cursor:pointer;white-space:nowrap" title="${esc((C[2] ? C[2] + ' · ' : '') + 'click to sort')}">${C[1]}${C === sc ? `<span class="sortmark on">${sd > 0 ? '▲' : '▼'}</span>` : '<span class="sortmark">⇅</span>'}</th>`).join('') + '<th></th></tr>' + rows.map(({t, c, k}, i) =>
    `<tr style="cursor:pointer" data-i="${i}"><td style="color:${cat[k] || FKC.noise}">■</td>` +
      VIS.map(C => `<td${C[5] ? ` class="${C[5]}"` : ''}>${C[3](t, c)}</td>`).join('') +
      `<td><button class="btn gotoviz" type="button" data-go="${i}" title="Go to the visualization: the timeline is placed on this object and the page scrolls up to the image">↑ view</button></td></tr>`
  ).join('') : `<tr><td class="muted">${all.length ? 'nothing to show with these filters' : 'nothing on this timeline yet'}</td></tr>`;
  document.querySelectorAll('#r_list th[data-sort]').forEach(th => th.onclick = () => {
    store('r_sort', JSON.stringify({k: th.dataset.sort, d: sc[0] === th.dataset.sort ? -sd : 1})); rList(); });
  R.rows = rows; R.listAt = null; rListSel();   // listAt: the row last clicked, until the list is built again
  // a click on a row: a few frames before the object starts (Draw says how many), by its ground truth label when it has one, else by FMDT
  const pick = ({t, c}) => { gtPick(t); rSeek(rLeadOf(gtE(t, c) || t)); };
  document.querySelectorAll('#r_list tr[data-i]').forEach(r => r.onclick = ev => {
    if (ev.target.closest('a')) return;
    const o = rows[+r.dataset.i], i = r.dataset.i, y0 = r.getBoundingClientRect().top; R.listAt = +i; pick(o);
    // on a phone the panels are one over the other: the card that opens in the ground truth pushes the list down, and
    // the row just touched leaves the finger. The page follows it (not for "↑ view", which goes up by itself).
    if (getComputedStyle($('#r_view')).position === 'sticky' && !ev.target.closest('.gotoviz')) {
      const now = document.querySelector(`#r_list tr[data-i="${i}"]`), dy = now ? now.getBoundingClientRect().top - y0 : 0;
      if (Math.abs(dy) > 1) window.scrollBy(0, dy);
    }
    if (ev.target.closest('.gotoviz')) {   // up to the image, under the sticky header
      // (on a phone the image stays in sight, static/ui/phone.css: up to the top of the tab then, where the timeline is)
      const v = $('#r_view'), to = getComputedStyle(v).position === 'sticky' ? $('#r_srcRow') : v;
      const y = to.getBoundingClientRect().top + window.scrollY - ($('header').offsetHeight || 0) - 6;
      window.scrollTo({top: Math.max(0, y), behavior: 'smooth'});
    }
  });
}
export function rListSel() {   // the selected object is highlighted in the list (a label, the detection it is paired with, or the detection being labelled)
  const rows = R.rows || [];
  document.querySelectorAll('#r_list tr[data-i]').forEach(r => { const o = rows[+r.dataset.i]; if (!o) return;
    const on = o.c === 'gt' ? gtSame(o.t, GT.sel) : (o.t === GT.trk || (GT.sel && gtSame(gtOf(o.t), GT.sel)));
    r.classList.toggle('selrow', !!on); });
  // list at a side, or given a height (it scrolls inside its panel): the selected object is brought into view, without moving the page
  const box = $('#r_listBox'), sel = document.querySelector('#r_list tr.selrow');
  const so = sel && rows[+sel.dataset.i], key = so ? [so.c, so.t.gbeg, so.t.tid ?? '', so.t.launch ?? '', so.t.run ?? ''].join(':') : '';
  const moved = key !== R.selKey; R.selKey = key;   // only when the selection changes: the list is redrawn every few seconds
  if (sel && moved && $('#ol_bar').matches('.side, .sized') && box.clientHeight) {
    const b = box.getBoundingClientRect(), r = sel.getBoundingClientRect(), head = 28;
    if (r.top < b.top + head) box.scrollTop -= b.top + head - r.top; else if (r.bottom > b.bottom) box.scrollTop += r.bottom - b.bottom;
  }
}
