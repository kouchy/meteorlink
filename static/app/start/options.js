import {$, DEF, esc, setDis} from '../base/core.js';
import {levelMark} from '../base/level.js';
import {formData} from '../base/datetime.js';
import {nightBase, outPath, tabFolder, updActions} from '../availability.js';
import {updUntil} from './form.js';
import {codecAny, codecOn, updCodec} from './codec.js';
import {camOf, driverOf, pixOf} from './drivers.js';
import {fpGet} from './presets.js';
import {TABS, readDom} from './tabs.js';
import {ageUntick, updAge} from './ageing.js';
import {schedEvery} from '../schedule.js';
import {camNow, durTyped, effPix, rateNow, untilVal} from './kind.js';

export function optRows(list) { return list.map(i => `<div class="lvl ${i.level === 'error' ? 'error' : 'warn'}">${i.level === 'error' ? '✖' : '⚠'} <b>${esc(i.label)}</b>: ${esc(i.msg)}</div>`).join(''); }
function updAdv() {   // the advanced settings that differ from the defaults are named on the closed box
  if (!DEF) return;
  const fd = formData($('#startForm')), ch = [];
  if (fd.force) ch.push('clock not checked');
  $('#advNote').innerHTML = ch.length ? `· <span class="lvl warn">changed: ${esc(ch.join(', '))}</span>` : '· all at their defaults';
  $('#runnerInfo').textContent = !DEF.systemd ? 'No systemd user session here: the night runner runs in a session of its own (it outlives the dashboard, but nothing restarts it after a crash or a reboot).'
    : `The night runner runs in the systemd user unit ${DEF.unit} (journalctl --user -u ${DEF.unit}); its state is in ${DEF.state_dir}/night.`;
}
const NO_FMDT = 'FMDT is not installed on this machine (install steps fmdt-src and fmdt-build)', noFmdt = () => (DEF || {}).fmdt_built === false;
export function updDetection() {   // a driver without FMDT (fmdt = false in its manifest): the night records without detection
  const d = driverOf(camNow()), none = noFmdt(), off = none || (d && d.fmdt === false);
  const why = none ? NO_FMDT : off ? `the ${d.label} driver cannot feed FMDT` : '';
  // Meteors only (3 Keep) is made of what FMDT finds: "No detection" cannot be ticked with it, and is unticked
  const keep = !off && keepMeteors();
  setDis('#f_fmdtOff', why || (keep ? 'Meteors only (3 Keep) needs the detection: choose Full recording there to record without it' : ''));
  if (off) $('#f_fmdtOff').checked = true; else if (keep) $('#f_fmdtOff').checked = false;
  setDis('#f_preset', $('#f_fmdtOff').checked ? (off ? why : 'no detection: untick “No detection” to choose a preset') : '');
  $('#f_noFmdt').hidden = !none;
  setDis('#pe_open', '');
  $('#f_presetNote').style.opacity = $('#f_fmdtOff').checked ? .5 : '';
}
// ---------------- Keep: Full recording / Meteors only (campaign/keepmode.py asks the same again) ----------------
export const keepMeteors = () => $('#f_keep').value === 'meteors';
const keepNum = (sel, def) => { const v = $(sel).value.trim(); return v === '' ? def : Number(v); };
export function keepIssue() {   // why this start cannot keep only its meteors ('' when it can, or when it keeps everything)
  if (!keepMeteors()) return '';
  const margin = keepNum('#f_keepMargin', 2), buffer = keepNum('#f_keepBuffer', 60);
  if (!(margin >= 0 && margin <= 60)) return 'Meteors only, margin: 0 to 60 s';
  if (!(buffer >= 5 && buffer <= 1440)) return 'Meteors only, buffer: 5 to 1440 min';
  const tabs = TABS.list.length ? TABS.list.map((t, i) => i === TABS.cur ? readDom() : t) : [readDom()];
  for (const t of tabs) {
    const c = camOf(t.camera) || {}, d = driverOf(t.camera) || {}, who = tabs.length > 1 ? ` (${c.name || c.model || t.camera})` : '';
    if (t.fmdt_off || d.fmdt === false || noFmdt()) return `Meteors only needs the detection${who}, which this camera or this machine does not have: keep the full recording`;
    const p = fpGet(t.fmdt_preset);
    if (p && !String(p.options || '').split(/\s+/).some(o => o === '--trk-all' || o === '--track-all')) return `Meteors only needs an FMDT preset with the option --trk-all${who} (See / edit, Other FMDT options)`;
    const seg = t.segment_s === '' || t.segment_s == null ? 120 : Number(t.segment_s);
    if (seg > 300) return `Meteors only: a segment of 300 s at most${who}`;
    if (buffer * 60 < 3 * seg) return `Meteors only: the buffer holds 3 segments at least${who} (${seg} s each)`;
  }
  return '';
}
export function setKeep(mode) {
  $('#f_keep').value = mode === 'meteors' ? 'meteors' : 'full';
  document.querySelectorAll('#f_keepSeg button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.keep === $('#f_keep').value)));
  // Meteors only: every camera of this start detects (the tab shown: its box, in updDetection; the others: what they hold)
  if (keepMeteors()) TABS.list.forEach(t => { if ((driverOf(t.camera) || {}).fmdt !== false) t.fmdt_off = false; });
  else ageUntick();   // (chosen again with Meteors only, as it is)
  updDetection(); updKeep();
  levelMark($('#f_keepSec'));
}
export function updKeep() {
  const none = noFmdt();   // without FMDT nothing finds the meteors: Meteors only cannot be chosen, and is left if it was
  setDis('#f_keepSeg [data-keep="meteors"]', none ? 'Meteors only needs the detection: ' + NO_FMDT : '');
  if (none && keepMeteors()) return setKeep('full');
  updAge();
  const on = keepMeteors(), why = keepIssue(), rate = rateNow(), margin = keepNum('#f_keepMargin', 2), buffer = keepNum('#f_keepBuffer', 60);
  $('#f_keepRow').hidden = !on;
  $('#f_keepNote').innerHTML = !on ? (codecAny() ? 'Every image of the night stays on the disk, in a video for the cameras whose Codec (4 Camera) is not Raw.' : 'Every raw segment of the night stays on the disk.') + (none ? ` Meteors only needs the detection: ${esc(NO_FMDT)}.` : '')
    : (why ? `<span class="lvl error">${esc(why)}</span><br>` : '') +
      `<span class="lvl warn">While the night records, the images that hold no meteor are REMOVED once they are ${esc(buffer)} min old.</span> ` +
      `Kept, in <span class="mono">events/</span> of the night: each meteor FMDT finds with ${esc(margin)} s before and after, the short moments FMDT did not look at (30 s at most), ` +
      'and what is labelled in the Viewer while it is still in the buffer. The time and the number of every frame stay (the <span class="mono">.csv</span> of each segment). ' +
      'When the night reaches its end the buffer is emptied the same way; a night stopped before its end keeps its buffer.' +
      (rate && isFinite(buffer) ? ` The buffer takes about ${esc(Math.round(rate * buffer / 60))} GB on the disk for this camera.` : '');
}
// The bar above Start: one line per acquisition the start launches (a tab: a camera, in its own folder of the night),
// yellow for a real camera, blue for a simulated one
export function updMode() {
  const b = $('#startBtn'), bar = $('#modeBar');
  updAdv(); updUntil(); updDetection(); updKeep(); updCodec();
  const out = $('#f_out').value.trim(); setDis('#f_night', out ? 'the custom output folder replaces the night: clear it to choose a night' : '');
  const base = t => (tabFolder(t) || {}).path || nightBase();   // the folder of the nights of a tab
  const ev = schedEvery();
  const when = (ev ? 'every night, from dusk to dawn' : durTyped() ? 'for ' + durTyped() + ' min' : untilVal() ? 'until ' + untilVal() + ' UTC' : 'until you stop it')
    + (keepMeteors() ? ' · METEORS ONLY: the rest is removed' : '');
  const tabs = TABS.list.length ? TABS.list.map((t, i) => i === TABS.cur ? {camera: camNow(), pix: effPix(), folder: t.folder, codec: $('#f_codec').value} : {camera: t.camera, pix: pixOf(t.camera, t.settings || {}), folder: t.folder, codec: t.codec})
    : [{camera: camNow(), pix: effPix(), codec: $('#f_codec').value}];
  const many = tabs.length > 1, lines = tabs.map(t => {
    const cam = camOf(t.camera);
    if (!cam) return {cls: '', text: many || t.camera ? 'A camera of this start is not seen by the drivers now (Look again once it is plugged in)' : 'No camera: the drivers see none (Look again once it is plugged in)'};
    const folder = out && !ev ? outPath(out, base(t)) : (DEF ? `${base(t)}/${ev ? '<evening>' : $('#f_night').value}/${cam.name || '<camera>'}` : '');   // layout 3: the folder of each camera in the night
    const eight = codecOn(t) ? ' · VIDEO: the raw files are removed' : '';
    return cam.simulated ? {cls: 'demo', sim: true, text: `Mode: SIMULATED ${ev ? 'NIGHTS' : 'NIGHT'} · ${cam.model || cam.id} (${cam.driver_label}) · no real camera · data in ${folder} ${when}${eight}`}
      : {cls: 'camera', real: true, text: `Mode: REAL ${ev ? 'NIGHTS' : 'NIGHT'} · ${cam.model || ''} ${cam.serial ? 'SN ' + cam.serial : ''} records ${t.pix} raw data into ${folder} ${when}${eight}`};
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
  // Keep: the mode is not kept from one visit to the next (a page opened again never removes by itself); its two numbers are
  document.querySelectorAll('#f_keepSeg button').forEach(b => { b.onclick = () => { setKeep(b.dataset.keep); updMode(); updActions(); }; });
  $('#f_keep').value = 'full';   // (a browser may give a page loaded again the value it had)
  document.querySelectorAll('#f_keepSeg button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.keep === 'full')));
  for (const [sel, k] of [['#f_keepMargin', 'keep:margin_s'], ['#f_keepBuffer', 'keep:buffer_min']]) {
    $(sel).value = localStorage.getItem(k) || '';
    $(sel).addEventListener('input', () => { localStorage.setItem(k, $(sel).value.trim()); updKeep(); updActions(); });
  }
  ['#f_out', '#f_until'].forEach(k => $(k).addEventListener('input', updMode));
  // on a phone the bar of the mode is cut to two lines (ui/phone.css): a tap shows it whole, another one cuts it again
  $('#modeBar').addEventListener('click', () => $('#modeBar').classList.toggle('open'));
}
