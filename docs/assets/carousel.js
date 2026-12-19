// The screenshots of the home page: one slide at a time, arrows, dots, keyboard, a swipe on a phone; it moves on by
// itself every few seconds, and stops when the pointer is over it, when it has the focus, when the visitor chose
// it (a click on an arrow or a dot), or when the system asks for less motion.
(function () {
  const PERIOD_MS = 6000;

  function setup(root) {
    if (root.dataset.ready) return;
    root.dataset.ready = '1';
    const track = root.querySelector('.ml-slides'), slides = [...root.querySelectorAll('.ml-slide')];
    const dots = root.querySelector('.ml-dots'), live = root.querySelector('.ml-live');
    let cur = 0, timer = null, held = false, chosen = false;
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    slides.forEach((s, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('aria-label', 'Screenshot ' + (i + 1) + ' of ' + slides.length + ': ' + (s.dataset.title || ''));
      b.onclick = () => { chosen = true; go(i); };
      dots.appendChild(b);
    });

    function go(i, auto) {
      cur = (i + slides.length) % slides.length;
      track.style.transform = 'translateX(' + (-100 * cur) + '%)';
      slides.forEach((s, k) => { s.setAttribute('aria-hidden', k === cur ? 'false' : 'true'); s.inert = k !== cur; });
      [...dots.children].forEach((d, k) => d.setAttribute('aria-current', k === cur ? 'true' : 'false'));
      if (!auto && live) live.textContent = (slides[cur].dataset.title || '') + ' (' + (cur + 1) + ' of ' + slides.length + ')';
    }
    function tick() {
      if (!root.isConnected) return clearInterval(timer);   // the page was left (instant navigation)
      if (!held && !chosen && !document.hidden) go(cur + 1, true);
    }

    root.querySelector('.ml-prev').onclick = () => { chosen = true; go(cur - 1); };
    root.querySelector('.ml-next').onclick = () => { chosen = true; go(cur + 1); };
    root.addEventListener('keydown', e => {
      if (e.key === 'ArrowLeft') { chosen = true; go(cur - 1); e.preventDefault(); }
      if (e.key === 'ArrowRight') { chosen = true; go(cur + 1); e.preventDefault(); }
    });
    root.addEventListener('mouseenter', () => { held = true; });
    root.addEventListener('mouseleave', () => { held = false; });
    root.addEventListener('focusin', () => { held = true; });
    root.addEventListener('focusout', () => { held = false; });
    let x0 = null;
    root.addEventListener('touchstart', e => { x0 = e.touches[0].clientX; }, {passive: true});
    root.addEventListener('touchend', e => {
      if (x0 === null) return;
      const dx = e.changedTouches[0].clientX - x0; x0 = null;
      if (Math.abs(dx) > 40) { chosen = true; go(cur + (dx < 0 ? 1 : -1)); }
    });

    go(0, true);
    if (!still) timer = setInterval(tick, PERIOD_MS);
    root._stop = () => clearInterval(timer);
  }

  function init() { document.querySelectorAll('.ml-carousel').forEach(setup); }
  // with instant navigation the page is replaced without a reload: document$ says when
  if (window.document$ && window.document$.subscribe) window.document$.subscribe(init);
  else if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
