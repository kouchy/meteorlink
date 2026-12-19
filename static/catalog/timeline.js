// MeteorLink Catalog: the timelines. Plain HTML elements placed in time (links, so that a keyboard and a screen reader
// reach them as the mouse does), a bubble for what the pointer or the focus is on, and a zoom.
//
//   overview(host, cat, {onEvent})   the home page: the campaigns as bands holding their datasets, the datasets of no
//                                    campaign alone, the events (showers) behind, over the years. Returns {dim(fn)}.
//   lanes(host, camp)                the page of a campaign: one line per dataset, its nights on it.
//
// A dataset opens its page, a campaign its page, a night (page of a campaign) its viewer. On a touch screen a first touch shows the bubble, a second opens.

import { icon } from '/ui/icons.js';

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const DAY = 86400, YEAR = 365.2425 * DAY;
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const PALETTE = ['--ch-2', '--ch-4', '--ch-1', '--ch-10', '--ch-3', '--ch-8', '--ch-7', '--ch-6'];
const ofDate = s => { const t = s ? Date.parse(String(s).slice(0, 10) + 'T00:00:00Z') / 1000 : NaN; return isFinite(t) ? t : null; };   // a date of a description
const num = n => (n || 0).toLocaleString('en');
const plural = (n, w) => num(n) + ' ' + w + (n === 1 ? '' : 's');
const hours = d => d.fps ? d.frames / d.fps / 3600 : 0;
const recorded = h => h >= 1 ? h.toFixed(1) + ' h' : h * 60 >= 1 ? Math.round(h * 60) + ' min' : Math.round(h * 3600) + ' s';
const touch = () => matchMedia('(hover: none)').matches;
const MAX_W = 4e6;   // the widest plane, in pixels (browsers lay out some millions at most)

// the period of a campaign: its declared dates, stretched to its recordings (the same everywhere)
export function campaignSpan(c, ds) {
  const a = Math.min(ofDate(c.start) ?? Infinity, ...ds.map(d => d.start_utc).filter(x => x != null));
  const e = ofDate(c.end), b = Math.max(e != null ? e + DAY : -Infinity, ...ds.map(d => d.end_utc).filter(x => x != null));
  return isFinite(a) && isFinite(b) ? [a, Math.max(a, b)] : [null, null];
}

function dd(t) { const d = new Date(t * 1000); return [d.getUTCDate(), MON[d.getUTCMonth()], d.getUTCFullYear()]; }
export function period(a, b) {   // 12 Aug 2025 · 11–13 Aug 2025 · 28 Jul → 2 Aug 2025 · 30 Dec 2025 → 2 Jan 2026
  if (a == null) return '';
  const [d1, m1, y1] = dd(a), [d2, m2, y2] = dd(b == null ? a : Math.max(a, b - 1));
  if (y1 !== y2) return `${d1} ${m1} ${y1} → ${d2} ${m2} ${y2}`;
  if (m1 !== m2) return `${d1} ${m1} → ${d2} ${m2} ${y1}`;
  return d1 === d2 ? `${d1} ${m1} ${y1}` : `${d1}–${d2} ${m1} ${y1}`;
}
const hm = t => new Date(t * 1000).toISOString().slice(11, 16);

// ---- the units of the axis: the finest that keeps room for its labels ----
const UNITS = [
  {n: 'hour', floor: t => Math.floor(t / 21600) * 21600, next: t => t + 21600, label: t => hm(t), wide: 21600},
  {n: 'day', floor: t => Math.floor(t / DAY) * DAY, next: t => t + DAY, label: t => String(dd(t)[0]), wide: DAY,
   big: t => { const [d, m, y] = dd(t); return `${d} ${m} ${y}`; }},
  {n: 'month', floor: t => { const d = new Date(t * 1000); return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1) / 1000; },
   next: t => { const d = new Date(t * 1000); return Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1) / 1000; },
   label: t => MON[new Date(t * 1000).getUTCMonth()], wide: 30.44 * DAY, big: t => { const [, m, y] = dd(t); return `${m} ${y}`; }},
  {n: 'year', floor: t => Date.UTC(new Date(t * 1000).getUTCFullYear(), 0, 1) / 1000,
   next: t => Date.UTC(new Date(t * 1000).getUTCFullYear() + 1, 0, 1) / 1000, label: t => String(new Date(t * 1000).getUTCFullYear()),
   wide: YEAR, big: t => String(new Date(t * 1000).getUTCFullYear())},
];

