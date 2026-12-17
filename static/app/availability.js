import {$, DEF, DEMOI, esc, NET, num, setDis, ST} from './base/core.js';
import {store} from './base/theme.js';
import {M_OPTI, mSame} from './monitor/end.js';
import {rActions} from './replay/groundtruth.js';
import {untilErr, updDest} from './start/form.js';
import {effPix, GB_PER_H, updPix} from './start/kind.js';
import {optErr, updMode} from './start/options.js';

// ---------------- what is possible now: every button that cannot work is disabled and says why ----------------
export function updActions() {
  const s = ST; if (!s) return;
  const n = s.night || {}, run = !!n.running, d = s.disk || {}, pv = !!(s.preview && s.preview.running), off = NET.down ? 'no answer from the dashboard' : '';
  fillDisks(); const sd = selDisk();
  const demo = $('#f_demo').checked, prep = (DEMOI && DEMOI.prep) || {};
  const why = off || (run ? `a ${n.demo ? 'demo ' : ''}night is already running: stop it first (header)` : '')
    || (demo ? (!DEMOI ? 'checking the demo night…' : !DEMOI.videos.length ? 'there is no demo video on meteor' : prep.state === 'running' ? 'the demo night is being prepared…' : !DEMOI.frames_ready ? 'the demo night is not prepared yet: click “Prepare demo night”' : '') : '')
    || ((demo || !$('#f_out').value.trim()) && !(sd && sd.mounted) ? 'the chosen disk is not mounted (Machine → Mount disks)' : '')
    || untilErr() || optErr();
  setDis('#startBtn', why);
  if (!$('#startBtn').classList.contains('busy')) $('#startMsg').innerHTML = why ? `<span class="lvl warn">Cannot start: ${esc(why)}</span>` : '';
  setDis('#mountBtn', off || (diskList().length && diskList().every(x => x.mounted) ? 'every known disk is already mounted (a disk not plugged in cannot be mounted)' : ''));
  const noCam = s.camera_usb === false && !$('#c_emu').checked ? 'no camera on USB (2676:ba02): plug it in, or tick “Pylon camera emulator”' : '';
  setDis('#camBtn', off || (run ? 'a night is running: the camera is in use' : pv ? 'the camera preview is running: stop it first' : noCam));
  setDis('#prevStart', off || (run ? 'a night is running: watch it with its own live view' : pv ? 'the preview is already running' : noCam));
  $('#prevMsg').textContent = !run && !pv && noCam ? '⚠ ' + noCam : '';
  setDis('#prevStop', off || (pv ? '' : 'no preview is running'));
  const mwhy = off || (n.stopping ? 'the night is stopping' : !(s.fmdt && s.fmdt.params) ? 'FMDT has not started yet'
    : M_OPTI.some(i => i.level === 'error') ? 'fix the other FMDT options first' : mSame() ? 'these values are already in use' : '');
  setDis('#m_apply', mwhy); $('#m_msg').textContent = mwhy && mwhy !== off ? mwhy : '';
  setDis('#d_prep', off || (prep.state === 'running' ? 'already being prepared' : DEMOI && DEMOI.frames_ready ? 'already prepared' : DEMOI && !DEMOI.videos.length ? 'there is no demo video on meteor' : ''));
  setDis('#d_clean', off || (run && n.demo ? 'a demo night is running: stop it first' : DEMOI && !DEMOI.night_files ? 'there is no demo night data' : ''));
  if (typeof rActions === 'function') rActions();
}

// ---------------- external disks (SSD, HDD...): the night is recorded on the one chosen in Start ----------------
const diskList = () => (ST && ST.disk && ST.disk.disks) || (DEF && DEF.disks) || [];
export const selDisk = () => diskList().find(d => d.mount === $('#f_disk').value) || null;
export const nightBase = () => (selDisk() || {}).base || (DEF ? DEF.base : '');
let DISK_SIG = '';
export function fillDisks() {   // the list follows the disks plugged in; the choice is kept (this browser)
  const L = diskList(), rate = GB_PER_H[effPix()] || 311;
  const sig = JSON.stringify(L.map(d => [d.mount, d.mounted, Math.round(d.free_gb || 0)])) + rate;
  if (sig === DISK_SIG) return; DISK_SIG = sig;
  const want = $('#f_disk').value || store('f_disk');
  const best = [...L].filter(d => d.mounted).sort((a, b) => (b.free_gb || 0) - (a.free_gb || 0))[0];
  const cur = L.find(d => d.mount === want && d.mounted) ? want : (best ? best.mount : (L[0] || {}).mount);
  $('#f_disk').innerHTML = L.map(d => `<option value="${esc(d.mount)}" ${d.mount === cur ? 'selected' : ''} ${d.mounted ? '' : 'disabled'}>` +
    esc(d.name + (d.mounted ? ` · ${num(d.free_gb)} GB free · ≈ ${num(Math.max(0, d.free_gb - 20) / rate, 1)} h of ${effPix()}` : ' · NOT MOUNTED')) + '</option>').join('');
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#f_disk').addEventListener('change', () => { store('f_disk', $('#f_disk').value); updDest(); updPix(); updMode(); });
}
