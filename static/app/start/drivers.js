import {$, api, ask, DEF, esc, notify} from '../base/core.js';
import {levelMark} from '../base/level.js';
import {store} from '../base/theme.js';

// ---------------- the cameras of the drivers and their settings (docs/dev/camera-drivers.md) ----------------
// One list of cameras for Start and for the camera settings of the Viewer: "driver:id", as the drivers say
// (probe). The settings of a driver come from its manifest (driver.toml): one field each, built here; what is typed
// is kept in this browser per driver (empty: the default of the manifest) and shared by the two forms.
export const CAMS = {list: [], drivers: {}, broken: {}};

export const camOf = key => CAMS.list.find(c => c.key === key) || null;
export const driverOf = key => { const c = camOf(key); return c ? CAMS.drivers[c.driver] || null : null; };
export const hasSetting = (key, name) => !!((driverOf(key) || {}).settings || []).find(s => s.name === name);

export function camLabel(c) {
  if (!c.key) return `${c.label || c.driver}: ${c.error || 'unavailable'}`;
  const who = [c.model, c.serial ? 'SN ' + c.serial : ''].filter(Boolean).join(' ') || c.id;
  return `${c.simulated ? 'SIMULATED · ' : ''}${c.name && c.name_from !== 'default' ? `“${c.name}” · ` : ''}${who} · ${c.driver_label || c.driver}`;
}
export function camFill(sel, want) {   // the camera list; the camera asked, else the last one used, else the first real one
  const L = CAMS.list.filter(c => c.key), cur = want && L.find(c => c.key === want) ? want
    : (L.find(c => c.key === store('camera')) || L.find(c => !c.simulated) || L[0] || {}).key;
  const bad = CAMS.list.filter(c => !c.key);
  sel.innerHTML = (L.length ? '' : '<option value="">no camera seen by the drivers</option>') +
    L.map(c => `<option value="${esc(c.key)}" ${c.key === cur ? 'selected' : ''}>${esc(camLabel(c))}</option>`).join('') +
    bad.map(c => `<option disabled>${esc(camLabel(c))}</option>`).join('');
}
export async function camScan(fresh) {   // the cameras of the drivers, now (fresh: ask them again)
  const r = await api('/api/cameras' + (fresh ? '?fresh=1' : ''));
  if (r.error) { notify('error', 'Cameras not listed: ' + r.error); return false; }
  setCams(r.cameras, r.drivers, r.broken);
  return true;
}
export function setCams(list, drivers, broken) {
  CAMS.list = list || []; CAMS.drivers = drivers || {}; CAMS.broken = broken || {};
}

// ---- settings of a driver ----
// The values typed are kept for each camera: two cameras of a driver have each their file and their black level. A
// camera never set starts from the values last typed for its driver when there was one set per driver (drvset:), but
// not from those that belong to one camera: its file, its black level (calibrated on it).
const KEY = k => 'camset:' + k;
export function setStored(key) {
  const read = k => { try { return JSON.parse(store(k) || 'null'); } catch (e) { return null; } };
  const own = read(KEY(key));
  if (own && typeof own === 'object') return own;
  const d = driverOf(key), old = (d && read('drvset:' + d.name)) || {}, o = {};
  Object.keys(old).forEach(n => { if (n !== 'black_level' && !(d.files || {})[n]) o[n] = old[n]; });
  return o;
}
function setStore(key, v) { store(KEY(key), JSON.stringify(v)); }
export function setSetting(driver, name, value, key) {   // a value given by the page (the black level calibrated): in the forms that show this camera
  const v = setStored(key); if (value === '' || value == null) delete v[name]; else v[name] = value; setStore(key, v);
  document.querySelectorAll(`[data-drv="${driver}"][data-set="${name}"]`).forEach(el => {
    if (key && (el.closest('.drvset') || {dataset: {}}).dataset.key !== key) return;
    if (el.type === 'checkbox') el.checked = value === true || value === 'true'; else el.value = value == null ? '' : String(value);
    SYNC.on = true;
    try { el.dispatchEvent(new Event('change', {bubbles: true})); } finally { SYNC.on = false; }   // the tab of Start keeps it
  });
}
export function setValues(box) {   // {name: value} of the fields of a box (only those typed: the others are the defaults)
  const o = {};
  box.querySelectorAll('[data-set]:not(:disabled)').forEach(el => {   // a setting this camera cannot take: not sent
    const v = el.type === 'checkbox' ? el.checked : el.value.trim();
    if (el.type === 'checkbox' ? v !== (el.dataset.def === 'true') : v !== '') o[el.dataset.set] = v;
  });
  return o;
}
export function setEffective(key, values) {   // what the camera will get: the values typed, else the defaults
  const d = driverOf(key), o = {};
  ((d || {}).settings || []).forEach(s => o[s.name] = values[s.name] !== undefined ? values[s.name] : s.default);
  return o;
}
   // ids of the lists of files (one per field: the same setting is in Start and in the Viewer)
