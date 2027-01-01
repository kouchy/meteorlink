// The last meteors of the night shown in Monitor, as FMDT finds them: when, how long, their clip, and the way to the Viewer.
// Asked apart from the status (/api/replay/latest): only while Monitor is looked at, for half a minute after the count of the status
// changed (it counts a meteor while it is still followed, the list has it once it is over), and once a minute anyway (a meteor that
// FMDT took back leaves the list).

import {$, esc, num} from '../base/core.js';
import {clipAttr} from '../clip.js';

const MET = {key: '', since: 0, at: -1e9, busy: false, folder: '', list: null, error: ''};
const AGAIN = 60e3, SOON = 30e3, STEP = 4500, N = 12;

export function meteorsShow(s) {   // at each status
  const m = s.meteors || {}, out = (s.night && s.night.out) || '';
  $('#clipcount').textContent = m.total != null ? `(${m.this_launch} this launch, ${m.total} total)` : '';
  if (out !== MET.folder) Object.assign(MET, {folder: out, list: null, error: '', key: '', at: -1e9});
  draw(m);
  const key = [out, m.total, m.this_launch].join('|'), now = performance.now();
  if (key !== MET.key) { MET.key = key; MET.since = now; }
  if (!out || !m.total || MET.busy || document.hidden || !$('#tab-mon').classList.contains('active') || now - MET.at < (now - MET.since < SOON ? STEP : AGAIN)) return;
  ask(out, m);
}
async function ask(folder, m) {
  MET.busy = true;
  const r = await fetch('/api/replay/latest?' + new URLSearchParams({folder, n: N})).catch(() => null), j = r ? await r.json().catch(() => null) : null;
  MET.busy = false;
  if (MET.folder !== folder) return;   // (another camera was chosen meanwhile)
  MET.at = performance.now();
  if (!j || j.error) { MET.error = (j && j.error) || 'no answer'; MET.key = ''; } else { MET.list = j; MET.error = ''; }   // (an error: asked again soon)
  draw(m);
}
function draw(m) {
  const j = MET.list, L = (j && j.meteors) || [];
  const line = t => {
    const len = t.xbeg != null && t.xend != null ? Math.hypot(t.xend - t.xbeg, t.yend - t.ybeg) : null, utc = new Date(t.utc * 1000).toISOString();
    const at = utc.slice(11, 19), c = {f: j.folder, a: t.gbeg, b: t.gend, gen: j.gen, box: len == null ? null : [t.xbeg, t.ybeg, t.xend, t.yend],
      n: `${utc.slice(0, 10)} ${at} UTC · meteor #${t.tid}`, o: t.clip ? j.clips_dir + '/' + t.clip : null};
    return `<tr><td class="mono">${at}</td><td><a href="#" class="cliplink" ${clipAttr(c)} title="Play its clip">▶ #${esc(t.tid)} · ${t.approx ? '≈ ' : ''}${num((t.gend - t.gbeg + 1) / (j.fps || 25), 2)} s` +
      `${len == null ? '' : ` · ${Math.round(len)} px`}</a></td><td><button class="btn small" type="button" data-viewer ${clipAttr(c)} title="Show it in the Viewer">Viewer</button></td></tr>`;
  };
  const html = L.length ? '<tr class="stackhead"><th>UTC</th><th>clip</th><th></th></tr>' + L.map(line).join('')
    : `<tr><td class="muted">${MET.error ? 'the last meteors cannot be listed now: ' + esc(MET.error) : m.total && !j ? 'reading the night…' : m.total ? 'none to show now' : 'no meteor yet'}</td></tr>`;
  const el = $('#clips'); if (el._html !== html) { el._html = html; el.innerHTML = html; }   // (not written again under the finger)
}
