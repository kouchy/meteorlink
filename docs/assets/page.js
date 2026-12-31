// What the theme does not do: the acronyms (includes/abbreviations.md) have a tooltip in the text only, not in a title, a
// table, a link or a term of the glossary, where the dotted lines would be noise.
(function () {
  const PLAIN = 'h1, h2, h3, h4, h5, h6, table, dt, summary, .tabbed-labels, .md-nav, .grid.cards > ul > li > p:first-child';

  function acronyms() {
    document.querySelectorAll('.md-content abbr[title]').forEach(a => { if (a.closest(PLAIN)) a.replaceWith(a.textContent); });
  }

  function init() { acronyms(); }
  if (window.document$ && window.document$.subscribe) window.document$.subscribe(init);   // instant navigation
  else if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
