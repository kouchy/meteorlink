// Regression bench: the same script operates the page of a reference commit and the page of the working tree, both
// on the demo server, and records what each control makes the page do. See README.md.
//
//   __bench('ref')   on the reference page          __bench('new')   on the page of the working tree
//
// What is recorded for each control: the requests sent to the server (method, URL, body) and the script errors.
// Nothing is judged here: compare.py puts the two records side by side.
(() => {
  const COLLECTOR = 'http://127.0.0.1:8767/';
  const W = ms => new Promise(x => setTimeout(x, ms));
  const H = window.__H || (window.__H = {log: [], err: []});
  if (!H.installed) {
    H.installed = true;
    const of = window.fetch;
    const norm = u => String(u).replace(/^https?:\/\/[^/]+/, '').replace(/([?&](?:t|_|ts|r)=)[\d.]+/g, '$1N');
    window.fetch = (u, o) => { const m = (o && o.method) || 'GET', p = norm(u);
      if (String(u).startsWith(COLLECTOR)) return of(u, o);
      if (!(m === 'GET' && /^\/api\/(status|sounds)$/.test(p))) H.log.push(m + ' ' + p + (o && o.body ? ' ' + String(o.body).slice(0, 400) : ''));
      return of(u, o); };
    window.confirm = () => true; window.alert = () => {}; window.prompt = () => '';
    window.addEventListener('error', e => H.err.push('error: ' + e.message + ' @' + e.lineno));
    window.addEventListener('unhandledrejection', e => H.err.push('rejection: ' + (e.reason && e.reason.message || e.reason)));
    const ce = console.error; console.error = (...a) => { H.err.push('console.error: ' + a.map(x => x && x.message || x).join(' ').slice(0, 200)); ce(...a); };
  }
  const q = s => document.querySelector(s);
  const fire = (e, ...types) => types.forEach(t => e.dispatchEvent(new Event(t, {bubbles: true})));
  const keydown = (k, extra = {}) => document.dispatchEvent(new KeyboardEvent('keydown', Object.assign({key: k, bubbles: true}, extra)));
  const since = (n, e) => [...H.log.slice(n), ...H.err.slice(e).map(x => '!! ' + x)];
  const tab = async id => { q(`nav button[data-tab=${id}]`).click(); await W(1500); };
  const open = R => { R.querySelectorAll('details').forEach(d => d.open = true); R.querySelectorAll('.pop[hidden]').forEach(p => p.hidden = false); };
  const SKIP = /^(fsBtn|r_imgFs|gt_export|dl_go|r_play)$/;   // full screen and downloads: the browser asks the person

  // every control WITH an id inside root: {id: [what was done, requests..., errors...]}
  const runIds = async (root, opt = {}) => {
    const R = q(root); if (!R) return {MISSING: root};
    open(R); await W(300);
    const els = [...R.querySelectorAll('button[id], input[id], select[id], textarea[id]')]
      .filter(e => !SKIP.test(e.id) && (!opt.only || opt.only.test(e.id)) && !(opt.skip && opt.skip.test(e.id)));
    const out = {};
    for (const e of els) {
      if (!document.contains(e)) { out[e.id] = ['(removed from the page before its turn)']; continue; }
      const vis = !!(e.offsetWidth || e.offsetHeight), n0 = H.log.length, e0 = H.err.length; let what = '';
      const tag = e.tagName + (e.type ? ':' + e.type : '');
      try {
        if (e.disabled) what = 'disabled';
        else if (!vis) what = 'hidden';
        else if (e.tagName === 'BUTTON') { e.click(); what = 'click'; }
        else if (e.type === 'checkbox' || e.type === 'radio') { e.click(); await W(250); e.click(); what = 'toggle x2'; }
        else if (e.tagName === 'SELECT') { const i = e.selectedIndex, j = e.options.length > 1 ? (i + 1) % e.options.length : i;
          e.selectedIndex = j; fire(e, 'input', 'change'); await W(250); e.selectedIndex = i; fire(e, 'input', 'change'); what = 'select ' + e.options.length; }
        else if (e.type === 'range' || e.type === 'number') { const v = e.value; e.value = e.type === 'range' ? e.min || 0 : (+v || 0) + 1;
          fire(e, 'input', 'change'); await W(200); e.value = v; fire(e, 'input', 'change'); what = e.type + ' =' + v; }
        else { fire(e, 'input', 'change'); what = 'text =' + String(e.value).slice(0, 40); }
      } catch (x) { H.err.push(e.id + ' threw ' + x.message); }
      await W(opt.wait || 350);
      out[e.id] = [tag + ' ' + what, ...since(n0, e0)];
    }
    return out;
  };

  // every control WITHOUT an id (generated rows, menus, column headers), keyed by what it says
  const label = e => (e.tagName + (e.type ? ':' + e.type : '') + ' ' + (e.dataset.dock || e.dataset.sort || e.dataset.k || e.dataset.i || '') + ' ' + (e.name || '') + ' ' +
    (e.getAttribute('title') || e.getAttribute('aria-label') || '').slice(0, 30) + ' ' + ((e.closest('label') || e).textContent || '').replace(/[^\w ]/g, '').trim().slice(0, 24)).replace(/\s+/g, ' ');
  const runNoId = async (root, max = 60) => {
    const R = q(root); if (!R) return {MISSING: root};
    open(R); await W(300);
    const els = [...R.querySelectorAll('button:not([id]), input:not([id]), select:not([id]), a[href="#"], th[data-sort]')].slice(0, max), out = {};
    for (const e of els) { const k = label(e), n0 = H.log.length, e0 = H.err.length; let what = '';
      if (!document.contains(e)) { (out[k] = out[k] || []).push('(gone)'); continue; }
      try { if (e.disabled) what = 'disabled'; else if (!(e.offsetWidth || e.offsetHeight)) what = 'hidden';
        else if (e.tagName === 'SELECT') { const i = e.selectedIndex; e.selectedIndex = (i + 1) % e.options.length; fire(e, 'change'); await W(250); e.selectedIndex = i; fire(e, 'change'); what = 'select'; }
        else if (e.type === 'range' || e.type === 'number' || e.type === 'text') { fire(e, 'input', 'change'); what = 'input =' + e.value; }
        else if (e.type === 'checkbox') { e.click(); await W(250); e.click(); what = 'toggle x2'; }
        else { e.click(); what = 'click'; } } catch (x) { H.err.push(k + ' threw ' + x.message); }
      await W(350); (out[k] = out[k] || []).push(what, ...since(n0, e0)); }
    return out;
  };

  const TABS = ['mon', 'start', 'pre', 'logs'];
  const pickNight = async () => {   // the recorded night with the most labels: the one the ground truth steps need
    const s = q('#r_src'), o = [...s.options].filter(o => /night/i.test(o.textContent) && !/preview|running|demo/i.test(o.textContent));
    if (!o.length) return '(no recorded night in the list)';
    s.value = o[0].value; fire(s, 'change'); await W(3000); return o[0].textContent.trim().slice(0, 60);
  };
  const rows = () => [...document.querySelectorAll('#r_list tr[data-i]')];
  const pickRow = async re => { const r = rows().find(t => re.test(t.textContent)); if (!r) return false; r.click(); await W(1500); return true; };

  // ---- part 1: controls with an id, the ground truth panel, the keys
  const part1 = async (res, post) => {
    res.ids = [...document.querySelectorAll('[id]')].map(e => e.id).sort();   // what the scripts can address
    res.header = await runIds('header'); await post();
    for (const id of TABS) { await tab(id);
      if (id === 'logs') { const au = q('#logAuto'); if (au && au.checked) { au.click(); await W(300); } }   // no refresh on a timer while the controls are operated
      res[id] = await runIds('#tab-' + id); await post(); }
    await tab('replay'); res.night = await pickNight();
    res.replay = await runIds('#tab-replay', {skip: /^(gt_|r_src$)/}); await post();
    res.pickLabel = await pickRow(/G\d+ ?meteor/); res.gt_label = await runIds('#gt_bar', {skip: /^gt_(export|del)$/}); await post();
    res.pickTrack = await pickRow(/noise\s*not reviewed/); res.gt_track = await runIds('#gt_bar', {skip: /^gt_(export|del)$/}); await post();
    res.pickLabel2 = await pickRow(/G\d+ ?meteor/); res.gt_del = await runIds('#gt_bar', {only: /^gt_del$/});
    res.keys = {};
    for (const k of [' ', ' ', 'ArrowRight', 'ArrowLeft', 'n', 'p', 'l', 'h', 'h', 'd', 'a', 'Escape', 'q', '1', '[', ']', 's', 'Escape', 'e', 'Escape', 'k', 'Escape']) {
      const n0 = H.log.length, e0 = H.err.length; keydown(k); await W(700);
      (res.keys[k] = res.keys[k] || []).push(...since(n0, e0)); }
    await post();
  };

  // ---- part 2: controls without an id, timeline and image, previous / next meteor, date picker
  const part2 = async (res, post) => {
    res.noid_header = await runNoId('header');
    for (const id of TABS) { await tab(id); await W(1500); res['noid_' + id] = await runNoId('#tab-' + id, 90); await post(); }
    await tab('replay'); await W(2500);
    res.noid_replay = await runNoId('#tab-replay', 120); await post();
    const ev = (el, t, fx, fy, extra = {}) => { const r = el.getBoundingClientRect();
      el.dispatchEvent(new (t === 'wheel' ? WheelEvent : MouseEvent)(t, Object.assign({clientX: r.left + r.width * fx, clientY: r.top + r.height * fy, bubbles: true, cancelable: true}, extra))); };
    const tl = q('#r_tl'), im = q('#r_img'); res.canvas = {};
    // the state of the viewer: a global of the page before it was made of modules, given by app/main.js since
    const RS = () => typeof R !== 'undefined' ? R : (window.__meteorlink || {}).R;
    const view = () => !RS() ? [] : ['span=' + Math.round(RS().v1 - RS().v0), 'g=' + RS().g];
    const step = async (name, f) => { const n0 = H.log.length, e0 = H.err.length; f(); await W(900);
      res.canvas[name] = [...since(n0, e0), 'sel=' + document.querySelectorAll('#r_list tr.selrow').length, ...view()]; };
    await step('tl dblclick', () => ev(tl, 'dblclick', .5, .5));
    await step('tl click 30%', () => { ev(tl, 'mousedown', .3, .2); ev(tl, 'mouseup', .3, .2); ev(tl, 'click', .3, .2); });
    await step('tl wheel in', () => ev(tl, 'wheel', .3, .5, {deltaY: -100}));
    await step('tl wheel out', () => ev(tl, 'wheel', .3, .5, {deltaY: 100}));
    await step('tl dblclick 2', () => ev(tl, 'dblclick', .5, .5));
    await step('row 0 click', () => q('#r_list tr[data-i="0"]').click());
    await step('img click centre', () => { ev(im, 'mousedown', .5, .5); ev(im, 'mouseup', .5, .5); ev(im, 'click', .5, .5); });
    await step('escape', () => keydown('Escape'));
    await step('arrow up (zoom)', () => keydown('ArrowUp', {shiftKey: true}));
    await step('shift right', () => keydown('ArrowRight', {shiftKey: true}));
    await post();
    // previous / next meteor, with and without the false positives of the timeline
    const hide = q('#r_hidefp');
    if (hide) { res.meteor_nav = {};
      for (const on of [false, true]) { if (hide.checked !== on) { hide.click(); await W(600); }
        const seq = []; for (const k of ['n', 'n', 'n', 'n', 'p', 'p']) { keydown(k); await W(700); seq.push(k + ':' + (view()[1] || '?')); }
        res.meteor_nav['hide false positives ' + on] = seq; }
      if (hide.checked) hide.click(); await post(); }
    // date and time picker of Start: open, pick a day, one hour later, done
    await tab('start'); await W(800);
    const f = q('#f_until'), b = f && f.closest('.dtwrap') && f.closest('.dtwrap').querySelector('.dtbtn');
    if (b) { const d = res.datepicker = {}; const before = f.value;
      f.value = '2030-01-15T22:30:00'; fire(f, 'input', 'change'); b.click(); await W(400);
      const pop = q('#dtPop'); d.open = !!pop && !pop.hidden;
      if (d.open) { d.month = (pop.querySelector('.dthead b') || {textContent: ''}).textContent;
        const day = pop.querySelector('[data-d="2030-1-20"], [data-d="2030-01-20"]'); if (day) day.click(); await W(200); d.afterDay = f.value;
        const up = pop.querySelector('.dtt[data-i="3"] [data-s="1"]'); if (up) up.click(); await W(200); d.afterHour = f.value;
        const nav = pop.querySelector('[data-nav="1"]'); if (nav) nav.click(); await W(200); d.nextMonth = (pop.querySelector('.dthead b') || {textContent: ''}).textContent;
        const done = pop.querySelector('[data-act="done"]'); if (done) done.click(); await W(200); d.closed = pop.hidden; }
      f.value = before; fire(f, 'input', 'change'); await post(); }
  };

  // ---- part 3: a night started through its confirmation box and stopped, in the three modes
  const part3 = async (res, post) => {
    const log = n => H.log.slice(n).filter(x => !/^GET \/api\/(gt|replay|preview|clock|machine)/.test(x));
    const modal = () => !q('#askModal').hidden;
    const set = (id, v) => { const e = typeof id === 'string' ? q(id) : id; if (e.type === 'checkbox') { if (e.checked !== v) e.click(); } else { e.value = v; fire(e, 'input', 'change'); } };
    for (const mode of ['emu', 'demo', 'real']) { const r = res['start_' + mode] = {};
      await fetch('/api/_demo/scenario?name=finished'); await W(1500);
      await tab('start'); await W(2500);
      const cam = [...q('#f_cam').options].map(o => o.value).find(v => mode === 'emu' ? /:emulator$/.test(v) : mode === 'demo' ? /^demo:/.test(v) : /^basler:\d/.test(v));
      if (cam) set('#f_cam', cam); await W(1200);
      if (mode === 'emu') { const g = q('#f_set [data-set="gain"]'), e = q('#f_set [data-set="exposure_us"]'); if (g) set(g, '12'); if (e) set(e, '30000'); await W(800); }
      r.startLabel = q('#startBtn').textContent.trim(); const fd = typeof formData === 'function' ? formData : (window.__meteorlink || {}).formData;   // a global before the modules
      r.form = fd ? fd(q('#startForm')) : '(formData is not reachable)';
      r.visible = [...document.querySelectorAll('#startForm input, #startForm select')].filter(e => e.offsetWidth).map(e => e.name || e.id).sort();
      const n = H.log.length; q('#startBtn').click();
      for (let i = 0; i < 20 && !modal(); i++) await W(500);
      r.ask = modal(); r.title = q('#askTitle').textContent; r.yes = q('#askYes').textContent.trim();
      r.banner = (q('#askBody .srcbar') || {textContent: ''}).textContent.replace(/[^\w ·]/g, '').trim();
      r.rows = [...document.querySelectorAll('#askBody table:last-of-type tr')].map(t => t.textContent.replace(/\(in [^)]*\)/, '').replace(/\s+/g, ' ').slice(0, 140));
      if (modal()) q('#askYes').click(); await W(5000);
      r.log = log(n); r.tab = q('nav button.active').dataset.tab; r.phase = q('#phase').textContent.trim();
      r.stopShown = !!q('#stopBtn').offsetWidth; r.stopLabel = q('#stopBtn').textContent.trim();
      const n2 = H.log.length; q('#stopBtn').click(); for (let i = 0; i < 10 && !modal(); i++) await W(400);
      r.stopAsk = modal() && q('#askTitle').textContent; if (modal()) q('#askYes').click(); await W(6000);
      r.stopLog = log(n2); r.phase2 = q('#phase').textContent.trim(); await post(); }
    await fetch('/api/_demo/scenario?name=finished');
  };

  window.__bench = async (name, parts = [1, 2, 3]) => {
    const res = {page: location.origin, started: new Date().toISOString()};
    const post = () => fetch(COLLECTOR + name, {method: 'POST', body: JSON.stringify(res)}).catch(() => {});
    try { for (const p of parts) { res.part = p; await [part1, part2, part3][p - 1](res, post); } }
    catch (x) { res.FATAL = String(x && x.stack || x); }
    res.errors = H.err; res.DONE = true; delete res.part; await post();
    return res.FATAL || ('done: ' + H.err.length + ' error(s)');
  };
  return 'bench installed: __bench(name)';
})()
