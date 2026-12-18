// Appearance settings of the interface, kept in this browser: theme and interface size.
// Independent of the dashboard: any page that loads ui/tokens.css can use it.
//
//   import { uiSettings } from './ui/settings.js';
//   uiSettings.get()                      -> {theme: 'outdoor' | 'indoor', scale: 0.8 .. 1.6}
//   uiSettings.set({theme: 'indoor'})     applies at once, stores, tells the subscribers
//   uiSettings.subscribe(s => redraw())   for what is drawn in a canvas (it cannot follow CSS by itself)
//   uiSettings.color('--c-meteor')        value of a token in the current theme, for canvases
//   uiSettings.px(10)                     a size in px multiplied by the interface size, for canvases
//
// Controls are wired by attributes, no id needed:
//   <button data-ui-theme="outdoor">     a click selects the theme; aria-pressed tells which one is on
//   <input type="range" data-ui-scale>   the interface size, in %; an element [data-ui-scale-value] shows it
//   <button data-ui-scale-reset>         back to 100 %

const KEY = 'ui_settings';
export const THEMES = ['outdoor', 'indoor', 'light'];   // light: offered by the Catalog only
export const SCALE = {min: 0.8, max: 1.6, step: 0.05, def: 1};
const clamp = v => Math.min(SCALE.max, Math.max(SCALE.min, Math.round((+v || SCALE.def) * 100) / 100));
const subs = new Set();
// the theme of a page that has never been set in this browser: the one its <html data-theme> names (the dashboard
// says none: Outdoor, the observing site; the Catalog says Indoor, a site read in a lit room)
const DEF_THEME = THEMES.includes(document.documentElement.dataset.theme) ? document.documentElement.dataset.theme : 'outdoor';
let state = {theme: DEF_THEME, scale: SCALE.def};
try { const s = JSON.parse(localStorage.getItem(KEY) || '{}'); state = {theme: THEMES.includes(s.theme) ? s.theme : DEF_THEME, scale: clamp(s.scale)}; } catch (e) {}

function apply() {
  const r = document.documentElement;
  r.dataset.theme = state.theme;
  r.style.setProperty('--ui-scale', state.scale);
  document.querySelectorAll('[data-ui-theme]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.uiTheme === state.theme)));
  document.querySelectorAll('input[data-ui-scale]').forEach(i => { if (document.activeElement !== i) i.value = Math.round(state.scale * 100); });
  document.querySelectorAll('[data-ui-scale-value]').forEach(e => { e.textContent = Math.round(state.scale * 100) + ' %'; });
  document.dispatchEvent(new CustomEvent('ui-settings', {detail: {...state}}));   // for scripts that are not modules
}

export const uiSettings = {
  get: () => ({...state}),
  set(patch) {
    const next = {theme: THEMES.includes(patch.theme) ? patch.theme : state.theme, scale: patch.scale != null ? clamp(patch.scale) : state.scale};
    if (next.theme === state.theme && next.scale === state.scale) return;
    state = next;
    try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {}
    apply();
    subs.forEach(f => { try { f({...state}); } catch (e) { console.error(e); } });
  },
  subscribe(f) { subs.add(f); return () => subs.delete(f); },
  color: name => getComputedStyle(document.documentElement).getPropertyValue(name).trim(),
  px: n => n * state.scale,
};

function wire() {
  document.querySelectorAll('input[data-ui-scale]').forEach(i => { i.min = SCALE.min * 100; i.max = SCALE.max * 100; i.step = SCALE.step * 100; });
  document.addEventListener('click', e => {
    const t = e.target.closest('[data-ui-theme]'); if (t) uiSettings.set({theme: t.dataset.uiTheme});
    if (e.target.closest('[data-ui-scale-reset]')) uiSettings.set({scale: SCALE.def});
  });
  document.addEventListener('input', e => { if (e.target.matches('input[data-ui-scale]')) uiSettings.set({scale: e.target.value / 100}); });
  apply();
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wire); else wire();
window.addEventListener('storage', e => { if (e.key === KEY) { try { const s = JSON.parse(e.newValue || '{}'); uiSettings.set(s); } catch (x) {} } });   // another tab changed it
window.uiSettings = uiSettings;   // for the scripts of the page that are not modules yet
