import {$, api, esc, notify, OV, placePop, setDis, sleep, ST} from '../base/core.js';
import {up} from '../base/hooks.js';
import {store} from '../base/theme.js';
import {rDrawImage, rDrawTimeline, rOthers, tlGeo} from './draw.js';
import {
  GT, gtAdd, gtArm, gtBar, gtDelete, gtEntries, gtHas, gtLabelTrack, gtLoad, gtOf, gtReviewNext, gtSame, gtSave,
  gtSelect, gtSelectTrack, gtSetFrame, gtStep, gtToggleLink, rActions, rLoadSources, rRows, rSelect, rSrcValue,
} from './groundtruth.js';
import {rLoadInfo} from './load.js';
import {keysHelp, ovHide, packSel, rFetch, rPause, rSeek} from './overlays.js';
import {R, rDetected, rExpected, rFps, rMeteors, rReadOnly, rRowsM, rTotal, tlList} from './source.js';

// frame by frame follows Speed too: x1 = 1 frame per step, x2 = 2, x10 = 10 (x0.25 / x0.5: 1); Shift = 25 steps
const rStep = sh => Math.max(1, Math.round(parseFloat($('#r_speed').value) || 1)) * (sh ? 25 : 1);
// a step never changes the zoom of the timeline (up / down arrows or the wheel do); it only slides the visible window,
// same width, when the playhead would leave it
function rStepTo(g) {
  const total = Math.max(1, rTotal()), span = R.v1 - R.v0;
  g = Math.max(0, Math.min(total - 1, g));
  if (g < R.v0 || g > R.v1) { R.v0 = Math.max(0, Math.min(total - span, g - span / 2)); R.v1 = R.v0 + span; }
  rSeek(g);
}
// zoom of the timeline by a factor f (< 1: in, > 1: out) keeping the frame g at the same place on the screen
function rZoom(g, f) {
  if (!R.info) return;
  const total = Math.max(1, rTotal()), s = Math.min(total, Math.max(50, (R.v1 - R.v0) * f));
  const v0 = Math.max(0, Math.min(total - s, g - (g - R.v0) * s / (R.v1 - R.v0)));
  R.v0 = v0; R.v1 = v0 + s; rDrawTimeline();
}
// keyboard zoom: around the playhead, brought to the middle first when it is outside the visible window
function rZoomKey(f) {
  if (R.g < R.v0 || R.g > R.v1) { const span = R.v1 - R.v0; R.v0 = R.g - span / 2; R.v1 = R.v0 + span; }
  rZoom(R.g, f);
}
// ⏮ ⏭: the meteors only (FMDT meteors + labelled meteors FMDT missed), no wrap-around: a button is greyed when there
// is no meteor before / after the current frame, and comes back by itself when a new one appears (running night)
function rMeteorStops() {
  // false positives hidden on the timeline (Draw): they are not stops either, ⏮ ⏭ / p n go from real object to real object
  const skip = $('#r_hidefp').checked ? t => (gtOf(t) || {}).class === 'false positive' : () => false;
  const T = [...rDetected(), ...rExpected()].filter(t => t.type === 'meteor' && !skip(t));
  return [...T, ...gtEntries().filter(e => e.class === 'meteor' && !gtHas(e, T))].sort((a, b) => a.gbeg - b.gbeg);
}
function rMeteorNext(dir) {
  const ms = rMeteorStops(), cur = R.g + 5;   // a jump lands 5 frames before the meteor
  // the selected object, while the timeline is still on it: its neighbour, whatever the frame shown (a click in the
  // list lands 5 frames before its LABEL, which can start before or after the FMDT track the stops are made of)
  // (one label can hold several FMDT tracks, all selected with it: the neighbour of the whole group)
  const on = m => m === GT.trk || m === GT.sel || (GT.sel && (gtSame(m, GT.sel) || gtSame(gtOf(m), GT.sel)));
  const G = ms.map((m, i) => on(m) ? i : -1).filter(i => i >= 0);
  if (G.length) {
    const all = G.flatMap(i => [ms[i], gtOf(ms[i]) || ms[i]]);
    if (R.g >= Math.min(...all.map(m => m.gbeg)) - 6 && R.g <= Math.max(...all.map(m => m.gend))) return ms[dir > 0 ? G[G.length - 1] + 1 : G[0] - 1];
  }
  return dir > 0 ? ms.find(m => m.gbeg > cur) : [...ms].reverse().find(m => m.gbeg < cur - 1);
}
export function rMeteorNav() {
  const none = !R.src ? 'pick a source first' : !R.info || !rTotal() ? 'no frame recorded yet' : '';
  setDis('#r_nextm', none || (rMeteorNext(1) ? '' : 'no meteor after this frame (yet)'));
  setDis('#r_prevm', none || (rMeteorNext(-1) ? '' : 'no meteor before this frame'));
}
// Where a jump to an object lands: 5 frames before it starts. The label of the ground truth says when it really
// starts (often earlier than the FMDT track): it wins over the detection when there is one.
function rLead(t) { const e = t.class === undefined ? gtOf(t) || t : t; return Math.max(0, e.gbeg - 5); }
function rJumpMeteor(dir) {   // goes to the next / previous meteor and selects it (its label if it has one)
  const t = rMeteorNext(dir); if (!t) return;
  if (t.class === undefined) gtSelectTrack(t); else gtSelect(t);
  rSeek(rLead(t));
}
// wheel zoom of the timeline: can be switched off (a trackpad or a touchy wheel zooms it while scrolling the page)
const rWheelOn = () => store('r_wheel') !== '0';
function rWheelShow() { const b = $('#r_wheel'), on = rWheelOn(); b.textContent = 'Wheel zoom: ' + (on ? 'on' : 'off'); b.classList.toggle('primary', on); }   // a switch, not an alarm: lit when on, quiet when off
function rZoomAll() { R.v0 = 0; R.v1 = Math.max(1, rTotal()); rDrawTimeline(); }   // the whole timeline (double-click, d)
// ↑ / ↓ with an object selected in the list: the row above / below in the list, as it is sorted and filtered (same as a click on it).
// false when the object was not picked in the list: the keys zoom the timeline then
// The keys walk the list only when the object was picked IN the list (the last click was on one of its rows): an object
// picked on the timeline or in the image leaves them to the zoom.
let LIST_NAV = false;
function rListMove(dir) {
  if (!LIST_NAV) return false;
  // several rows are selected together when one label holds several FMDT tracks: the row after the last / before the first
  const S = [...document.querySelectorAll('#r_list tr.selrow')].map(r => +r.dataset.i).sort((a, b) => a - b); if (!S.length) return false;
  // from the row last clicked / reached (the rows of a group are apart when the list is sorted by another column),
  // to the first row beyond it that is not of the same group
  let i = (S.includes(R.listAt) ? R.listAt : dir > 0 ? S[0] : S[S.length - 1]) + dir;
  while (S.includes(i)) i += dir;
  const next = document.querySelector(`#r_list tr[data-i="${i}"]`);
  if (next) { next.click(); if (!$('#ol_bar').classList.contains('side')) next.scrollIntoView({block: 'nearest'}); }
  return true;   // first / last row: nothing moves, and no zoom by surprise
}
function rUnselect() { if (GT.arm) { GT.arm = null; gtBar(); } else { GT.trk = null; gtSelect(null); } }   // cancel the aim, else unselect
// A key pressed lights the button that does the same thing, the way the pointer over it does: the key was taken, and
// one learns which key goes with which button. Only a button that is shown and enabled when the key is pressed (a key
// that can do nothing lights nothing); keys without a button (b, d, the zoom) light nothing.
const KEY_BTN = {' ': '#r_play', ArrowLeft: '#r_back', ArrowRight: '#r_fwd', n: '#r_nextm', p: '#r_prevm', l: '#r_live', h: '#r_ovhide',
  a: '#gt_add', u: '#gt_next', k: '#gt_link', '[': '#gt_f0', ']': '#gt_f1', s: '#gt_p0', e: '#gt_p1', Delete: '#gt_del', Backspace: '#gt_del',
  Escape: '#gt_close', q: '#gt_close', '?': '#r_keysBtn'};
