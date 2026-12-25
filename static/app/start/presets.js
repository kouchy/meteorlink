import {$, api, ask, DEF, esc, notify, setDis} from '../base/core.js';
import {store} from '../base/theme.js';
import {updActions} from '../availability.js';
import {camOf} from './drivers.js';

// ---------------- FMDT presets: files, the shipped ones (presets/fmdt/) and those made here (<config>/fmdt_presets/) ----------------
// A preset holds every setting of FMDT for a camera and a lens: the 4 detection settings, the other numeric ones,
// any other option of fmdt-detect, the margin of the clips, the conversion to 8 bits and the automatic black level.
// Start picks one from the list; the editor shows all of it and saves it as a preset of the user.
export let FP = null;   // /api/fmdt/presets: {presets, params, more, shipped_dir, user_dir}
export const FP_KEYS = ['hyst_lo', 'hyst_hi', 'knn_d', 'trk_ddev'];
export const fpGet = name => FP && FP.presets.find(p => p.name === name) || null;
const paramsTxt = p => FP_KEYS.map(k => (p.params || {})[k]).join(' / ');

// ---- the list of Start ----
export function presetFill(camKey) {   // the presets of the camera model first; the choice made for this camera is kept
  if (!FP) return;
  const sel = $('#f_preset'), cam = camOf(camKey) || {}, model = (cam.model || '').toLowerCase();
  const fits = p => !!model && !!p.camera && (model.includes(p.camera.toLowerCase()) || p.camera.toLowerCase().includes(model));
  const ok = FP.presets.filter(p => !p.error), mine = ok.filter(fits), other = ok.filter(p => !fits(p)), bad = FP.presets.filter(p => p.error);
  const want = [sel.dataset.want, store('preset:' + camKey), ((DEF && DEF.preset_for) || {})[camKey]].find(n => n && fpGet(n) && !fpGet(n).error)
    || (mine[0] || ok[0] || {}).name;
  sel.dataset.want = '';
  const opt = p => `<option value="${esc(p.name)}" ${p.name === want ? 'selected' : ''}>${esc(p.label || p.name)}${p.source === 'user' ? ' (yours)' : ''}</option>`;
  sel.innerHTML = (mine.length ? `<optgroup label="For this camera (${esc(cam.model || '?')})">${mine.map(opt).join('')}</optgroup>` : '') +
    (other.length ? `<optgroup label="${mine.length ? 'Other cameras' : 'Presets'}">${other.map(opt).join('')}</optgroup>` : '') +
    (bad.length ? `<optgroup label="Unreadable">${bad.map(p => `<option disabled>${esc(p.name)}: ${esc(p.error)}</option>`).join('')}</optgroup>` : '') +
    (!ok.length ? '<option value="">no preset: make one with See / edit</option>' : '');
  presetNote();
}
export function presetNote() {
  const p = fpGet($('#f_preset').value), cam = camOf($('#f_cam').value) || {};
  if (!p) { $('#f_presetNote').textContent = ''; return; }
  const other = p.camera && cam.model && !cam.model.toLowerCase().includes(p.camera.toLowerCase()) && !p.camera.toLowerCase().includes(cam.model.toLowerCase());
  $('#f_presetNote').innerHTML = `<span class="mono">${esc(p.name)}</span> · ${p.source === 'user' ? 'yours' : 'shipped with MeteorLink'}` +
    (p.camera ? ` · for ${esc(p.camera)}${p.lens ? ', ' + esc(p.lens) : ''}` : '') +
    (other ? ` <span class="lvl warn">· made for another camera than ${esc(cam.model)}</span>` : '') +
    `<br>hyst ${esc((p.params || {}).hyst_lo)}/${esc((p.params || {}).hyst_hi)} · knn ${esc((p.params || {}).knn_d)} · ddev ${esc((p.params || {}).trk_ddev)}` +
    Object.entries(p.more || {}).map(([k, v]) => ` · ${esc(k)} ${esc(v)}`).join('') +
    (p.options ? ` · <span class="mono">${esc(p.options)}</span>` : '') +
    ` · ${p.clips === false ? 'no clip' : `clips ±${esc(p.ext_margin)} frames`}${p.restart_h > 0 ? ` · restarted every ${esc(p.restart_h)} h` : ''} · shift ${esc(p.fmdt_shift)} · black ${esc(p.fmdt_black)}` +
    (p.description ? `<br>${esc(p.description)}` : '');
}
export async function fpLoad() {
  const r = await api('/api/fmdt/presets');
  if (r.error) { setTimeout(fpLoad, 5000); return; }
  FP = r;
  presetFill($('#f_cam').value);
  mFill();
}

