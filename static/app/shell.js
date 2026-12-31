import {$, CUR_TAB, setCUR_TAB, ST} from './base/core.js';
import {levelMark} from './base/level.js';
import {palLoad, store, US} from './base/theme.js';
import {loadLog, loadUnits, logLevel} from './logs.js';
import {mcChecks, mcLoad, mixLoad, netLoad} from './machine.js';
import {stLoad} from './storage.js';
import {tsLoad} from './timesource.js';
import {cpuLoad} from './cpu.js';
import {drawCharts, render} from './monitor/status.js';
import {rDrawImage, rDrawTimeline} from './replay/draw.js';
import {gtBar} from './replay/groundtruth.js';
import {rList} from './replay/list.js';
import {rOnEnter} from './replay/navigate.js';
import {ovRows, rFitCanvas} from './replay/overlays.js';
import {dockLayout} from './replay/panels.js';
import {R} from './replay/source.js';
import {preflight} from './start/form.js';
import {updMode} from './start/options.js';

const TAB_NAMES = {mon: 'monitor', start: 'start', pre: 'machine', replay: 'viewer', logs: 'logs'};
export function tabFromHash() {
  let h = location.hash.slice(1).toLowerCase();
  if (['demo', 'replay', 'camera'].includes(h)) { h = 'viewer'; history.replaceState(null, '', '#viewer'); }   // the former names of the Viewer tab
  const id = Object.keys(TAB_NAMES).find(k => TAB_NAMES[k] === h || k === h);
  const b = id && document.querySelector(`nav button[data-tab=${id}]`);
  if (b && !b.classList.contains('active')) b.click();
}
let palTheme, palScale;   // set in init()
// ---------------- introductions of the tabs ----------------
// The few lines at the top of a tab that say what it is for (in the Viewer: how to use it). Shown by default,
// hidden with a line of the settings (the gear of the header): one state for the whole application, kept in
// localStorage ui_intro. The button says what a click does, and is lit while they are shown.
function introSet(on) {
  document.documentElement.classList.toggle('no-intro', !on); store('ui_intro', on ? '1' : '0');
  $('#introBtn').classList.toggle('primary', on); $('#introBtn').setAttribute('aria-pressed', on); $('#introBtn').textContent = on ? 'hide' : 'show';
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  // ---------------- tabs / theme ----------------
  document.querySelectorAll('nav button').forEach(b => b.onclick = () => {
    document.querySelectorAll('nav button').forEach(x => x.classList.toggle('active', x === b));
    document.querySelectorAll('section.tab').forEach(s => s.classList.toggle('active', s.id === 'tab-' + b.dataset.tab));
    if (b.dataset.tab === 'pre') { preflight(); stLoad(); mcLoad(); mcChecks(); mixLoad(); netLoad(); tsLoad(); cpuLoad(); }
    if (b.dataset.tab === 'mon') drawCharts(ST);
    if (b.dataset.tab === 'logs') { loadLog(); loadUnits(); }
    if (b.dataset.tab === 'replay') rOnEnter();
    setCUR_TAB(b.dataset.tab);
    if (b.dataset.tab === 'start') { updMode(); levelMark($('#tab-start')); }
    // remember the tab in the URL (#monitor, #start, ...) so that a refresh comes back to it
    const name = TAB_NAMES[b.dataset.tab] || b.dataset.tab;
    if (location.hash !== '#' + name) history.replaceState(null, '', '#' + name);
  });
  window.addEventListener('hashchange', tabFromHash);
  // sections of a long page: a button of the sub-navigation scrolls to its section (the hash is kept for the tabs)
  document.addEventListener('click', e => { const b = e.target.closest('[data-goto]'); if (b) document.getElementById(b.dataset.goto).scrollIntoView({behavior: 'smooth', block: 'start'}); });
  // the sub-navigations stay on one line and scroll sideways: a fade at each edge where there is more (ui/machine.css)
  document.querySelectorAll('.subnav').forEach(el => {
    const upd = () => { el.classList.toggle('more-l', el.scrollLeft > 2); el.classList.toggle('more-r', el.scrollLeft + el.clientWidth < el.scrollWidth - 2); };
    el.addEventListener('scroll', upd, {passive: true});
    new ResizeObserver(upd).observe(el);   // also when its tab is shown (hidden, it has no width)
    el.addEventListener('wheel', e => {   // a mouse wheel scrolls it sideways while it can, then the page as usual
      if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
      const before = el.scrollLeft; el.scrollLeft += e.deltaY;
      if (el.scrollLeft !== before) e.preventDefault();
    }, {passive: false});
    // the section the page shows now has its button marked: the last one whose top went under the bar. At the end of
    // the page the last sections cannot reach the bar: the one that was clicked is marked, else the last one. The bar
    // scrolls sideways to keep the marked button in view
    let asked = false, picked = null;
    el.addEventListener('click', e => { picked = e.target.closest('[data-goto]'); });
    for (const ev of ['wheel', 'touchmove', 'keydown']) window.addEventListener(ev, e => { if (!el.contains(e.target)) picked = null; }, {passive: true});   // the page scrolled by hand: the click is forgotten
    const mark = () => {
      asked = false;
      if (!el.clientWidth) return;   // its tab is hidden
      const btns = [...el.querySelectorAll('[data-goto]')].filter(b => b.offsetParent), line = el.getBoundingClientRect().bottom + 24;
      const root = document.scrollingElement, end = root.scrollTop + root.clientHeight >= root.scrollHeight - 2;
      let cur = btns[0];
      for (const b of btns) { const t = document.getElementById(b.dataset.goto); if (t && t.offsetParent && (end || t.getBoundingClientRect().top <= line)) cur = b; }
      if (end && picked && btns.includes(picked)) cur = picked;
      for (const b of btns) {
        if ((b.getAttribute('aria-current') === 'true') === (b === cur)) continue;
        if (b !== cur) { b.removeAttribute('aria-current'); continue; }
        b.setAttribute('aria-current', 'true');
        const left = b.offsetLeft - el.offsetLeft, pad = 48;
        if (left < el.scrollLeft + pad) el.scrollLeft = left - pad;
        else if (left + b.offsetWidth > el.scrollLeft + el.clientWidth - pad) el.scrollLeft = left + b.offsetWidth - el.clientWidth + pad;
      }
    };
    const ask = () => { if (!asked) { asked = true; requestAnimationFrame(mark); } };
    document.addEventListener('scroll', ask, {passive: true, capture: true});
    window.addEventListener('resize', ask);
    new ResizeObserver(ask).observe(el);
  });
  palLoad();
  palTheme = document.documentElement.dataset.theme; palScale = US(1);
  document.addEventListener('ui-settings', () => {   // theme or size changed: what is already drawn is drawn again
    if (document.documentElement.dataset.theme === palTheme && US(1) === palScale) return;
    palTheme = document.documentElement.dataset.theme; palScale = US(1); palLoad();
    try { dockLayout(); rFitCanvas(); if (R.info) { rList(); rDrawTimeline(); rDrawImage(); ovRows(); } gtBar(); if (ST) render(ST); } catch (e) { console.error(e); }
  });
  document.addEventListener('ui-level', () => {   // Standard / Advanced (base/level.js): what was drawn for the other one is drawn again
    try { dockLayout(); rFitCanvas(); if (R.info) { rList(); rDrawTimeline(); } if (ST) { render(ST); drawCharts(ST); } logLevel(); updMode(); } catch (e) { console.error(e); }
  });
  $('#introBtn').onclick = () => introSet(document.documentElement.classList.contains('no-intro'));
  introSet(store('ui_intro') !== '0');
}
