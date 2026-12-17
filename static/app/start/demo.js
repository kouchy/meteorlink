import {$, api, ask, busy, DEMOI, esc, notify, num, setDEMOI} from '../base/core.js';
import {updActions} from '../availability.js';
import {rLoadSources, rSrcValue} from '../replay/groundtruth.js';
import {R} from '../replay/source.js';

// demo night administration (Start tab)
let demoTimer = null;
export async function demoAdminRefresh() {
  const I = await api('/api/demo/info');
  if (I.error) return;
  const was = DEMOI && DEMOI.prep && DEMOI.prep.state;
  setDEMOI(I);
  const p = I.prep || {};
  if (was === 'running' && p.state !== 'running') p.state === 'error' ? notify('error', 'Demo night not prepared: ' + p.error) : notify('ok', 'Demo night prepared');
  $('#d_prepMsg').innerHTML = p.state === 'running' ? `extracting frames… ${p.done}/${p.total} videos` :
    p.state === 'error' ? `<span class="lvl error">${esc(p.error)}</span>` : !I.videos.length ? `<span class="lvl error">no demo video in ${esc(I.folder)}</span>`
    : (I.frames_ready ? '<span class="lvl ok">✔ prepared</span>' : '<span class="lvl warn">not prepared yet (needed once, about a minute)</span>');
  $('#d_paths').textContent = `demo videos: ${I.folder} (${I.videos.length} files) · frames: ${I.frames_dir} · demo nights: ${I.night_out} (${num(I.night_data_gb, 1)} GB)`;
  clearTimeout(demoTimer);
  if (p.state === 'running') demoTimer = setTimeout(demoAdminRefresh, 2000);
  updActions();
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#d_prep').onclick = () => busy($('#d_prep'), async () => {
    const r = await api('/api/demo/prepare', {});
    if (r.error) notify('error', 'Demo night not prepared: ' + r.error); else notify('info', 'Preparing the demo night (extracting the frames)…');
    await demoAdminRefresh();
  });
  $('#d_clean').onclick = () => busy($('#d_clean'), async () => {
    const I = await api('/api/demo/info');
    if (I.error) return notify('error', I.error);
    if (!await ask({title: 'Delete all demo night data?', danger: true, yes: 'Delete', html:
      `<span class="mono">${esc(I.night_out)}</span> (${num(I.night_data_gb, 1)} GB) and the FMDT logs of the demo nights are deleted for good.<br>` +
      'Kept: the demo videos, the prepared frames, the ground truth labels of the demo videos, and every real night.'})) return;
    const r = await api('/api/demo/cleanup', {});
    if (r.error) notify('error', 'Nothing deleted: ' + r.error); else notify('ok', 'Deleted: ' + (r.removed.join(', ') || 'nothing to delete'));
    demoAdminRefresh(); if (R.sources) rLoadSources(rSrcValue());
  });
}
