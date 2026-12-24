// The detections of a night followed by the page. /api/replay/info is asked every few seconds while a night runs, and
// its list of tracks grows with the night: the page says which answer it holds (`since`, the `stamp` of that answer),
// and the machine then sends only the tracks that came or changed (`detected`, with their `uids`) and the uids of
// those that left (`gone`), marked `delta`. No import: node runs this file alone (dev/test_follow.py).

// The answer the page may name in `since`: the one it holds (info), when it has a stamp. Not when the source is
// opened (reset): everything is asked then.
export const rHeld = (info, reset) => !reset && info && info.stamp && info.uids ? info : null;

// held: the answer the request named, already merged ({detected, uids}); I: the delta answer made from it; now: the
// answer the page holds when I comes. Gives {detected, uids} to show: the tracks that did not change are the same
// objects (a track being selected stays selected), sorted as the machine sorts its whole list: by first frame, then
// by uid. null when another answer replaced the one named meanwhile: these changes were not made from it.
export function rMerge(held, I, now) {
  if (!held || now !== held) return null;
  const gone = new Set(I.gone || []), fresh = new Map((I.uids || []).map((u, i) => [u, I.detected[i]]));
  if (!gone.size && !fresh.size) return {detected: held.detected, uids: held.uids};   // nothing new: the same arrays
  const rows = [];
  held.uids.forEach((u, i) => {
    if (gone.has(u)) return;
    rows.push([fresh.has(u) ? fresh.get(u) : held.detected[i], u]);
    fresh.delete(u);
  });
  fresh.forEach((t, u) => rows.push([t, u]));
  rows.sort((a, b) => a[0].gbeg - b[0].gbeg || a[1] - b[1]);
  return {detected: rows.map(r => r[0]), uids: rows.map(r => r[1])};
}
