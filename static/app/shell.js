import {$, ST} from './core.js';
import {mcChecks, mcLoad, mixLoad, netLoad} from './machine.js';
import {drawCharts, render} from './monitor/status.js';
import {dockLayout} from './replay/panels.js';
import {preflight} from './start/form.js';
import {loadLog} from './logs.js';
import {R} from './replay/source.js';
import {gtBar} from './replay/groundtruth.js';
import {rList} from './replay/list.js';
import {rDrawImage, rDrawTimeline} from './replay/draw.js';
import {ovRows, rFitCanvas} from './replay/overlays.js';
import {rOnEnter} from './replay/navigate.js';
import {demoAdminRefresh} from './start/demo.js';
import {onEnterStart} from './start/options.js';

export let CUR_TAB = 'mon';
const TAB_NAMES = {mon: 'monitor', start: 'start', pre: 'machine', replay: 'camera', logs: 'logs'};
export function tabFromHash() {
  let h = location.hash.slice(1).toLowerCase();
  if (h === 'demo') { R.wantDemo = true; h = 'camera'; history.replaceState(null, '', '#camera'); }   // old Demo tab
  if (h === 'replay') { h = 'camera'; history.replaceState(null, '', '#camera'); }   // old Replay tab
  const id = Object.keys(TAB_NAMES).find(k => TAB_NAMES[k] === h || k === h);
  const b = id && document.querySelector(`nav button[data-tab=${id}]`);
  if (b && !b.classList.contains('active')) b.click();
}
// Colours of everything a script draws or writes (canvases, generated HTML): read from the theme (ui/tokens.css) and
// read again when the theme changes. GTC: class of a label -> colour; FKC: type of an FMDT track -> colour.
export const tok = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
export const GTC = {}, FKC = {}, PAL = {}, RCATS = [];
// sizes drawn in a canvas follow the "Interface size" setting like the rest of the page: US(10) = 10 px at 100 %
export const US = n => n * (parseFloat(tok('--ui-scale')) || 1);
function palLoad() {
  Object.assign(GTC, {'meteor': tok('--c-meteor'), 'false positive': tok('--c-false'), 'plane': tok('--c-plane'), 'satellite': tok('--c-satellite'),
    'other': tok('--c-other'), 'star': tok('--c-star')});
  Object.assign(FKC, {meteor: tok('--c-fmdt-meteor'), star: GTC.star, noise: tok('--c-noise')});
  Object.assign(PAL, {missed: tok('--c-missed'), expected: tok('--c-expected'), expectedDim: tok('--c-expected-dim'), select: tok('--c-select'),
    aim: tok('--c-aim'), bandA: tok('--tl-band-a'), bandB: tok('--tl-band-b'), sep: tok('--tl-sep'), tlText: tok('--tl-text'), tlName: tok('--tl-name'),
    playhead: tok('--tl-playhead'), live: tok('--tl-live'), onMark: tok('--tl-on-mark'), chAxis: tok('--ch-axis')});
  // categories of the list (filter checkboxes, counts): what the object really is when it is labelled, else what FMDT says
  RCATS.splice(0, RCATS.length, ['meteor', 'meteors', GTC.meteor, 'FMDT meteors labelled meteor (true positives)'],
    ['fp', 'false positives', GTC['false positive'], 'FMDT meteors labelled false positive'],
    ['unrev', 'not reviewed', FKC.meteor, 'FMDT meteors without a label yet'],
    ['missed', 'missed by FMDT', PAL.missed, 'meteors of the ground truth that FMDT did not detect'],
    ['plane', 'planes', GTC.plane, ''], ['satellite', 'satellites', GTC.satellite, ''],
    ['star', 'stars', FKC.star, 'FMDT star tracks, and the objects labelled star'], ['other', 'other', GTC.other, 'objects labelled other'],
    ['noise', 'noise', FKC.noise, 'FMDT noise tracks']);
}
let palTheme, palScale;   // set in init()
// Night theme: red mode ON and 55 % brightness by default, stored per browser
export const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } };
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
    if (b.dataset.tab === 'pre') { preflight(); mcLoad(); mcChecks(); mixLoad(); netLoad(); }
    if (b.dataset.tab === 'mon') drawCharts(ST);
    if (b.dataset.tab === 'logs') loadLog();
    if (b.dataset.tab === 'replay') rOnEnter();
    if (b.dataset.tab === 'start') demoAdminRefresh();
    const prev = CUR_TAB; CUR_TAB = b.dataset.tab;
    if (b.dataset.tab === 'start') onEnterStart(prev);
    // remember the tab in the URL (#monitor, #start, ...) so that a refresh comes back to it
    const name = TAB_NAMES[b.dataset.tab] || b.dataset.tab;
    if (location.hash !== '#' + name) history.replaceState(null, '', '#' + name);
  });
  window.addEventListener('hashchange', tabFromHash);
  // sections of a long page: a button of the sub-navigation scrolls to its section (the hash is kept for the tabs)
  document.addEventListener('click', e => { const b = e.target.closest('[data-goto]'); if (b) document.getElementById(b.dataset.goto).scrollIntoView({behavior: 'smooth', block: 'start'}); });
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
