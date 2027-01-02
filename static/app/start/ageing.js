// Start, 3 Keep: what becomes of the events later (Meteors only): their raw files replaced by videos once they are old, or the disk short
// of room (campaign/ageing.py asks the same again). Of every camera of this start whose Codec is Raw. Never ticked beforehand: a page
// opened again removes no raw file by itself; its numbers and its codec are kept in this browser.
import {$, DEF, esc} from '../base/core.js';
import {store} from '../base/theme.js';
import {updActions} from '../availability.js';
import {codecOffered, codecOn, codecPicked, drawCodec, notThis} from './codec.js';
import {camOf, pixOf} from './drivers.js';
import {keepMeteors, updMode} from './options.js';
import {TABS, readDom} from './tabs.js';

const A = () => (DEF || {}).ageing || {qualities: [], days: [1, 3650], free_gb: [1, 1e5]};
export const ageOn = () => keepMeteors() && $('#f_ageOn').checked;
const tabs = () => (TABS.list.length ? TABS.list.map((t, i) => i === TABS.cur ? readDom() : t) : [readDom()]).filter(t => t.camera && !codecOn(t));
// the pixels of the cameras that are concerned, those with the fewest bits first
const bits = p => +(/\d+/.exec(p) || [0])[0];
const pixels = () => tabs().map(t => pixOf(t.camera, t.settings || {})).filter(bits).sort((a, b) => bits(a) - bits(b));
const pix = () => pixels()[0] || '';
// why a codec cannot be chosen here: as for a night, and those whose videos are as large as the raw files
const not = (q, p) => notThis(q, p) || (A().qualities.includes(q) ? '' : 'as large as the raw files');
const ok = q => codecOffered(q) && !not(q, pix());
function quality() {   // the one chosen in this browser; where it cannot be, one that loses no more than it was asked
  const was = codecOffered(store('age:codec')) ? store('age:codec') : '';
  if (!was) return [A().quality, 'high', 'h265_8_high', 'ffv1_8'].find(ok) || A().quality || 'high';
  if (ok(was)) return was;
  const x = codecOffered(was), L = A().qualities.filter(q => ok(q) && codecOffered(q).lossless === x.lossless);
  return L.sort((a, b) => Math.abs(codecOffered(a).bits - x.bits) - Math.abs(codecOffered(b).bits - x.bits) || (codecOffered(b).codec === x.codec) - (codecOffered(a).codec === x.codec))[0] || was;
}
const text = sel => $(sel).value.trim();

export const ageUntick = () => { $('#f_ageOn').checked = false; };
export function ageWords() {   // the rule, in words
  const d = text('#f_ageDays'), g = text('#f_ageFree'), q = codecOffered(quality()) || {};
  return {when: [d && `once ${d} day${d === '1' ? '' : 's'} old`, g && `when the disk has less than ${g} GB free (the oldest first)`].filter(Boolean).join(', or '),
    codec: `${q.codec}, ${q.bits} bits, ${q.lossless ? 'lossless' : 'high quality'}`,
    loss: [!pixels().length && 'the pixel format of this camera is not known here: bits may be lost', Math.max(0, ...pixels().map(bits)) > q.bits && `only the ${q.bits} high bits of each pixel stay`, !q.lossless && 'a pixel may be a few gray levels away'].filter(Boolean).join(', and '),
    who: tabs().map(t => (camOf(t.camera) || {}).name || t.camera), some: tabs().length < TABS.list.length};
}
export function ageIssue() {   // why this start cannot be asked so ('' when it can, or when nothing is asked)
  if (!ageOn()) return '';
  const d = text('#f_ageDays'), g = text('#f_ageFree'), R = A(), out = (v, [lo, hi]) => v !== '' && !(Number(v) >= lo && Number(v) <= hi);
  if (!d && !g) return 'Old events: give an age, a free space, or both (3 Keep)';
  if (out(d, R.days)) return `Old events, age: ${R.days[0]} to ${R.days[1]} days`;
  if (out(g, R.free_gb)) return `Old events, free space: ${R.free_gb[0]} to ${R.free_gb[1]} GB`;
  const least = Number(text('#f_minfree') || 20);
  if (g && Number(g) <= least + Math.max(1, least / 10)) return `Old events, free space: well above the ${least} GB under which the camera stops writing (2 Destination)`;
  if (((DEF || {}).codec || {}).why) return 'Old events: ' + DEF.codec.why;
  if (!tabs().length) return 'Old events: every camera of this start writes videos already (Codec): untick it';
  return ok(quality()) ? '' : 'Old events: no codec of this machine fits these cameras';
}
// what is sent for the camera of a tab: nothing when its events are videos from the start
export const ageFields = t => !ageOn() || codecOn(t) ? {} : {age_days: text('#f_ageDays'), age_free_gb: text('#f_ageFree'), age_codec: quality()};
export function updAge() {
  $('#f_ageBox').hidden = !keepMeteors();
  const on = ageOn(); $('#f_ageRow').hidden = !on;
  if (!on) { $('#f_ageNote').textContent = ''; return; }
  const q = quality(), why = ageIssue(), w = ageWords(), all = TABS.list.length, L = tabs().length;
  drawCodec(q, pix(), ((DEF || {}).codec || {}).why, 'f_age', not);
  $('#f_ageNote').innerHTML = (why ? `<span class="lvl error">${esc(why)}</span><br>` : '') +
    (w.when ? `<span class="lvl warn">${esc(w.when[0].toUpperCase() + w.when.slice(1))}, the raw file of each event of these nights is REMOVED</span>, its video in its place (${esc(w.codec)}), compared with it image by image before. ${w.loss ? `<b>${esc(w.loss[0].toUpperCase() + w.loss.slice(1))}.</b> ` : 'Every bit of the camera stays. '}` : '') +
    'It is done between the nights, never while a camera records; Monitor says how far it is, and pauses it. Nights already recorded are not concerned.' +
    (L && L < all ? ' The cameras whose Codec is not Raw write videos already: nothing changes for them.' : '');
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#f_ageOn').checked = false;   // (a browser may give a page loaded again the value it had)
  $('#f_ageOn').addEventListener('change', () => { updMode(); updActions(); });
  for (const [sel, k, def] of [['#f_ageDays', 'age:days', '30'], ['#f_ageFree', 'age:free_gb', '']]) {
    $(sel).value = store(k) ?? def;
    $(sel).addEventListener('input', () => { store(k, text(sel)); updAge(); updActions(); });
  }
  for (const [s, what] of [['Name', 'name'], ['Bits', 'bits'], ['Loss', 'loss']]) $('#f_age' + s).addEventListener('change', () => {
    const was = codecOffered(quality()) || {}, name = $('#f_ageName').value;   // (never from lossless to less by the choice of another list)
    const keep = what !== 'loss' && was.lossless && A().qualities.some(k => ok(k) && codecOffered(k).codec === name && codecOffered(k).lossless);
    const q = codecPicked(what, quality(), pix(), 'f_age', (k, p) => not(k, p) || (keep && !codecOffered(k).lossless ? 'not lossless' : ''));
    if (q !== 'raw') store('age:codec', q);
    updAge(); updActions();
  });
}
