import {$, DEF, esc, NET, num, setDis, ST} from './base/core.js';
import {M_OPTI, mSame} from './monitor/end.js';
import {rActions} from './replay/groundtruth.js';
import {untilErr} from './start/form.js';
import {folderPicked, renderTabs, TABS, tabsIssue} from './start/tabs.js';
import {camOf} from './start/drivers.js';
import {effPix, rateNow, recIssue, updPix} from './start/kind.js';
import {ageIssue} from './start/ageing.js';
import {keepIssue, updMode} from './start/options.js';
import {loadSchedPreview, schedEvery, schedIssue, scheduleOf} from './schedule.js';

// The night that keeps a camera busy ("driver:id"): its own night that records or stops; any one of the runner of
// before (it knew one camera only). Several cameras may record at once, each with its night.
// The preview of this camera key when it runs (a preview per camera: several at once), else undefined
export const PV_STOPPING = {all: false, keys: new Set()};   // previews being stopped by this page (preview.js)
const pvStopping = key => PV_STOPPING.all || PV_STOPPING.keys.has(key);
export const pvOf = (key, s = ST) => (((s && s.preview) || {}).list || []).find(x => x.camera === key);
export function camBusy(key, s = ST) {
  const blocks = (s && s.cameras && s.cameras.length ? s.cameras : [{night: s && s.night}]).map(b => b.night || {});
  return blocks.find(n => (n.running || n.stopping) && (!n.camera_key || n.camera_key === key)) || null;
}

// ---------------- what is possible now: every button that cannot work is disabled and says why ----------------
export function updActions() {
  const s = ST; if (!s) return;
  const n = s.night || {}, d = s.disk || {}, pv = !!(s.preview && s.preview.running), off = NET.down ? 'no answer from the dashboard' : '';
  if (fillFolders()) { updPix(); updMode(); }   // another folder or other hours left: what is said of them follows
  renderTabs(); const sd = selFolder();
  const cam = camOf($('#f_cam').value), fb = camBusy($('#f_cam').value);
  const sch = schedEvery(), mine = sch && fb && fb.scheduled;   // every night: a night started by a schedule does not prevent a new schedule
  const has = !sch && scheduleOf($('#f_cam').value);
  if (sch) loadSchedPreview();   // (asked again only when the camera or the fields of the schedule changed)
  const why = off || (has ? 'this camera has a schedule (a night every evening): cancel it first (Monitor, Scheduled nights), or choose Multiple nights to change it' : '')
    || (fb && !mine ? `${fb.camera_name ? 'camera ' + fb.camera_name : 'the camera'} records a ${fb.simulated ? 'simulated ' : ''}night already: stop it first (header), or choose another camera` : '')
    || (!cam ? ($('#f_cam').querySelector('option[data-missing]') ? 'the camera of this tab is not seen by the drivers now: Look again once it is plugged in, or remove its tab'
      : 'no camera: the drivers see none (Camera: Look again once it is plugged in)') : '')
    || (cam.problem ? `camera ${cam.model || cam.id}: ${cam.problem}` : '')
    || (!$('#f_fmdtOff').checked && !$('#f_preset').value && cam ? 'choose an FMDT preset' + ($('#f_keep').value === 'meteors' ? '' : ', or tick “No detection”') : '')
    || (sch ? '' : outIssue($('#f_out').value.trim()))
    || (!(sd && sd.state === 'ok') ? (!folderList().length ? 'no folder of the nights yet: choose one in Machine → Disks and folders'
      : sd ? `the chosen folder ${sd.state === 'read-only' ? 'cannot be written' : 'is ' + sd.state} (Machine → Disks and folders)` : 'no folder of the nights can be written now (Machine → Disks and folders)') : '')
    || (sch ? schedIssue() : untilErr()) || recIssue() || tabsIssue() || keepIssue() || ageIssue();
  setDis('#startBtn', why);
  if (!$('#startBtn').classList.contains('busy')) $('#startMsg').innerHTML = why ? `<span class="lvl warn">Cannot ${sch ? 'schedule' : 'start'}: ${esc(why)}</span>` : '';
  const noCam = !$('#c_cam').value ? 'no camera: the drivers see none (Start: Look again once it is plugged in)' : '';
  const run = !!camBusy($('#c_cam').value), cpv = !!pvOf($('#c_cam').value);   // the camera of this panel records, is previewed
  setDis('#camBtn', off || (run ? 'this camera records a night: it is in use' : cpv ? 'the preview of this camera is running: stop it first' : noCam));
  setDis('#camReset', off || (run ? 'this camera records a night: it is in use' : cpv ? 'the preview of this camera is running: stop it first' : noCam));
  setDis('#camSave', off || (run ? 'this camera records a night: it is in use' : cpv ? 'the preview of this camera is running: stop it first' : noCam));
  const stopping = pvStopping($('#c_cam').value) ? 'the preview is stopping' : '';
  setDis('#prevStart', off || stopping || (run ? 'this camera records a night: watch it with its own live view' : noCam));
  $('#prevStart').innerHTML = cpv ? '↻ Restart the preview' : '▶ Start preview';
  if (!stopping) $('#prevStart').title = cpv ? 'Opens this camera again with the settings of the Camera panel (its preview stops, then starts again)' : 'Opens this camera (settings of the Camera panel below) into RAM only; the previews of the other cameras go on';
  $('#prevMsg').textContent = !run && noCam ? '⚠ ' + noCam : '';
  setDis('#prevStop', off || stopping || (cpv ? '' : 'no preview of this camera is running'));
  setDis('#prevStopAll', off || (PV_STOPPING.all ? 'the previews are stopping' : '') || (pv ? '' : 'no preview is running'));
  const mwhy = off || (n.stopping ? 'the night is stopping' : !(s.fmdt && s.fmdt.params) ? 'FMDT has not started yet'
    : M_OPTI.some(i => i.level === 'error') ? 'fix the other FMDT options first' : mSame() ? 'these values are already in use' : '');
  setDis('#m_apply', mwhy); $('#m_msg').textContent = mwhy && mwhy !== off ? mwhy : '';
  if (typeof rActions === 'function') rActions();
}