// ---- the bubble: one for the page ----
// It never takes a pointer: on a touch screen the item under it stays where the second touch goes.
let tip = null, tipOf = null, tipTimer = 0, armed = null;   // armed: the item a first touch showed (the next one opens it)
let pinned = null, tipMap = null;   // pinned: the item a click showed, its bubble kept with its links; tipMap(kind, id): "Show on the map"
let moved = 0;
function bubble() {
  if (!tip) {
    tip = document.createElement('div');
    tip.className = 'tl-tip'; tip.setAttribute('role', 'tooltip'); tip.id = 'tl-tip'; tip.hidden = true;
    document.body.appendChild(tip);
    addEventListener('scroll', e => {   // the bubble follows its item when it has the focus (a Tab scrolls to it) or was clicked; else it goes
      if (tip.contains(e.target)) return;
      if (tipOf && tipOf.isConnected && (pinned === tipOf || document.activeElement === tipOf)) {
        cancelAnimationFrame(moved);
        moved = requestAnimationFrame(() => {
          const r = tipOf && tipOf.getBoundingClientRect();
          if (!r || r.bottom < 0 || r.top > innerHeight) hide(0); else place(tipOf);   // its item gone out of the window: it goes
        });
      } else hide(0);
    }, true);
    document.addEventListener('keydown', e => {
      if (e.key !== 'Escape' || !tipOf) return;
      const back = pinned;
      hide(0);
      if (back && back.isConnected) back.focus({preventScroll: true});
    });
    document.addEventListener('pointerdown', e => { if (armed && !armed.contains(e.target) && !tip.contains(e.target)) hide(0); });   // a touch or a click elsewhere
    tip.addEventListener('click', e => {   // the links of a bubble kept open
      const m = e.target.closest('[data-tt-map]');
      if (m) { e.preventDefault(); const [k, id] = m.dataset.ttMap.split(':'); hide(0); if (tipMap) tipMap(k, id); return; }
      if (e.target.closest('a[href]')) hide(0);
    });
  }
  return tip;
}
function place(el) {   // above the item, else below, else on the larger side with its height bounded: never over it
  const b = tip, r = el.getBoundingClientRect(), vw = document.documentElement.clientWidth, vh = innerHeight, m = 10;
  b.style.maxHeight = ''; 
  const w = b.offsetWidth, h = b.offsetHeight, up = r.top - 2 * m, down = vh - r.bottom - 2 * m;
  let y;
  if (h <= up) y = r.top - h - m;
  else if (h <= down) y = r.bottom + m;
  else if (up >= down) { b.style.maxHeight = up + 'px'; y = m; }
  else { b.style.maxHeight = down + 'px'; y = r.bottom + m; }
  b.style.left = Math.min(vw - w - m, Math.max(m, r.left + r.width / 2 - w / 2)) + 'px'; b.style.top = y + 'px';
}
function show(el, html) {
  const b = bubble();
  clearTimeout(tipTimer);
  if (tipOf && tipOf !== el) tipOf.removeAttribute('aria-describedby');
  b.innerHTML = html; b.hidden = false; tipOf = el;
  place(el);
  el.setAttribute('aria-describedby', 'tl-tip');
}
export function hide(delay = 120) {
  clearTimeout(tipTimer);
  const go = () => {
    if (tip) { tip.hidden = true; tip.classList.remove('pinned'); tip.setAttribute('role', 'tooltip'); }
    if (tipOf) tipOf.removeAttribute('aria-describedby');
    if (pinned) pinned.removeAttribute('aria-expanded');
    tipOf = null; armed = null; pinned = null;
  };
  if (delay) tipTimer = setTimeout(go, delay); else go();
}

