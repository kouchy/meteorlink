// The map of the places of MeteorLink Catalog: where the campaigns (and the datasets that say where they were
// recorded) are. A small map of its own (no library): Web Mercator, dragged with the mouse or a finger, zoomed with
// its buttons or Ctrl / ⌘ + wheel (the wheel alone scrolls the page, as on the timelines).
// The tiles come from the address [map] of catalog.toml gives (the only other source of images the site allows);
// without one, the land of the world (Natural Earth 1:110m, public domain, embedded) under a grid of latitudes and
// longitudes: coasts to see where the places are, not a map to read (it stays coarse when zoomed in).
import { icon } from '/ui/icons.js';
import { LAND } from '/catalog/world.js';   // the land of the world (Natural Earth 1:110m), under the grid
import { makeGlobe } from '/catalog/globe.js';   // the view "3D": the Earth in WebGL
import { campaignSpan } from '/catalog/timeline.js';   // when a campaign was, as the timeline draws it

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

const TILE = 256;
const MAXLAT = 85.05112878;
const wx = lon => (lon + 180) / 360;                                   // 0..1 across the world
const wy = lat => {                                                     // 0..1 down the world (Mercator)
  const s = Math.sin(Math.max(-MAXLAT, Math.min(MAXLAT, lat)) * Math.PI / 180);
  return .5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI);
};
const lonOf = x => x * 360 - 180;
const latOf = y => 180 / Math.PI * Math.atan(Math.sinh(Math.PI * (1 - 2 * y)));

// host: an element (its content is replaced). points: [{lat, lon, title, href, kind ('campaign' | 'dataset'), sub}].
// tiles: {tiles, attribution, max_zoom} or null. Returns {fit(), only(a, b)} or null when no point has coordinates:
// only(a, b) shows the places of that period only (seconds UTC; null: all), as the timeline above shows it.
const MAPS = new Set();   // WeakRefs to the hosts of the maps made (theme changes)
new MutationObserver(() => {
  for (const r of MAPS) {
    const h = r.deref();
    if (!h || !h.isConnected || !h._repaint) MAPS.delete(r); else h._repaint();
  }
}).observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});

