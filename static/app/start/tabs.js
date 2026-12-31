import {$, DEF, esc, notify} from '../base/core.js';
import {levelMark} from '../base/level.js';
import {store} from '../base/theme.js';
import {camBusy, fillFolders, folderOf, tabFolder, updActions} from '../availability.js';
import {camChanged} from './form.js';
import {updBlack} from './camera.js';
import {fillCodec} from './codec.js';
import {CAMS, camOf, setValues} from './drivers.js';
import {updPix} from './kind.js';
import {updMode} from './options.js';
import {schedEvery, scheduleOf} from '../schedule.js';

// Start: a tab per camera the start launches, around the sections Camera and Detection. The form shows one camera at
// a time (the tab chosen); each tab keeps what was set for its camera: its driver's settings, compression, segment
// length, RAM pool, FMDT preset or no detection. Start launches every tab at once, each camera with its own runner
// and in its own folder of the night (<night>/<its name>). The other sections are common to all. The tabs and what
// they hold are kept in this browser. The folder of the nights is a choice of each tab too (a camera per disk):
// kept only when one was chosen there, else the tab follows the folder marked with a star in Machine.
export const TABS = {list: [], cur: 0, applying: false, busy: false};   // busy: Start runs (no other tab meanwhile)
const KEY = 'start:tabs';