// ---- the frame shared by both timelines: axis, grid, events, zoom ----
function frame(host, {t0, t1, events = [], title, legend = '', names = null, onEvent = null}) {
  host.innerHTML = `<div class="tl-bar"><h2>${icon('calendar-range', 'sm')}${esc(title)}</h2><span class="tl-legend">${legend}</span>
      <span class="spacer"></span><span class="tl-zoom" role="group" aria-label="Zoom">
      <button class="btn hicon small" type="button" data-z="out" title="Zoom out">${icon('zoom-out', 'sm')}</button>
      <button class="btn small" type="button" data-z="fit" title="The whole period">${icon('maximize', 'sm')}All</button>
      <button class="btn hicon small" type="button" data-z="in" title="Zoom in (or ⌘/Ctrl + wheel)">${icon('zoom-in', 'sm')}</button></span></div>
    <div class="tl-wrap">${names ? '<div class="tl-names"></div>' : ''}<div class="tl-scroll" tabindex="-1"><span class="tl-stick" aria-hidden="true"></span><div class="tl-plane"></div></div></div>`;
  const scroll = host.querySelector('.tl-scroll'), plane = host.querySelector('.tl-plane'), side = host.querySelector('.tl-names');
  const st = {k: 0, fit: 0, t0, t1, scroll, plane, side, host};
  const ctx = document.createElement('canvas').getContext('2d');
  st.text = (s, px) => {   // width of a label in the font of the page
    const cs = getComputedStyle(host);
    ctx.font = `600 ${px || parseFloat(cs.fontSize) * .857}px ${cs.fontFamily}`;
    return ctx.measureText(s).width;
  };
  st.X = t => (t - t0) * st.k + 16;
  const stick = host.querySelector('.tl-stick');
  st.stick = () => {   // zoomed in: the year (or the month) of the left edge stays written there
    const u = st.coarse, t = (scroll.scrollLeft - 16) / st.k + t0;
    const show = u && scroll.scrollLeft > 4 && st.X(u.next(u.floor(t))) - scroll.scrollLeft > 90;
    stick.hidden = !show;
    if (show) { stick.textContent = u.big(u.floor(Math.max(t0, t))); stick.style.left = scroll.scrollLeft + 'px'; }
  };
  scroll.addEventListener('scroll', () => { st.stick(); st.window(); }, {passive: true});
  let winFrame = 0;
  st.window = () => {   // the period shown, to onWindow (the map of the places): once a frame; all of it: null
    if (!st.onWindow || winFrame) return;
    winFrame = requestAnimationFrame(() => {
      winFrame = 0;
      if (!st.k) return;
      if (st.k <= st.fit * 1.001) return st.onWindow(null, null);
      const v = scroll.clientWidth;
      st.onWindow((scroll.scrollLeft - 16) / st.k + t0, (scroll.scrollLeft + v - 16) / st.k + t0);
    });
  };
  st.axis = () => {   // the ticks of the visible part and one screen around it (the hours of years would be too many)
    const w = st.X(t1) + 16, k = st.k, view = scroll.clientWidth || 1000;
    const from = Math.max(t0, (scroll.scrollLeft - view - 16) / k + t0), to = Math.min(t1, (scroll.scrollLeft + 2 * view) / k + t0);
    const fine = UNITS.find(u => u.wide * k >= (u.n === 'day' ? 22 : u.n === 'hour' ? 44 : 30)) || UNITS[3];
    const coarse = UNITS[Math.min(3, UNITS.indexOf(fine) + 1)];
    let out = '';
    if (fine !== coarse) for (let t = fine.floor(from); t < to; t = fine.next(t)) {
      if (t < t0) continue;
      out += `<span class="tl-tick" style="left:${st.X(t).toFixed(1)}px"></span><span class="tl-fl" style="left:${(st.X(t) + 4).toFixed(1)}px">${esc(fine.label(t))}</span>`;
    }
    const every = fine === coarse ? Math.max(1, Math.ceil(44 / (YEAR * k))) : 1;   // years only: one label in n when crowded
    for (let t = coarse.floor(fine === coarse ? t0 : from), i = 0; t < (fine === coarse ? t1 : to); t = coarse.next(t), i++) {
      const x = Math.max(st.X(t0), st.X(t));
      out += `<span class="tl-tick big" style="left:${st.X(t).toFixed(1)}px"></span>`
        + (i % every ? '' : `<span class="tl-cl" style="left:${(x + 4).toFixed(1)}px">${esc(fine === coarse ? coarse.label(t) : coarse.big(t))}</span>`);
    }
    const now = Date.now() / 1000;
    if (now > t0 && now < t1) out += `<span class="tl-now${st.X(now) > w - 60 ? ' end' : ''}" style="left:${st.X(now).toFixed(1)}px" title="Today"><b>today</b></span>`;
    st.coarse = fine === coarse ? null : coarse;
    st.axisSpan = [from, to];
    return {html: out, w};
  };
  st.events = top => {   // bands behind the lines, their names in a strip under the axis (by date, none over another)
    let out = '', right = -1e9;
    const end = st.X(t1);
    for (const e of [...events].sort((p, q) => (ofDate(p.start) ?? 0) - (ofDate(q.start) ?? 0))) {
      const a = ofDate(e.start), b = (ofDate(e.end) ?? a) + DAY;
      if (a == null || b < t0 || a > t1) continue;
      const x = st.X(a), w = Math.max(3, st.X(b) - x), lw = st.text(e.title) + 30;
      out += `<span class="tl-ev" style="left:${x.toFixed(1)}px;width:${w.toFixed(1)}px;top:${top}px"></span>`;
      const lx = Math.max(0, Math.min(x, end - lw)), show = lx >= right;   // near the end of the period: its name ends there
      const ix = Math.max(x, right);   // no room for its name: its icon only, after the name before it
      out += `<button type="button" class="tl-evl${show ? '' : ' mute'}" data-ev="${esc(e.id)}" style="left:${(show ? lx : ix).toFixed(1)}px" aria-label="${esc(e.title)}">${icon('sparkles', 'sm')}${show ? esc(e.title) : ''}</button>`;
      right = (show ? lx + lw : ix + 26) + 6;
    }
    return out;
  };
  st.eventTip = id => {
    const e = events.find(x => x.id === id);
    if (!e) return '';
    const a = ofDate(e.start), b = (ofDate(e.end) ?? a) + DAY;
    return `<div class="tt-body"><span class="tt-kind ev">${icon('sparkles', 'sm')}${esc(e.kind || 'event')}</span><b class="tt-title">${esc(e.title)}</b>
      <span class="tt-when">${icon('calendar', 'sm')}${period(a, b)}</span>${e.summary ? `<p class="tt-sum">${esc(e.summary)}</p>` : ''}
      ${onEvent ? `<span class="tt-hint">${icon('mouse-pointer-click', 'sm')}Click: its datasets in the list below</span>` : ''}</div>`;
  };
  st.zoom = (f, at) => {   // keep the time under `at` (a point of the visible plane) where it is
    const r = scroll.getBoundingClientRect(), px = at ?? r.width / 2, t = (scroll.scrollLeft + px - 16) / st.k + t0;
    const maxK = Math.max(st.fit, Math.min(2400 / DAY, MAX_W / (t1 - t0)));   // a day 2400 px wide at most: the hours of a night
    st.k = f === 'fit' ? st.fit : Math.min(maxK, Math.max(st.fit, st.k * f));
    scroll.scrollLeft = 0;
    st.plane.style.width = (st.X(t1) + 16) + 'px';   // the room first, so that the scroll position is kept
    scroll.scrollLeft = f === 'fit' ? 0 : (t - t0) * st.k + 16 - px;
    st.redraw();
    st.stick();
    st.window();
    host.querySelector('[data-z="out"]').disabled = st.k <= st.fit * 1.001;
    host.querySelector('[data-z="in"]').disabled = st.k >= maxK * .999;
  };
  host.querySelector('.tl-zoom').addEventListener('click', e => {
    const b = e.target.closest('[data-z]');
    if (b) st.zoom(b.dataset.z === 'fit' ? 'fit' : b.dataset.z === 'in' ? 2 : .5);
  });
  let wheel = 1, wheelAt = 0, wheelFrame = 0;
  scroll.addEventListener('wheel', e => {   // a pinch of a trackpad sends many small steps: summed, one drawing a frame
    if (!(e.ctrlKey || e.metaKey)) return;   // the plain wheel scrolls the page
    e.preventDefault();
    wheel *= Math.exp(-Math.max(-60, Math.min(60, e.deltaMode ? e.deltaY * 30 : e.deltaY)) * .004);
    wheelAt = e.clientX - scroll.getBoundingClientRect().left;
    if (!wheelFrame) wheelFrame = requestAnimationFrame(() => { wheelFrame = 0; const f = wheel; wheel = 1; st.zoom(f, wheelAt); });
  }, {passive: false});
  let axisFrame = 0;
  scroll.addEventListener('scroll', () => {   // the ticks follow the scroll when only a part of them is drawn
    if (axisFrame || !st.axisSpan) return;
    axisFrame = requestAnimationFrame(() => {
      axisFrame = 0;
      const v = scroll.clientWidth, a = (scroll.scrollLeft - 16) / st.k + t0, b = (scroll.scrollLeft + v) / st.k + t0;
      if (a < st.axisSpan[0] + v / st.k / 2 && st.axisSpan[0] > t0 || b > st.axisSpan[1] - v / st.k / 2 && st.axisSpan[1] < t1) {
        const ax = host.querySelector('.tl-axis');
        if (ax) ax.innerHTML = st.axis().html;
      }
    });
  }, {passive: true});
  st.redraw = () => {   // drawn again, the focus kept on the same item
    const f = document.activeElement, key = f && plane.contains(f) ? (f.dataset.tip ? `[data-tip="${CSS.escape(f.dataset.tip)}"]` : f.dataset.ev ? `[data-ev="${CSS.escape(f.dataset.ev)}"]` : null) : null;
    st.draw();
    if (key) { const n = plane.querySelector(key); if (n) n.focus({preventScroll: true}); }
  };
  st.refit = () => { st.fit = Math.max(1e-9, (scroll.clientWidth - 32) / Math.max(DAY, t1 - t0)); st.hmax = 0; };   // another width: another height
  // the bubbles: pointer, focus, touch
  // pin: a click on a dataset or a campaign keeps its bubble open with its links (html(el, true)) instead of following
  // its link; onMap(kind, id): what its "Show on the map" does
  st.tips = (html, {pin = false, onMap = null} = {}) => {
    const target = e => e.target.closest && e.target.closest('[data-tip], [data-ev]');
    const content = (el, open) => el.dataset.ev ? st.eventTip(el.dataset.ev) : html(el, open);
    let touched = 0;
    host.addEventListener('pointerdown', e => { if (e.pointerType === 'touch') touched = Date.now(); });
    host.addEventListener('pointerover', e => { const el = target(e); if (el && !pinned && e.pointerType !== 'touch' && !touch() && el !== tipOf) show(el, content(el)); });
    host.addEventListener('pointerout', e => { const el = target(e); if (el && !pinned && e.pointerType !== 'touch' && !touch() && !el.contains(e.relatedTarget)) hide(); });
    host.addEventListener('focusin', e => {   // the keyboard; not the focus a touch gives a link (Chrome), which the click handles
      const el = target(e);
      if (el && !pinned && Date.now() - touched > 800) show(el, content(el));
    });
    host.addEventListener('focusout', () => { if (!armed) hide(); });
    host.addEventListener('click', e => {
      const el = target(e);
      if (!el) return;
      if (pin && el.dataset.tip) {   // its bubble, kept, with its links (again: closed)
        e.preventDefault();
        if (pinned === el) { hide(0); return; }
        show(el, content(el, true));
        tip.classList.add('pinned'); tip.setAttribute('role', 'dialog');
        pinned = armed = el; tipMap = onMap;
        el.setAttribute('aria-expanded', 'true');
        if (!e.detail) { const a = tip.querySelector('a[href], button'); if (a) a.focus({preventScroll: true}); }   // the keyboard: into its links
        return;
      }
      if (touch() && armed !== el) { e.preventDefault(); show(el, content(el)); armed = el; return; }   // first touch: the bubble
      hide(0);
      if (el.dataset.ev && onEvent) onEvent(el.dataset.ev);
    });
  };
  let lastW = 0;
  new ResizeObserver(() => {
    if (!host.isConnected || Math.abs(scroll.clientWidth - lastW) < 2) return;
    const wasFit = !st.k || st.k <= st.fit * 1.001;
    lastW = scroll.clientWidth; st.refit();
    if (wasFit) st.zoom('fit'); else st.redraw();
  }).observe(scroll);
  return st;
}