// ---------------- folders of the nights (Machine > Disks and folders): the night is recorded in the one chosen in Start ----------------
const folderList = () => ((ST && ST.disk && ST.disk.folders) || (DEF && DEF.folders) || []).filter(f => f.write);
const fval = f => f.path || f.key;   // a folder whose disk is not there has no path: its key stands for it
export const folderOf = v => folderList().find(f => fval(f) === v) || null;   // the folder of a value of the list
// The folder a tab of Start records in: the one chosen in it (tab.folder: its key), else the one marked with a star in
// Machine, whichever it is now; that one not there, the first that can be written (as default_folder() in disks.py)
export function tabFolder(t) {
  const L = folderList(), ok = f => f.state === 'ok';
  return (t && t.folder && L.find(f => f.key === t.folder)) || L.find(f => f.default && ok(f)) || L.find(ok) || L[0] || null;
}
export const selFolder = () => folderOf($('#f_folder').value);
// A custom output folder (Start) is a name inside the folder of the nights of the camera, never a path: Campaign writes
// only in the folders chosen in Machine (custom_out in disks.py refuses the rest: a name that leaves the folder, a night)
export const outIssue = o => o.startsWith('/') || o === '~' || o.startsWith('~/')
  ? 'the custom output folder is a name inside the folder of the nights, not a path: to record somewhere else, add that folder in Machine → Disks and folders' : '';
export const outPath = (o, base) => `${base}/${o}`;
export const nightBase = () => (selFolder() || {}).path || (DEF && DEF.base) || '(no folder of the nights)';
let FOLDER_SIG = '';
export function fillFolders() {   // the list follows the disks plugged in and the folder of the tab shown; true when it was drawn again
  const L = folderList(), rate = rateNow(), cur = tabFolder(TABS.list[TABS.cur]), ok = f => f.state === 'ok';
  const sig = JSON.stringify(L.map(f => [fval(f), f.state, f.default, Math.round(f.free_gb || 0)])) + rate + '|' + $('#f_minfree').value + '|' + (cur ? cur.key : '');
  if (sig === FOLDER_SIG) return false;
  FOLDER_SIG = sig;
  $('#f_folder').innerHTML = !L.length ? '<option value="">none yet: Machine → Disks and folders</option>' : L.map(f => `<option value="${esc(fval(f))}" ${f === cur ? 'selected' : ''} ${ok(f) ? '' : 'disabled'}>` +
    esc((f.default ? '★ ' : '') + f.name + (ok(f) ? ` · ${num(f.free_gb)} GB free` + (rate ? ` · ≈ ${num(Math.max(0, f.free_gb - (v => isNaN(v) || v < 0 ? 20 : v)(parseFloat($('#f_minfree').value))) / rate, 1)} h of ${effPix()}` : '') : ' · ' + f.state.toUpperCase())) + '</option>').join('');
  return true;
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#f_folder').addEventListener('change', () => { folderPicked(); updPix(); updMode(); });
}
