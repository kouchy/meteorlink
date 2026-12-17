import {$, api, ask, esc, notify} from '../base/core.js';
import {updActions} from '../availability.js';
import {dParamsChanged} from '../replay/navigate.js';

// ---------------- FMDT presets (4 detection settings, one preset per camera) ----------------
export let FP = null;
export const FP_KEYS = ['hyst_lo', 'hyst_hi', 'knn_d', 'trk_ddev'];
function fpBlock(px, title) {
  $('#' + px + '_fmdt').innerHTML = `<div class="fmdtbox"><div class="row">
    <label>${title}<select id="${px}_preset"></select></label>
    ${FP_KEYS.map((k, i) => `<label>${['--ccl-hyst-lo', '--ccl-hyst-hi', '--knn-d', '--trk-ddev'][i]}<input type="number" id="${px}_${k}" step="${i < 2 ? 1 : 'any'}"></label>`).join('')}
    <button class="btn" id="${px}_save" title="Store these 4 values in the selected preset (on meteor)">Save to preset</button>
    <button class="btn" id="${px}_reset" title="Campaign: follow run_night.sh again. Demo: values calibrated on the demo videos">Reset preset</button>
    </div><p class="note" id="${px}_src" style="margin-top:-4px"></p></div>`;
  $('#' + px + '_preset').onchange = () => fpFill(px, $('#' + px + '_preset').value);
  FP_KEYS.forEach(k => $('#' + px + '_' + k).oninput = () => { fpNote(px); if (px === 'd') dParamsChanged(); if (px === 'm') updActions(); });
  $('#' + px + '_save').onclick = async () => {
    const id = $('#' + px + '_preset').value;
    if (!await ask({title: 'Save the preset?', yes: 'Save', html: `<span class="mono">${esc(FP_KEYS.map(k => $('#' + px + '_' + k).value).join(' / '))}</span> replace the values stored in the preset <b>${esc(FP.presets[id].label)}</b>.`})) return;
    const r = await api('/api/fmdt/preset', {id, values: fpValues(px)});
    if (r.error) return notify('error', 'Preset not saved: ' + r.error);
    notify('ok', 'Preset saved: ' + FP.presets[id].label);
    FP.presets = r.presets; ['s', 'd', 'm'].forEach(x => fpNote(x));
  };
  $('#' + px + '_reset').onclick = async () => {
    const id = $('#' + px + '_preset').value;
    if (!await ask({title: 'Reset the preset?', yes: 'Reset', html: `The values saved in <b>${esc(FP.presets[id].label)}</b> are replaced by its original ones (campaign: the values of run_night.sh; demo: the values calibrated on the demo videos).`})) return;
    const r = await api('/api/fmdt/preset', {id, reset: true});
    if (r.error) return notify('error', 'Preset not reset: ' + r.error);
    notify('ok', 'Preset reset: ' + FP.presets[id].label);
    FP.presets = r.presets; fpFill(px, id);
  };
}
export function fpValues(px) { const o = {}; FP_KEYS.forEach(k => o[k] = $('#' + px + '_' + k).value); return o; }
export function fpFill(px, id) {
  if (!FP) return;
  $('#' + px + '_preset').value = id;
  const v = FP.presets[id].values;
  FP_KEYS.forEach(k => $('#' + px + '_' + k).value = v[k]);
  fpNote(px);
  if (px === 'd') dParamsChanged();
}
export function fpNote(px) {
  if (!FP) return;
  const p = FP.presets[$('#' + px + '_preset').value], cur = fpValues(px);
  const changed = FP_KEYS.some(k => parseFloat(cur[k]) !== parseFloat(p.values[k]));
  $('#' + px + '_src').innerHTML = (p.follow ? 'preset follows run_night.sh' : `preset saved ${esc(p.saved || '(built-in values)')}`) +
    (changed ? ' · <span class="lvl warn">modified, not saved (used as is)</span>' : '') + ` · stored in ${esc(FP.file)}`;
}
export async function fpLoad() {
  const r = await api('/api/fmdt/presets');
  if (r.error) { setTimeout(fpLoad, 5000); return; }
  FP = r;
  ['s', 'd', 'm'].forEach(px => {
    const sel = $('#' + px + '_preset'), keep = sel.value;
    sel.innerHTML = Object.values(FP.presets).map(p => `<option value="${p.id}">${esc(p.label)}</option>`).join('');
    fpFill(px, keep && FP.presets[keep] ? keep : (px === 'd' || ($('#f_demo') && $('#f_demo').checked) ? FP.demo : FP.campaign));
  });
}
export let mInit = null;
export function setMInit(v) { return mInit = v; }   // an imported name cannot be assigned
// the values of the demo set as a query for the Replay, once the presets are loaded
export function demoParams() { return FP ? fpValues('d') : null; }

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  fpBlock('s', 'FMDT detection preset');
  fpBlock('d', 'FMDT preset for the markers');
  fpBlock('m', 'Start from preset');
}