function keyFlash(sel, probe) {   // probe: only says whether the button can be lit now; else lights it (after the action: it may have been redrawn)
  const b = sel && $(sel); if (!b || b.disabled || !b.offsetParent) return false;
  if (probe) return true;
  b.classList.add('kflash'); clearTimeout(b._kf); b._kf = setTimeout(() => b.classList.remove('kflash'), 260);
  return true;
}
export function rOnEnter() { rLoadSources(rSrcValue()); }

// ---- the refresh of the live image: what is asked, what the page really shows ----
// "native" is the frame rate of the camera (of the night followed, of the camera previewed), "half native" one frame out of two
function rPeriod() {
  const v = $('#r_period').value, fps = rFps();
  return 1000 * Math.max(0.005, v === 'native' ? 1 / fps : v === 'half' ? 2 / fps : parseFloat(v) || 1);
}
const fpsTxt = v => (v >= 100 ? Math.round(v) : v >= 1 ? +v.toFixed(1) : +v.toFixed(2)) + ' fps';
function rPeriodNames() {   // the two native rates say what they are for this camera
  const fps = rFps(), o = $('#r_period').options, t = [`native (${fpsTxt(fps)})`, `half native (${fpsTxt(fps / 2)})`];
  [0, 1].forEach(i => { if (o[i].textContent !== t[i]) o[i].textContent = t[i]; });
}
// RATE: the last refreshes (c: when each one ended) and the last new images (d: when each one was shown), over a window
// of 3 s or 6 refreshes. The number shown is the rate of the new images; the refresh is "not held" when the refreshes
// themselves come slower than asked (an image takes longer to come than the period), said once per choice.
const RATE = {key: '', c: [], d: [], t: [], id: '', drawn: 0, told: '', txt: null, tm: null, want: 0, shown: 0};
const mean = a => a.length < 2 ? 0 : 1000 * (a.length - 1) / (a[a.length - 1] - a[0]);   // events per second
function rRate(on, asked, period) {
  const el = $('#r_fps'), now = performance.now();
  const key = [period, R.src && R.src.kind, $('#c_cam').value, $('#r_scale').value, packSel()].join('|');
  if (!on || document.hidden || key !== RATE.key) { RATE.key = key; RATE.late = 0; RATE.c = []; RATE.d = []; RATE.t = []; RATE.id = ''; RATE.drawn = 0; if (!on) { rRateDraw(el, '', '', ''); rRatePop(false); } if (!on || document.hidden) return; }
  if (!asked) return;
  const m = R.meta || {}, id = [m.segment, m.frame_in_segment, m.frame, m.g].join('#');
  const win = Math.max(3000, 6 * period);
  RATE.c.push(now); if (id !== RATE.id) { if (RATE.id) RATE.d.push(now); RATE.id = id; }   // (the first image is not a new one: it may be an old one still there)
  if (R.tm && R.tm !== RATE.tm) { RATE.tm = R.tm; RATE.t.push(R.tm); if (RATE.t.length > Math.max(6, RATE.c.length)) RATE.t.shift(); }   // the steps of the same refreshes
  for (const a of [RATE.c, RATE.d]) while (a.length && now - a[0] > win) a.shift();
  if (now - RATE.drawn < 500) return;
  RATE.drawn = now; rPeriodNames();
  const d = RATE.d, want = 1000 / period;
  if (d.length < 2) return rRateDraw(el, '', '', '');
  const stale = now - d[d.length - 1] > 3 * (d[d.length - 1] - d[0]) / (d.length - 1);   // no new image for a while: counted up to now
  const shown = stale ? 1000 * (d.length - 1) / (now - d[0]) : mean(d), done = mean(RATE.c);
  RATE.want = want; RATE.shown = shown; rRateDetail();
  const full = RATE.c.length >= 5 && now - RATE.c[0] >= 0.6 * win, late = full && done < 0.87 * want;
  if (!late) { RATE.late = 0; return rRateDraw(el, fpsTxt(shown), '', `Images shown per second by this page, over the last seconds (the refresh asks ${fpsTxt(want).replace(' fps', '')} per second). Click: where the time of a refresh goes, step by step.`); }
  const tips = ['a slower refresh'].concat(+$('#r_scale').value < 4 ? ['a smaller Resolution (Image ▾)'] : [], packSel() ? [] : ['a Transfer compress (Image ▾)']);
  const why = `The refresh asked (${fpsTxt(want).replace(' fps', '')} per second) is not held: an image takes about ${Math.round(1000 / done)} ms to come, this page shows ${fpsTxt(shown).replace(' fps', '')} per second. Choose ${tips.join(tips.length > 2 ? ', ' : ' or ').replace(/, ([^,]*)$/, ' or $1')}. Click the number beside the refresh: where the time goes, step by step.`;
  rRateDraw(el, `${fpsTxt(shown)} of ${fpsTxt(want).replace(' fps', '')}`, 'warn', why);
  RATE.late = RATE.late || now;
  if (RATE.told !== key && now - RATE.late >= 2000) { RATE.told = key; notify('warn', why, 12000); }   // said once per choice, when it lasts
}
function rRateDraw(el, txt, lvl, title) {
  const k = txt + '|' + lvl + '|' + title; if (k === RATE.txt) return;
  if (!txt) rRatePop(false);
  RATE.txt = k; el.hidden = !txt; el.className = 'btn rfps' + (lvl ? ' ' + lvl : ''); el.title = title;
  el.innerHTML = (lvl ? '<ui-icon name="triangle-alert" size="sm"></ui-icon> ' : '') + txt;
}