// ---- the home page ----
// onWindow(a, b): the period the timeline shows (seconds UTC; null, null: all of it), each time it is zoomed or scrolled
// onMap: {has(kind, id), show(kind, id)}: the bubble of a dataset or a campaign offers "Show on the map" when it has a place
export function overview(host, cat, {onEvent, onWindow = null, onMap = null, title = 'Timeline', href = d => '/d/' + d.id, hint = 'the page of the dataset'} = {}) {   // href: where a dataset leads
  const ds = cat.datasets.filter(d => d.start_utc != null);
  if (!ds.length) { host.hidden = true; return {dim() {}}; }
  const camps = Object.values(cat.campaigns).map((c, i) => {
    const mine = ds.filter(d => d.campaign === c.id).sort((a, b) => a.start_utc - b.start_utc), [a, b] = campaignSpan(c, mine);
    return {c, ds: mine, a, b, color: PALETTE[i % PALETTE.length]};
  }).filter(g => g.ds.length && g.a != null);
  const alone = ds.filter(d => !camps.some(g => g.c.id === d.campaign));
  const evs = Object.values(cat.events);
  const all = [...camps.flatMap(g => [g.a, g.b]), ...alone.flatMap(d => [d.start_utc, d.end_utc]),
               ...evs.flatMap(e => [ofDate(e.start), ofDate(e.end)]).filter(x => x != null)];
  // whole years around what is there
  const y0 = new Date(Math.min(...all) * 1000).getUTCFullYear(), y1 = new Date(Math.max(...all) * 1000).getUTCFullYear();
  const t0 = Date.UTC(y0, 0, 1) / 1000, t1 = Date.UTC(y1 + 1, 0, 1) / 1000;
  const legend = `<span><i class="sw band"></i>campaign</span><span><i class="sw pill"></i>dataset</span><span><i class="sw ev"></i>event</span>`;
  const st = frame(host, {t0, t1, events: evs.filter(e => ds.some(d => d.event === e.id)), title, legend, onEvent});
  st.onWindow = onWindow;
  const byId = Object.fromEntries(ds.map(d => [d.id, d]));
  const dimmed = new Set();
  const PH = 14, GAP = 3, PAD = 5, BP = 4;   // BP: room between a band and its pills, left and right

  const pill = (d, x, y, w, color) => `<a class="tl-pill${dimmed.has(d.id) ? ' dim' : ''}" data-tip="d:${esc(d.id)}" href="${esc(href(d))}"
    style="left:${x.toFixed(1)}px;top:${y}px;width:${w.toFixed(1)}px;--c:var(${color})" aria-label="Dataset ${esc(d.title)}, ${esc(period(d.start_utc, d.end_utc))}: its page"></a>`;
  st.draw = () => {
    const X = st.X, items = [], end = X(t1);
    const side = (x0, x1, lw) => {   // the name after the item; before it near the end; else where there is more room, cut
      if (x1 + 8 + lw <= end) return {lx: x1 + 8, start: x0, end: x1 + 8 + lw, mw: lw};
      if (x0 - 8 - lw >= 0) return {lx: x0 - 8 - lw, start: x0 - 8 - lw, end: x1, mw: lw};
      const after = end - x1 - 8, before = x0 - 8;
      return after >= before ? {lx: x1 + 8, start: x0, end, mw: after} : {lx: 0, start: 0, end: x1, mw: before};
    };
    for (const g of camps) {   // a band, its datasets packed in lines inside it, the same margin (BP) at both ends
      const x0 = X(g.a), lines = [];
      const placed = g.ds.map(d => {
        const x = Math.max(x0 + BP, X(d.start_utc)), w = Math.max(8, X(d.end_utc) - x);
        let i = lines.findIndex(r => r < x - 2);
        if (i < 0) { i = lines.length; lines.push(0); }
        lines[i] = x + w;
        return {d, x, w, i};
      });
      const x1 = Math.max(X(g.b), x0 + 12, ...placed.map(p => p.x + p.w + BP));   // a pill wider than its night (8 px at least) widens the band
      const h = PAD * 2 + lines.length * PH + (lines.length - 1) * GAP, label = g.c.title, lw = st.text(label) + 8 + st.text(String(g.ds.length)) + 22;
      const L = side(x0, x1, lw);
      items.push({x0: L.start, h, end: L.end, draw: y => `<a class="tl-band${g.ds.every(d => dimmed.has(d.id)) ? ' dim' : ''}" data-tip="c:${esc(g.c.id)}" href="/c/${esc(g.c.id)}"
          style="left:${x0.toFixed(1)}px;top:${y}px;width:${(x1 - x0).toFixed(1)}px;height:${h}px;--c:var(${g.color})" aria-label="Campaign ${esc(label)}: its page"></a>`
        + placed.map(p => pill(p.d, p.x, y + PAD + p.i * (PH + GAP), p.w, g.color)).join('')
        + `<a class="tl-lab${g.ds.every(d => dimmed.has(d.id)) ? ' dim' : ''}" data-tip="c:${esc(g.c.id)}" href="/c/${esc(g.c.id)}" tabindex="-1" style="left:${L.lx.toFixed(1)}px;top:${y + h / 2}px;max-width:${L.mw.toFixed(0)}px;--c:var(${g.color})"><span class="t">${esc(label)}</span><span class="n">${g.ds.length}</span></a>`});
    }
    for (const d of alone) {
      const x0 = X(d.start_utc), w = Math.max(8, X(d.end_utc) - x0), lw = st.text(d.title) + 8, L = side(x0, x0 + w, lw);
      items.push({x0: L.start, h: PH, end: L.end, draw: y => pill(d, x0, y, w, '--c-fmdt-meteor')
        + `<a class="tl-lab alone${dimmed.has(d.id) ? ' dim' : ''}" data-tip="d:${esc(d.id)}" href="${esc(href(d))}" tabindex="-1" style="left:${L.lx.toFixed(1)}px;top:${y + PH / 2}px;max-width:${L.mw.toFixed(0)}px"><span class="t">${esc(d.title)}</span></a>`});
    }
    items.sort((a, b) => a.x0 - b.x0);
    const rows = [];   // lines of the plane: an item goes on the first one where it fits, its name included
    for (const it of items) {
      let r = rows.find(r => r.end + 14 < it.x0);
      if (!r) { r = {end: 0, items: [], h: 0}; rows.push(r); }
      r.end = it.end; r.items.push(it); r.h = Math.max(r.h, it.h);
    }
    const AX = 46, EV = 26, top = AX + EV + 8;
    let y = top, html = '';
    for (const r of rows) { for (const it of r.items) html += it.draw(y + (r.h - it.h) / 2); y += r.h + 12; }
    const a = st.axis(), w = Math.max(a.w, ...items.map(i => i.end + 16));
    st.hmax = Math.max(st.hmax || 0, y + 4);   // zoomed in, fewer lines are needed: the panel keeps its height (no jump)
    st.plane.style.width = w + 'px'; st.plane.style.height = st.hmax + 'px';
    st.plane.innerHTML = `<div class="tl-axis">${a.html}</div>${st.events(AX)}${html}`;
    st.plane.style.setProperty('--tl-axis', AX + 'px');
  };
  const cap = t => t[0].toUpperCase() + t.slice(1);
  // the foot of a bubble: a hint while it only shows; once clicked, its links
  const foot = (kind, id, links) => {
    const map = onMap && onMap.has(kind, id);
    return `<div class="tt-acts">${links.map(([u, t, ic]) => `<a class="btn small" href="${esc(u)}">${icon(ic, 'sm')}${esc(t)}</a>`).join('')}
      ${map ? `<button class="btn small" type="button" data-tt-map="${kind}:${esc(id)}">${icon('map-pin', 'sm')}Show on the map</button>` : ''}</div>`;
  };
  const hintOf = (kind, id) => `<span class="tt-hint">${icon('mouse-pointer-click', 'sm')}${touch() ? 'Touch' : 'Click'}: its links${onMap && onMap.has(kind, id) ? ' (its page, its place on the map)' : ''}</span>`;
  st.tips((el, open) => {
    const [kind, id] = el.dataset.tip.split(':');
    if (kind === 'd') {
      const d = byId[id], g = camps.find(g => g.c.id === d.campaign);
      return `<div class="tt-img"><img src="/api/thumb.png?d=${encodeURIComponent(d.id)}" alt=""></div><div class="tt-body">
        <span class="tt-kind" style="--c:var(${g ? g.color : '--c-fmdt-meteor'})"><i></i>Dataset${g ? ' · ' + esc(g.c.title) : ''}</span>
        <b class="tt-title">${esc(d.title)}</b><span class="tt-when">${icon('calendar', 'sm')}${period(d.start_utc, d.end_utc)}</span>
        ${d.summary ? `<p class="tt-sum">${esc(d.summary)}</p>` : ''}
        <span class="tt-facts"><span>${icon('film', 'sm')}${plural(d.sessions, 'session')}</span><span>${icon('clock', 'sm')}${recorded(hours(d))}</span>
          ${d.labels ? `<span>${icon('tag', 'sm')}${plural(d.labels, 'labelled object')}</span>` : ''}
          ${d.width ? `<span>${icon('camera', 'sm')}${d.width}×${d.height} · ${d.fps} fps</span>` : ''}${d.platform ? `<span>${icon({aircraft: 'plane', balloon: 'balloon', satellite: 'satellite'}[d.platform] || 'telescope', 'sm')}${esc(d.platform)}</span>` : ''}</span>
        ${open ? foot('d', d.id, [[href(d), cap(hint), 'arrow-right'], ...(g ? [['/c/' + g.c.id, 'Its campaign', 'calendar-range']] : [])]) : hintOf('d', d.id)}</div>`;
    }
    const g = camps.find(g => g.c.id === id), c = g.c, h = g.ds.reduce((a, d) => a + hours(d), 0);
    return `<div class="tt-body"><span class="tt-kind" style="--c:var(${g.color})"><i></i>Campaign</span><b class="tt-title">${esc(c.title)}</b>
      <span class="tt-when">${icon('calendar', 'sm')}${period(g.a, g.b)}${c.place ? ` <span class="sep"></span>${icon('map-pin', 'sm')}${esc(c.place)}` : ''}</span>
      ${c.summary ? `<p class="tt-sum">${esc(c.summary)}</p>` : ''}
      <span class="tt-facts"><span>${icon('database', 'sm')}${plural(g.ds.length, 'dataset')}</span><span>${icon('film', 'sm')}${plural(g.ds.reduce((a, d) => a + d.sessions, 0), 'session')}</span>
        <span>${icon('clock', 'sm')}${recorded(h)}</span>${(c.team || []).length ? `<span>${icon('users', 'sm')}${esc(c.team.join(', '))}</span>` : ''}</span>
      <ul class="tt-list">${g.ds.slice(0, 6).map(d => `<li><i style="--c:var(${g.color})"></i>${esc(d.title)}<span>${esc(period(d.start_utc, d.end_utc))}</span></li>`).join('')}
        ${g.ds.length > 6 ? `<li class="more">and ${plural(g.ds.length - 6, 'other dataset')}</li>` : ''}</ul>
      ${open ? foot('c', c.id, [['/c/' + c.id, 'The page of the campaign', 'arrow-right']]) : hintOf('c', c.id)}</div>`;
  }, {pin: true, onMap: onMap && onMap.show});
  return {
    dim(keep) {   // the datasets the filters of the list leave out, faded
      dimmed.clear();
      for (const d of ds) if (!keep(d)) dimmed.add(d.id);
      if (st.k) st.redraw();
    },
  };
}

