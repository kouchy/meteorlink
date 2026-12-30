import {$, api, ask, busy, CUR_TAB, esc, notify, num} from './base/core.js';
import {refreshS} from './base/refresh.js';
import {poll} from './monitor/status.js';
import {filePick} from './start/drivers.js';

// ---------------- Machine tab: the external disks and the folders of the nights (meteorlink/campaign/disks.py) ----------------
const STG = {st: null, t: null, key: ''};
const gb = v => v == null ? '—' : v >= 1000 ? num(v / 1000, 1) + ' TB' : num(v) + ' GB';
const STATE_LVL = {ok: 'ok', 'read-only': 'warn', missing: 'error', 'not mounted': 'warn', 'not plugged in': 'warn'};
const I = n => `<ui-icon name="${n}" size="sm"></ui-icon>`;

export async function stLoad() {
  clearTimeout(STG.t);
  const r = await api('/api/storage');
  if (!r.error) {
    STG.st = r;
    const key = JSON.stringify(r);
    if (key !== STG.key) { STG.key = key; stRender(); }
  }
  if (CUR_TAB === 'pre') STG.t = setTimeout(stLoad, refreshS(1) * 1000);
}
async function act(path, body, what) {   // a change: said when it fails, then everything read again
  const r = await api(path, body);
  if (r.error) notify('error', what + ': ' + r.error, 15000);
  await stLoad(); poll();
  return r;
}
function stRender() {
  const s = STG.st;
  $('#stConf').textContent = s.config;
  if (document.activeElement !== $('#stTz')) $('#stTz').value = s.time_zone || '';
  $('#stTzNote').innerHTML = `used: <span class="mono">${esc(s.time_zone_used)}</span>; tonight: <span class="mono">${esc(s.night_today)}</span>`;
  $('#stErr').hidden = !s.config_error; $('#stErr').textContent = s.config_error ? s.config_error + ' Nothing is changed here, nor written in any folder of the nights, until this file is corrected or removed.' : '';
  // the folders of the nights: one line each, the default one starred
  const F = s.folders;
  $('#stFolders').innerHTML = '<colgroup><col style="width:2.2em"><col><col style="width:11em"><col style="width:8em"><col style="width:5.5em"><col style="width:10em"></colgroup>' +
    '<tr><th title="Start records in this one unless another one is chosen there">★</th><th>folder</th><th>state</th><th>free</th><th>nights</th><th></th></tr>' +
    (F.length ? F.map(f => {
      const cli = f.source === 'command line';
      const box = cli ? (f.same || [])[0] : f.key;   // (--base on a folder of the list: the box of its line in the list)
      return `<tr>
      <td>${f.default ? '<span class="lvl ok" style="font-size:1.3em" title="The folder Start records in, unless another one is chosen there">★</span>'
        : f.write && !cli ? `<button type="button" class="btn" data-def="${esc(f.key)}" data-op title="Make it the folder Start records in">☆</button>` : ''}</td>
      <td><b>${esc(f.name)}</b>${f.path && f.path !== f.name ? `<div class="note mono">${esc(f.path)}</div>` : ''}${cli ? `<div class="note">from --base: for this run only${box ? '; the folder is in the list too, which keeps its “write” box' : ', not saved'}</div>` : ''}</td>
      <td class="lvl ${STATE_LVL[f.state] || ''}">${esc(f.state)}</td>
      <td>${gb(f.free_gb)}</td><td>${f.state === 'ok' || f.state === 'read-only' ? f.nights : '—'}</td>
      <td><div style="display:flex;gap:8px;align-items:center;justify-content:flex-end">${box ? `<label class="cb" title="Start may record a night in it. Not ticked, the folder is read only: MeteorLink writes nothing in it (no night, no label, no new folder)"><input type="checkbox" data-w="${esc(box)}" data-op ${f.write ? 'checked' : ''}> write</label>` : ''}
        ${cli ? '' : `<button type="button" class="btn danger" data-rm="${esc(f.key)}" data-op title="Take it out of the list (nothing is deleted on the disk)">${I('x')}</button>`}</div></td></tr>`;
    }).join('') : '<tr><td colspan="6" class="muted">No folder of the nights yet: Start cannot record and the Viewer shows no night. Add one, on an internal or an external disk.</td></tr>');
  $('#stFolders').querySelectorAll('[data-def]').forEach(b => b.onclick = () => act('/api/storage/folder', {action: 'default', key: b.dataset.def}, 'Folder'));
  $('#stFolders').querySelectorAll('[data-w]').forEach(b => b.onchange = () => act('/api/storage/folder', {action: 'write', key: b.dataset.w, value: b.checked}, 'Folder'));
  $('#stFolders').querySelectorAll('[data-rm]').forEach(b => b.onclick = async () => {
    const f = F.find(x => x.key === b.dataset.rm);
    if (!await ask({title: 'Take this folder out of the list?', yes: 'Take it out', html: `<b>${esc(f.name)}</b> is no longer offered by Start nor read by the Viewer. <b>Nothing is deleted</b>: its nights stay on the disk, and adding it again shows them again.`})) return;
    act('/api/storage/folder', {action: 'remove', key: b.dataset.rm}, 'Folder');
  });
  // the external disks: those plugged in, and the known ones that are not
  const D = s.disks;
  $('#stDisks').innerHTML = '<colgroup><col><col style="width:12em"><col style="width:9em"><col style="width:10em"><col style="width:17em"></colgroup>' +
    '<tr><th>disk</th><th>state</th><th>free / size</th><th title="Mounted when Campaign starts and whenever it is plugged in">mount by itself</th><th></th></tr>' +
    (D.length ? D.map(d => {
      const st = !d.present ? '<span class="lvl warn">not plugged in</span>' : d.mount ? `<span class="lvl ok">mounted</span>${d.ro || d.mount_ro ? ' <span class="lvl warn">read-only</span>' : ''}`
        : d.held ? '<span class="note">unmounted from here</span>' : '<span class="lvl warn">not mounted</span>';
      const last = d.last && !d.last.ok ? `<div class="note lvl error">${esc(d.last.msg)}</div>` : '';
      const hurt = d.unclean ? '<div class="note lvl error">It was not properly unmounted (unplugged, or its power cut): its files may be damaged. Copy what matters, then check it, before writing on it.' +
        (d.ro || d.mount_ro ? '' : ' It is mounted for writing: <b>Unmount</b>, then <b>Mount</b> protects it (read-only).') + '</div>' : '';
      return `<tr>
      <td>${I('usb')} <b>${esc(d.label || '(no label)')}</b> <span class="note mono">${esc(d.uuid)}${d.fs ? ' · ' + esc(d.fs) : ''}${d.dev ? ' · ' + esc(d.dev) : ''}</span>${d.mount ? `<div class="note mono">${esc(d.mount)}</div>` : ''}${d.folders ? `<div class="note">${d.folders} folder${d.folders > 1 ? 's' : ''} of the nights</div>` : ''}${hurt}${last}</td>
      <td>${st}</td>
      <td>${d.mount ? gb(d.free_gb) + ' / ' : ''}${gb(d.size_gb != null ? d.size_gb : d.total_gb)}</td>
      <td><label class="cb"><input type="checkbox" data-auto="${esc(d.uuid)}" data-op ${d.automount ? 'checked' : ''}> automatic</label></td>
      <td>${d.present ? (d.mount ? `<button type="button" class="btn" data-um="${esc(d.uuid)}" data-op title="Unmount it before unplugging it">${I('upload')}Unmount</button>${d.mount_ro && !d.ro ? ` <button type="button" class="btn danger" data-rw="${esc(d.uuid)}" data-op title="Mount it again for writing">Allow writing…</button>` : ''}`
          : `<button type="button" class="btn primary" data-mt="${esc(d.uuid)}" data-op>${I('hard-drive')}Mount</button>`) : ''}
        ${d.known && !d.folders ? `<button type="button" class="btn" data-fg="${esc(d.uuid)}" data-op title="Not mounted automatically any more, not listed when it is not plugged in">Forget</button>` : ''}</td></tr>`;
    }).join('') : `<tr><td colspan="5" class="muted">${s.lsblk ? 'No external disk is plugged in.' : 'lsblk is not available on this machine: the disks cannot be listed.'}</td></tr>`);
  $('#stDisks').querySelectorAll('[data-mt]').forEach(b => b.onclick = () => busy(b, async () => {
    const r = await act('/api/storage/mount', {uuid: b.dataset.mt}, 'Mount');
    if (!r.error) notify('ok', 'Mounted: ' + (r.output || ''));
  }));
  $('#stDisks').querySelectorAll('[data-rw]').forEach(b => b.onclick = () => busy(b, async () => {
    const d = D.find(x => x.uuid === b.dataset.rw);
    if (!await ask({title: 'Write on this disk?', yes: 'Allow writing', html: `<b>${esc(d.label || d.uuid)}</b> is mounted read-only${d.unclean ? ' because it was not properly unmounted' : ''}. If its file system is damaged, <b>writing on it can lose files that are still there</b>. Copy what exists nowhere else first, and check the disk.`})) return;
    const r = await act('/api/storage/mount', {uuid: b.dataset.rw, write: true}, 'Mount');
    if (!r.error) notify('ok', 'Mounted for writing: ' + (r.output || ''));
  }));
  $('#stDisks').querySelectorAll('[data-um]').forEach(b => b.onclick = () => busy(b, async () => {
    const d = D.find(x => x.uuid === b.dataset.um);
    if (!await ask({title: 'Unmount this disk?', yes: 'Unmount', html: `<b>${esc(d.label || d.uuid)}</b> can then be unplugged safely. It is not mounted again automatically until it is unplugged and plugged in again.`})) return;
    const r = await act('/api/storage/unmount', {uuid: b.dataset.um}, 'Unmount');
    if (!r.error) notify('ok', `${d.label || d.uuid}: unmounted, it can be unplugged`);
  }));
  $('#stDisks').querySelectorAll('[data-auto]').forEach(b => b.onchange = () => act('/api/storage/disk', {uuid: b.dataset.auto, automount: b.checked}, 'Disk'));
  $('#stDisks').querySelectorAll('[data-fg]').forEach(b => b.onclick = () => act('/api/storage/disk', {uuid: b.dataset.fg, forget: true}, 'Disk'));
}

// ---------------- the folder browser: a box to pick (or make) the folder to add ----------------
const BR = {path: null};
async function brShow(path) {
  const r = await api('/api/storage/browse', {path: path || ''});
  if (r.error) { notify('error', 'Folders: ' + r.error); if (path) return; }
  BR.path = r.path || null;
  const roots = (r.roots || []).map(x => `<button type="button" class="btn${r.path === x.path ? ' primary' : ''}" data-go="${esc(x.path)}">${I(x.path === '/' ? 'server' : x.name.includes('external') ? 'usb' : 'house')}${esc(x.name)}</button>`).join(' ');
  const body = $('#askBody');
  body.innerHTML = `<div class="row" style="flex-wrap:wrap;gap:6px">${roots}</div>` + (!r.path ? '<p class="note">Start from one of these places.</p>' :
    `<div class="row" style="margin-top:8px;align-items:center"><button type="button" class="btn" data-go="${esc(r.parent || '')}" ${r.parent ? '' : 'disabled'}>${I('chevron-left')}Up</button>
      <span class="mono" style="word-break:break-all">${esc(r.path)}</span></div>
     <p class="note">${r.disk ? `On the external disk <b>${esc(r.disk)}</b>: found again wherever it is mounted next time. ` : 'Not on an external disk. '}${gb(r.free_gb)} free. ${r.writable ? '' : '<span class="lvl warn">Cannot be written: Replay only.</span>'}</p>
     <div style="max-height:40vh;overflow:auto;border:1px solid var(--border, #8884);border-radius:6px;padding:4px">${r.dirs.length ? r.dirs.map(n => `<div><a href="#" data-go="${esc(r.path.replace(/\/$/, '') + '/' + n)}">${I('folder')} ${esc(n)}</a></div>`).join('') : '<span class="muted">no sub-folder</span>'}${r.more ? `<div class="note">and ${r.more} more</div>` : ''}</div>
     <div class="row" style="margin-top:8px"><input id="brNew" type="text" size="24" placeholder="new folder name" aria-label="Name of a new folder" ${r.writable ? '' : 'disabled'}>
       <button type="button" class="btn" id="brMk" ${r.writable ? '' : 'disabled'}>${I('plus')}Make it here</button></div>`);
  body.querySelectorAll('[data-go]').forEach(a => a.onclick = ev => { ev.preventDefault(); if (a.dataset.go) brShow(a.dataset.go); });
  const mk = body.querySelector('#brMk');
  if (mk) mk.onclick = async () => {
    const name = body.querySelector('#brNew').value.trim(); if (!name) return;
    const m = await api('/api/storage/mkdir', {path: r.path, name});
    if (m.error) notify('error', 'New folder: ' + m.error); else brShow(m.path);
  };
  $('#askYes').disabled = !r.path;
}
async function stAdd() {
  const pick = ask({title: 'Add a folder of the nights', yes: 'Use this folder', html: '<span class="muted">…</span>'});
  await brShow(STG.last || '');
  if (!await pick || !BR.path) return;
  STG.last = BR.path;
  const r = await act('/api/storage/folder', {action: 'add', path: BR.path}, 'Add the folder');
  if (!r.error) notify('ok', 'Folder of the nights added: ' + BR.path);
}

