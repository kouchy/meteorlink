import {$, DEF, esc, num} from '../base/core.js';
import {std} from '../base/level.js';
import {dtParse, dtVal, formData} from '../base/datetime.js';
import {selFolder} from '../availability.js';
import {cmpRatio} from './camera.js';
import {codecRate} from './codec.js';
import {camOf, driverOf, pixOf, rateOf, setValues} from './drivers.js';
import {readDom} from './tabs.js';

// When the night stops by itself: a duration typed takes the place of the stop time (its field is greyed, not sent)
export const durTyped = () => $('#startForm').elements.duration_min.value.trim();
export const durMin = () => { const v = durTyped(), x = Number(v); return v !== '' && isFinite(x) && x > 0 ? x : null; };
// The stop time: typed in UTC or in the local time of this computer (#f_untilTz), always handled and sent in UTC
const untilLocal = () => $('#f_untilTz').value === 'local';
const p2 = n => String(n).padStart(2, '0');
const localText = d => `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}T${p2(d.getHours())}:${p2(d.getMinutes())}:${p2(d.getSeconds())}`;
export function untilUtc() {   // the field in UTC; as typed when it is not a date (untilErr says so)
  const v = dtVal($('#f_until')), t = untilLocal() && dtParse(v) ? new Date(v).getTime() : NaN;
  return isNaN(t) ? v : new Date(t).toISOString().slice(0, 19);
}
export function untilSet(utc) { const t = Date.parse(utc + 'Z'); $('#f_until').value = untilLocal() && !isNaN(t) ? localText(new Date(t)) : utc; }
export const untilNow = () => dtParse(untilLocal() ? localText(new Date()) : new Date().toISOString().slice(0, 19));
export const untilVal = () => durTyped() ? '' : untilUtc();

// ---------------- what Start will record: the camera, its raw format and data rate ----------------
export const camNow = () => $('#f_cam').value;
export const simulatedNow = () => !!(camOf(camNow()) || {}).simulated;
export const effPix = () => pixOf(camNow(), setValues($('#f_set')));
export const rateNow = () => rateOf(camNow(), setValues($('#f_set')));   // GB/h, null when the driver gives no rate
export function updPix() {
  const key = camNow(), d = selFolder(), rate = rateNow(), fd = formData($('#startForm'));
  updRec();
  if (!driverOf(key)) { $('#pixInfo').textContent = ''; return; }
  const keep = fd.min_free_gb !== '' && fd.min_free_gb != null && !isNaN(parseFloat(fd.min_free_gb)) ? parseFloat(fd.min_free_gb) : 20;
  let txt = `${effPix()} · ` + (rate ? `~${num(rate)} GB/h` : 'data rate not given by the driver');
  if (rate && d && d.free_gb != null) txt += ` · ${d.name} (${num(d.free_gb)} GB free) holds ≈ ${num(Math.max(0, d.free_gb - keep) / rate, 1)} h`;
  const t = Date.parse((fd.until || '') + 'Z');
  if (rate && !isNaN(t)) { const need = (t - Date.now()) / 3.6e6; txt += ` · needed until the stop time: ${num(need, 1)} h (${num(need * rate)} GB)`; }
  else if (rate && durMin()) txt += ` · needed for ${num(durMin())} min: ${num(durMin() / 60 * rate, 1)} GB`;
  const cr = fd.compress && fd.compress !== 'none' ? cmpRatio(key, fd.compress) : null;
  if (rate && fd.compress && fd.compress !== 'none') txt += cr && d && d.free_gb != null ? ` · with ${fd.compress} ÷${num(cr, 2)} (measured): ≈ ${num(Math.max(0, d.free_gb - keep) / (rate / cr), 1)} h`
    : ` · with ${fd.compress}: fewer GB/h${std() ? '' : ', Measure the compression says how many'}`;
  const kept = codecRate(readDom(), cr);
  if (kept) txt += ` · with the codec: ≈ ${num(kept)} GB/h stay` + (d && d.free_gb != null ? `, ${num(Math.max(0, d.free_gb - keep) / kept, 1)} h` : '');
  $('#pixInfo').textContent = txt;
}
export function recIssue() {   // why the segment length, the free space or the RAM pool cannot be used ('' when they can)
  const fd = formData($('#startForm')), mem = DEF && DEF.mem_mb, v = k => fd[k] === '' || fd[k] == null ? null : Number(fd[k]);
  const seg = v('segment_s'), keep = v('min_free_gb'), ram = v('ram_mb'), d = driverOf(camNow()), eff = ram != null ? ram : d && d.ram_mb;
  if (seg != null && !(Number.isInteger(seg) && seg >= 10 && seg <= 3600)) return 'segment length: a whole number of seconds, 10 to 3600';
  if (keep != null && !(keep >= 0 && keep <= 100000)) return 'free space to keep: 0 to 100000 GB';
  if (ram != null && !(Number.isInteger(ram) && ram >= 64)) return 'RAM frame pool: a whole number of MB, 64 or more';
  const most = mem ? Math.floor(Math.min(0.8 * mem, mem - 1536)) : null;   // as launch.pool_max_mb
  if (eff && most && eff > most) return `RAM frame pool: ${eff} MB${ram != null ? '' : ", the driver's,"} leaves too little of the memory of this machine (${num(mem)} MB; at most ${most} MB: 80 %, and 1.5 GB left for the system, FMDT and Campaign): give a smaller one`;
  return '';
}
export function updRec() {   // the note of the segment length, free space and RAM pool: what the pool holds, the memory
  const d = driverOf(camNow()), rate = rateNow(), mem = DEF && DEF.mem_mb, fd = formData($('#startForm'));
  $('#f_ram').placeholder = d && d.ram_mb ? String(d.ram_mb) : 'driver';
  const ram = fd.ram_mb !== '' && fd.ram_mb != null ? Number(fd.ram_mb) : d && d.ram_mb, err = recIssue();
  ['#f_seg', '#f_minfree', '#f_ram'].forEach(s => $(s).classList.toggle('bad', !!err && err.startsWith({'#f_seg': 'segment', '#f_minfree': 'free', '#f_ram': 'RAM'}[s])));
  $('#recRow').toggleAttribute('data-warns', !!err);   // (Standard: the fields that set it right are there)
  if (err) { $('#recInfo').innerHTML = `<span class="lvl error">${esc(err)}</span>`; return; }
  const parts = [];
  if (ram) {
    if (rate) parts.push(`the pool holds ≈ ${num(ram * 1048576 / (rate * 1e9 / 3600))} s of frames`);
    if (mem) parts.push(`<span class="${ram > 0.5 * mem ? 'lvl warn' : ''}">${num(100 * ram / mem)} % of the ${num(mem / 1024, 1)} GB of memory of this machine</span>`);
  }
  $('#recInfo').innerHTML = parts.join(' · ');
}
export function fillCodecs() {   // the codecs the driver of the camera can write; the last choice is kept, else lossless zstd when it can
  const d = driverOf(camNow()), have = (d && d.codecs) || ['none'], c = $('#f_cmp');
  const names = {none: 'none (.bin)', zstd: 'lossless zstd (.binz)', lz4: 'lossless lz4, fast (.binz)'};
  const def = have.includes('zstd') ? 'zstd' : 'none';   // lossless, and the smallest files: the choice when none was made
  const keep = c.value || localStorage.getItem('compress') || def;
  c.innerHTML = have.map(k => `<option value="${k}">${names[k] || k}</option>`).join('');
  c.value = have.includes(keep) ? keep : def;
  c.dataset.def = def;   // (base/level.js: another one is shown in Standard too)
}