// ---- the page of a campaign: one line per dataset, its nights on it ----
export function lanes(host, camp, title = 'Nights of the campaign') {
  const ds = camp.datasets.filter(d => d.start_utc != null);
  if (!ds.length) { host.hidden = true; return; }
  const [a, b] = campaignSpan(camp, ds);
  const pad = Math.max(DAY / 2, (b - a) * .06);
  const t0 = Math.floor((a - pad) / DAY) * DAY, t1 = Math.ceil((b + pad) / DAY) * DAY;
  const st = frame(host, {t0, t1, events: Object.values(camp.events || {}), title, names: true,
                          legend: `<span><i class="sw pill"></i>night (session)</span><span><i class="sw ev"></i>event</span>`});
  const LH = 34, AX = 46, EV = 26, top = AX + EV + 8;
  const color = i => PALETTE[i % PALETTE.length];
  st.side.innerHTML = `<div style="height:${top}px"></div>` + ds.map((d, i) => `<a class="tl-name" href="/d/${esc(d.id)}" style="height:${LH}px;--c:var(${color(i)})"
      title="${esc(d.title)}"><i></i><span>${esc(d.title)}</span></a>`).join('');
  st.draw = () => {
    let html = '';
    ds.forEach((d, i) => {
      const y = top + i * LH;
      html += `<span class="tl-lane" style="top:${y}px;height:${LH}px"></span>`;
      for (const s of d.nights) {
        if (s.start_utc == null) continue;
        const x = st.X(s.start_utc), w = Math.max(8, st.X(s.end_utc) - x);
        html += `<a class="tl-pill night" data-tip="${esc(d.id)}/${esc(s.id)}" href="/d/${esc(d.id)}${d.viewer === false ? '' : '/' + esc(s.id)}" style="left:${x.toFixed(1)}px;top:${y + (LH - 18) / 2}px;width:${w.toFixed(1)}px;--c:var(${color(i)})"
          aria-label="${esc(d.title)}, ${esc(s.title || s.id)}: ${d.viewer === false ? 'its dataset' : 'open the viewer'}">${w > st.text(s.title || s.id) + 14 ? `<span>${esc(s.title || s.id)}</span>` : ''}</a>`;
      }
    });
    const ax = st.axis();
    st.plane.style.width = ax.w + 'px'; st.plane.style.height = (top + ds.length * LH + 6) + 'px';
    st.plane.innerHTML = `<div class="tl-axis">${ax.html}</div>${st.events(AX)}${html}`;
  };
  st.tips(el => {
    const [did, sid] = el.dataset.tip.split('/'), i = ds.findIndex(d => d.id === did), d = ds[i], s = d.nights.find(x => x.id === sid);
    return `<div class="tt-body"><span class="tt-kind" style="--c:var(${color(i)})"><i></i>${esc(d.title)}</span><b class="tt-title">${esc(s.title || s.id)}</b>
      <span class="tt-when">${icon('clock', 'sm')}${period(s.start_utc, s.end_utc)} · ${hm(s.start_utc)} → ${hm(s.end_utc)} UTC</span>
      <span class="tt-facts"><span>${icon('film', 'sm')}${num(s.frames)} frames</span><span>${icon('clock', 'sm')}${recorded(s.fps ? s.frames / s.fps / 3600 : (s.end_utc - s.start_utc) / 3600)}</span>
        ${s.labels ? `<span>${icon('tag', 'sm')}${plural(s.labels, 'labelled object')}</span>` : ''}</span>
      <span class="tt-hint">${icon('circle-play', 'sm')}${touch() ? 'Touch again: open the viewer' : 'Click: open the viewer'}</span></div>`;
  });
}