// What this camera takes of a setting (probe, "limits" of the camera: docs/dev/camera-drivers.md): off (the field is
// greyed, its value not sent: the camera keeps its own), or a range in the unit of the setting (the default of the
// manifest, "as the camera has it", stays allowed), the choices it has, or the names of its controls. A range that
// depends on another setting (by: the black level of a Basler camera follows its pixel format) is the one of the
// value that setting has (vals)
const limRaw = (key, name) => ((camOf(key) || {}).limits || {})[name] || null;
function limOf(key, name, vals) {
  const lim = limRaw(key, name);
  if (!lim || !lim.by) return lim;
  const [f, map] = Object.entries(lim.by)[0] || [], v = String((vals || {})[f]);
  return (map || {})[v] || {off: true, why: `not with the ${f.replace(/_/g, ' ')} ${v}`};
}
const limNum = lim => !!lim && !lim.off && (lim.min != null || lim.max != null);   // a range to keep to
function limRange(s, lim) {   // [lo, hi, step] a value typed must keep to (null: no bound), from the manifest and the camera
  let lo = s.min ?? null, hi = s.max ?? null;
  if (lim && lim.min != null) lo = lo == null ? lim.min : Math.max(lo, lim.min);
  if (lim && lim.max != null) hi = hi == null ? lim.max : Math.min(hi, lim.max);
  return [lo, hi, (lim && lim.step) || (s.type === 'int' ? 1 : null)];
}
function limText(s, lim) {   // what the help of the field adds for this camera
  if (!lim) return '';
  if (lim.off) return `\nThis camera: not possible (${lim.why || 'no such control'}): it keeps its own.`;
  if (lim.names) return `\nThis camera has: ${lim.names.join(', ')}.`;
  if (lim.choices) return `\nThis camera has: ${lim.choices.join(', ')}.`;
  const [lo, hi] = limRange(s, lim), u = s.unit ? ' ' + s.unit : '';
  return (lo != null && hi != null ? `\nThis camera: ${lo} to ${hi}${u}${s.default < lo || s.default > hi ? ` (and ${s.default}, the default: see above)` : ''}.` : '') +
    (lim.note ? `\n${lim.note[0].toUpperCase() + lim.note.slice(1)}.` : '');   // what the camera offers, as it says it
}
function limFix(el, s, lim) {   // a value out of the range of the camera: brought back into it (the default stays)
  const x = el.value.trim();
  if (x === '' || !limNum(lim)) return false;
  let v = Number(x);   // a word (gain "max") is left as it is
  if (!Number.isFinite(v) || v === Number(s.default)) return false;
  const [lo, hi, step] = limRange(s, lim);
  if (Array.isArray(lim.values) && lim.values.length) v = lim.values.reduce((a, b) => Math.abs(b - v) < Math.abs(a - v) ? b : a);   // the nearest the camera offers
  else if (step && lo != null) v = +(lo + Math.round((v - lo) / step) * step).toFixed(6);
  if (lo != null) v = Math.max(lo, v);
  if (hi != null) v = Math.min(hi, v);
  if (v === Number(x)) return false;
  el.value = String(v);
  return true;
}
function field(drv, s, v, files, lim) {
  const t = esc((s.help || '') + (s.applies === 'camera' ? '\n(written into the camera)' : '') + limText(s, lim)), lab = esc(s.label || s.name) + (s.unit ? ` (${esc(s.unit)})` : '');
  const off = lim && lim.off, adv = /^(exposure|gain)/.test(s.name) ? '' : ' data-adv';   // Standard (base/level.js): the exposure and the gain, and what was changed
  if (off) v = undefined;   // the field shows the default, greyed: the value kept for another camera of this driver stays stored
  const data = `data-drv="${esc(drv)}" data-set="${esc(s.name)}" data-def="${esc(String(s.default))}"${off ? ' disabled' : ''}`;
  const lclass = off ? ' class="off"' : '';
  if (s.type === 'enum')
    return `<label${lclass}${adv} title="${t}">${lab}<select ${data}>${(s.choices || []).map(c => `<option ${String(c) === String(v !== undefined ? v : s.default) ? 'selected' : ''}` +
      `${lim && lim.choices && !lim.choices.includes(String(c)) ? ' disabled' : ''}>${esc(c)}</option>`).join('')}</select></label>`;   // a choice the camera has not: greyed
  if (s.type === 'bool')
    return `<label class="cb${off ? ' off' : ''}"${adv} title="${t}"><input type="checkbox" ${data} ${(v !== undefined ? v === true || v === 'true' : s.default) ? 'checked' : ''}> ${lab}</label>`;
  if (s.type === 'int' || s.type === 'float') {   // the input bounds: those of the camera, widened to the default
    let [lo, hi, step] = limRange(s, off ? null : lim);
    if (lo != null && Number(s.default) < lo) lo = Number(s.default);
    if (hi != null && Number(s.default) > hi) hi = Number(s.default);
    return `<label${lclass}${adv} title="${t}">${lab}<input type="number" ${data} size="8" step="${s.type === 'int' && !(lim && lim.step) ? 1 : 'any'}"` +
      `${lo != null ? ` min="${lo}"` : ''}${hi != null ? ` max="${hi}"` : ''} placeholder="${esc(String(s.default))}" value="${v !== undefined ? esc(String(v)) : ''}"></label>`;
  }
  const dl = !!(files && files.length);   // a setting that names a file: the files known, or any path typed
  const ph = lim && lim.names && lim.names.length && !s.default ? `e.g. ${lim.names[0]}=…` : String(s.default || '(none)');   // the controls of the camera
  const inp = `<input ${data}${dl ? ' class="fpin" autocomplete="off" role="combobox" aria-expanded="false"' : ''} size="${Math.min(48, Math.max(12, String(s.default || '').length + 4))}" placeholder="${esc(ph)}" value="${v !== undefined ? esc(String(v)) : ''}">`;
  if (!dl) return `<label${lclass}${adv} title="${t}">${lab}${inp}</label>`;
  // our own list, not a <datalist>: a browser shows a datalist only when it likes, and only the files like the text
  return `<label${lclass}${adv} title="${t}\nThe list: the files of the driver, and those saved from the Viewer; any path may be typed.">${lab}<span class="filepick">${inp}` +
    `<button type="button" class="fpbtn" tabindex="-1" aria-label="The files"${off ? ' disabled' : ''}><ui-icon name="chevron-down" size="sm"></ui-icon></button>` +
    `<div class="pop fplist" role="listbox" hidden>${files.map(f => `<button type="button" class="fprow" role="option" tabindex="-1" data-v="${esc(f.value)}">` +
      `<span class="mono">${esc(f.value)}</span>${f.label && f.label !== f.value && !f.value.endsWith('/' + f.label) ? `<span class="muted">${esc(f.label)}</span>` : ''}</button>`).join('')}</div></span></label>`;
}
// a field with a list of files: every file is listed when the field is entered or its arrow clicked; what is typed
// narrows the list (all of it again when nothing is like it); a click, or the arrows and Enter, choose one
export function filePick(w) {   // a field with its list (.filepick: an input, .fpbtn, .fplist of .fprow[data-v]): typed text filters the list
  const el = w.querySelector('input'), pop = w.querySelector('.fplist'), rows = [...pop.querySelectorAll('.fprow')];
  let cur = -1, typed = false;
  const vis = () => rows.filter(r => !r.hidden);
  const mark = i => { cur = i; vis().forEach((r, k) => r.classList.toggle('hi', k === i)); if (i >= 0) vis()[i].scrollIntoView({block: 'nearest'}); };
  const show = () => {
    const q = typed ? el.value.trim().toLowerCase() : '';
    const like = rows.filter(r => !q || r.dataset.v.toLowerCase().includes(q));
    rows.forEach(r => { r.hidden = like.length && !like.includes(r); r.classList.toggle('on', r.dataset.v === el.value); });
    pop.hidden = false; el.setAttribute('aria-expanded', 'true'); mark(-1);
  };
  const hide = () => { pop.hidden = true; el.setAttribute('aria-expanded', 'false'); typed = false; };
  const pick = r => { el.value = r.dataset.v; hide(); el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); };
  el.addEventListener('focus', () => { typed = false; show(); });
  el.addEventListener('click', () => { if (pop.hidden) show(); });
  el.addEventListener('input', e => { if (e.isTrusted) { typed = true; show(); } });
  el.addEventListener('blur', hide);
  el.addEventListener('keydown', e => {
    const n = vis().length;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (pop.hidden) show(); mark(n ? (cur + (e.key === 'ArrowDown' ? 1 : n - 1)) % n : -1); }
    else if (e.key === 'Enter' && !pop.hidden && cur >= 0) { e.preventDefault(); pick(vis()[cur]); }
    else if (e.key === 'Escape' && !pop.hidden) { e.preventDefault(); hide(); }
  });
  w.querySelector('.fpbtn').addEventListener('mousedown', e => { e.preventDefault(); if (pop.hidden) { el.focus(); show(); } else hide(); });
  pop.addEventListener('mousedown', e => e.preventDefault());   // the field keeps the focus: no blur before the click
  rows.forEach(r => r.addEventListener('click', () => pick(r)));
}
const SYNC = {on: false};   // a value copied into the other form (its listener does not copy it back)
export function setFields(box, key, onChange) {   // the fields of the driver of this camera, in a box
  const d = driverOf(key);
  box.dataset.key = key || '';
  if (!d) { box.innerHTML = ''; box.dataset.drv = ''; return; }
  const cur = setStored(key), S = d.settings || [];
  const eff = Object.fromEntries(S.map(s => [s.name, cur[s.name] !== undefined ? cur[s.name] : s.default]));
  const deps = new Set(S.flatMap(s => { const l = limRaw(key, s.name); return l && l.by ? Object.keys(l.by) : []; }));   // the pixel format of a Basler
  box.dataset.drv = d.name;
  box.innerHTML = S.length ? `<div class="row">${S.map(s => field(d.name, s, cur[s.name], (d.files || {})[s.name], limOf(key, s.name, eff))).join('')}</div>` : '<p class="note">this driver has no setting</p>';
  S.forEach(s => {   // the range of this camera: a value kept from another one brought into it now, one typed when it is left
    const el = box.querySelector(`[data-set="${s.name}"]`), lim = limOf(key, s.name, eff);
    if (!el || el.tagName !== 'INPUT' || el.type === 'checkbox' || !limNum(lim)) return;
    limFix(el, s, lim);
    el.addEventListener('change', () => { if (limFix(el, s, lim)) el.dispatchEvent(new Event('input')); });
  });
  box.querySelectorAll('.filepick').forEach(filePick);
  levelMark(box);
  if (!box.dataset.marks) { box.dataset.marks = '1'; box.addEventListener('change', () => levelMark(box)); }   // (a camera preset, a calibration, the other form: a value that is not the default shows)
  const again = el => { if (deps.has(el.dataset.set)) setTimeout(() => setFields(box, key, onChange)); };   // the ranges that follow it
  box.querySelectorAll('[data-set]').forEach(el => el.addEventListener(el.tagName === 'SELECT' || el.type === 'checkbox' ? 'change' : 'input', () => {
    if (SYNC.on) { again(el); return; }   // a value copied from the other form: stored already
    const v = setStored(key), x = el.type === 'checkbox' ? el.checked : el.value.trim();
    if (el.type === 'checkbox' ? x === (el.dataset.def === 'true') : x === '') delete v[el.dataset.set]; else v[el.dataset.set] = x;
    setStore(key, v);
    document.querySelectorAll(`[data-drv="${d.name}"][data-set="${el.dataset.set}"]`).forEach(o => {   // the other form, when it shows the same camera
      if (o === el || (o.closest('.drvset') || {dataset: {}}).dataset.key !== box.dataset.key) return;
      if (o.type === 'checkbox') o.checked = el.checked; else o.value = el.value;
      SYNC.on = true;
      try { o.dispatchEvent(new Event('change', {bubbles: true})); } finally { SYNC.on = false; }   // the tab of Start keeps it
    });
    if (onChange) onChange();
    again(el);
  }));
}

