// A file the machine makes before it is downloaded (a video, a ZIP of frames): a line in the Download block says how far it is, then it is
// downloaded. While that line is not in sight (the block folded, another tab), a bubble at the top right holds the same bar. A long one takes
// hours: the page may even be closed, and finds it again when it is opened (localStorage "making"), as long as Campaign runs (meteorlink/campaign/making.py).

import {$, esc, fmtDur, notify, ntfIsOpen, ntfLog} from './base/core.js';
import {store} from './base/theme.js';
import {download} from './replay/video.js';

const API = '/api/replay/';
const kept = () => { try { const v = JSON.parse(store('making') || '[]'); return Array.isArray(v) ? v.filter(x => x && typeof x.id === 'string' && typeof x.what === 'string') : []; } catch (e) { return []; } };
// file: what was asked (fileOf), to know it again; `making-changed` is told to the document each time one begins or ends
const keep = (id, what, file) => { store('making', JSON.stringify([...kept().filter(x => x.id !== id), ...(what ? [{id, what, file}] : [])].slice(-12))); document.dispatchEvent(new CustomEvent('making-changed')); };
// (gen is left out: it changes with each frame of a night that records, the file asked is the same)
const fileOf = (kind, query) => { const q = new URLSearchParams(query); q.delete('gen'); q.sort(); return kind + '?' + q; };
const HERE = new Set();   // those this page follows: another tab downloads its own, and may be closed
export const isMaking = (kind, query) => { const f = fileOf(kind, query); return kept().some(x => x.file === f && HERE.has(x.id)); };
const span = s => s < 90 ? `${Math.max(1, Math.round(s))} s` : fmtDur(s);

function bar(what, j) {
  const pct = j && j.state === 'making' && j.total ? Math.min(100, 100 * j.done / j.total) : null;
  const text = !j || j.state === 'waiting' ? `${what}: waiting for its turn…` : pct >= 100 ? `${what}: finishing…`
    : `${what}: ${j.done.toLocaleString('en')} of ${j.total.toLocaleString('en')} frames · ${Math.floor(pct)} %${j.left_s != null ? ` · about ${span(j.left_s)} left` : ''}`;
  return `<div class="loadbar${pct === null ? ' wait' : ''}" role="progressbar" aria-valuemin="0" aria-valuemax="100"${pct === null ? '' : ` aria-valuenow="${Math.floor(pct)}"`}>` +
    `<div class="track"><i style="width:${pct ?? 30}%"></i></div><span>${esc(text)}</span></div>`;
}

const stop = id => fetch(API + 'unmake?id=' + id).catch(() => {});

// Follows one until its download starts. asked: by this page, now. Gives {} once it is downloaded, {stopped}, or {error}
async function follow(id, what, asked = false) {
  HERE.add(id);
  const line = Object.assign(document.createElement('div'), {className: 'dl-job', innerHTML: '<div class="mk"></div><button class="btn small mkstop" type="button">Stop</button>'});
  line.querySelector('.mkstop').onclick = e => { e.target.disabled = true; stop(id).then(() => { e.target.disabled = false; }); };
  $('#dl_jobs').append(line);
  const seen = () => {   // (in the window, and in the block when that one scrolls at a side)
    const r = line.getBoundingClientRect(), b = line.closest('.dl-body').getBoundingClientRect();
    return r.height > 0 && r.bottom > Math.max(0, b.top) && r.top < Math.min(innerHeight, b.bottom);
  };
  let box = null, shut = false, drawn = '', lost = 0;
  const show = j => {
    const html = bar(what, j);
    if (html !== drawn) { line.querySelector('.mk').innerHTML = html; if (box) box.querySelector('.mk').innerHTML = html; drawn = html; }
    if (seen()) { if (box) box.remove(); return; }
    if (!box) {
      ntfLog('info', `${what} is being made: it is downloaded when it is ready.`);
      box = Object.assign(document.createElement('div'), {className: 'toast info making', title: 'click to hide it: it is downloaded all the same when it is ready',
        innerHTML: `<div class="mk">${html}</div><button class="btn small mkstop" type="button">Stop</button>`});
      box.onclick = e => { if (e.target.closest('.mkstop')) stop(id); shut = true; box.remove(); };
    }
    if (!shut && !box.isConnected && !ntfIsOpen()) {   // (the notification center empties the place of the bubbles: back once it is closed)
      const at = $('#toasts'); at.style.top = Math.max(8, Math.round($('header').getBoundingClientRect().bottom + 8)) + 'px'; at.prepend(box);
    }
  };
  const over = r => { HERE.delete(id); keep(id); shut = true; if (box) box.remove(); line.remove(); return r; };
  for (;;) {
    const r = await fetch(API + 'making?id=' + id).catch(() => null), j = r && r.ok ? await r.json().catch(() => null) : null;
    if (!j) { if (++lost > 900) return over({error: 'no answer from the machine'}); await new Promise(w => setTimeout(w, 2000)); continue; }
    lost = 0;
    if (j.state === 'made') {
      if (asked || kept().some(x => x.id === id)) { download(API + 'made?id=' + id); notify('ok', `${what} is ready: it is downloading.`, 5000); }   // (else another tab of this browser has taken it)
      return over({});
    }
    if (j.state === 'stopped') return over({stopped: true});
    if (j.state === 'failed' || j.state === 'unknown') return over({error: j.error || 'Campaign was started again meanwhile'});
    show(j);
    await new Promise(w => setTimeout(w, j.left_s > 120 ? 2000 : 400));
  }
}

// Asks one, and follows it. kind: "video" or "zip", query: of the file, what it is ("Video, G12"). Gives why it could not be begun, or ''
export async function making(kind, query, what) {
  const r = await fetch(`${API}make?kind=${kind}&${query}`, {headers: {'X-MeteorLink': '1'}}).catch(() => null), j = r ? await r.json().catch(() => ({})) : {};
  if (!(r && r.ok && j.id)) return j.error || 'no answer from the machine';
  HERE.add(j.id); keep(j.id, what, fileOf(kind, query));
  follow(j.id, what, true).then(x => { if (x.error) notify('error', `${what}: ${x.error}`, 10000); });
  return '';
}
export function init() {   // those asked before the page was loaded again
  for (const {id, what} of kept()) follow(id, what).then(r => { if (r.error) notify('warn', `${what}: ${r.error}`, 10000); });
}
