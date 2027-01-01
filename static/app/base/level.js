import {store} from './theme.js';

// ---------------- Standard / Advanced (⚙): how much of the interface is shown ----------------
// Standard shows the essentials. It hides, and changes nothing: a night is started, recorded and read the same way in both.
// The choice is of the browser (localStorage ui_level), Standard until another one is made; it is in <html data-level>, set
// before the first paint (index.html). A page that sets none (MeteorLink Catalog) shows everything.
//
//   data-adv            on an element: hidden in Standard (ui/base.css) ...
//   data-changed        ... unless this is there too: a setting that is not at its default is never hidden, and what warns
//                       is not either. levelMark() puts it on the elements that hold fields
//   data-warns          the same as data-changed, for what is wrong in it although its fields are at their defaults
//   data-adv="state"    data-changed is put by the code that draws it (a black level that is not calibrated)
//   data-adv="only"     hidden in Standard, whatever it holds
//
// The default of a field: its data-def, else what its markup says. `ui-level` is told to the document at each change.
export const std = () => document.documentElement.dataset.level === 'standard';

const isDef = f => {
  if (f.dataset.def !== undefined) return f.type === 'checkbox' ? String(f.checked) === f.dataset.def : f.value === '' || f.value === f.dataset.def;
  if (f.type === 'checkbox') return f.checked === f.defaultChecked;
  if (f.tagName === 'SELECT') { const o = f.options[f.selectedIndex]; return !o || o.defaultSelected || (f.selectedIndex === 0 && ![...f.options].some(x => x.defaultSelected)); }
  return f.value === f.defaultValue;
};
export function levelMark(root = document) {
  const els = [...root.querySelectorAll('[data-adv=""]')];
  if (root !== document && root.matches('[data-adv=""]')) els.push(root);
  for (const el of els) {
    const fields = [...el.querySelectorAll('input, select')].filter(f => { const h = f.closest('[hidden]'); return !h || !el.contains(h) || h === el; });
    if (!fields.length) continue;
    const changed = !fields.every(isDef);
    if (changed || !el.contains(document.activeElement)) el.toggleAttribute('data-changed', changed);   // (one being typed in does not go away under the hand)
  }
  const used = document.getElementById('advUsed');   // Start: said near its button
  if (used) used.hidden = !std() || ![...document.querySelectorAll('#startForm [data-adv=""][data-changed]')].some(e => !e.closest('[hidden]'));
}
export function levelSet(v) {
  document.documentElement.dataset.level = v === 'advanced' ? 'advanced' : 'standard';
  store('ui_level', document.documentElement.dataset.level);
  show();
  document.dispatchEvent(new CustomEvent('ui-level'));
}
function show() {
  document.querySelectorAll('.seg [data-level-set]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.levelSet === document.documentElement.dataset.level)));
  const hint = document.getElementById('levelHint');
  if (hint) hint.hidden = !std() || !!store('ui_level');   // until a choice was made in this browser
  levelMark();
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order. Last: the fields hold what was kept.
export function init() {
  document.addEventListener('click', e => { const b = e.target.closest('[data-level-set]'); if (b) levelSet(b.dataset.levelSet); });
  window.addEventListener('storage', e => { if (e.key === 'ui_level' && e.newValue && e.newValue !== document.documentElement.dataset.level) levelSet(e.newValue); });   // another tab changed it
  show();
}
