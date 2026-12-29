import {$, CLK, notify} from './base/core.js';

// name of the local time zone, from this computer's settings: "Paris (GMT+1)" (city of the IANA zone + offset at time t)
export function tzLabel(t) {
  const z = (Intl.DateTimeFormat().resolvedOptions().timeZone || '').split('/').pop().replace(/_/g, ' ') || 'local';
  const m = -new Date(t == null ? Date.now() : t).getTimezoneOffset(), a = Math.abs(m);
  return `${z} (GMT${m ? (m > 0 ? '+' : '-') + Math.floor(a / 60) + (a % 60 ? ':' + String(a % 60).padStart(2, '0') : '') : ''})`;
}
export function tickClock() {
  if (!CLK.ok) return;
  const t = new Date(Date.now() + CLK.off), p = n => String(n).padStart(2, '0');
  const utc = t.toISOString().slice(0, 19).replace('T', ' ');
  const loc = `${p(t.getHours())}:${p(t.getMinutes())}:${p(t.getSeconds())}`;
  const tz = tzLabel(t.getTime());
  // (the date in an element of its own: a phone, short of room, shows the hour first)
  const u = $('#utc'); if (!u.firstElementChild) u.innerHTML = '<span class="cdate"></span><span></span>';
  u.firstElementChild.textContent = utc.slice(0, 11); u.lastElementChild.textContent = `${utc.slice(11)} UTC · ${loc} ${tz}`;
  $('#utc').title = `The machine's clock (synchronized on the time source chosen in Machine, GPS or Internet, when Clock says sync; set by hand with the manual time source); ${tz} = time zone of this computer` +
    (Math.abs(CLK.off) > 1000 ? ` · this computer's own clock is ${(CLK.off / 1000).toFixed(1)} s off` : '');
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  // ---------------- header: full screen on / off (the button follows Esc and the browser's own full screen) ----------------
  (() => {
    const d = document, el = d.documentElement;
    const isFs = () => !!(d.fullscreenElement || d.webkitFullscreenElement);
    const ICON = d => `<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" style="display:block"><path d="${d}"/></svg>`;
    const FS_IN = 'M7 14H5v5h5v-2H7v-3zm-2-4h2V7h3V5H5v5zm12 7h-3v2h5v-5h-2v3zM14 5v2h3v3h2V5h-5z';
    const FS_OUT = 'M5 16h3v3h2v-5H5v2zm3-8H5v2h5V5H8v3zm6 11h2v-3h3v-2h-5v5zm2-11V5h-2v5h5V8h-3z';
    const upd = () => { const b = $('#fsBtn'); b.innerHTML = `<ui-icon name="${isFs() ? 'minimize' : 'maximize'}"></ui-icon>`; b.title = isFs() ? 'Exit full screen (Esc)' : 'Full screen'; b.classList.toggle('primary', isFs()); };
    const can = !!(el.requestFullscreen || el.webkitRequestFullscreen);
    if (!can) { $('#fsBtn').style.display = 'none'; return; }
    $('#fsBtn').onclick = () => {
      if (isFs()) (d.exitFullscreen || d.webkitExitFullscreen).call(d);
      else { const r = (el.requestFullscreen || el.webkitRequestFullscreen).call(el); if (r && r.catch) r.catch(e => notify('error', 'Full screen refused: ' + e.message)); }
    };
    d.addEventListener('fullscreenchange', upd); d.addEventListener('webkitfullscreenchange', upd); upd();
  })();
  (function align() { setTimeout(() => { tickClock(); align(); }, 1000 - ((Date.now() + CLK.off) % 1000) + 5); })();   // on each second of the machine
}
