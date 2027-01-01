// MeteorLink Campaign: a video (MP4) of frames of a recorded night, from a button of the ground truth bar. What it
// asks and how is shared with MeteorLink Catalog (replay/video.js); the server makes it with ffmpeg
// (meteorlink/recording/video.py). To look at and to show: the frames themselves are those of the night.

import {$, ask, notify} from './base/core.js';
import {R, rRecorded} from './replay/source.js';
import {rPause} from './replay/overlays.js';
import {placeBox, placeKnown} from './frames.js';
import {download, META_URL, VIDEO_OVERLAYS, VIDEO_SPEEDS, VIDEO_URL, videoCheck, videoNote, videoObject, videoParams, videoRange} from './replay/video.js';

let seq = 0;

async function open() {
  if (!R.info || !rRecorded()) { notify('warn', 'A video is made of the frames of a recorded night: open one in Source.'); return; }
  rPause();
  const [a, b] = videoRange(), o = videoObject(), gen = R.info.gen;   // (the numbers shown in the box are of that state)
  const ok = ask({title: 'Video of these frames', yes: 'Download the video', html: `
    <p class="note">The frames as they are shown (gain, levels and curve of <b>Image</b>), in MP4: to look at and to show, not to measure.
      ${GT_NOTE(o)}</p>
    <div class="row" style="gap:12px; flex-wrap:wrap">
      <label>From <input type="number" id="vd_a" min="1" max="${R.info.total}" value="${a + 1}" style="width:9em"></label>
      <label>to <input type="number" id="vd_b" min="1" max="${R.info.total}" value="${b + 1}" style="width:9em"></label></div>
    <div class="row" style="gap:16px; flex-wrap:wrap; margin-top:8px; align-items:end">
      <label class="cb"><input type="radio" name="vd_part" value="whole" checked> whole image</label>
      <label class="cb" title="${o ? '' : 'select an object with its two points first'}"><input type="radio" name="vd_part" value="object" ${o ? '' : 'disabled'}> around the object</label>
      <label>speed <select id="vd_speed">${VIDEO_SPEEDS.map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}</select></label></div>
    <div class="row" style="gap:16px; flex-wrap:wrap; margin-top:8px"><span class="note">Drawn over the frames:</span>${VIDEO_OVERLAYS.map(([v, t, h]) =>
      `<label class="cb" title="${h}"><input type="checkbox" name="vd_ov" value="${v}"> ${t}</label>`).join('')}</div>
    <p class="note mono" id="vd_note">…</p>
    <div class="row" style="gap:16px; flex-wrap:wrap; align-items:center"><button class="btn" type="button" id="vd_meta" title="A file beside the video: the UTC time of each frame, the camera, the objects labelled and detected and where they are">Metadata (.json)</button>${placeBox('vd_place')}</div>`});
  const read = () => ({a: (+$('#vd_a').value | 0) - 1, b: (+$('#vd_b').value | 0) - 1,
                       part: (document.querySelector('input[name="vd_part"]:checked') || {}).value || 'whole', speed: $('#vd_speed').value,
                       ov: [...document.querySelectorAll('input[name="vd_ov"]:checked')].map(x => x.value)});
  const check = async () => {
    const v = read(), my = ++seq, note = $('#vd_note');
    if (v.b < v.a || v.a < 0) { note.textContent = 'The end comes before the start.'; $('#askYes').disabled = $('#vd_meta').disabled = true; return; }
    const j = await videoCheck(videoParams(v.a, v.b, v.part, v.speed, v.ov, gen));
    if (my !== seq || !$('#vd_note')) return;
    note.textContent = j.error ? j.error : videoNote(j, v.speed);
    $('#askYes').disabled = $('#vd_meta').disabled = !!j.error;
  };
  $('#vd_meta').onclick = () => { const v = read(), p = videoParams(v.a, v.b, v.part, v.speed, v.ov, gen); if ($('#vd_place').checked) p.set('place', '1'); download(`${META_URL}?${p}`); };
  placeKnown('#vd_place');
  for (const el of document.querySelectorAll('#vd_a, #vd_b, #vd_speed, input[name="vd_part"], input[name="vd_ov"]')) el.oninput = el.onchange = check;
  check();
  const yes = await ok;
  seq++;   // an answer still on its way is for a box closed: it changes nothing
  $('#askYes').disabled = false;
  if (!yes) return;
  const v = read();
  download(VIDEO_URL + '?' + videoParams(v.a, v.b, v.part, v.speed, v.ov, gen));
  notify('info', 'The video is being made: the download starts when it is ready (a few seconds).', 5000);
}

const GT_NOTE = o => o ? 'The object selected, with a second before and after.' : 'Two seconds around the frame shown; select an object to take it.';

export function init() {
  const b = document.createElement('button');
  b.className = 'btn'; b.id = 'gt_video'; b.type = 'button';
  b.title = 'A video (MP4) of these frames as they are shown: the object selected, or around the frame shown';
  b.innerHTML = '<ui-icon name="film" size="sm"></ui-icon> Video…';
  $('#gt_export').after(b);
  b.onclick = open;
}
