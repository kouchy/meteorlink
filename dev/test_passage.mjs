// Tests of static/app/replay/passage.js, the rules of the passage chosen with two marks in the timeline of the Viewer.
// Run: node dev/test_passage.mjs
import {readFileSync} from 'node:fs';
import {drag, FRAMES_BYTES, HOLE_S, put, refusals, VIDEO_FRAMES, whole} from '../static/app/replay/passage.js';

let n = 0, bad = 0;
const check = (what, got, want) => { n++; const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) bad++; console.log(`  ${ok ? 'ok  ' : 'FAIL'}  ${what}${ok ? '' : '   ' + JSON.stringify(got)}`); };
const src = f => readFileSync(new URL('../' + f, import.meta.url), 'utf8');

const M0 = {a: null, b: null};
check('a start', put(M0, 'a', 50), {a: 50, b: null});
check('then an end', put({a: 50, b: null}, 'b', 80), {a: 50, b: 80});
check('the end on the same frame: a passage of one frame', put({a: 50, b: null}, 'b', 50), {a: 50, b: 50});
check('a start after the end: the end goes', put({a: 50, b: 80}, 'a', 90), {a: 90, b: null});
check('an end before the start: the start goes', put({a: 50, b: 80}, 'b', 10), {a: null, b: 10});
check('a start moved before: the end stays', put({a: 50, b: 80}, 'a', 5), {a: 5, b: 80});
check('the first frame is a mark as any other', [put(M0, 'b', 0), whole({a: 0, b: 0}), whole({a: 0, b: null})], [{a: null, b: 0}, true, false]);
check('a start dragged stops at the end', drag({a: 50, b: 80}, 'a', 200, 1000), {a: 80, b: 80});
check('an end dragged stops at the start', drag({a: 50, b: 80}, 'b', 3, 1000), {a: 50, b: 50});
check('dragged out of the night', [drag({a: 50, b: null}, 'a', -9, 1000), drag({a: 50, b: 80}, 'b', 5000, 1000)], [{a: 0, b: null}, {a: 50, b: 999}]);

const I = {w: 1920, h: 1200, fmt: 'Mono12p', fmt_shown: null}, no = {video: '', frames: ''};
check('nothing to say of a short passage', refusals(0, 50, [], false, I, true), no);
check('a short hole stops nothing', refusals(0, 50, [[20, 0.5, 0]], false, I, true), no);
check('a stop of the recording: no video, but the frames', refusals(0, 50, [[20, 1, 1]], false, I, true), {video: 'the recording stopped inside', frames: ''});
check('frames not kept: neither', refusals(0, 50, [], true, I, true), {video: 'some frames not kept', frames: 'some frames not kept'});
check('1500 frames are a video, 1501 are not', [refusals(0, 1499, [], false, {...I, w: 64}, true).video, refusals(0, 1500, [], false, {...I, w: 64}, true).video], ['', '1,500 frames at most']);
check('... nor is there a limit for who has none', refusals(0, 90000, [], false, {...I, w: 64}, false, null), no);
const most = Math.floor(FRAMES_BYTES / (1920 * 1200 * 1.5));
check('the weight of the ZIP', [refusals(0, most - 1, [], false, I, true).frames, refusals(0, most, [], false, I, true).frames], ['', 'more than 2 GB']);
check('... not said for a night kept in videos, nor where the limit is not that one', [refusals(0, most, [], false, {...I, fmt_shown: '8 bits (H.264)'}, true).frames, refusals(0, most, [], false, I, false).frames], ['', '']);

const py = (f, k) => eval((src(f).match(new RegExp(`^${k} = ([^#\\n]+)`, 'm')) || [])[1]);
check('the limits are those of the server', [HOLE_S, VIDEO_FRAMES, FRAMES_BYTES],
  [py('meteorlink/recording/replay.py', 'HOLE_S'), py('meteorlink/recording/video.py', 'MAX_FRAMES'), py('meteorlink/recording/review.py', 'EXTRACT_MAX_BYTES')]);

console.log(`\n${n} checks, ${bad} failed`);
process.exit(bad ? 1 : 0);