// ---- the editor ----
let PE_OPTS = [], PE_SEQ = 0, PE_T = null;
function peBuild() {
  $('#pe_params').innerHTML = FP.params.map(q => `<label title="${esc(q.opt)}">${esc(q.opt)}<input type="number" id="pe_p_${q.key}" step="${q.int ? 1 : 'any'}" min="${q.min}" max="${q.max}" size="6"></label>`).join('');
  $('#pe_more').innerHTML = FP.more.map(q => `<label title="${esc(q.help)} (empty: FMDT's default)">${esc(q.opt)}<input type="number" id="pe_m_${q.key}" step="${q.int ? 1 : 'any'}" min="${q.min}" max="${q.max}" size="6"></label>`).join('');
}
function peFill(p) {
  if (!$('#pe_p_hyst_lo')) peBuild();
  const v = (k, x) => $('#pe_' + k).value = x == null ? '' : String(x);
  v('name', p.name); v('label', p.label); v('camera', p.camera); v('lens', p.lens); v('desc', p.description);
  FP.params.forEach(q => v('p_' + q.key, (p.params || {})[q.key]));
  FP.more.forEach(q => v('m_' + q.key, (p.more || {})[q.key]));
  v('opts', p.options); v('margin', p.ext_margin != null ? p.ext_margin : 15); $('#pe_clips').checked = p.clips !== false; $('#pe_margin').disabled = p.clips === false; v('restart', p.restart_h || ''); v('shift', p.fmdt_shift || 'auto'); v('black', p.fmdt_black || 'auto');
  v('boff', p.fmdt_black_offset != null ? p.fmdt_black_offset : 0); v('bsig', p.fmdt_black_sigma != null ? p.fmdt_black_sigma : 2);
  v('bfree', p.fmdt_black_noise_free != null ? p.fmdt_black_noise_free : 8);
  peUpd(); peCheckSoon();
}
function peValues() {
  const g = k => $('#pe_' + k).value.trim(), o = {};
  FP.more.forEach(q => { if (g('m_' + q.key) !== '') o[q.key] = g('m_' + q.key); });
  return {name: g('name'), label: g('label'), camera: g('camera'), lens: g('lens'), description: $('#pe_desc').value.trim(),
          params: Object.fromEntries(FP.params.map(q => [q.key, g('p_' + q.key)])), more: o, options: g('opts'),
          clips: $('#pe_clips').checked, ext_margin: g('margin') === '' ? 15 : g('margin'), restart_h: g('restart') === '' ? 0 : g('restart'), fmdt_shift: g('shift') || 'auto', fmdt_black: g('black') || 'auto',
          fmdt_black_offset: g('boff') === '' ? 0 : g('boff'), fmdt_black_sigma: g('bsig') === '' ? 2 : g('bsig'),
          fmdt_black_noise_free: g('bfree') === '' ? 8 : g('bfree')};
}
function peUpd() {
  const name = $('#pe_name').value.trim(), old = fpGet(name);
  const why = !/^fmdt_[A-Za-z0-9_.-]{1,80}$/.test(name) ? 'the name is fmdt_ then letters, digits, _ . -'
    : old && old.source === 'shipped' ? 'a preset shipped with MeteorLink keeps its values: give it another name'
    : PE_OPTS.length ? 'fix the other FMDT options first' : '';
  setDis('#pe_save', why);
  $('#pe_save').textContent = old && old.source === 'user' ? 'Save (replaces yours)' : 'Save as a new preset';
  setDis('#pe_del', !old ? 'no preset of this name' : old.source !== 'user' ? 'a shipped preset cannot be deleted' : '');
  $('#pe_msg').textContent = why;
  $('#pe_where').textContent = old ? old.path || '' : `saved in ${FP.user_dir}/${name || 'fmdt_…'}.json`;
}
async function peCheck() {   // the other options: names from fmdt-detect --help, those the night sets itself refused
  const seq = ++PE_SEQ, opts = $('#pe_opts').value.trim();
  if (!opts) { PE_OPTS = []; $('#pe_optIssues').innerHTML = ''; $('#pe_opts').classList.remove('bad'); peUpd(); return; }
  const r = await api('/api/start/check', {options: opts, more: peValues().more});
  if (seq !== PE_SEQ || r.error) return;
  PE_OPTS = (r.issues || []).filter(i => i.field === 'options');
  $('#pe_opts').classList.toggle('bad', PE_OPTS.length > 0);
  $('#pe_optIssues').innerHTML = PE_OPTS.map(i => `<div class="lvl error">✖ ${esc(i.msg)}</div>`).join('');
  peUpd();
}
const peCheckSoon = () => { clearTimeout(PE_T); PE_T = setTimeout(peCheck, 350); };
async function peSave() {
  const p = peValues();
  let r = await api('/api/fmdt/preset', {preset: p, overwrite: false});
  if (r.exists) {
    if (!await ask({title: 'Replace your preset?', yes: 'Replace', html: `A preset of yours is named <span class="mono">${esc(p.name)}</span>: its values are replaced by these ones.`})) return;
    r = await api('/api/fmdt/preset', {preset: p, overwrite: true});
  }
  if (r.error) return notify('error', 'Preset not saved: ' + r.error, 15000);
  FP.presets = r.presets.presets; $('#f_preset').dataset.want = r.name;
  presetFill($('#f_cam').value); store('preset:' + $('#f_cam').value, r.name); mFill();
  notify('ok', 'Preset saved: ' + r.path);
  peUpd();
}
async function peDelete() {
  const name = $('#pe_name').value.trim();
  if (!await ask({title: 'Delete the preset?', yes: 'Delete', danger: true, html: `Your preset <span class="mono">${esc(name)}</span> is deleted (the nights that used it keep their copy).`})) return;
  const r = await api('/api/fmdt/preset/delete', {name});
  if (r.error) return notify('error', 'Preset not deleted: ' + r.error);
  FP.presets = r.presets.presets; presetFill($('#f_cam').value); mFill();
  notify('ok', 'Preset deleted: ' + name); peUpd();
}

