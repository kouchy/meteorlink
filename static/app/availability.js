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
  fillFolders(); const sd = selFolder();
  const demo = $('#f_demo').checked, prep = (DEMOI && DEMOI.prep) || {};
  const why = off || (run ? `a ${n.demo ? 'demo ' : ''}night is already running: stop it first (header)` : '')
    || (demo ? (!DEMOI ? 'checking the demo night…' : !DEMOI.videos.length ? 'there is no demo video on meteor' : prep.state === 'running' ? 'the demo night is being prepared…' : !DEMOI.frames_ready ? 'the demo night is not prepared yet: click “Prepare demo night”' : '') : '')
    || ((demo || !$('#f_out').value.trim()) && !(sd && sd.state === 'ok') ? (!folderList().length ? 'no folder of the nights yet: choose one in Machine → Disks and folders'
      : sd ? `the chosen folder ${sd.state === 'read-only' ? 'cannot be written' : 'is ' + sd.state} (Machine → Disks and folders)` : 'no folder of the nights can be written now (Machine → Disks and folders)') : '')
    || untilErr() || optErr();
  setDis('#startBtn', why);
  if (!$('#startBtn').classList.contains('busy')) $('#startMsg').innerHTML = why ? `<span class="lvl warn">Cannot start: ${esc(why)}</span>` : '';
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

// ---------------- folders of the nights (Machine > Disks and folders): the night is recorded in the one chosen in Start ----------------
const folderList = () => ((ST && ST.disk && ST.disk.folders) || (DEF && DEF.folders) || []).filter(f => f.write);
const fval = f => f.path || f.key;   // a folder whose disk is not there has no path: its key stands for it
export const selFolder = () => folderList().find(f => fval(f) === $('#f_folder').value) || null;
export const nightBase = () => (selFolder() || {}).path || (DEF && DEF.base) || '(no folder of the nights)';
let FOLDER_SIG = '';
export function fillFolders() {   // the list follows the disks plugged in; the choice is kept (this browser), else the default one
  const L = folderList(), rate = GB_PER_H[effPix()] || 311;
  const sig = JSON.stringify(L.map(f => [fval(f), f.state, f.default, Math.round(f.free_gb || 0)])) + rate;
  if (sig === FOLDER_SIG) return; FOLDER_SIG = sig;
  const want = $('#f_folder').value || store('f_folder'), ok = f => f.state === 'ok';
  const cur = L.find(f => fval(f) === want && ok(f)) || L.find(f => f.default && ok(f)) || L.find(ok) || L[0];
  $('#f_folder').innerHTML = !L.length ? '<option value="">none yet: Machine → Disks and folders</option>' : L.map(f => `<option value="${esc(fval(f))}" ${f === cur ? 'selected' : ''} ${ok(f) ? '' : 'disabled'}>` +
    esc(f.name + (ok(f) ? ` · ${num(f.free_gb)} GB free · ≈ ${num(Math.max(0, f.free_gb - 20) / rate, 1)} h of ${effPix()}` : ' · ' + f.state.toUpperCase())) + '</option>').join('');
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#f_folder').addEventListener('change', () => { store('f_folder', $('#f_folder').value); updDest(); updPix(); updMode(); });
}
