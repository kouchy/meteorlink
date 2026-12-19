import {$, num} from '../base/core.js';
import {formData} from '../base/datetime.js';
import {selFolder} from '../availability.js';
import {CMP} from './camera.js';
import {camOf, driverOf, pixOf, rateOf, setValues} from './drivers.js';

// ---------------- what Start will record: the camera, its raw format and data rate ----------------
export const camNow = () => $('#f_cam').value;
export const simulatedNow = () => !!(camOf(camNow()) || {}).simulated;
export const effPix = () => pixOf(camNow(), setValues($('#f_set')));
export const rateNow = () => rateOf(camNow(), setValues($('#f_set')));   // GB/h, null when the driver gives no rate
export function updPix() {
  const key = camNow(), d = selFolder(), rate = rateNow(), fd = formData($('#startForm'));
  if (!driverOf(key)) { $('#pixInfo').textContent = ''; return; }
  let txt = `${effPix()} · ` + (rate ? `~${num(rate)} GB/h` : 'data rate not given by the driver');
  if (rate && d && d.free_gb != null) txt += ` · ${d.name} (${num(d.free_gb)} GB free) holds ≈ ${num(Math.max(0, d.free_gb - 20) / rate, 1)} h`;
  const t = Date.parse((fd.until || '') + 'Z');
  if (rate && !isNaN(t)) { const need = (t - Date.now()) / 3.6e6; txt += ` · needed until the stop time: ${num(need, 1)} h (${num(need * rate)} GB)`; }
  const cr = fd.compress && fd.compress !== 'none' ? CMP[fd.compress] : null;
  if (rate && fd.compress && fd.compress !== 'none') txt += cr && d && d.free_gb != null ? ` · with ${fd.compress} ÷${num(cr, 2)} (measured): ≈ ${num(Math.max(0, d.free_gb - 20) / (rate / cr), 1)} h`
    : ` · with ${fd.compress}: fewer GB/h, Measure the compression says how many`;
  $('#pixInfo').textContent = txt;
}
export function fillCodecs() {   // the codecs the driver of the camera can write; the last choice is kept
  const d = driverOf(camNow()), have = (d && d.codecs) || ['none'], c = $('#f_cmp');
  const names = {none: 'none (.bin)', zstd: 'lossless zstd (.binz)', lz4: 'lossless lz4, fast (.binz)'};
  const keep = c.value || localStorage.getItem('compress') || 'none';
  c.innerHTML = have.map(k => `<option value="${k}">${names[k] || k}</option>`).join('');
  c.value = have.includes(keep) ? keep : 'none';
}
