import {$, api, DEF, esc, setDis, ST} from '../base/core.js';
import {dtVal, formData} from '../base/datetime.js';
import {nightBase, updActions} from '../availability.js';
import {rIsDemo} from '../replay/source.js';
import {blackCalibrate, cmpMeasure, updBlack} from './camera.js';
import {demoAdminRefresh} from './demo.js';
import {updUntil} from './form.js';
import {demoRoot, effPix, updPix} from './kind.js';

// ---- options typed by hand: checked by the server (what run_night.sh sets itself, typos, missing values) ----
let OPTI = [], OPT_T = null, OPT_SEQ = 0;
const OPT_FIELDS = ['cam_opts', 'fmdt_opts', 'fmdt_extra', 'extra_args'];
export function optErr() { const e = OPTI.filter(i => i.level === 'error'); return e.length ? `${e[0].label}: ${e[0].msg}${e.length > 1 ? ` (+${e.length - 1} more, listed above the button)` : ''}` : ''; }
export function optRows(list) { return list.map(i => `<div class="lvl ${i.level === 'error' ? 'error' : 'warn'}">${i.level === 'error' ? '✖' : '⚠'} <b>${esc(i.label)}</b>: ${esc(i.msg)}</div>`).join(''); }
export async function checkOpts() {
  const f = $('#startForm'), fd = formData(f), seq = ++OPT_SEQ, body = {demo: !!fd.demo, emulator: !!fd.emulator};
  OPT_FIELDS.forEach(k => body[k] = fd[k] || '');
  const r = await api('/api/start/check', body);
  if (seq !== OPT_SEQ || r.error) return OPTI;     // a newer check is running, or no answer: the last result stays
  OPTI = r.issues || [];
  OPT_FIELDS.forEach(k => { const el = f.elements[k], l = OPTI.filter(i => i.field === k);
    el.classList.toggle('bad', l.some(i => i.level === 'error')); el.classList.toggle('warnf', l.length > 0 && !l.some(i => i.level === 'error'));
    el.title = l.map(i => i.msg).join('\n'); });
  $('#optIssues').innerHTML = optRows(OPTI);
  if (OPTI.some(i => i.level === 'error' && i.field === 'extra_args')) $('#adv').open = true;   // the only checked field still in the closed box
  updActions();
  return OPTI;
}
export function checkOptsSoon() { clearTimeout(OPT_T); OPT_T = setTimeout(checkOpts, 350); }
function updAdv() {   // the advanced settings that differ from the defaults are named on the closed box
  if (!DEF) return;
  const fd = formData($('#startForm')), ch = [];
  if (fd.extra_args) ch.push('extra arguments');
  if (fd.force) ch.push('FORCE=1');
  if (fd.emulator) ch.push('camera emulator');
  $('#advNote').innerHTML = ch.length ? `· <span class="lvl warn">changed: ${esc(ch.join(', '))}</span>` : '· all at their defaults';
}
export function updMode() {
  const demo = $('#f_demo').checked, emu = $('#f_emu').checked, b = $('#startBtn'), bar = $('#modeBar');
  $('#demoAdmin').style.display = demo ? '' : 'none'; $('#d_paths').style.display = demo ? '' : 'none';
  ['#f_night', '#f_out', '#f_until', '#f_pfs', '#f_camopts', '#f_pix'].forEach(k => setDis(k, demo ? 'not used by a demo night' : (k === '#f_pix' && emu ? 'the camera emulator is always 8-bit' : '')));
  setDis('#f_blk', demo ? 'not used by a demo night' : emu ? 'the camera emulator has no black level' : '');
  updAdv(); updUntil();
  const folder = $('#f_out').value.trim() || (DEF ? `${nightBase()}/${$('#f_night').value}` : '');
  if (demo) {
    bar.textContent = `Mode: DEMO NIGHT · recorded videos through the camera emulator · real camera NOT used · data in ${demoRoot()}/<UTC start>`;
    bar.className = 'srcbar demo'; b.textContent = '▶ Start the DEMO night';
  } else if (emu) {
    bar.textContent = `Mode: TEST NIGHT · camera emulator test pattern · real camera NOT used · data in ${folder}`;
    bar.className = 'srcbar demo'; b.textContent = '▶ Start the TEST night';
  } else {
    bar.textContent = `Mode: REAL NIGHT · the REAL CAMERA records ${effPix() === 'Mono8' ? '8-bit' : '12-bit'} raw data into ${folder} ${$('#f_until').value ? 'until ' + dtVal($('#f_until')) + ' UTC' : $('#startForm').elements.duration_min.value ? 'for ' + $('#startForm').elements.duration_min.value + ' min' : 'until you stop it'}`;
    bar.className = 'srcbar camera'; b.textContent = '▶ Start the REAL night';
  }
}
export function onEnterStart(prev) {
  // coming from the demo videos or a demo night in Camera / Replay: most likely a demo night is wanted
  if (((prev === 'replay' && rIsDemo()) || (ST && ST.preview && ST.preview.kind === 'demo')) && !$('#f_demo').checked) {
    $('#f_demo').checked = true; $('#f_demo').dispatchEvent(new Event('change'));
    $('#modeNote').innerHTML = '<span class="lvl warn">"Demo night" was ticked because you came from the demo. Untick it for a real night.</span>';
  }
  updMode();
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  ['#f_blk', '#c_black'].forEach(k => $(k).addEventListener('input', e => {
    const v = e.target.value; localStorage.setItem('black_level', v); ['#f_blk', '#c_black'].forEach(o => { if ($(o) !== e.target) $(o).value = v; }); updBlack();
  }));
  ['#f_pfs', '#c_pfs'].forEach(k => $(k).addEventListener('change', updBlack));
  $('#cmpBtn').onclick = cmpMeasure;
  $('#blkCal').onclick = blackCalibrate;
  ['#f_demo', '#f_emu', '#f_night', '#f_pix'].forEach(k => $(k).addEventListener('change', () => { $('#modeNote').textContent = ''; updMode(); updPix(); if ($('#f_demo').checked) demoAdminRefresh(); }));
  $('#startForm').addEventListener('input', e => { if (OPT_FIELDS.includes(e.target.name)) checkOptsSoon(); });
  $('#f_demo').addEventListener('change', checkOptsSoon);
  $('#f_emu').addEventListener('change', checkOptsSoon);
  $('#adv').addEventListener('input', updAdv);
  $('#adv').addEventListener('change', updAdv);
  ['#f_camopts', '#f_until'].forEach(k => $(k).addEventListener('input', updPix));
  ['#f_out', '#f_until'].forEach(k => $(k).addEventListener('input', updMode));
}
