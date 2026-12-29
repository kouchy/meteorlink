import {$} from './core.js';

// ---- date and time picker ------------------------------------------------------------------------------------------
// The calendar of the browser cannot be styled (it stays white or blue under the red light of the observing site): the
// fields keep a typed value YYYY-mm-ddTHH:MM:SS and get a button that opens a bubble of the page, drawn with the tokens
// of the theme. A date is handled as six numbers without time zone: the field says what zone it is read in.
export function dtVal(el) { const v = (el.value || '').trim().replace(' ', 'T'); return /T\d\d:\d\d$/.test(v) ? v + ':00' : v; }   // always with its seconds
export const dtParse = v => { const m = /^(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d)(?::(\d\d))?)?$/.exec((v || '').trim()); return m ? m.slice(1).map(x => +(x || 0)) : null; };
const dtFmt = a => `${a[0]}-${String(a[1]).padStart(2, '0')}-${String(a[2]).padStart(2, '0')}T` + a.slice(3).map(x => String(x).padStart(2, '0')).join(':');
export const dtUtcNow = () => dtParse(new Date().toISOString().slice(0, 19));
const DT = {el: null, y: 0, m: 0};
const DT_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
// dateOnly: the field holds a day, YYYY-mm-dd: the bubble shows no time, and a day picked closes it
export function dtAttach(el, nowFn, dateOnly) {   // nowFn: the present as six numbers, in the zone of the field (UTC by default)
  const wrap = document.createElement('span'); wrap.className = 'dtwrap'; el.parentNode.insertBefore(wrap, el); wrap.appendChild(el);
  const b = document.createElement('button'); b.type = 'button'; b.className = 'dtbtn'; b.title = dateOnly ? 'Pick the day' : 'Pick the date and the time';
  b.innerHTML = '<ui-icon name="calendar"></ui-icon>'; wrap.appendChild(b);
  el._dtNow = nowFn || dtUtcNow; el._dtDate = !!dateOnly; el.classList.add('dt'); el.classList.toggle('dtdate', !!dateOnly);
  b.onclick = e => { e.preventDefault(); e.stopPropagation(); if (el.disabled) return; if (DT.el === el) dtClose(); else dtOpen(el); };
}
function dtPop() {
  let p = $('#dtPop'); if (p) return p;
  p = document.createElement('div'); p.id = 'dtPop'; p.hidden = true; document.body.appendChild(p);
  p.addEventListener('click', e => {
    e.stopPropagation();
    const b = e.target.closest('button'); if (!b || !DT.el) return;
    const cur = dtParse(DT.el.value), now = DT.el._dtNow(), base = cur || [now[0], now[1], now[2], now[3], now[4], 0];
    if (b.dataset.nav) { const d = new Date(Date.UTC(DT.y, DT.m - 1 + +b.dataset.nav, 1)); DT.y = d.getUTCFullYear(); DT.m = d.getUTCMonth() + 1; dtRender(); }
    else if (b.dataset.d) { const [y, m, d] = b.dataset.d.split('-').map(Number); DT.y = y; DT.m = m; dtSet([y, m, d, base[3], base[4], base[5]]); if (DT.el._dtDate) dtClose(); }
    else if (b.dataset.s) { const c = b.closest('.dtt'), i = +c.dataset.i, n = +c.dataset.max + 1; base[i] = (base[i] + +b.dataset.s + n) % n; dtSet(base); }
    else if (b.dataset.act === 'today') { DT.y = now[0]; DT.m = now[1]; dtSet([now[0], now[1], now[2], base[3], base[4], base[5]]); }
    else if (b.dataset.act === 'clear') { DT.el.value = ''; dtFire(); dtRender(); }
    else if (b.dataset.act === 'done') dtClose();
  });
  p.addEventListener('change', e => {   // an hour, a minute or a second typed
    const c = e.target.closest('.dtt'); if (!c || !DT.el) return;
    const now = DT.el._dtNow(), base = dtParse(DT.el.value) || [now[0], now[1], now[2], now[3], now[4], 0], v = parseInt(e.target.value, 10);
    if (!isNaN(v)) base[+c.dataset.i] = Math.max(0, Math.min(+c.dataset.max, v));
    dtSet(base);
  });
  p.addEventListener('wheel', e => {   // the wheel over a column of the time steps it
    const c = e.target.closest('.dtt'); if (!c) return;
    e.preventDefault(); c.querySelector(`button[data-s="${e.deltaY < 0 ? 1 : -1}"]`).click();
  }, {passive: false});
  p.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.tagName === 'INPUT') { e.preventDefault(); e.target.blur(); } });
  return p;
}
function dtFire() { DT.el.dispatchEvent(new Event('input', {bubbles: true})); DT.el.dispatchEvent(new Event('change', {bubbles: true})); }
function dtSet(a) { DT.el.value = DT.el._dtDate ? dtFmt(a).slice(0, 10) : dtFmt(a); dtFire(); dtRender(); }
function dtRender() {
  const el = DT.el, cur = dtParse(el.value), now = el._dtNow(), y = DT.y, m = DT.m;
  const lead = (new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 6) % 7, same = (a, Y, M, D) => !!a && a[0] === Y && a[1] === M && a[2] === D;
  let cells = '';
  for (let i = 0; i < 42; i++) {
    const d = new Date(Date.UTC(y, m - 1, 1 - lead + i)), Y = d.getUTCFullYear(), M = d.getUTCMonth() + 1, D = d.getUTCDate();
    const cls = [M !== m ? 'out' : '', same(cur, Y, M, D) ? 'sel' : '', same(now, Y, M, D) ? 'today' : ''].filter(Boolean).join(' ');
    cells += `<button type="button" class="${cls}" data-d="${Y}-${M}-${D}"${same(now, Y, M, D) ? ' title="today"' : ''}>${D}</button>`;
  }
  const t = cur || [0, 0, 0, now[3], now[4], 0], p2 = n => String(n).padStart(2, '0');
  const col = (i, max, name) => `<div class="dtt" data-i="${i}" data-max="${max}"><button type="button" data-s="1" title="${name} +1"><ui-icon name="chevron-up"></ui-icon></button>` +
    `<input value="${p2(t[i])}" inputmode="numeric" maxlength="2" aria-label="${name}"><button type="button" data-s="-1" title="${name} −1"><ui-icon name="chevron-down"></ui-icon></button><span>${name}</span></div>`;
  dtPop().classList.toggle('dateonly', !!el._dtDate);
  dtPop().innerHTML = `<div class="dtcal"><div class="dthead"><button type="button" data-nav="-1" title="Previous month"><ui-icon name="chevron-left"></ui-icon></button>` +
    `<b>${DT_MONTHS[m - 1]} ${y}</b><button type="button" data-nav="1" title="Next month"><ui-icon name="chevron-right"></ui-icon></button></div>` +
    `<div class="dtgrid">${['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => `<span>${d}</span>`).join('')}${cells}</div></div>` +
    `<div class="dtside">` + (el._dtDate ? '' : `<div class="dttime">${col(3, 23, 'hour')}<i>:</i>${col(4, 59, 'min')}<i>:</i>${col(5, 59, 's')}</div>`) +
    `<div class="dtfoot"><button type="button" class="btn" data-act="today">Today</button><button type="button" class="btn" data-act="clear">Clear</button>` +
    `<button type="button" class="btn primary" data-act="done">Done</button></div></div>`;
}
function dtPlace() {   // under the field, above it when there is no room, never out of the window
  const p = dtPop(), r = DT.el.closest('.dtwrap').getBoundingClientRect(), w = p.offsetWidth, h = p.offsetHeight, gap = 6;
  const top = r.bottom + gap + h <= innerHeight || r.top - gap - h < 0 ? r.bottom + gap : r.top - gap - h;
  p.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.left)) + 'px'; p.style.top = Math.max(8, Math.min(innerHeight - h - 8, top)) + 'px';
}
function dtOpen(el) {
  dtClose(); DT.el = el;
  const a = dtParse(el.value) || el._dtNow(); DT.y = a[0]; DT.m = a[1];
  dtRender(); dtPop().hidden = false; dtPlace(); el.closest('.dtwrap').querySelector('.dtbtn').classList.add('on');
}
function dtClose() {
  if (!DT.el) return;
  DT.el.closest('.dtwrap').querySelector('.dtbtn').classList.remove('on'); DT.el = null; dtPop().hidden = true;
}
export function formData(f) {
  const o = {};
  for (const el of f.elements) {
    if (!el.name) continue;
    o[el.name] = el.type === 'checkbox' ? el.checked : el.dataset.nopfs || el.dataset.unused ? '' : el._dtUtc ? el._dtUtc() : el._dtNow ? dtVal(el) : el.value;   // nopfs: a black level kept for the other form, not sent with this one; unused: a field another one takes the place of (the stop time when a duration is typed)
  }
  return o;
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  document.addEventListener('click', e => { if (DT.el && !e.target.closest('#dtPop')) dtClose(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && DT.el) { e.stopPropagation(); dtClose(); } }, true);
  document.addEventListener('scroll', () => { if (DT.el) dtPlace(); }, true);
  addEventListener('resize', () => { if (DT.el) dtPlace(); });
}