// ---- raw data per hour of a camera with these settings (the [[rates]] of its manifest, as the server computes it) ----
export function rateOf(key, values) {
  const d = driverOf(key); if (!d) return null;
  const e = setEffective(key, values), pix = e.pixel_format || (d.pixel_formats || [])[0];
  const r = (d.rates || []).find(x => x.pixel_format === pix); if (!r) return null;
  const own = k => { const v = (camOf(key) || {})[k]; return typeof v === 'number' && v > 0 ? v : 0; };   // what the camera says it has (the videos of a demo camera)
  const w = parseFloat(e.width) || own('width') || r.width, h = parseFloat(e.height) || own('height') || r.height, fps = parseFloat(e.fps) || own('fps') || r.fps;
  return r.gb_per_hour * (w * h * fps) / (r.width * r.height * r.fps);
}
export function shapeOf(key, values) {   // the frames it will give: {fmt, w, h, fps}, null for what nothing says (as codec.shape of the server)
  const d = driverOf(key); if (!d) return null;
  const e = setEffective(key, values), c = camOf(key) || {};   // (the rates of the driver are an example, not this camera)
  const one = k => [e[k], c[k]].map(parseFloat).find(x => x > 0 && isFinite(x)) || null;
  return {fmt: e.pixel_format || (d.pixel_formats || [])[0] || null, w: one('width'), h: one('height'), fps: one('fps')};
}
export const pixOf = (key, values) => setEffective(key, values).pixel_format || ((driverOf(key) || {}).pixel_formats || [])[0] || '?';

