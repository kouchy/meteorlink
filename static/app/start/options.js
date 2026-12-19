import {$, DEF, esc, setDis} from '../base/core.js';
import {dtVal, formData} from '../base/datetime.js';
import {nightBase} from '../availability.js';
import {updUntil} from './form.js';
import {camOf, driverOf} from './drivers.js';
import {camNow, effPix} from './kind.js';

export function optRows(list) { return list.map(i => `<div class="lvl ${i.level === 'error' ? 'error' : 'warn'}">${i.level === 'error' ? '✖' : '⚠'} <b>${esc(i.label)}</b>: ${esc(i.msg)}</div>`).join(''); }
function updAdv() {   // the advanced settings that differ from the defaults are named on the closed box
  if (!DEF) return;
  const fd = formData($('#startForm')), ch = [];
  if (fd.force) ch.push('clock not checked');
  if (fd.allow_internal) ch.push('internal disk allowed');
  $('#advNote').innerHTML = ch.length ? `· <span class="lvl warn">changed: ${esc(ch.join(', '))}</span>` : '· all at their defaults';
  $('#runnerInfo').textContent = !DEF.systemd ? 'No systemd user session here: the night runner runs in a session of its own (it outlives the dashboard, but nothing restarts it after a crash or a reboot).'
    : `The night runner runs in the systemd user unit ${DEF.unit} (journalctl --user -u ${DEF.unit}); its state is in ${DEF.state_dir}/night.`;
}
export function updDetection() {   // a driver without FMDT (fmdt = false in its manifest): the night records without detection
  const d = driverOf(camNow()), off = d && d.fmdt === false;
  setDis('#f_fmdtOff', off ? `the ${d.label} driver cannot feed FMDT` : '');
  if (off) $('#f_fmdtOff').checked = true;
  setDis('#f_preset', $('#f_fmdtOff').checked ? (off ? 'this camera cannot feed FMDT' : 'no detection: untick “No detection” to choose a preset') : '');
  setDis('#pe_open', '');
  $('#f_presetNote').style.opacity = $('#f_fmdtOff').checked ? .5 : '';
}
export function updMode() {
  const key = camNow(), cam = camOf(key), sim = !!(cam && cam.simulated), b = $('#startBtn'), bar = $('#modeBar');
  updAdv(); updUntil(); updDetection();
  const folder = $('#f_out').value.trim() || (DEF ? `${nightBase()}/${$('#f_night').value}` : '');
  const when = $('#f_until').value ? 'until ' + dtVal($('#f_until')) + ' UTC' : $('#startForm').elements.duration_min.value ? 'for ' + $('#startForm').elements.duration_min.value + ' min' : 'until you stop it';
  if (!cam) {
    bar.textContent = 'No camera: the drivers see none (Look again once it is plugged in)'; bar.className = 'srcbar'; b.textContent = '▶ Start the night';
  } else if (sim) {
    bar.textContent = `Mode: SIMULATED NIGHT · ${cam.model || cam.id} (${cam.driver_label}) · no real camera · data in ${folder} ${when}`;
    bar.className = 'srcbar demo'; b.textContent = '▶ Start the SIMULATED night';
  } else {
    bar.textContent = `Mode: REAL NIGHT · ${cam.model || ''} ${cam.serial ? 'SN ' + cam.serial : ''} records ${effPix()} raw data into ${folder} ${when}`;
    bar.className = 'srcbar camera'; b.textContent = '▶ Start the REAL night';
  }
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#adv').addEventListener('input', updAdv);
  $('#adv').addEventListener('change', updAdv);
  $('#f_fmdtOff').addEventListener('change', updDetection);
  ['#f_out', '#f_until'].forEach(k => $(k).addEventListener('input', updMode));
}
