import {$, api, DEF, esc, notify} from '../base/core.js';
import {store} from '../base/theme.js';

// ---------------- the cameras of the drivers and their settings (docs/dev/camera-drivers.md) ----------------
// One list of cameras for Start and for the camera settings of Camera / Replay: "driver:id", as the drivers say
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
const KEY = d => 'drvset:' + d;
export function setStored(driver) { try { return JSON.parse(store(KEY(driver)) || '{}') || {}; } catch (e) { return {}; } }
function setStore(driver, v) { store(KEY(driver), JSON.stringify(v)); }
export function setSetting(driver, name, value) {   // a value given by the page (the black level calibrated)
  const v = setStored(driver); if (value === '' || value == null) delete v[name]; else v[name] = value; setStore(driver, v);
  document.querySelectorAll(`[data-drv="${driver}"][data-set="${name}"]`).forEach(el => {
    if (el.type === 'checkbox') el.checked = value === true || value === 'true'; else el.value = value == null ? '' : String(value);
  });
}
export function setValues(box) {   // {name: value} of the fields of a box (only those typed: the others are the defaults)
  const o = {};
  box.querySelectorAll('[data-set]').forEach(el => {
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
let DL = 0;   // ids of the lists of files (one per field: the same setting is in Start and in Camera / Replay)
function field(drv, s, v, files) {
  const t = esc((s.help || '') + (s.applies === 'camera' ? '\n(written into the camera)' : '')), lab = esc(s.label || s.name) + (s.unit ? ` (${esc(s.unit)})` : '');
  const data = `data-drv="${esc(drv)}" data-set="${esc(s.name)}" data-def="${esc(String(s.default))}"`;
  if (s.type === 'enum')
    return `<label title="${t}">${lab}<select ${data}>${(s.choices || []).map(c => `<option ${String(c) === String(v !== undefined ? v : s.default) ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select></label>`;
  if (s.type === 'bool')
    return `<label class="cb" title="${t}"><input type="checkbox" ${data} ${(v !== undefined ? v === true || v === 'true' : s.default) ? 'checked' : ''}> ${lab}</label>`;
  if (s.type === 'int' || s.type === 'float')
    return `<label title="${t}">${lab}<input type="number" ${data} size="8" step="${s.type === 'int' ? 1 : 'any'}"` +
      `${s.min != null ? ` min="${s.min}"` : ''}${s.max != null ? ` max="${s.max}"` : ''} placeholder="${esc(String(s.default))}" value="${v !== undefined ? esc(String(v)) : ''}"></label>`;
  const dl = files && files.length ? 'drvfiles' + (++DL) : '';   // a setting that names a file: the files known, or any path typed
  return `<label title="${t}${dl ? '\nThe list: the files of the driver, and those saved from Camera / Replay; any path may be typed.' : ''}">${lab}<input ${data}${dl ? ` list="${dl}"` : ''} size="${Math.min(48, Math.max(12, String(s.default || '').length + 4))}" placeholder="${esc(String(s.default || '(none)'))}" value="${v !== undefined ? esc(String(v)) : ''}">` +
    (dl ? `<datalist id="${dl}">${files.map(f => `<option value="${esc(f.value)}">${esc(f.label)}</option>`).join('')}</datalist>` : '') + '</label>';
}
export function setFields(box, key, onChange) {   // the fields of the driver of this camera, in a box
  const d = driverOf(key);
  if (!d) { box.innerHTML = ''; box.dataset.drv = ''; return; }
  const cur = setStored(d.name), S = d.settings || [];
  box.dataset.drv = d.name;
  box.innerHTML = S.length ? `<div class="row">${S.map(s => field(d.name, s, cur[s.name], (d.files || {})[s.name])).join('')}</div>` : '<p class="note">this driver has no setting</p>';
  box.querySelectorAll('[data-set]').forEach(el => el.addEventListener(el.tagName === 'SELECT' || el.type === 'checkbox' ? 'change' : 'input', () => {
    const v = setStored(d.name), x = el.type === 'checkbox' ? el.checked : el.value.trim();
    if (el.type === 'checkbox' ? x === (el.dataset.def === 'true') : x === '') delete v[el.dataset.set]; else v[el.dataset.set] = x;
    setStore(d.name, v);
    document.querySelectorAll(`[data-drv="${d.name}"][data-set="${el.dataset.set}"]`).forEach(o => {   // the other form
      if (o !== el) { if (o.type === 'checkbox') o.checked = el.checked; else o.value = el.value; }
    });
    if (onChange) onChange();
  }));
}

// ---- raw data per hour of a camera with these settings (the [[rates]] of its manifest, as the server computes it) ----
export function rateOf(key, values) {
  const d = driverOf(key); if (!d) return null;
  const e = setEffective(key, values), pix = e.pixel_format || (d.pixel_formats || [])[0];
  const r = (d.rates || []).find(x => x.pixel_format === pix); if (!r) return null;
  const w = parseFloat(e.width) || r.width, h = parseFloat(e.height) || r.height, fps = parseFloat(e.fps) || r.fps;
  return r.gb_per_hour * (w * h * fps) / (r.width * r.height * r.fps);
}
export const pixOf = (key, values) => setEffective(key, values).pixel_format || ((driverOf(key) || {}).pixel_formats || [])[0] || '?';

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  if (DEF && DEF.cameras) setCams(DEF.cameras, DEF.drivers, {});
}
