// The passage chosen with two marks in the timeline (marks.js draws them): the rules, with nothing of the page.
// M: {a, b}, the first and the last frame, both in the passage; null for a mark that is not set.

export const HOLE_S = 1;             // a video goes through no hole as long as that (recording/replay.py, HOLE_S)
export const VIDEO_FRAMES = 1500;    // ... and has no more frames (recording/video.py, MAX_FRAMES)
export const FRAMES_BYTES = 2e9;     // the frames of one ZIP (recording/review.py, EXTRACT_MAX_BYTES)
const PIXEL_BYTES = {Mono8: 1, Mono10p: 1.25, Mono12p: 1.5};   // (the others: 2)

// The mark `which` put at frame g. The other one goes when it would be on the wrong side: a new passage is begun.
export function put(M, which, g) {
  const o = which === 'a' ? 'b' : 'a', n = {...M, [which]: g};
  if (n[o] != null && n.a > n.b) n[o] = null;
  return n;
}
// The mark `which` dragged to frame g: it stops at the other one.
export function drag(M, which, g, total) {
  g = Math.max(0, Math.min(total - 1, g));
  if (which === 'a' && M.b != null) g = Math.min(g, M.b);
  if (which === 'b' && M.a != null) g = Math.max(g, M.a);
  return {...M, [which]: g};
}
export const whole = M => M.a != null && M.b != null;

// What cannot be taken of the passage [a, b], in words: {video, frames}, '' for what can. holes: those after frame a, up
// to b ([g, seconds]); gone: some of its frames were not kept; I: the night (w, h, fmt, fmt_shown), its ZIP limited (zip);
// most: frames of one video at most, null for no limit.
export function refusals(a, b, holes, gone, I, zip, most = VIDEO_FRAMES) {
  if (gone) return {video: 'some frames not kept', frames: 'some frames not kept'};
  const n = b - a + 1, cut = holes.some(h => h[1] >= HOLE_S);
  return {video: cut ? 'the recording stopped inside' : most && n > most ? `${most.toLocaleString('en')} frames at most` : '',
    // (a night kept in videos: the size of its frames is not known here, the window says it)
    frames: zip && !I.fmt_shown && n * I.w * I.h * (PIXEL_BYTES[I.fmt] || 2) > FRAMES_BYTES ? 'more than 2 GB' : ''};
}
