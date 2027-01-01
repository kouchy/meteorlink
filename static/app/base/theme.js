// Colours of everything a script draws or writes (canvases, generated HTML): read from the theme (ui/tokens.css) and
// read again when the theme changes. GTC: class of a label -> colour; FKC: type of an FMDT track -> colour.
export const tok = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
export const GTC = {}, FKC = {}, PAL = {}, RCATS = [];
// sizes drawn in a canvas follow the "Interface size" setting like the rest of the page: US(10) = 10 px at 100 %
export const US = n => n * (parseFloat(tok('--ui-scale')) || 1);
export function palLoad() {
  Object.assign(GTC, {'meteor': tok('--c-meteor'), 'false positive': tok('--c-false'), 'plane': tok('--c-plane'), 'satellite': tok('--c-satellite'),
    'other': tok('--c-other'), 'star': tok('--c-star')});
  Object.assign(FKC, {meteor: tok('--c-fmdt-meteor'), star: GTC.star, noise: tok('--c-noise')});
  Object.assign(PAL, {missed: tok('--c-missed'), expected: tok('--c-expected'), expectedDim: tok('--c-expected-dim'), select: tok('--c-select'),
    aim: tok('--c-aim'), bandA: tok('--tl-band-a'), bandB: tok('--tl-band-b'), sep: tok('--tl-sep'), tlText: tok('--tl-text'), tlName: tok('--tl-name'),
    tlHole: tok('--tl-hole'), tlHoleBg: tok('--tl-hole-bg'), tlGone: tok('--tl-gone'),
    playhead: tok('--tl-playhead'), mark: tok('--accent'), markBad: tok('--warn'), live: tok('--tl-live'), onMark: tok('--tl-on-mark'), chAxis: tok('--ch-axis')});
  // categories of the list (filter checkboxes, counts): what the object really is when it is labelled, else what FMDT says
  RCATS.splice(0, RCATS.length, ['meteor', 'meteors', GTC.meteor, 'FMDT meteors labelled meteor (true positives)'],
    ['fp', 'false positives', GTC['false positive'], 'FMDT meteors labelled false positive'],
    ['unrev', 'not reviewed', FKC.meteor, 'FMDT meteors without a label yet'],
    ['missed', 'missed by FMDT', PAL.missed, 'meteors of the ground truth that FMDT did not detect'],
    ['plane', 'planes', GTC.plane, ''], ['satellite', 'satellites', GTC.satellite, ''],
    ['star', 'stars', FKC.star, 'FMDT star tracks, and the objects labelled star'], ['other', 'other', GTC.other, 'objects labelled other'],
    ['noise', 'noise', FKC.noise, 'FMDT noise tracks']);
}
// Night theme: red mode ON and 55 % brightness by default, stored per browser
export const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } };
