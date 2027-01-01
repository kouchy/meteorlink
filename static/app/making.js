// A file the machine makes before it is downloaded (a video, a ZIP of frames): how far it is, in the window it was asked from, then its
// download. The window may be closed meanwhile: a bubble at the top right goes on with the same bar. A long one takes hours: the page may
// even be closed, and finds it again when it is opened (localStorage "making"), as long as Campaign runs (meteorlink/campaign/making.py).

import {$, ASK, esc, fmtDur, notify, ntfIsOpen, ntfLog} from './base/core.js';
import {store} from './base/theme.js';
import {download} from './replay/video.js';

const API = '/api/replay/';
const kept = () => { try { const v = JSON.parse(store('making') || '[]'); return Array.isArray(v) ? v.filter(x => x && typeof x.id === 'string' && typeof x.what === 'string') : []; } catch (e) { return []; } };
const keep = (id, what) => store('making', JSON.stringify([...kept().filter(x => x.id !== id), ...(what ? [{id, what}] : [])].slice(-12)));
const span = s => s < 90 ? `${Math.max(1, Math.round(s))} s` : fmtDur(s);

function bar(what, j) {
  const pct = j && j.state === 'making' && j.total ? Math.min(100, 100 * j.done / j.total) : null;
  const text = !j || j.state === 'waiting' ? `${what}: waiting for its turn…` : pct >= 100 ? `${what}: finishing…`
    : `${what}: ${j.done.toLocaleString('en')} of ${j.total.toLocaleString('en')} frames · ${Math.floor(pct)} %${j.left_s != null ? ` · about ${span(j.left_s)} left` : ''}`;
  return `<div class="loadbar${pct === null ? ' wait' : ''}" role="progressbar" aria-valuemin="0" aria-valuemax="100"${pct === null ? '' : ` aria-valuenow="${Math.floor(pct)}"`}>` +
    `<div class="track"><i style="width:${pct ?? 30}%"></i></div><span>${esc(text)}</span></div>`;
}

// Follows one until its download starts. put(html): where its bar goes; gives false once it is there no more: a bubble then takes it
async function follow(id, what, put = () => false, asked = false) {   // asked: by this page, now
  let box = null, shut = false, drawn = '', lost = 0;
  const show = j => {
    const html = bar(what, j);
    if (put(html)) return;
    if (!box) {
      ntfLog('info', `${what} is being made: it is downloaded when it is ready.`);
      box = Object.assign(document.createElement('div'), {className: 'toast info making', title: 'click to hide it: it is downloaded all the same when it is ready',
        innerHTML: '<div class="mk"></div><button class="btn small mkstop" type="button">Stop it</button>'});
      box.onclick = e => { if (e.target.closest('.mkstop')) fetch(API + 'unmake?id=' + id).catch(() => {}); shut = true; box.remove(); };
    }
    if (shut) return;
    if (!box.isConnected && !ntfIsOpen()) {   // (the notification center empties the place of the bubbles: back once it is closed)
      const at = $('#toasts'); at.style.top = Math.max(8, Math.round($('header').getBoundingClientRect().bottom + 8)) + 'px'; at.prepend(box);
    }
    if (html !== drawn) { box.querySelector('.mk').innerHTML = html; drawn = html; }
  };
  const over = () => { keep(id); shut = true; if (box) box.remove(); };
  for (;;) {
    const r = await fetch(API + 'making?id=' + id).catch(() => null), j = r && r.ok ? await r.json().catch(() => null) : null;
    if (!j) { if (++lost > 900) { over(); return {error: 'no answer from the machine'}; } await new Promise(w => setTimeout(w, 2000)); continue; }
    lost = 0;
    if (j.state === 'made') {
      const mine = asked || kept().some(x => x.id === id);   // (else another tab of this browser has taken it)
      over();
      if (mine) { download(API + 'made?id=' + id); notify('ok', `${what} is ready: it is downloading.`, 5000); }
      return {};
    }
    if (j.state === 'stopped') { over(); return {stopped: true}; }
    if (j.state === 'failed' || j.state === 'unknown') { over(); return {error: j.error || 'Campaign was started again meanwhile'}; }
    show(j);
    await new Promise(w => setTimeout(w, j.left_s > 120 ? 2000 : 400));
  }
}

// The button of a window (ask() in base/core.js), in the place of its answer. query: of the file, kind: "video" or "zip", what it is ("The
// video"), note: the element of the window that gives way to the bar
export async function making(kind, query, what, note) {
  const yes = $('#askYes'), no = $('#askNo'), own = ASK, text = [yes.textContent, no.textContent], here = () => ASK === own && own && note.isConnected;
  const fields = [...$('#askBody').querySelectorAll('input, select, button')].filter(x => !x.disabled);
  const was = note.innerHTML, press = yes.onclick;
  let id = null, out = null;
  const hold = on => {
    for (const x of fields) x.disabled = on;
    yes.textContent = on ? 'Stop' : text[0]; no.textContent = on ? 'Close' : text[1]; yes.disabled = on && !id;
    yes.onclick = on ? () => { yes.disabled = true; fetch(API + 'unmake?id=' + id).catch(() => { yes.disabled = false; }); } : press;
  };
  hold(true); note.innerHTML = bar(what, null);
  const r = await fetch(`${API}make?kind=${kind}&${query}`, {headers: {'X-MeteorLink': '1'}}).catch(() => null), j = r ? await r.json().catch(() => ({})) : {};
  if (r && r.ok && j.id) { id = j.id; keep(id, what); if (here()) hold(true); out = await follow(id, what, html => { if (!here()) return false; if (note.innerHTML !== html) note.innerHTML = html; return true; }, true); }
  else out = {error: j.error || 'no answer from the machine'};
  if (here()) {
    hold(false);
    if (out.error) note.innerHTML = `<span class="lvl error">${esc(out.error)}</span>`; else if (out.stopped) note.innerHTML = was; else ASK(false);
  } else if (out.error) notify('error', `${what}: ${out.error}`, 10000);
}
export function init() {   // those asked before the page was loaded again
  for (const {id, what} of kept()) follow(id, what).then(r => { if (r.error) notify('warn', `${what}: ${r.error}`, 10000); });
}
