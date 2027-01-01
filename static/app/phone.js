// ---------------- The page on a phone (static/ui/phone.css): what the styles cannot do alone ----------------
// - a table of the page is shown as cards, one per line: each cell is given the title of its column (data-th), which
//   the styles write before it;
// - a finger cannot hover: a long press on anything that has an explanation (title) shows it in a bubble; a short
//   tap does so too on what is not a control;
// - the timeline of the Viewer is driven with a mouse (press and drag to move, wheel to zoom, double click to see
//   everything): the fingers are translated into that mouse, so that the Viewer itself does not change. One finger
//   moves, two fingers pinch to zoom, two quick taps show everything.
const PH = {mq: null, t: null, press: null, tip: null, hide: null};
// lists and grids that scroll in their frame instead; the table of a bubble (.pop: timings of an image, what the USB
// devices ask) stays a table: it is small, and written again each second, which made it jump between the two shapes
const KEEP = '#r_list, #logUnits, .setsnd, .tile table, .pop table, [style*="table-layout"], .nostack';
const CONTROL = 'button, a, input, select, textarea, label, summary, [role=button], canvas, tr.unitrow';

function label() {   // gives the cells the title of their column
  PH.t = null;
  if (!PH.mq.matches) return;
  for (const tb of document.querySelectorAll('main table')) {
    if (tb.matches(KEEP)) continue;
    const head = [...tb.rows].find(r => r.cells.length && [...r.cells].every(c => c.tagName === 'TH'));
    const names = head ? [...head.cells].map(c => c.textContent.trim()) : [];
    if (!tb.classList.contains('stack')) tb.classList.add('stack');
    if (head && !head.classList.contains('stackhead')) head.classList.add('stackhead');
    for (const r of tb.rows) {
      if (r === head) continue;
      [...r.cells].forEach((c, i) => {
        const n = c.colSpan > 1 ? '' : names[i] || '';
        if ((c.dataset.th || '') !== n) { if (n) c.dataset.th = n; else delete c.dataset.th; }
      });
    }
  }
}
function later() { if (!PH.t) PH.t = setTimeout(label, 150); }
// What changed in the page. A table written again (the services, the networks: at each refresh) is named at once,
// before it is drawn: named later, its cards were seen without their titles, then with them (they jumped). Anything
// else waits, as the tables are all read each time.
const TABLE = 'table, thead, tbody, tr';
function changed(muts) {
  if (!PH.mq.matches) return;
  const now = muts.some(m => (m.target.closest && m.target.closest(TABLE)) ||
    [...m.addedNodes].some(n => n.nodeType === 1 && (n.matches(TABLE) || n.querySelector('table'))));
  if (now) { clearTimeout(PH.t); label(); } else later();
}

function tipShow(el) {
  const text = el.getAttribute('title') || el.dataset.t0;
  if (!text) return;
  PH.tip.textContent = text;
  PH.tip.hidden = false;
  clearTimeout(PH.hide);
  PH.hide = setTimeout(tipHide, 8000);
}
function tipHide() { clearTimeout(PH.hide); PH.tip.hidden = true; }
function explained(e) { return e.target.closest ? e.target.closest('[title]:not([title=""])') : null; }

function mouse(type, t, target) {
  target.dispatchEvent(new MouseEvent(type, {bubbles: true, cancelable: true, view: window, clientX: t.clientX, clientY: t.clientY, button: 0}));
}
function fingers(c) {   // c: the canvas of the timeline
  let down = false, pinch = 0, lastTap = 0;
  const gap = e => Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY);
  const up = t => { if (down) { down = false; mouse('mouseup', t, window); } };
  c.addEventListener('touchstart', e => {
    if (e.touches.length === 2) { up(e.touches[0]); pinch = gap(e); return; }
    if (e.touches.length !== 1) return;
    down = true; mouse('mousedown', e.touches[0], c);
  }, {passive: true});
  c.addEventListener('touchmove', e => {
    if (e.touches.length === 2 && pinch) {
      const g = gap(e), k = g / pinch;
      if (k < 1.25 && k > 0.8) return;   // one step of the wheel per quarter of the spread
      pinch = g;
      c.dispatchEvent(new WheelEvent('wheel', {bubbles: true, cancelable: true, deltaY: k > 1 ? -100 : 100,
        clientX: (e.touches[0].clientX + e.touches[1].clientX) / 2, clientY: (e.touches[0].clientY + e.touches[1].clientY) / 2}));
    } else if (down && e.touches.length === 1) mouse('mousemove', e.touches[0], window);
  }, {passive: true});
  const end = e => {
    if (e.touches.length < 2) pinch = 0;
    if (!down || e.touches.length) return;
    up(e.changedTouches[0]);
    if (e.cancelable) e.preventDefault();   // no second, simulated mouse press after the fingers
    const now = e.timeStamp;
    if (now - lastTap < 320) { lastTap = 0; mouse('dblclick', e.changedTouches[0], c); } else lastTap = now;
  };
  c.addEventListener('touchend', end, {passive: false});
  c.addEventListener('touchcancel', end, {passive: false});
}

export function init() {
  PH.mq = matchMedia('(max-width: 700px)');
  PH.tip = Object.assign(document.createElement('div'), {id: 'phTip', hidden: true});
  PH.tip.setAttribute('role', 'status');
  document.body.appendChild(PH.tip);
  new MutationObserver(changed).observe(document.querySelector('main'), {childList: true, subtree: true});
  PH.mq.addEventListener('change', later);
  later();
  if (document.querySelector('#r_tl')) fingers(document.querySelector('#r_tl'));
  // explanations, for a finger only (a mouse hovers)
  document.addEventListener('pointerdown', e => {
    if (!PH.tip.hidden && !PH.tip.contains(e.target)) tipHide();
    clearTimeout(PH.press);
    if (e.pointerType !== 'touch' || !PH.mq.matches) return;
    const el = explained(e);
    if (el) PH.press = setTimeout(() => tipShow(el), 550);
  }, {passive: true});
  for (const ev of ['pointerup', 'pointercancel', 'pointermove', 'scroll'])
    document.addEventListener(ev, e => { if (ev !== 'pointermove' || Math.abs(e.movementX) + Math.abs(e.movementY) > 6) clearTimeout(PH.press); }, {passive: true, capture: true});
  document.addEventListener('click', e => {
    if (!PH.mq.matches || !e.target.closest || e.target.closest(CONTROL)) return;
    const el = explained(e);
    if (el && !el.matches(CONTROL) && !el.querySelector(CONTROL)) tipShow(el);
  });
  document.addEventListener('contextmenu', e => { if (PH.mq.matches && !PH.tip.hidden) e.preventDefault(); });   // the long press itself
}
