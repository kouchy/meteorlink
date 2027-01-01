// MeteorLink Campaign: the frames themselves of a passage of a night, in a ZIP, from a button of the ground truth bar
// beside the one of the video. To measure and to keep: the values of the camera, or those of the video a segment was
// encoded in, their times and their labels (meteorlink/recording/extract.py). The range is the one of the video.

import {$, ask, esc, notify} from './base/core.js';
import {store} from './base/theme.js';
import {GT} from './replay/groundtruth.js';
import {R, rFps, rRecorded, rWhere} from './replay/source.js';
import {rPause} from './replay/overlays.js';
import {videoRange} from './replay/video.js';

const URL_ = '/api/replay/extract.zip';
const FORMATS = [['bin', 'Raw (.bin)', 'A session folder: the frames one after the other, read by meteorlink.recording.formats.open_session'],
  ['binz', 'Compressed (.binz)', 'The same, compressed without loss'], ['fits', 'FITS cube', 'One cube of 16 bits a pixel and the times of its frames, for astropy, ds9...']];
const size = b => b >= 1e9 ? (b / 1e9).toFixed(2) + ' GB' : Math.max(0.1, b / 1e6).toFixed(1) + ' MB';
let seq = 0;

async function open() {
  if (!R.info || !rRecorded()) { notify('warn', 'Frames are taken from a recorded night: open one in Source.'); return; }
  rPause();
  const [a, b] = videoRange(), o = GT.sel || GT.trk, gen = R.info.gen, where = rWhere();   // (the numbers shown in the box are of that state, of that night)
  const fmt = FORMATS.some(f => f[0] === store('extract_fmt')) ? store('extract_fmt') : 'bin';
  const ok = ask({title: 'Frames of this passage', yes: 'Download the frames', html: `
    <p class="note">A ZIP of the frames themselves, to measure and to keep, with the UTC time of each one and the labels.
      ${o ? 'The object selected, with a second before and after.' : 'Two seconds around the frame shown; select an object to take it.'}</p>
    <div class="row" style="gap:12px; flex-wrap:wrap">
      <label>From <input type="number" id="xt_a" min="1" max="${R.info.total}" value="${a + 1}" style="width:9em"></label>
      <label>to <input type="number" id="xt_b" min="1" max="${R.info.total}" value="${b + 1}" style="width:9em"></label></div>
    <div class="row" style="gap:16px; flex-wrap:wrap; margin-top:8px">${FORMATS.map(([v, t, h]) =>
      `<label class="cb" title="${esc(h)}"><input type="radio" name="xt_fmt" value="${v}"${v === fmt ? ' checked' : ''}> ${t}</label>`).join('')}</div>
    <p class="note mono" id="xt_note">…</p><p class="note" id="xt_kept"></p>`});
  const params = () => {
    const p = new URLSearchParams({...where, a: (+$('#xt_a').value | 0) - 1, b: (+$('#xt_b').value | 0) - 1, fmt: (document.querySelector('input[name="xt_fmt"]:checked') || {}).value || 'bin'});
    if (gen) p.set('gen', gen);   // (refused when the frames changed their numbers since)
    return p;
  };
  let t = 0;
  const check = async () => {
    clearTimeout(t);
    const p = params(), my = ++seq, note = $('#xt_note'), kept = $('#xt_kept');
    $('#askYes').disabled = true;
    if (+p.get('b') < +p.get('a') || +p.get('a') < 0) { note.textContent = 'The end comes before the start.'; kept.textContent = ''; return; }
    store('extract_fmt', p.get('fmt'));
    const r = await fetch(`${URL_}?${p}&check=1`).catch(() => null), j = r ? await r.json().catch(() => ({})) : {error: 'no answer'};
    if (my !== seq || !$('#xt_note')) return;
    if (r && r.ok && j.busy) j.error = 'another extract is being made: try again in a moment';
    const bad = !r || !r.ok || !!j.busy;
    if (j.busy) t = setTimeout(check, 3000);
    note.textContent = bad ? j.error || 'cannot be made now' : `${j.frames.toLocaleString('en')} frames (${(j.frames / rFps()).toFixed(1)} s) · ${size(j.bytes)}${p.get('fmt') === 'binz' ? ', less once compressed' : ''} · at most ${size(j.max_bytes)}`;
    kept.innerHTML = bad || !j.kept ? '' : `These frames were kept in a video (<b>${esc(j.kept)}</b>): they are given decoded, on its bits. The README says what that means for a measure.`;
    $('#askYes').disabled = bad;
  };
  for (const el of document.querySelectorAll('#xt_a, #xt_b')) el.oninput = () => { $('#askYes').disabled = true; clearTimeout(t); t = setTimeout(check, 250); };
  for (const el of document.querySelectorAll('input[name="xt_fmt"]')) el.onchange = check;
  check();
  const yes = await ok;
  seq++; clearTimeout(t);   // an answer still on its way is for a box closed: it changes nothing
  $('#askYes').disabled = false;
  if (!yes) return;
  const link = document.createElement('a');
  link.href = `${URL_}?${params()}`;
  link.download = '';
  document.body.appendChild(link); link.click(); link.remove();
  notify('info', 'The ZIP is being made: the download starts when it is ready (seconds for a meteor, minutes for a long passage).', 6000);
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order (after video.js: its button is beside).
export function init() {
  const b = document.createElement('button');
  b.className = 'btn'; b.id = 'gt_frames'; b.type = 'button';
  b.title = 'The frames themselves, in a ZIP with their times and labels, to measure: the object selected, or around the frame shown';
  b.innerHTML = '<ui-icon name="download" size="sm"></ui-icon> Frames…';
  $('#gt_video').after(b);
  b.onclick = open;
}