export function placesMap(host, points, {tiles = null, title = 'Places', note = ''} = {}) {
  points = points.filter(p => Number.isFinite(p.lat) && Number.isFinite(p.lon));
  if (!points.length) { host.hidden = true; return null; }
  host.hidden = false;
  const maxZ = tiles ? Math.min(22, tiles.max_zoom || 19) : 14;
  host.innerHTML = `<div class="tl-bar"><h2>${icon('map-pin', 'sm')}${esc(title)}</h2>
      <span class="tl-legend"></span>
      <span class="spacer"></span><span class="seg" role="group" aria-label="What the map shows first">
      <button type="button" data-mv="places" title="Framed on the places">${icon('map-pin', 'sm')}Places</button>
      <button type="button" data-mv="world" title="The whole world">${icon('orbit', 'sm')}World</button>
      <button type="button" data-mv="globe" title="The Earth in 3D: drag to turn it">${icon('circle', 'sm')}3D</button></span>
      <span class="tl-zoom" role="group" aria-label="Zoom">
      <button class="btn hicon small" type="button" data-mz="-1" title="Zoom out">${icon('zoom-out', 'sm')}</button>
      <button class="btn small" type="button" data-mz="0" title="Back to the view chosen (places or world)">${icon('maximize', 'sm')}All</button>
      <button class="btn hicon small" type="button" data-mz="1" title="Zoom in (or ⌘/Ctrl + wheel)">${icon('zoom-in', 'sm')}</button></span></div>
    <div class="mapv${tiles ? '' : ' grid'}" tabindex="0" aria-label="Map: drag to move, + and − to zoom">
      <div class="map-tiles"></div><svg class="map-grid" aria-hidden="true"></svg><canvas class="map-globe" hidden></canvas><div class="map-pins"></div><div class="map-pop" hidden></div><p class="map-empty" hidden></p>
      <span class="map-attr">${tiles ? esc(tiles.attribution) : 'Land: Natural Earth (public domain) · Mercator'}</span></div>
    <div class="mapsplit" role="separator" aria-orientation="horizontal" aria-label="Height of the map" tabindex="0"
      title="Drag to make the map taller or shorter (↑ / ↓ too; double-click: its usual height)"></div>`;
  const box = host.querySelector('.mapv'), tl = host.querySelector('.map-tiles'), grid = host.querySelector('.map-grid'),
        pins = host.querySelector('.map-pins'), pop = host.querySelector('.map-pop');
  const st = {z: 2, cx: .5, cy: .5};   // zoom; the centre, in world units (0..1)
  let fitted = false;   // fitted to the places once the map has its width (it may have none yet when made)
  let span = null;      // [a, b]: the period the timeline shows; the places of other times are not drawn
  const inPeriod = () => span ? points.filter(p => p.a == null || (p.b >= span[0] && p.a <= span[1])) : points;
  const legend = () => {
    const n = inPeriod().length, all = points.length, many = k => k === 1 ? 'one place' : k + ' places';
    host.querySelector('.tl-legend').textContent = note || (n === all ? many(all) : `${n} of ${many(all)} · those of the period shown above`);
    const e = host.querySelector('.map-empty');   // nothing to draw: said on the map, not left blank
    e.hidden = n > 0;
    e.textContent = n ? '' : 'No place in the period the timeline shows: its datasets do not say where they were recorded. '
      + 'Zoom out the timeline, or move it, to see the others.';
  };
  let hl = null, hlTimer = 0;   // the href of the place shown by "Show on the map", marked a while
  legend();
  let view = ['world', 'globe'].includes(localStorage.getItem('catalog_map_view')) ? localStorage.getItem('catalog_map_view') : 'places';   // what it shows first, kept
  const gcv = host.querySelector('.map-globe'), gs = {lon: 0, lat: 20, zoom: 1};   // the globe: the point in the middle, its zoom
  let G;   // made when first shown (null: no WebGL here, the button says so)
  const globe = () => { if (G === undefined) G = makeGlobe(gcv); return G; };
  const gst = () => {   // its state for globe.js: the longitude back in -180..180 (turned many times, it would leave the textures)
    gs.lon = ((gs.lon + 180) % 360 + 360) % 360 - 180;
    return Object.assign({W: W(), H: H()}, gs);
  };
  if (view === 'globe' && !globe()) view = 'world';
  const W = () => box.clientWidth, H = () => box.clientHeight, world = () => TILE * 2 ** st.z;
  const px = (x, y) => [(x - st.cx) * world() + W() / 2, (y - st.cy) * world() + H() / 2];

  function fit() {
    if (view === 'globe') {   // the whole Earth, the places in the middle (their mean direction)
      let x = 0, y = 0, z = 0;
      for (const p of points) { const a = p.lat * Math.PI / 180, b = p.lon * Math.PI / 180; x += Math.cos(a) * Math.cos(b); y += Math.cos(a) * Math.sin(b); z += Math.sin(a); }
      gs.lon = Math.atan2(y, x) * 180 / Math.PI; gs.lat = Math.max(-60, Math.min(60, Math.atan2(z, Math.hypot(x, y)) * 180 / Math.PI)); gs.zoom = 1;
      fitted = true;
      draw();
      return;
    }
    if (view === 'world') {   // the whole width of the world at the largest zoom where it fits, centred on the latitudes people live at
      st.z = Math.max(1, Math.floor(Math.log2(Math.max(1, W()) / TILE)));
      st.cx = .5; st.cy = wy(25);
      fitted = true;
      draw();
      return;
    }
    const xs = points.map(p => wx(p.lon)), ys = points.map(p => wy(p.lat));
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    st.cx = (x0 + x1) / 2; st.cy = (y0 + y1) / 2;
    const span = Math.max((x1 - x0) * TILE / Math.max(1, W() - 120), (y1 - y0) * TILE / Math.max(1, H() - 80));
    st.z = span > 0 ? Math.max(1, Math.min(Math.floor(Math.log2(1 / span)), tiles ? 13 : 12)) : (tiles ? 9 : 6);
    fitted = true;
    draw();
  }
  function zoomAt(dz, mx = W() / 2, my = H() / 2) {
    if (view === 'globe') { gs.zoom = Math.max(1, Math.min(40, gs.zoom * (dz > 0 ? 1.4 : 1 / 1.4) ** Math.abs(dz))); draw(); return; }
    const z = Math.max(1, Math.min(maxZ, st.z + dz));
    if (z === st.z) return;
    const ax = st.cx + (mx - W() / 2) / world(), ay = st.cy + (my - H() / 2) / world();   // the point under the mouse stays
    st.z = z;
    st.cx = ax - (mx - W() / 2) / world(); st.cy = ay - (my - H() / 2) / world();
    draw();
  }
  function clamp() {
    st.cy = Math.max(Math.min(.5, H() / 2 / world()), Math.min(1 - Math.min(.5, H() / 2 / world()), st.cy));
    st.cx = ((st.cx % 1) + 1) % 1;
  }
  function drawTiles() {
    const n = 2 ** st.z, [ox, oy] = px(0, 0), out = [];
    const tx0 = Math.floor(-ox / TILE), tx1 = Math.floor((W() - ox) / TILE), ty0 = Math.max(0, Math.floor(-oy / TILE)), ty1 = Math.min(n - 1, Math.floor((H() - oy) / TILE));
    for (let ty = ty0; ty <= ty1; ty++) for (let tx = tx0; tx <= tx1; tx++) {
      const x = ((tx % n) + n) % n;
      const src = tiles.tiles.replace('{z}', st.z).replace('{x}', x).replace('{y}', ty);
      out.push(`<img src="${esc(src)}" alt="" draggable="false" loading="lazy" style="left:${Math.round(ox + tx * TILE)}px;top:${Math.round(oy + ty * TILE)}px">`);
    }
    tl.innerHTML = out.join('');
  }
  function land() {   // the land, one path for each copy of the world in view (the map wraps east-west)
    const [ox, oy] = px(0, 0), Wd = world(), out = [];
    for (let k = Math.floor(-ox / Wd); k <= Math.floor((W() - ox) / Wd); k++) {
      const x0 = ox + k * Wd;
      let d = '';
      for (const r of LAND) {
        for (let i = 0; i < r.length; i += 2) d += (i ? 'L' : 'M') + (x0 + wx(r[i]) * Wd).toFixed(1) + ' ' + (oy + wy(r[i + 1]) * Wd).toFixed(1);
        d += 'Z';
      }
      out.push(`<path class="land" d="${d}"/>`);
    }
    return out.join('');
  }
  function drawGrid() {   // every 30, 10, 5, 2, 1, 0.5... degrees, as the zoom allows (about 80 px apart)
    const degPx = world() / 360, step = [30, 10, 5, 2, 1, .5, .2, .1, .05, .02, .01].find(s => s * degPx < 160) || 30;
    const lo0 = lonOf(st.cx - W() / 2 / world()), lo1 = lonOf(st.cx + W() / 2 / world());
    const la1 = latOf(Math.max(0, st.cy - H() / 2 / world())), la0 = latOf(Math.min(1, st.cy + H() / 2 / world()));
    const out = [], dec = step < 1 ? (step < .1 ? 2 : 1) : 0, fmt = (v, p, n) => `${Math.abs(v).toFixed(dec)}°${v === 0 ? '' : v > 0 ? p : n}`;
    for (let lo = Math.ceil(lo0 / step) * step; lo <= lo1; lo += step) {
      const [x] = px(wx(((lo + 540) % 360) - 180) + Math.floor((lo + 180) / 360), 0);
      out.push(`<line x1="${x}" y1="0" x2="${x}" y2="${H()}" class="${Math.abs(lo % 360) < 1e-9 ? 'g0' : ''}"/><text x="${x + 3}" y="${H() - 4}">${fmt(((lo + 540) % 360) - 180, 'E', 'W')}</text>`);
    }
    for (let la = Math.ceil(la0 / step) * step; la <= la1; la += step) {
      const [, y] = px(0, wy(la));
      out.push(`<line x1="0" y1="${y}" x2="${W()}" y2="${y}" class="${Math.abs(la) < 1e-9 ? 'g0' : ''}"/><text x="4" y="${y - 3}">${fmt(la, 'N', 'S')}</text>`);
    }
    grid.setAttribute('viewBox', `0 0 ${W()} ${H()}`);
    grid.innerHTML = land() + out.join('');
  }
  function drawPins() {   // the places closer than 18 px at this zoom are one pin: a list when clicked
    const groups = [];
    for (const p of inPeriod()) {
      let x, y;
      if (view === 'globe') {   // on the globe: only the places on the side seen
        const q = G.project(p.lat, p.lon, gst());
        if (!q) continue;
        [x, y] = q;
      } else {
        [x, y] = px(wx(p.lon), wy(p.lat));
        x -= Math.round((x - W() / 2) / world()) * world();   // the copy of the world nearest the centre
      }
      const g = groups.find(g => Math.hypot(g.x - x, g.y - y) < 18);
      if (g) g.ps.push(p); else groups.push({x, y, ps: [p]});
    }
    pins.innerHTML = groups.filter(g => g.x > -40 && g.x < W() + 40 && g.y > -40 && g.y < H() + 40).map((g, i) => {
      const p = g.ps[0], many = g.ps.length > 1, camp = g.ps.some(q => q.kind === 'campaign'), on = hl && g.ps.some(q => q.href === hl);
      return `<a class="map-pin${camp ? ' camp' : ''}${on ? ' hl' : ''}" style="left:${g.x}px;top:${g.y}px" href="${many ? '#' : esc(p.href)}" data-pg="${i}"
          title="${esc(g.ps.map(q => q.title).join(' · '))}"><span class="dot${many ? ' n' : ''}">${many ? g.ps.length : ''}</span><span class="lbl">${esc(many ? `${p.title} +${g.ps.length - 1}` : p.title)}</span></a>`;
    }).join('');
    const shown = groups.filter(g => g.x > -40 && g.x < W() + 40 && g.y > -40 && g.y < H() + 40);
    spread(shown);
    for (const a of pins.querySelectorAll('[data-pg]')) a.onclick = e => {
      const g = shown[+a.dataset.pg];
      if (g.ps.length === 1) return;
      e.preventDefault();
      pop.innerHTML = g.ps.map(q => `<a href="${esc(q.href)}">${icon(q.kind === 'campaign' ? 'map-pin' : 'database', 'sm')}${esc(q.title)}${q.sub ? `<span class="muted">${esc(q.sub)}</span>` : ''}</a>`).join('');
      pop.style.left = Math.min(W() - 260, Math.max(4, g.x + 10)) + 'px'; pop.style.top = Math.min(H() - 40, Math.max(4, g.y + 10)) + 'px';
      pop.hidden = false;
    };
  }
  // the names of the pins never cover each other nor another pin: each one, in order of importance (the place shown
  // by "Show on the map", the campaigns, the groups, the rest), takes the first free place among right, left, above,
  // below of its pin; with none free it is hidden (shown when its pin has the pointer or the focus, and in its title)
  function spread(shown) {
    const els = [...pins.querySelectorAll('.map-pin')];
    if (els.length > 300) return;   // a crowd: as they are (not measured at every frame)
    const items = els.map((a, i) => {
      const l = a.querySelector('.lbl'), d = a.querySelector('.dot');
      l.style.translate = ''; l.classList.remove('hid');
      return {a, l, i, d: d.getBoundingClientRect(), r: l.getBoundingClientRect(),
              rank: (a.classList.contains('hl') ? 0 : 10) + (a.classList.contains('camp') ? 0 : 2) + (shown[i] && shown[i].ps.length > 1 ? 0 : 1)};
    });
    const o = pins.getBoundingClientRect(), pad = 3;
    const box = (r, dx, dy) => ({x0: r.left - o.left + dx - pad, y0: r.top - o.top + dy - pad, x1: r.right - o.left + dx + pad, y1: r.bottom - o.top + dy + pad});
    const hit = (a, b) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
    const taken = items.map(it => box(it.d, 0, 0));   // every dot is in the way of the names
    const w = W(), h = H();
    for (const it of items.sort((a, b) => a.rank - b.rank || a.i - b.i)) {
      const r = it.r, lw = r.width, lh = r.height, dw = it.d.width, gap = r.left - it.d.right;
      const left = -(lw + dw + 2 * gap);   // the other side of the dot
      const tries = [[0, 0], [left, 0], [0, -lh - 2], [0, lh + 2], [left, -lh - 2], [left, lh + 2], [0, -2 * lh - 4], [0, 2 * lh + 4]];
      const ok = tries.find(([dx, dy]) => {
        const b = box(r, dx, dy);
        return b.x0 >= -pad && b.x1 <= w + pad && b.y0 >= -pad && b.y1 <= h + pad && !taken.some((t, k) => k !== it.i && hit(b, t));   // its own dot aside
      });
      if (!ok) { it.l.classList.add('hid'); continue; }
      if (ok[0] || ok[1]) it.l.style.translate = `${ok[0]}px ${ok[1]}px`;
      taken.push(box(r, ok[0], ok[1]));
    }
  }
  function draw() {
    if (!W()) return;
    if (!fitted) { fit(); return; }
    pop.hidden = true;
    const g3 = view === 'globe' && globe();
    box.classList.toggle('g3', !!g3); gcv.hidden = !g3;
    if (!tiles || g3) host.querySelector('.map-attr').textContent = 'Land: Natural Earth (public domain) · ' + (g3 ? 'the globe seen from afar' : 'Mercator');
    if (g3) G.draw(gst());
    else { clamp(); if (tiles) drawTiles(); else drawGrid(); }
    drawPins();
    for (const b of host.querySelectorAll('[data-mv]')) b.setAttribute('aria-pressed', String(b.dataset.mv === view));
    for (const b of host.querySelectorAll('[data-mz]')) b.disabled = g3 ? (+b.dataset.mz > 0 ? gs.zoom >= 40 : +b.dataset.mz < 0 ? gs.zoom <= 1 : false)
      : +b.dataset.mz > 0 ? st.z >= maxZ : +b.dataset.mz < 0 ? st.z <= 1 : false;
  }
  for (const b of host.querySelectorAll('[data-mz]')) b.onclick = () => +b.dataset.mz ? zoomAt(+b.dataset.mz) : fit();
  for (const b of host.querySelectorAll('[data-mv]')) b.onclick = () => {
    if (b.dataset.mv === 'globe' && !globe()) { b.disabled = true; b.title = 'This browser cannot draw in 3D (no WebGL)'; return; }
    view = b.dataset.mv; localStorage.setItem('catalog_map_view', view); fit();
  };
  // the wheel and the pinch of a trackpad (many small steps): the zoom follows the size of the gesture, summed and
  // drawn once a frame. The globe zooms smoothly (a notch of a wheel, about x1.2); the flat map changes level every
  // notch (its tiles have levels).
  let wheelSum = 0, wheelAt = [0, 0], wheelFrame = 0, flatSum = 0;
  box.addEventListener('wheel', e => {
    if (!(e.ctrlKey || e.metaKey)) return;
    e.preventDefault();
    const r = box.getBoundingClientRect();
    wheelSum += Math.max(-100, Math.min(100, e.deltaMode ? e.deltaY * 33 : e.deltaY));   // lines -> pixels; one step bounded
    wheelAt = [e.clientX - r.left, e.clientY - r.top];
    if (wheelFrame) return;
    wheelFrame = requestAnimationFrame(() => {
      wheelFrame = 0;
      const d = wheelSum;
      wheelSum = 0;
      if (view === 'globe') {
        gs.zoom = Math.max(1, Math.min(40, gs.zoom * Math.exp(-d * .002)));
        draw();
        return;
      }
      flatSum += d;
      const steps = Math.trunc(flatSum / 100);   // a notch of a wheel (about 100) or a whole pinch: one level
      if (!steps) return;
      flatSum -= steps * 100;
      zoomAt(-steps, wheelAt[0], wheelAt[1]);
    });
  }, {passive: false});
  box.addEventListener('keydown', e => {
    const k = {'+': 1, '=': 1, '-': -1, '_': -1}[e.key], mv = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[e.key];
    if (k) { zoomAt(k); e.preventDefault(); }
    else if (mv && view === 'globe') { gs.lon += mv[0] * 10 / gs.zoom; gs.lat = Math.max(-85, Math.min(85, gs.lat - mv[1] * 10 / gs.zoom)); draw(); e.preventDefault(); }
    else if (mv) { st.cx += mv[0] * 80 / world(); st.cy += mv[1] * 80 / world(); draw(); e.preventDefault(); }
  });
  let drag = null;
  box.addEventListener('pointerdown', e => {
    if (e.button !== 0 || e.target.closest('.map-pin, .map-pop')) return;
    drag = {x: e.clientX, y: e.clientY, cx: st.cx, cy: st.cy, lon: gs.lon, lat: gs.lat, moved: false};
    box.setPointerCapture(e.pointerId);
  });
  box.addEventListener('pointermove', e => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
    if (view === 'globe' && G) {   // the globe turns under the mouse: a point keeps about under it
      const R = G.radius(gst());
      gs.lon = drag.lon - dx / R * 180 / Math.PI; gs.lat = Math.max(-85, Math.min(85, drag.lat + dy / R * 180 / Math.PI));
    } else { st.cx = drag.cx - dx / world(); st.cy = drag.cy - dy / world(); }
    draw();
  });
  const end = () => { drag = null; };
  box.addEventListener('pointerup', end); box.addEventListener('pointercancel', end);
  // its height: the bar under it, dragged (kept per map: the home page, the page of a campaign...)
  const split = host.querySelector('.mapsplit'), hKey = 'catalog_map_h_' + (host.id || 'map');
  const setH = h => { if (h == null) { box.style.height = ''; localStorage.removeItem(hKey); return; }
    h = Math.round(Math.max(160, Math.min(window.innerHeight * .85, h))); box.style.height = h + 'px'; localStorage.setItem(hKey, String(h)); };
  if (+localStorage.getItem(hKey)) box.style.height = Math.max(160, +localStorage.getItem(hKey)) + 'px';
  let sd = null;
  split.addEventListener('pointerdown', e => { sd = {y: e.clientY, h: box.getBoundingClientRect().height}; split.setPointerCapture(e.pointerId); split.classList.add('on'); e.preventDefault(); });
  split.addEventListener('pointermove', e => { if (sd) setH(sd.h + e.clientY - sd.y); });
  const sEnd = () => { sd = null; split.classList.remove('on'); };
  split.addEventListener('pointerup', sEnd); split.addEventListener('pointercancel', sEnd);
  split.addEventListener('dblclick', () => setH(null));
  split.addEventListener('keydown', e => { const d = {ArrowUp: -24, ArrowDown: 24}[e.key]; if (d) { setH(box.getBoundingClientRect().height + d); e.preventDefault(); } });
  new ResizeObserver(() => draw()).observe(box);
  // the globe is painted in the colours of the theme (a texture, not CSS): painted again when the theme changes. One
  // observer for the page; each map holds its own callback (host._repaint): a map gone keeps nothing alive
  host._repaint = () => { if (view === 'globe' && G) requestAnimationFrame(draw); };
  MAPS.add(new WeakRef(host));
  requestAnimationFrame(() => { if (W()) fit(); });   // else when the map gets its width (ResizeObserver)
  const at = href => points.find(p => p.href === href);
  return {fit, only(a, b) {
    const s = a == null ? null : [a, b];
    if (JSON.stringify(s) === JSON.stringify(span)) return;
    span = s; legend(); if (W() && fitted) drawPins();
  },
  has: href => !!at(href),   // a place for this page ('/c/<id>', '/d/<id>')
  show(href) {   // that place in the middle of the map, marked a while; the map brought into the window
    const p = at(href);
    if (!p) return false;
    if (span && p.a != null && !(p.b >= span[0] && p.a <= span[1])) span = null;   // out of the period shown: all the places
    if (view === 'globe' && globe()) { gs.lon = p.lon; gs.lat = Math.max(-85, Math.min(85, p.lat)); gs.zoom = Math.max(gs.zoom, 2); }
    else { st.cx = wx(p.lon); st.cy = wy(p.lat); st.z = Math.max(st.z, Math.min(maxZ, tiles ? 9 : 5)); }
    fitted = true; hl = href; legend(); draw();
    clearTimeout(hlTimer); hlTimer = setTimeout(() => { hl = null; drawPins(); }, 8000);
    host.scrollIntoView({block: 'nearest', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
    return true;
  }};
}

// The places of a catalog: the campaigns that say where they were, and the datasets whose position says it and whose
// campaign does not (cat: /api/catalog). only: the id of a campaign (its page): it and its datasets.
const when = ([a, b]) => a != null ? {a, b: b ?? a} : {};   // a, b: when it was (seconds UTC), for only() of the map

export function placesOf(cat, only = null) {
  const out = [], camps = cat.campaigns || {};
  for (const [id, c] of Object.entries(camps)) {
    if (only && id !== only) continue;
    if (Number.isFinite(c.latitude) && Number.isFinite(c.longitude))
      out.push(Object.assign({lat: c.latitude, lon: c.longitude, title: c.title, href: '/c/' + id, kind: 'campaign', sub: c.place || ''},
        when(campaignSpan(c, (cat.datasets || []).filter(d => d.campaign === id && d.start_utc != null)))));
  }
  for (const d of cat.datasets || []) {
    if (only && d.campaign !== only) continue;
    const c = camps[d.campaign];
    if (!only && c && Number.isFinite(c.latitude)) continue;   // its campaign stands for it on the map of the catalog
    if (Number.isFinite(d.lat) && Number.isFinite(d.lon)) out.push(Object.assign({lat: d.lat, lon: d.lon, title: d.title, href: '/d/' + d.id, kind: 'dataset', sub: d.platform || ''},
      when([d.start_utc, d.end_utc])));
  }
  return out;
}
