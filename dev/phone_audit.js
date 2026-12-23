// Check of the page on a phone: paste this in the console of a browser whose window is 375 px wide (the device mode of
// the developer tools), on the demo (dev/run.sh) or on a machine. It opens every tab and lists what is wider than the
// screen and what is too small for a finger; an empty "wider" everywhere is the rule (static/ui/phone.css).
(async () => {
  const W = document.documentElement.clientWidth, seen = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const name = e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\s+/)[0] : '');
  const framed = e => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) if (getComputedStyle(p).overflowX !== 'visible' && p.getBoundingClientRect().right <= W + 1) return true; return false; };
  const out = {};
  for (const b of document.querySelectorAll('nav button')) {
    b.click();
    await new Promise(r => setTimeout(r, 2500));
    const wider = new Set(), small = new Set();
    for (const e of document.querySelectorAll('body *')) {
      if (!seen(e) || e.closest('nav')) continue;
      const r = e.getBoundingClientRect();
      if (r.right > W + 1 && !framed(e) && ![...e.children].some(c => seen(c) && c.getBoundingClientRect().right > W + 1)) wider.add(name(e) + ' ' + Math.round(r.right));
      if (e.matches('button, select, a, summary') && r.height < 30) small.add(name(e) + ' ' + Math.round(r.height));
    }
    out[b.textContent.trim()] = {page: document.documentElement.scrollWidth, wider: [...wider], small: [...small]};
  }
  console.table(Object.entries(out).map(([tab, v]) => ({tab, page: v.page, wider: v.wider.join(', '), small: v.small.join(', ')})));
  return out;
})();