// ---------------- camera presets: a named set of settings of a driver (campresets.py), in Start and the Viewer ----------------
export const CP = {presets: {}, loaded: false};
export async function loadCamPresets() {
  const r = await api('/api/camera/presets');
  if (!r.error) { CP.presets = r.presets || {}; CP.loaded = true; }
  document.querySelectorAll('.campre[data-key]').forEach(row => campreFill(row, row.dataset.key, $('#' + row.dataset.box)));
}
const sameSettings = (a, b) => { const k = new Set([...Object.keys(a), ...Object.keys(b)]); return [...k].every(x => String(a[x] ?? '') === String(b[x] ?? '')); };
function campreMark(row, box) {   // the preset whose settings are those of the fields, else none
  const sel = row.querySelector('select'); if (!sel) return;
  const L = CP.presets[box.dataset.drv] || [], now = setValues(box);
  const hit = L.find(p => !p.error && sameSettings(p.settings || {}, now));
  sel.value = hit ? hit.name : '';
  row.querySelector('[data-del]').disabled = !hit;
  if (hit && !row.querySelector('input').value) row.querySelector('input').placeholder = hit.name;
}
// The row of the camera presets of the driver of this camera, over its fields (box): choose one to load it, a name to
// save the fields as one, delete the one chosen
export function campreFill(row, key, box) {
  const d = driverOf(key), c = camOf(key) || {};
  row.dataset.key = key || ''; row.dataset.box = box.id;
  if (!d || !(d.settings || []).length) { row.innerHTML = ''; row.style.display = 'none'; return; }
  row.style.display = '';
  const L = (CP.presets[d.name] || []).slice(), model = (c.model || '').toLowerCase();
  L.sort((a, b) => ((b.model || '').toLowerCase() === model) - ((a.model || '').toLowerCase() === model) || a.name.localeCompare(b.name));
  row.innerHTML = `<label title="A named set of settings of the ${esc(d.label || d.name)} driver, saved on this machine (shared by Start and the Viewer). Choose one: its values fill the fields (those it does not set take their default)">Camera preset
      <select><option value="">${L.length ? '— none (the fields as they are) —' : '— no preset of this driver yet —'}</option>${L.map(p => p.error
        ? `<option disabled>${esc(p.name)}: ${esc(p.error)}</option>`
        : `<option value="${esc(p.name)}">${esc(p.name)}${p.model ? ' · ' + esc(p.model) : ''}</option>`).join('')}</select></label>
    <label title="Saves the settings of these fields under this name (letters, digits, space _ . -), for this driver">Save as<input size="18" maxlength="60" autocomplete="off" placeholder="name"></label>
    <button class="btn" type="button" data-save data-op>Save the preset</button>
    <button class="btn danger" type="button" data-del data-op title="Deletes the preset chosen">Delete</button>`;
  const sel = row.querySelector('select'), inp = row.querySelector('input');
  sel.onchange = () => {
    const p = L.find(x => x.name === sel.value);
    if (!p) return;
    box.querySelectorAll('[data-set]').forEach(el => {   // its values, else the defaults; each field says it changed
      const v = (p.settings || {})[el.dataset.set], def = el.dataset.def;
      if (el.type === 'checkbox') el.checked = v !== undefined ? v === true || v === 'true' : def === 'true';
      else if (el.tagName === 'SELECT') el.value = String(v !== undefined ? v : def);
      else el.value = v !== undefined ? String(v) : '';
      el.dispatchEvent(new Event(el.tagName === 'SELECT' || el.type === 'checkbox' ? 'change' : 'input', {bubbles: true}));
      el.dispatchEvent(new Event('change', {bubbles: true}));
    });
    if (p.dropped && p.dropped.length) notify('warn', `Preset ${p.name}: ${p.dropped.join(', ')} no longer a setting of the driver, left out`);
    campreMark(row, box);
  };
  const save = async overwrite => {
    const name = inp.value.trim() || inp.placeholder.trim();
    if (!name || name === 'name') return notify('warn', 'Give the preset a name');
    const r = await api('/api/camera/preset', {driver: d.name, name, settings: setValues(box), model: c.model || '', overwrite});
    if (r.exists && !overwrite) { if (await ask({title: 'Overwrite the preset?', html: `A camera preset <b>${esc(name)}</b> exists for this driver: replace its settings by those of the fields?`, yes: 'Overwrite', no: 'Cancel'})) return save(true); return; }
    if (r.error) return notify('error', 'Preset not saved: ' + r.error, 12000);
    CP.presets = r.presets || CP.presets; inp.value = '';
    notify('ok', `Camera preset “${name}” saved`);
    document.querySelectorAll('.campre[data-key]').forEach(x => campreFill(x, x.dataset.key, $('#' + x.dataset.box)));
  };
  row.querySelector('[data-save]').onclick = () => save(false);
  inp.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); save(false); } };
  row.querySelector('[data-del]').onclick = async () => {
    if (!sel.value || !await ask({title: 'Delete the preset?', html: `The camera preset <b>${esc(sel.value)}</b> of this driver is deleted on this machine.`, yes: 'Delete', no: 'Cancel', danger: true})) return;
    const r = await api('/api/camera/preset/delete', {driver: d.name, name: sel.value});
    if (r.error) return notify('error', 'Preset not deleted: ' + r.error);
    CP.presets = r.presets || CP.presets; notify('info', 'Camera preset deleted');
    document.querySelectorAll('.campre[data-key]').forEach(x => campreFill(x, x.dataset.key, $('#' + x.dataset.box)));
  };
  if (!box.dataset.campre) {   // a field typed: the preset chosen no longer says what is used
    box.dataset.campre = '1';
    ['input', 'change'].forEach(ev => box.addEventListener(ev, () => { const r = document.querySelector(`.campre[data-box="${box.id}"]`); if (r && r.querySelector('select')) campreMark(r, box); }));
  }
  campreMark(row, box);
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  if (DEF && DEF.cameras) setCams(DEF.cameras, DEF.drivers, {});
  loadCamPresets();
}