// ---- Monitor: the 4 settings of the running night, which may start from a preset ----
export function mFill() {
  if (!FP) return;
  const sel = $('#m_preset'), keep = sel.value;
  sel.innerHTML = '<option value="">(as the night runs)</option>' + FP.presets.filter(p => !p.error).map(p => `<option value="${esc(p.name)}">${esc(p.label || p.name)}: ${esc(paramsTxt(p))}</option>`).join('');
  sel.value = keep && fpGet(keep) ? keep : '';
}
export function fpValues(px) { const o = {}; FP_KEYS.forEach(k => o[k] = $('#' + px + '_' + k).value); return o; }
export let mInit = null;
export function setMInit(v) { return mInit = v; }   // an imported name cannot be assigned

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#m_fmdt').innerHTML = `<div class="fmdtbox"><div class="row">
    <label title="Puts the 4 values of a preset in the fields (nothing is applied before Apply now)">Take the values of<select id="m_preset"></select></label>
    ${FP_KEYS.map((k, i) => `<label>${['--ccl-hyst-lo', '--ccl-hyst-hi', '--knn-d', '--trk-ddev'][i]}<input type="number" id="m_${k}" step="${i < 2 ? 1 : 'any'}"></label>`).join('')}
    </div></div>`;
  $('#m_preset').onchange = () => { const p = fpGet($('#m_preset').value); if (p) FP_KEYS.forEach(k => $('#m_' + k).value = p.params[k]); updActions(); };
  FP_KEYS.forEach(k => $('#m_' + k).oninput = () => updActions());
  $('#f_preset').addEventListener('change', () => { store('preset:' + $('#f_cam').value, $('#f_preset').value); presetNote(); if ($('#pe_box').style.display !== 'none') peFill(fpGet($('#f_preset').value) || {}); });
  $('#pe_open').onclick = () => {
    if (!FP) return;
    const show = $('#pe_box').style.display === 'none';
    $('#pe_box').style.display = show ? '' : 'none';
    if (show) {
      const p = fpGet($('#f_preset').value), cam = camOf($('#f_cam').value) || {};
      peFill(p || {name: 'fmdt_', camera: cam.model || '', params: {hyst_lo: 55, hyst_hi: 80, knn_d: 10, trk_ddev: 4}});
    }
  };
  $('#pe_close').onclick = () => $('#pe_box').style.display = 'none';
  $('#pe_clips').onchange = () => { $('#pe_margin').disabled = !$('#pe_clips').checked; };
  $('#pe_box').addEventListener('input', e => { if (e.target.id === 'pe_opts' || e.target.id.startsWith('pe_m_')) peCheckSoon(); peUpd(); });
  $('#pe_save').onclick = peSave;
  $('#pe_del').onclick = peDelete;
  fpLoad();
}
