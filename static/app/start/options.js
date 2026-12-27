import {$, DEF, esc, setDis} from '../base/core.js';
import {formData} from '../base/datetime.js';
import {nightBase, outPath, tabFolder} from '../availability.js';
import {updUntil} from './form.js';
import {camOf, driverOf, pixOf} from './drivers.js';
import {TABS} from './tabs.js';
import {schedEvery} from '../schedule.js';
import {camNow, durTyped, effPix, untilVal} from './kind.js';

export function optRows(list) { return list.map(i => `<div class="lvl ${i.level === 'error' ? 'error' : 'warn'}">${i.level === 'error' ? '✖' : '⚠'} <b>${esc(i.label)}</b>: ${esc(i.msg)}</div>`).join(''); }
function updAdv() {   // the advanced settings that differ from the defaults are named on the closed box
  if (!DEF) return;
  const fd = formData($('#startForm')), ch = [];
  if (fd.force) ch.push('clock not checked');
  $('#advNote').innerHTML = ch.length ? `· <span class="lvl warn">changed: ${esc(ch.join(', '))}</span>` : '· all at their defaults';
  $('#runnerInfo').textContent = !DEF.systemd ? 'No systemd user session here: the night runner runs in a session of its own (it outlives the dashboard, but nothing restarts it after a crash or a reboot).'
    : `The night runner runs in the systemd user unit ${DEF.unit} (journalctl --user -u ${DEF.unit}); its state is in ${DEF.state_dir}/night.`;
}
export function updDetection() {   // a driver without FMDT (fmdt = false in its manifest): the night records without detection
  const d = driverOf(camNow()), none = (DEF || {}).fmdt_built === false, off = none || (d && d.fmdt === false);
  const why = none ? 'FMDT is not installed on this machine (install steps fmdt-src and fmdt-build)' : off ? `the ${d.label} driver cannot feed FMDT` : '';
  setDis('#f_fmdtOff', why);
  if (off) $('#f_fmdtOff').checked = true;
  setDis('#f_preset', $('#f_fmdtOff').checked ? (off ? why : 'no detection: untick “No detection” to choose a preset') : '');
  $('#f_noFmdt').hidden = !none;
  setDis('#pe_open', '');
  $('#f_presetNote').style.opacity = $('#f_fmdtOff').checked ? .5 : '';
}
// The bar above Start: one line per acquisition the start launches (a tab: a camera, in its own folder of the night),
// yellow for a real camera, blue for a simulated one
export function updMode() {
  const b = $('#startBtn'), bar = $('#modeBar');
  updAdv(); updUntil(); updDetection();
  const out = $('#f_out').value.trim(); setDis('#f_night', out ? 'the custom output folder replaces the night: clear it to choose a night' : '');
  const base = t => (tabFolder(t) || {}).path || nightBase();   // the folder of the nights of a tab
  const ev = schedEvery();
  const when = ev ? 'every night, from dusk to dawn' : durTyped() ? 'for ' + durTyped() + ' min' : untilVal() ? 'until ' + untilVal() + ' UTC' : 'until you stop it';
  const tabs = TABS.list.length ? TABS.list.map((t, i) => i === TABS.cur ? {camera: camNow(), pix: effPix(), folder: t.folder} : {camera: t.camera, pix: pixOf(t.camera, t.settings || {}), folder: t.folder})
    : [{camera: camNow(), pix: effPix()}];
  const many = tabs.length > 1, lines = tabs.map(t => {
    const cam = camOf(t.camera);
    if (!cam) return {cls: '', text: many || t.camera ? 'A camera of this start is not seen by the drivers now (Look again once it is plugged in)' : 'No camera: the drivers see none (Look again once it is plugged in)'};
    const folder = out && !ev ? outPath(out, base(t)) : (DEF ? `${base(t)}/${ev ? '<evening>' : $('#f_night').value}/${cam.name || '<camera>'}` : '');   // layout 3: the folder of each camera in the night
    return cam.simulated ? {cls: 'demo', sim: true, text: `Mode: SIMULATED ${ev ? 'NIGHTS' : 'NIGHT'} · ${cam.model || cam.id} (${cam.driver_label}) · no real camera · data in ${folder} ${when}`}
      : {cls: 'camera', real: true, text: `Mode: REAL ${ev ? 'NIGHTS' : 'NIGHT'} · ${cam.model || ''} ${cam.serial ? 'SN ' + cam.serial : ''} records ${t.pix} raw data into ${folder} ${when}`};
  });
  const html = lines.map(l => `<div class="srcbar ${l.cls}"><span>${esc(l.text)}</span></div>`).join('');   // (the span: what a phone cuts)
  if (bar.dataset.html !== html) { bar.innerHTML = html; bar.dataset.html = html; }
  const real = lines.filter(l => l.real).length, sim = lines.filter(l => l.sim).length;
  b.textContent = (ev ? (real ? '◷ Schedule the REAL nights' : sim ? '◷ Schedule the SIMULATED nights' : '◷ Schedule the nights')
    : real ? '▶ Start the REAL night' : sim ? '▶ Start the SIMULATED night' : '▶ Start the night') + (real + sim > 1 ? ` (${real + sim} cameras)` : '');
  setDis('#f_out', ev ? 'a schedule records each night in the folder of the nights' : '');
  if (ev) setDis('#f_night', 'every night: each night is named after its evening');
  setDis('#f_reboot', ev ? 'a scheduled night always starts again after a restart of the machine' : '');
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#adv').addEventListener('input', updAdv);
  $('#adv').addEventListener('change', updAdv);
  $('#f_fmdtOff').addEventListener('change', updDetection);
  ['#f_out', '#f_until'].forEach(k => $(k).addEventListener('input', updMode));
  // on a phone the bar of the mode is cut to two lines (ui/phone.css): a tap shows it whole, another one cuts it again
  $('#modeBar').addEventListener('click', () => $('#modeBar').classList.toggle('open'));
}
