// Applies the theme and interface size stored in this browser before the page is drawn (no flash of the default
// theme). A plain script, not a module, so that it runs at once; the policy of the site forbids inline scripts.
// ui/settings.js does the rest (the controls, the changes).
try {
  const s = JSON.parse(localStorage.getItem('ui_settings') || '{}'), r = document.documentElement;
  if (s.theme === 'outdoor' || s.theme === 'indoor' || s.theme === 'light') r.dataset.theme = s.theme;
  else if (matchMedia('(prefers-color-scheme: light)').matches) r.dataset.theme = 'light';   // never chosen here: as the system
  if (+s.scale >= 0.8 && +s.scale <= 1.6) r.style.setProperty('--ui-scale', +s.scale);
} catch (e) {}
