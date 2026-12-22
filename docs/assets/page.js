// Two things the theme does not do.
// 1. Acronyms (includes/abbreviations.md) have a tooltip in the text only: not in a title, a table, a link or a term
//    of the glossary, where the dotted lines would be noise.
// 2. A click on a Mermaid diagram shows it as large as the window, as the other figures. Its SVG is in a closed shadow
//    root: the element itself is moved to the dialog, then back.
(function () {
  const PLAIN = 'h1, h2, h3, h4, h5, h6, table, dt, summary, .tabbed-labels, .md-nav, .grid.cards > ul > li > p:first-child';

  function acronyms() {
    document.querySelectorAll('.md-content abbr[title]').forEach(a => { if (a.closest(PLAIN)) a.replaceWith(a.textContent); });
  }

  let shown = null;   // {box, fig, hole}: the dialog, the diagram in it, what keeps its place in the page

  function label(root) {
    root.querySelectorAll('div.mermaid:not([role])').forEach(f => {
      f.tabIndex = 0;
      f.setAttribute('role', 'button');
      f.setAttribute('aria-label', 'Diagram: show it larger');
    });
  }
  function fit() {   // the size the diagram was drawn at, then the scale that fills the window
    const {box, fig} = shown;
    fig.style.cssText = 'margin:0;width:200px';
    const ratio = fig.offsetHeight / 200;
    fig.style.width = '20000px';   // the SVG stops at its own width
    const h = fig.offsetHeight, w = Math.ceil(h / ratio);
    const k = Math.min(innerWidth * 0.94 / w, innerHeight * 0.9 / h);
    fig.style.cssText = `margin:0;width:${w}px;transform:scale(${k});transform-origin:0 0`;
    const frame = box.firstChild;
    frame.style.width = w * k + 'px';
    frame.style.height = h * k + 'px';
  }
  function open(fig) {
    if (shown) return;
    const box = document.createElement('dialog'), frame = document.createElement('div'), hole = document.createElement('div');
    box.className = 'ml-zoom';
    box.setAttribute('aria-label', 'Diagram, enlarged');
    hole.style.height = fig.offsetHeight + 'px';
    hole.style.margin = getComputedStyle(fig).margin;
    fig.replaceWith(hole);
    frame.append(fig);
    box.append(frame);
    document.body.append(box);
    shown = {box, fig, hole};
    box.addEventListener('close', close);
    box.showModal();
    fit();
  }
  function close() {
    if (!shown) return;
    const {box, fig, hole} = shown;
    shown = null;
    fig.style.cssText = '';
    hole.replaceWith(fig);
    box.remove();
    fig.focus({preventScroll: true});
  }

  document.addEventListener('click', e => {
    if (shown) return close();
    const fig = e.target.closest && e.target.closest('div.mermaid');
    if (fig) open(fig);
  });
  document.addEventListener('keydown', e => {
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('div.mermaid')) {
      e.preventDefault();
      if (shown) close(); else open(e.target);
    }
  });
  window.addEventListener('resize', () => { if (shown) fit(); });
  new MutationObserver(() => label(document)).observe(document.documentElement, {childList: true, subtree: true});   // drawn later

  function init() { if (shown) { shown.box.remove(); shown = null; } acronyms(); label(document); }
  if (window.document$ && window.document$.subscribe) window.document$.subscribe(init);   // instant navigation
  else if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