// The bubble of that number: where the time of one refresh goes, each step on average over the last refreshes. The
// machine says its own steps with each image (meta.srv); what is left of the wait for the answer is the network.
function rRatePop(open) {
  const p = $('#r_fpsPop'); if (p.hidden === !open) return;
  p.hidden = !open; $('#r_fps').setAttribute('aria-expanded', String(open));
  if (open) { rRateDetail(); placePop(p, $('#r_fps')); }
}
function rRateDetail() {
  const p = $('#r_fpsPop'), T = RATE.t; if (p.hidden) return;
  if (!T.length) { p.innerHTML = '<p class="note">no image yet</p>'; return; }
  const avg = f => { const v = T.map(f).filter(x => x != null && isFinite(x)); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };
  const last = T[T.length - 1], srv = k => avg(t => t.srv ? t.srv[k] : null), comp = srv('compress'), packed = srv('pack');
  const zip = last.pack === 'png' ? '' : last.pack.split(' ')[0];   // deflate, zstd
  const onSrv = avg(t => t.srv ? ['read', 'zero', 'image', 'pack'].reduce((a, k) => a + (t.srv[k] || 0), 0) : null);
  const rows = [
    ['machine', 'read the newest frame', srv('read')], ['machine', 'count its pixels at 0', srv('zero')], ['machine', 'image: pixels, levels, scale', srv('image')],
    ['machine', comp == null ? 'make the PNG (deflate inside)' : 'bit planes', packed == null ? null : packed - (comp || 0)],
    ['machine', `compress (${zip})`, comp],
    ['network', onSrv == null ? 'request, machine and answer (an older server does not say its steps)' : 'request and answer, waiting', avg(t => Math.max(0, t.wait - (onSrv == null ? 0 : ['read', 'zero', 'image', 'pack'].reduce((a, k) => a + (t.srv[k] || 0), 0))))],
    ['network', `the image comes (${last.kb < 10 ? last.kb.toFixed(1) : Math.round(last.kb)} kB)`, avg(t => t.down)],
    ['this page', `decompress (${last.pack})`, avg(t => t.unzip)], ['this page', 'image from the bit planes', avg(t => t.build)], ['this page', 'decode the PNG', avg(t => t.png)],
    ['this page', 'draw', avg(t => t.draw)],
  ].filter(r => r[2] != null);
  const total = rows.reduce((a, r) => a + r[2], 0), ms = v => v < 99.95 ? v.toFixed(1) : String(Math.round(v)), period = RATE.want ? 1000 / RATE.want : 0;
  let grp = '';
  p.innerHTML = `<table><tr><th colspan="2">one refresh, on average over the last ${T.length}</th><th>ms</th><th></th></tr>` + rows.map(r => {
    const g = r[0] === grp ? '' : r[0]; grp = r[0]; const sh = total ? 100 * r[2] / total : 0;
    return `<tr class="${g ? 'first' : ''}"><td class="g">${g}</td><td>${esc(r[1])}</td><td class="n">${ms(r[2])}</td><td class="b"><i style="width:${sh.toFixed(1)}%"></i></td></tr>`; }).join('') +
    `<tr class="first tot"><td class="g">total</td><td></td><td class="n">${ms(total)}</td><td></td></tr></table>` +
    `<p class="note${period && total > period ? ' warn' : ''}">asked: one image every ${ms(period)} ms (${fpsTxt(RATE.want)}) · shown: ${fpsTxt(RATE.shown)}${period && total > period ? ' · one refresh takes longer than that' : ''}</p>`;
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#r_back').onclick = e => rStepTo(R.g - rStep(e.shiftKey));
  $('#r_fwd').onclick = e => rStepTo(R.g + rStep(e.shiftKey));
  $('#r_nextm').onclick = () => rJumpMeteor(1);
  $('#r_prevm').onclick = () => rJumpMeteor(-1);
  $('#r_src').onchange = () => rSelect($('#r_src').value);
  $('#r_refresh').onclick = () => rLoadSources(rSrcValue());
  ['#r_scale', '#r_gain', '#r_stretch', '#r_auto', '#r_pack'].forEach(k => $(k).onchange = () => R.src && R.src.kind === 'preview' ? up.fetchPreview() : rFetch(R.g));
  (() => { const el = $('#r_hidefp'); el.checked = store('ov_r_hidefp') === '1';
    el.onchange = () => { store('ov_r_hidefp', el.checked ? '1' : '0'); rDrawTimeline(); rMeteorNav(); }; })();
  $('#r_stars').onchange = () => {   // at once on the image shown (the tracks may already be loaded), then again once loaded
    rActions(); rDrawImage(); rDrawTimeline(); rLoadInfo(false);
  };
  (() => {   // timeline: click/drag = move, wheel = zoom, double-click = everything
    const c = $('#r_tl'); let drag = false;
    const at = e => { const r = c.getBoundingClientRect(); return R.v0 + (e.clientX - r.left) / r.width * (R.v1 - R.v0); };
    const snap = g => {   // a click near an object: a few frames before its start. Several objects under the click
      // (a long satellite label over a short meteor): the shortest one, i.e. the one really aimed at, not the first in time
      const px = (R.v1 - R.v0) / c.clientWidth * 4;
      const m = rMeteors().filter(t => g >= t.gbeg - px && g <= t.gend + px).sort((a, b) => (a.gend - a.gbeg) - (b.gend - b.gbeg))[0];
      return m ? m.gbeg - 5 : g;
    };
    let edge = null;   // 'beg' / 'end' of the selected ground truth label being dragged
    c.onmousedown = e => {
      if (!R.info) return;
      const g = at(e), y = e.clientY - c.getBoundingClientRect().top, {L, sn, snY, snH} = tlGeo(c), fpp = (R.v1 - R.v0) / c.clientWidth;
      const lane = y < 4 + L ? 'det' : y < 4 + 2 * L ? 'gt' : sn && y >= snY - 2 && y < snY + snH ? 'sn' : '';
      const ly = lane === 'sn' ? Math.max(0, Math.min(0.999, (y - snY) / snH)) : (y - 4 - (lane === 'det' ? 0 : L)) / L;   // 0..1 inside the lane
      const hit = lst => {   // markers stacked in the lane: the one of the row under the mouse first
        const row = lst === tlList('gt') ? rRows(lst) : rRowsM(lst), c = lst.filter(t => g >= t.gbeg - 4 * fpp && g <= t.gend + 1 + 4 * fpp);
        return c.find(t => { const [r, n] = row(t); return Math.floor(ly * n) === r; }) || c[0];
      };
      const onSel = s => { const [r, n] = rRows(tlList('gt'))(s); return n === 1 || Math.floor(ly * n) === r; };
      if (lane === 'gt') {
        const s = rReadOnly() ? null : GT.sel;   // read only: the ends of a label are not dragged
        if (s && g >= s.gbeg - 6 * fpp && g <= s.gend + 1 + 6 * fpp && onSel(s)) {   // an end of the selected label: resize it
          edge = g < (s.gbeg + s.gend + 1) / 2 ? 'beg' : 'end'; rPause(); R.follow = false; e.preventDefault(); return;
        }
        const en = hit(tlList('gt'));
        if (en) { const arm = GT.arm === 'link' && gtSame(en, GT.sel); gtSelect(en, true); if (arm) { GT.arm = 'link'; gtBar(); } return; }
      } else if (lane) {
        const t = lane === 'sn' ? hit(rOthers()) : hit(tlList('dm'));
        if (t && GT.arm === 'link' && GT.sel && !rReadOnly()) { gtToggleLink(t); return; }
        if (t) { gtSelectTrack(t); if (lane === 'sn') { drag = true; rSeek(Math.max(t.gbeg, Math.min(t.gend, Math.round(g)))); return; }
          drag = true; rSeek(rLead(t)); return; }   // the marker clicked: a few frames before the start of the object
      }
      drag = true; rSeek(snap(g));
    };
    window.addEventListener('mousemove', e => {
      if (edge && GT.sel) {
        const s = GT.sel, g = Math.max(0, Math.min(rTotal() - 1, Math.round(at(e))));
        if (edge === 'beg') s.gbeg = Math.min(g, s.gend); else s.gend = Math.max(g, s.gbeg);
        R.g = edge === 'beg' ? s.gbeg : s.gend; rDrawTimeline(); if (!R.loading) rFetch(R.g);
        return;
      }
      if (drag) { R.g = Math.max(0, Math.min(rTotal() - 1, Math.round(at(e)))); rDrawTimeline(); if (!R.loading) rFetch(R.g); }
    });
    window.addEventListener('mouseup', () => {
      if (edge && GT.sel) { const near = GT.sel.gbeg; edge = null; rFetch(R.g); gtSave({...GT.sel}, near); return; }
      if (drag) { drag = false; rFetch(R.g); }
    });
    c.addEventListener('wheel', e => {
      if (!R.info || !rWheelOn()) return;   // wheel zoom off: the page scrolls as usual
      e.preventDefault();
      rZoom(at(e), e.deltaY > 0 ? 1.4 : 1 / 1.4);
    }, {passive: false});
    c.ondblclick = rZoomAll;
    c.onmousemove = e => { if (R.info) c.title = `frame ${Math.round(at(e))}`; };
    window.addEventListener('resize', rDrawTimeline);
  })();
  $('#r_wheel').onclick = () => { store('r_wheel', rWheelOn() ? '0' : '1'); rWheelShow(); rDrawTimeline(); };
  rWheelShow();
  document.addEventListener('pointerdown', e => { LIST_NAV = !!e.target.closest('#r_list tr[data-i]'); }, true);
  document.addEventListener('keydown', e => {
    if (!$('#tab-replay').classList.contains('active') || /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
    const k = {ArrowLeft: () => rStepTo(R.g - rStep(e.shiftKey)), ArrowRight: () => rStepTo(R.g + rStep(e.shiftKey)),
      // an object selected in the list: the row above / below; else (or with Shift) zoom of the timeline
      ArrowUp: () => (!e.shiftKey && rListMove(-1)) || rZoomKey(1 / 1.4), ArrowDown: () => (!e.shiftKey && rListMove(1)) || rZoomKey(1.4),
      ' ': () => $('#r_play').click(), n: () => rJumpMeteor(1), p: () => rJumpMeteor(-1), l: () => R.info && (R.info.live ? $('#r_live').click() : rSeek(rTotal() - 1)),   // no running night: the last frame
   
      h: () => ovHide(!OV.hide), k: () => GT.sel && gtArm('link'), a: gtAdd, '[': () => gtSetFrame('beg'), ']': () => gtSetFrame('end'), s: () => GT.sel && gtArm('start'), e: () => GT.sel && gtArm('end'),
      // q = Esc: in full screen the browser keeps Esc to leave the full screen, q works everywhere
      Escape: () => rUnselect(), q: () => rUnselect(), d: () => rZoomAll(), b: () => R.info && rTotal() && rSeek(0),   // b = begin: the first frame
      u: () => gtReviewNext(1), U: () => gtReviewNext(-1), '?': () => keysHelp(),
      Delete: gtDelete, Backspace: gtDelete}[e.key] || (() => {
        const cl = GT.data && GT.data.classes[+e.key - 1];   // 1-5: class of the selected label, or verdict on the selected detection
        return cl && (GT.sel ? () => gtSave({...GT.sel, class: cl}) : GT.trk ? () => gtLabelTrack(cl) : null);
      })();
    if ((e.metaKey || e.ctrlKey) && !e.altKey && ['z', 'y'].includes(e.key.toLowerCase())) {   // Ctrl / Cmd + Z: undo; + Shift (or Ctrl+Y): redo
      e.preventDefault(); if (!e.repeat) { const redo = e.shiftKey || e.key.toLowerCase() === 'y'; const b = redo ? '#gt_redo' : '#gt_undo'; if (keyFlash(b, true)) keyFlash(b); gtStep(redo); } return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (k) { e.preventDefault(); const sel = KEY_BTN[e.key] || (/^[1-9]$/.test(e.key) ? `#gt_edit .gtclasses .gtcls:nth-child(${e.key})` : ''), was = keyFlash(sel, true);
      k(); if (was) keyFlash(sel); }
  });
  setInterval(() => {   // running night: the timeline grows, new detections appear
    if ($('#tab-replay').classList.contains('active') && R.info && R.info.live) {
      // one request at a time: a slow answer must not pile up requests and take all the browser connections
      // (6 per host), which would leave none for the frames (Play stuck)
      if (!R.infoBusy) { R.infoBusy = true; rLoadInfo(false).finally(() => { R.infoBusy = false; }); }
    }
    else if ($('#tab-replay').classList.contains('active') && R.info && GT.data && !rReadOnly()) gtLoad();   // labels made from another screen (a published one does not change)
  }, 5000);
  $('#r_fps').onclick = e => { e.stopPropagation(); rRatePop($('#r_fpsPop').hidden); };
  document.addEventListener('click', e => { if (!$('#r_fpsPop').hidden && !e.target.closest('#r_fpsPop') && !e.target.closest('#r_fps')) rRatePop(false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#r_fpsPop').hidden) { e.stopPropagation(); rRatePop(false); } }, true);
  ['resize', 'scroll'].forEach(ev => window.addEventListener(ev, () => placePop($('#r_fpsPop'), $('#r_fps')), {passive: true}));
  (async function rLiveLoop() {   // following the running night or a camera preview: the newest frame every "refresh"
    let due = 0;   // when the next frame is asked: a fixed pace (the loading time is inside the period, a timer that wakes late is caught up)
    for (;;) {
      const period = rPeriod(), tab = $('#tab-replay').classList.contains('active');
      const night = tab && R.info && R.info.live && R.follow && !R.playing;
      const pv = tab && !night && R.src && R.src.kind === 'preview' && ST && ST.preview && ST.preview.running;
      let asked = false;
      if (night) { if (!R.loading) { await rFetch(-1); asked = true; } }
      else if (pv) { await up.fetchPreview(); asked = true; }
      rRate(!!(night || pv), asked, period);
      const now = performance.now();
      due = Math.max(due + period, now);   // late (an image longer to come than the period): the next one at once, nothing to catch up
      await sleep(Math.max(1, due - now));
    }
  })();
}