// What the form says of the camera of the tab shown: the fields of the start that are its own
export function readDom() {
  return {camera: $('#f_cam').value, settings: setValues($('#f_set')), compress: $('#f_cmp').value,
          codec: $('#f_codec').value || 'raw', codec_speed: $('#f_codecSpeed').value,
          segment_s: $('#f_seg').value.trim(), ram_mb: $('#f_ram').value.trim(),
          fmdt_preset: $('#f_preset').value, fmdt_off: $('#f_fmdtOff').disabled && $('#f_fmdtOff').checked ? !!(TABS.list[TABS.cur] || {}).fmdt_off : $('#f_fmdtOff').checked,   // ticked by force (no FMDT): not a choice to keep; unticked by Meteors only: it is one
          folder: (TABS.list[TABS.cur] || {}).folder || ''};
}
function persist() { store(KEY, JSON.stringify({v: 2, list: TABS.list, cur: TABS.cur})); }
export function folderPicked() {   // the folder chosen in the list, for this tab; the one with the star: none of its own
  const f = folderOf($('#f_folder').value), t = TABS.list[TABS.cur];
  if (f && t) { t.folder = f.default ? '' : f.key; persist(); }
}
export function saveCur() {   // the form into the tab shown
  if (TABS.applying || !TABS.list[TABS.cur] || !$('#f_cam').value) return;
  TABS.list[TABS.cur] = readDom();
  persist();
}
// A tab into the form: its camera (the fields of its driver, its codecs, its presets), then what was set for it
export function applyTab(t) {
  if (!t) return;
  TABS.applying = true;
  try { applyNow(t); } finally { TABS.applying = false; }
}
function applyNow(t) {
  if (t.fmdt_preset) $('#f_preset').dataset.want = t.fmdt_preset;
  $('#f_cam').querySelectorAll('option[data-missing]').forEach(o => o.remove());
  if (t.camera && [...$('#f_cam').options].some(o => o.value === t.camera)) $('#f_cam').value = t.camera;
  else {   // its camera is not seen now: no other camera in its place (the tab keeps its own, saveCur skips an empty one)
    const o = document.createElement('option');
    o.value = ''; o.dataset.missing = '1'; o.textContent = `${t.camera || 'no camera'} — not seen by the drivers now (Look again once it is plugged in)`;
    $('#f_cam').prepend(o); $('#f_cam').value = '';
  }
  camChanged();
  markUsed();
  if (t.settings) $('#f_set').querySelectorAll('[data-set]').forEach(el => {   // its values, else the defaults
    const v = t.settings[el.dataset.set], def = el.dataset.def;
    if (el.type === 'checkbox') el.checked = v !== undefined ? v === true || v === 'true' : def === 'true';
    else if (el.tagName === 'SELECT') el.value = String(v !== undefined ? v : def);
    else el.value = v !== undefined ? String(v) : '';
  });
  if (t.compress && [...$('#f_cmp').options].some(o => o.value === t.compress && !o.disabled)) $('#f_cmp').value = t.compress;
  fillCodec(t);
  fillFolders();
  if ('segment_s' in t) $('#f_seg').value = t.segment_s || '';
  if ('ram_mb' in t) $('#f_ram').value = t.ram_mb || '';
  if ('fmdt_off' in t && !$('#f_fmdtOff').disabled) $('#f_fmdtOff').checked = !!t.fmdt_off;
  ['#f_cmp', '#f_preset', '#f_fmdtOff'].forEach(s => $(s).dispatchEvent(new Event('change')));
  $('#f_set').dispatchEvent(new Event('change'));   // the camera preset of these values (its row says it)
  updPix(); updBlack(); updMode();
  levelMark($('#tab-start'));
}
// A value given for a camera (the black level calibrated): kept in every tab of that camera, the one shown by its field
export function setTabValue(key, name, value) {
  TABS.list.forEach((t, i) => {
    if (t.camera !== key || i === TABS.cur) return;
    t.settings = Object.assign({}, t.settings || {}, {[name]: value});
  });
  persist();
}
// The cameras of the other tabs cannot be chosen in this one
export function markUsed() {
  const other = new Set(TABS.list.filter((_, i) => i !== TABS.cur).map(t => t.camera));
  [...$('#f_cam').options].forEach(o => {
    if (!o.value) return;
    const used = other.has(o.value);
    o.disabled = used;
    if (o.dataset.text === undefined) o.dataset.text = o.textContent;
    o.textContent = o.dataset.text + (used ? ' — in another tab' : '');
  });
}
const tabName = t => { const c = camOf(t.camera); return c ? c.name || c.model || c.id : t.camera ? 'not seen now' : 'no camera'; };
export function tabIssue(t) {   // why the camera of a tab cannot start now ('' when it can)
  const c = camOf(t.camera), b = camBusy(t.camera);
  if (!t.camera || !c) return 'its camera is not seen by the drivers now (Look again once it is plugged in)';
  if (b && !(schedEvery() && b.scheduled)) return `it records a ${b.simulated ? 'simulated ' : ''}night already: stop it first (header), or remove its tab`;
  if (!schedEvery() && scheduleOf(t.camera)) return 'it has a schedule (a night every evening): cancel it first (Monitor), or choose Multiple nights';
  if (c.problem) return c.problem;
  if ((tabFolder(t) || {}).state !== 'ok') return 'its folder of the nights cannot be written now (Machine → Disks and folders): choose another one in its tab';
  if ((DEF || {}).fmdt_built !== false && !t.fmdt_off && !t.fmdt_preset && (CAMS.drivers[c.driver] || {}).fmdt !== false) return 'choose an FMDT preset' + ($('#f_keep').value === 'meteors' ? '' : ', or tick “No detection”');
  return '';
}
export function renderTabs() {
  if (!TABS.list.length) return;
  const L = TABS.list, many = L.length > 1;
  const html = L.map((t, i) => {
    const bad = i === TABS.cur ? '' : tabIssue(t);
    return `<button type="button" role="tab" data-i="${i}" aria-pressed="${i === TABS.cur}" class="${bad ? 'bad' : ''}" title="${esc(bad ? 'Cannot start: ' + bad : camOf(t.camera) ? 'The camera ' + tabName(t) + ': its settings and its detection' : '')}">` +
      `${esc(tabName(t))}${many ? `<span class="x" data-x="${i}" title="Remove this camera from the start">×</span>` : ''}</button>`;
  }).join('') + '<button type="button" class="add" id="f_tabAdd" title="Add a camera: Start launches it with the others, with its own settings and detection">+ Add a camera</button>';
  if ($('#f_tabs').dataset.html !== html) { $('#f_tabs').innerHTML = html; $('#f_tabs').dataset.html = html; }   // redrawn only when it changed (the status comes every few seconds)
  $('#f_tabsNote').textContent = many ? `Start launches these ${L.length} cameras, each in its folder of the night` : 'each tab: one camera, its settings and its detection';
}
// The cameras were listed again (Look again, a name saved): the tab shown is drawn again from what it holds
export function refreshTab() {
  if (TABS.list.length && !TABS.applying) applyTab(TABS.list[TABS.cur]); else camChanged();
  markUsed(); renderTabs();
}
export function selectTab(i) {
  if (TABS.busy) return notify('warn', 'Start is running: the tabs stay as they are until it is done');
  if (i === TABS.cur || !TABS.list[i]) return;
  saveCur(); TABS.cur = i; applyTab(TABS.list[i]); renderTabs(); persist(); updActions();
}
export function addTab() {
  if (TABS.busy) return notify('warn', 'Start is running: the tabs stay as they are until it is done');
  saveCur();
  const used = new Set(TABS.list.map(t => t.camera));
  const free = k => { const b = camBusy(k); return schedEvery() ? !b || b.scheduled : !b && !scheduleOf(k); };   // as tabIssue
  const c = CAMS.list.find(x => x.key && !used.has(x.key) && free(x.key) && !x.problem);
  if (!c) { notify('warn', 'No other camera to add: every camera the drivers see is in a tab, records already, has a schedule, or has a problem'); return; }
  TABS.list.push({camera: c.key, fmdt_off: false}); TABS.cur = TABS.list.length - 1;   // with detection (its driver says when it cannot)
  applyTab(TABS.list[TABS.cur]); saveCur(); renderTabs(); updActions();
}
export function removeTab(i) {
  if (TABS.busy || TABS.list.length < 2) return;
  if (i !== TABS.cur) saveCur();
  TABS.list.splice(i, 1);
  TABS.cur = i < TABS.cur ? TABS.cur - 1 : Math.min(TABS.cur, TABS.list.length - 1);
  applyTab(TABS.list[TABS.cur]); renderTabs(); persist(); updActions();
}
// Why the other tabs keep Start from launching ('' when they do not): the tab shown is checked by updActions
export function tabsIssue() {
  if (TABS.list.length < 2) return '';
  if (!schedEvery() && $('#f_out').value.trim()) return 'a custom output folder is the folder of one camera: clear it, or remove the other tabs';
  const keys = TABS.list.map(t => t.camera), twice = keys.find((k, i) => k && keys.indexOf(k) !== i);
  if (twice) return `the camera ${(camOf(twice) || {}).name || twice} is in two tabs: remove one`;
  for (const [i, t] of TABS.list.entries()) {
    const w = i === TABS.cur ? '' : tabIssue(t);
    if (w) return `the tab ${tabName(t)}: ${w}`;
  }
  return '';
}
// The camera of the tab shown changed in its list: a camera of another tab is not taken twice
export function camPicked() {
  const k = $('#f_cam').value;
  if (TABS.busy) { $('#f_cam').value = (TABS.list[TABS.cur] || {}).camera || ''; return notify('warn', 'Start is running: the tabs stay as they are until it is done'); }
  if (TABS.list.some((t, i) => i !== TABS.cur && t.camera === k)) {
    notify('warn', 'This camera is in another tab already');
    $('#f_cam').value = (TABS.list[TABS.cur] || {}).camera || '';
  }
  if ($('#f_cam').value !== (TABS.list[TABS.cur] || {}).camera) $('#f_codec').value = 'raw';   // (the 8 bits were chosen for the camera of before)
  camChanged(); markUsed(); saveCur(); renderTabs();
}
// Once the cameras are known (the page starts): the tabs of last time, their cameras still seen; else the camera of
// the form alone
export function initTabs() {
  if (!TABS.list.length) {
    let s = null;
    try { s = JSON.parse(store(KEY) || 'null'); } catch (e) { s = null; }
    if (s && s.v !== 2) (s.list || []).forEach(t => t && delete t.folder);   // kept without being chosen before: the star says it
    const seen = new Set(CAMS.list.filter(c => c.key).map(c => c.key)), done = new Set();
    TABS.list = ((s && s.list) || []).filter(t => t && seen.has(t.camera) && !done.has(t.camera) && done.add(t.camera));
    TABS.cur = Math.max(0, Math.min((s && s.cur) || 0, TABS.list.length - 1));
  }
  if (!TABS.list.length) TABS.list = [{camera: $('#f_cam').value}];
  TABS.list.forEach(t => { t.codec = 'raw'; });   // (chosen again at each visit: codec.js)
  if ($('#f_keep').value === 'meteors') TABS.list.forEach(t => { t.fmdt_off = false; });   // (Meteors only chosen before the tabs came back: options.js)
  applyTab(TABS.list[TABS.cur]); saveCur(); renderTabs();
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#f_tabs').addEventListener('click', e => {
    const x = e.target.closest('[data-x]');
    if (x) { e.stopPropagation(); removeTab(+x.dataset.x); return; }
    if (e.target.closest('#f_tabAdd')) { addTab(); return; }
    const b = e.target.closest('button[data-i]');
    if (b) selectTab(+b.dataset.i);
  });
  // every change of the fields of the tab shown is kept in it
  ['#f_set', '#f_cmp', '#f_seg', '#f_ram', '#f_preset', '#f_fmdtOff', '#f_folder'].forEach(s => {
    $(s).addEventListener('change', saveCur); $(s).addEventListener('input', saveCur);
  });
}
