// What the modules of base/ and replay/ ask of the modules above them, which they must not import.
// main.js gives each of these functions before anything runs. On a page that only shows a recorded night, without
// the modules that drive a campaign, they are not given and do nothing.
export const up = {
  updActions() {},        // availability.js: every button that cannot work now is disabled and says why
  roleDenied() {},        // roles.js: an observer was refused, say it once
  setClose() {},          // roles.js: close the settings bubble
  mixPlayB() {},          // sounds.js: play a sound of the mixer of this browser
  mixAckErrors() {},      // sounds.js: the error sounds of the server were heard
  previewInfo() {},       // preview.js: the source is the camera preview, show its state
  fetchPreview() {},      // preview.js: fetch and draw the latest frame of the camera preview
  demoPanel() {},         // preview.js: the panel of the demo videos (FMDT analysis)
  markDemoUse() {},       // start/kind.js: the demo was used by this browser
  demoParams() {},        // start/presets.js: FMDT values of the demo set, or nothing when not loaded yet
  fpValues() {},          // start/presets.js: FMDT values of a set, as the server takes them
  imageOver() {},         // a page draws its own marks over the image (ctx, canvas in camera pixels): Catalog, the crop of a thumbnail
  timelineOver() {},      // ... and over the timeline (ctx, X: frame -> x, height): Catalog, the frames of a thumbnail
  srcChanged() {},       // proposal.js: another source is shown in the Replay (its proposal of labels goes away)
  gtApi() { return null; },     // a page keeps the ground truth itself (path, body) -> Promise of the server's answer; null: the server. Catalog: the visitor's own labels
  gtExport() { return false; }, // ... and downloads it itself (true: done). Catalog: the visitor's own labels
  headers() { return {}; },     // headers of every request of api() (Catalog: the role the page says, with --dev-roles)
  infoQuery() { return ''; },   // more of the query of /api/replay/info ('&k=v'). Catalog: the tracks of a run instead of the night's
};
