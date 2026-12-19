import {$, CUR_TAB, setCUR_TAB, ST} from './base/core.js';
import {palLoad, store, US} from './base/theme.js';
import {loadLog} from './logs.js';
import {mcChecks, mcLoad, mixLoad, netLoad} from './machine.js';
import {stLoad} from './storage.js';
import {tsLoad} from './timesource.js';
import {drawCharts, render} from './monitor/status.js';
import {rDrawImage, rDrawTimeline} from './replay/draw.js';
import {gtBar} from './replay/groundtruth.js';
import {rList} from './replay/list.js';
import {rOnEnter} from './replay/navigate.js';
import {ovRows, rFitCanvas} from './replay/overlays.js';
import {dockLayout} from './replay/panels.js';
import {R} from './replay/source.js';
import {demoAdminRefresh} from './start/demo.js';
import {preflight} from './start/form.js';
import {onEnterStart} from './start/options.js';

const TAB_NAMES = {mon: 'monitor', start: 'start', pre: 'machine', replay: 'camera', logs: 'logs'};
export function tabFromHash() {
  let h = location.hash.slice(1).toLowerCase();
  if (h === 'demo') { R.wantDemo = true; h = 'camera'; history.replaceState(null, '', '#camera'); }   // old Demo tab
  if (h === 'replay') { h = 'camera'; history.replaceState(null, '', '#camera'); }   // old Replay tab
  const id = Object.keys(TAB_NAMES).find(k => TAB_NAMES[k] === h || k === h);
  const b = id && document.querySelector(`nav button[data-tab=${id}]`);
  if (b && !b.classList.contains('active')) b.click();
}
let palTheme, palScale;   // set in init()
// ---------------- introductions of the tabs ----------------
// The few lines at the top of a tab that say what it is for (in Camera / Replay: how to use it). Shown by default,
// hidden with the ? button of the header, next to the notifications: one state for the whole application, kept in
// localStorage ui_intro. The button is lit while they are shown.
function introSet(on) {
  document.documentElement.classList.toggle('no-intro', !on); store('ui_intro', on ? '1' : '0');
  $('#introBtn').classList.toggle('primary', on); $('#introBtn').setAttribute('aria-pressed', on);
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  // ---------------- tabs / theme ----------------
  document.querySelectorAll('nav button').forEach(b => b.onclick = () => {
    document.querySelectorAll('nav button').forEach(x => x.classList.toggle('active', x === b));
    document.querySelectorAll('section.tab').forEach(s => s.classList.toggle('active', s.id === 'tab-' + b.dataset.tab));
    if (b.dataset.tab === 'pre') { preflight(); stLoad(); mcLoad(); mcChecks(); mixLoad(); netLoad(); tsLoad(); }
    if (b.dataset.tab === 'mon') drawCharts(ST);
    if (b.dataset.tab === 'logs') loadLog();
    if (b.dataset.tab === 'replay') rOnEnter();
    if (b.dataset.tab === 'start') demoAdminRefresh();
    const prev = CUR_TAB; setCUR_TAB(b.dataset.tab);
    if (b.dataset.tab === 'start') onEnterStart(prev);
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
  });
  palLoad();
  palTheme = document.documentElement.dataset.theme; palScale = US(1);
  document.addEventListener('ui-settings', () => {   // theme or size changed: what is already drawn is drawn again
    if (document.documentElement.dataset.theme === palTheme && US(1) === palScale) return;
    palTheme = document.documentElement.dataset.theme; palScale = US(1); palLoad();
    try { dockLayout(); rFitCanvas(); if (R.info) { rList(); rDrawTimeline(); rDrawImage(); ovRows(); } gtBar(); if (ST) render(ST); } catch (e) { console.error(e); }
  });
  $('#introBtn').onclick = () => introSet(document.documentElement.classList.contains('no-intro'));
  introSet(store('ui_intro') !== '0');
}
