import {$, DEF, num, ST} from '../base/core.js';
import {formData} from '../base/datetime.js';
import {selDisk} from '../availability.js';
import {CMP} from './camera.js';

// ---------------- what Start will launch: REAL camera / DEMO / TEST (always visible, cannot be mistaken) ----------------
export function markDemoUse() { try { sessionStorage.setItem('demoUsed', String(Date.now())); } catch (e) {} }
export function demoRecentlyUsed() {
  let t = 0; try { t = parseInt(sessionStorage.getItem('demoUsed') || '0', 10); } catch (e) {}
  return Date.now() - t < 15 * 60 * 1000 || !!(ST && ST.preview && ST.preview.kind === 'demo');
}
export const GB_PER_H = {Mono12p: 311, Mono8: 207, Mono12: 415, Mono16: 415};   // 1920x1200, 25 fps
export function effPix() {   // the raw format a start would really use
  const fd = formData($('#startForm'));
  if (fd.demo || fd.emulator) return 'Mono8';   // the camera emulator has no Mono12p
  return (fd.cam_opts.match(/--pixel-format\s+(\S+)/) || [])[1] || $('#f_pix').value;
}
export function updPix() {
  const pix = effPix(), d = selDisk(), rate = GB_PER_H[pix] || 311;
  const fd = formData($('#startForm'));
  let txt = `${pix} · ~${rate} GB/h`;
  if (d && d.free_gb != null) txt += ` · ${d.name} (${num(d.free_gb)} GB free) holds ≈ ${num(Math.max(0, d.free_gb - 20) / rate, 1)} h`;
  const t = Date.parse((fd.until || '') + 'Z');
  if (!fd.demo && !isNaN(t)) { const need = (t - Date.now()) / 3.6e6; txt += ` · needed until the stop time: ${num(need, 1)} h (${num(need * rate)} GB)`; }
  const cr = fd.compress && fd.compress !== 'none' ? CMP[fd.compress] : null;
  if (fd.compress && fd.compress !== 'none') txt += cr && d && d.free_gb != null ? ` · with ${fd.compress} ÷${num(cr, 2)} (measured): ≈ ${num(Math.max(0, d.free_gb - 20) / (rate / cr), 1)} h`
    : ` · with ${fd.compress}: fewer GB/h, Measure the compression says how many`;
  if (fd.demo || fd.emulator) txt += ' · demo/emulator: always 8-bit';
  else if (/--pixel-format/.test(fd.cam_opts)) txt += ' · set by --pixel-format in the camera options';
  $('#pixInfo').textContent = txt;
}
export function demoRoot() { return `${$('#f_disk').value || (DEF && DEF.disk) || ''}/${(DEF && DEF.demo_dirname) || 'dashboard_demo'}`; }   // on the chosen disk
export function demoFolder() {   // the server names a demo night folder after its UTC start time
  const t = new Date().toISOString();
  return `${demoRoot()}/${t.slice(0, 10).replace(/-/g, '')}_${t.slice(11, 19).replace(/:/g, '')}`;
}