// The time zones this browser knows (tz database), each with its offset now: the list of the field Time zone
function tzList() {
  let zones = [];
  try { zones = Intl.supportedValuesOf('timeZone'); } catch (e) {}
  if (!zones.includes('UTC')) zones = ['UTC', ...zones];
  const now = new Date();
  const off = z => { try { return new Intl.DateTimeFormat('en', {timeZone: z, timeZoneName: 'shortOffset'}).formatToParts(now).find(p => p.type === 'timeZoneName').value.replace('GMT', 'UTC'); } catch (e) { return ''; } };
  const clock = z => { try { return new Intl.DateTimeFormat('en-GB', {timeZone: z, hour: '2-digit', minute: '2-digit'}).format(now); } catch (e) { return ''; } };
  const row = (v, name, info) => `<button type="button" class="fprow" role="option" tabindex="-1" data-v="${esc(v)}"><span class="mono">${esc(name)}</span><span class="muted">${esc(info)}</span></button>`;
  let here = ''; try { here = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) {}
  $('#stTzList').innerHTML = row('', '(this machine)', 'the time zone set on the machine that records' + (here ? `; this computer: ${here}` : '')) +
    zones.map(z => row(z, z, [off(z), clock(z) && clock(z) + ' now'].filter(Boolean).join(' · '))).join('');
  filePick($('#stTzPick'));
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#stAdd').onclick = stAdd;
  tzList();
  $('#stTzSave').onclick = () => busy($('#stTzSave'), async () => {
    const r = await act('/api/storage/timezone', {tz: $('#stTz').value.trim()}, 'Time zone');
    if (!r.error) notify('ok', 'Time zone of the site saved: tonight is ' + r.night_today);
  });
  $('#stRefresh').onclick = () => busy($('#stRefresh'), stLoad);
  $('#stSpeed').onclick = () => busy($('#stSpeed'), async () => {   // (the speeds shown by Monitor, Disk free)
    const t = notify('info', 'Measuring the speeds of the disks…', 120000);
    const r = await api('/api/disks/speed', {}); t.remove();
    if (r.error) { if (!r.denied) notify('error', 'Disks not measured: ' + r.error); return; }
    const done = (r.disks || []).filter(x => !x.error).map(x => `${x.name} ${x.speed.read_mbs == null ? '' : 'reads ' + num(x.speed.read_mbs) + ', '}writes ${num(x.speed.write_mbs)} MB/s`);
    if (done.length) notify('ok', 'Disks measured: ' + done.join(' · '), 12000);
    (r.disks || []).filter(x => x.error).forEach(x => notify('warn', `${x.name}: not measured: ${x.error}`, 12000));
  });
  $('#mountBtn').onclick = () => busy($('#mountBtn'), async () => {
    const t = notify('info', 'Mounting the known disks…', 60000);
    const r = await act('/api/mount', {}, 'Disks'); t.remove();
    if (!r.error) notify('ok', 'Disks: ' + (r.output || 'mounted'));
  });
}
