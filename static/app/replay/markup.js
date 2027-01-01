// The markup of the viewer of a recorded night (the Viewer tab of MeteorLink Campaign, the viewer of MeteorLink
// Catalog): one copy for both pages. mountReplay() puts it in place of an element, before the init() of the replay
// modules run (they look their elements up by id). What only a page has goes in its slots: an element of that page
// with the id of a slot (r_right: the camera settings) takes the place of the empty one.

const HTML = `
  <div class="row" id="r_srcRow" style="align-items:center">
    <span id="r_srcLab">Source</span><select id="r_src" hidden></select>
    <div id="r_srcWrap">
      <button type="button" id="r_srcBtn" aria-haspopup="listbox" aria-expanded="false" aria-labelledby="r_srcLab r_srcBtn" title="Choose what the Viewer shows"><span class="srct">—</span><span class="srcs"></span><ui-icon name="chevron-down"></ui-icon></button>
      <div id="r_srcPop" class="pop" role="listbox" aria-label="Source" hidden></div>
    </div>
    <button class="btn" id="r_refresh" title="Reload the list of sources">↻</button>
    <button class="btn" type="button" id="r_keysBtn" title="Keyboard and mouse shortcuts of this tab (key: ?)" aria-label="Shortcuts"><ui-icon name="keyboard"></ui-icon></button>
  </div>
  <div id="r_lsGrip" title="Drag: the width of the image (two taps: the usual width)"></div>
  <div id="r_view">
  <div id="gt_dockL" class="gt-dock" style="display:none"><div class="hsplit" title="Drag: share of the height between the two panels (double-click: half each)"></div></div>
  <div class="vsplit" id="r_splitL" style="display:none" title="Drag: width of the panels at the left (double-click: default width)"></div>
  <div id="r_pvBox">
  <div class="tb pvhead">
    <b class="pvtitle">Preview</b><button class="btn foldbtn" type="button" data-fold="pv" aria-expanded="true" title="Fold the preview to one line, or unfold it (or click the title)" aria-label="Fold or unfold the preview"><ui-icon name="chevron-up"></ui-icon></button>
    <span class="setw">
      <button class="btn" type="button" id="r_imgSetBtn" title="How the image is shown: resolution, gain, curve, levels (display only, the data are not changed)">Image ▾</button>
      <div id="r_imgPop" class="pop" hidden style="right:auto; left:0; min-width:17rem">
        <div class="setgrp">
          <span class="t">Image display <span class="muted" style="text-transform:none; letter-spacing:0; font-weight:400">· the data are not changed</span></span>
          <div class="setrow" data-adv title="Resolution sent to this page: 1 = every pixel, 2 = half (faster)"><span class="l">Resolution 1/</span><select id="r_scale"><option>1</option><option selected>2</option><option>4</option></select></div>
          <div class="setrow" title="Digital gain, for display only"><span class="l">Gain</span><select id="r_gain"><option value="0">×1</option><option value="1">×2</option><option value="2">×4</option><option value="3">×8</option><option value="4">×16</option></select></div>
          <div class="setrow" data-adv title="Display curve"><span class="l">Curve</span><select id="r_stretch"><option>linear</option><option>sqrt</option><option>log</option></select></div>
          <label class="cb setrow" title="Levels adjusted to each image"><span class="l">Auto levels</span><input type="checkbox" id="r_auto" checked></label>
          <div class="setrow" data-adv="only" title="How the server sends the image. none: a PNG. deflate: a compact form this page unpacks, the same image, about 1.5 times fewer bytes on the network (faster on Wi-Fi). zstd: the same compact form, 10 to 25 % smaller again, and quicker to make on the machine, decoded by this page in JavaScript (js) or WebAssembly (wasm, faster); the size and time of each image are shown under it"><span class="l">Transfer compress</span><select id="r_pack"><option value="">none</option><option value="deflate">deflate</option><option value="zstd">zstd (js)</option><option value="zstd-wasm">zstd (wasm)</option></select></div>
        </div>
      </div>
    </span>
    <span class="setw" id="r_camW" style="display:none">
      <button class="btn" type="button" id="r_camBtn" title="The camera shown and set (the same as Camera in the Camera settings): the list says which ones are previewed or record a night now. Several cameras can be previewed at once: choose one, Start preview, then another">Camera ▾</button>
      <div id="r_camPop" class="pop" hidden style="right:auto; left:0; min-width:19rem">
        <div class="setgrp"><span class="t">Cameras</span><div id="r_camList" class="camlist"></div></div>
      </div>
    </span>
    <span class="tbg rnav" id="r_ovrow" title="What is drawn over the image. Key h hides everything while you look at the object, h again shows it back.">
      <span class="sep"></span>
      <span class="setw rnav">
        <button class="btn" type="button" id="r_drawBtn" title="What is drawn over the image: FMDT tracks, labels, names, other objects, style, opacity (global and by type)">Draw ▾</button>
        <div id="r_drawPop" class="pop movable" hidden style="right:auto; left:0">
          <div class="pophead" id="r_drawHead" title="Drag to move this panel anywhere; its bottom-right corner resizes it">
            <span class="gt-grip">⠿</span><b>Drawn over the image</b>
            <button class="btn" type="button" id="r_drawReset" data-adv="only" title="Back under the Draw button, at its normal size">⟲</button>
          </div>
          <div class="setgrp">
            <span class="t">Shown</span>
            <div class="chkgrid">
              <label class="cb" title="What was detected during the night (FMDT; for a recording of RMS, its meteors)"><input type="checkbox" id="r_tracks" checked> <span id="r_tracksName">FMDT tracks</span></label>
              <label class="cb" title="Your ground truth labels"><input type="checkbox" id="r_ovgt" checked> Ground truth</label>
              <label class="cb" data-adv title="Names next to the objects"><input type="checkbox" id="r_ovtxt" checked> Names</label>
              <label class="cb" data-adv title="Also the other tracks of FMDT: stars, noise (planes, satellites... are among them until labelled) — timeline lane and image"><input type="checkbox" id="r_stars"> Stars &amp; noise</label>
              <label class="cb" data-adv style="grid-column: 1 / -1" title="Timeline only: the detections and labels of class “false positive” are not drawn, to see the real objects better, and ⏮ ⏭ (p, n) skip them. The one selected stays visible; the image and the list of objects still show them all"><input type="checkbox" id="r_hidefp"> Hide false positives <span class="muted">(timeline)</span></label>
            </div>
          </div>
          <div class="setgrp" id="r_ovStyleG">
            <span class="t" data-adv="only">Style</span>
            <div class="setrow" data-adv title="Line on the object, or a box around it that does not cover it"><span class="l">Marker</span><select id="r_ovstyle"><option value="line">line</option><option value="box">box</option></select></div>
            <div class="setrow" data-adv title="Size of the names written next to the objects, in pixels of the screen: the same whatever the resolution of the image (16 by default)"><span class="l">Text size</span>
              <input type="range" id="r_ovtxtsz" min="8" max="40" step="1" value="16"><span id="r_ovtxtszV" class="v"></span></div>
            <div class="setrow" data-adv title="How visible the drawings are: lower it to see the object through them (5 % at least: a type is hidden with its own slider, at 0 %). Moving it sets every type of object to this value"><span class="l">Global opacity</span>
              <input type="range" id="r_ovalpha" min="0" max="100" step="5" value="45"><span id="r_ovalphaV" class="v"></span></div>
          </div>
          <div class="setgrp">
            <span class="t">Going to an object</span>
            <div class="setrow" title="How many frames before its first one the Viewer lands when it goes to an object: ⏮ ⏭ (p, n), a click in the list or on the timeline (5 by default). 0: on its first frame. With an object selected, the Viewer moves to the new place when the slider is let go"><span class="l">Frames before it</span>
              <input type="range" id="r_before" min="0" max="50" step="1" value="5"><span id="r_beforeV" class="v"></span></div>
          </div>
          <div class="setgrp" id="r_ovTypes" data-adv="state">
            <span class="t">Opacity by type of object <span class="muted" style="text-transform:none; letter-spacing:0; font-weight:400">· 0 % hides a type</span></span>
            <div id="r_ovRows"></div>
            <button class="btn" type="button" id="r_ovSame" title="Every type back to the value of the global opacity slider" style="align-self:flex-start; height:var(--ctl-h-sm); font-size:var(--fs-sm)">All at the global level</button>
          </div>
        </div>
      </span>
      <button class="btn rnav" type="button" id="r_ovhide" title="Hide / show every drawing (key h)">Hide<span class="keyhint"> (h)</span></button>
    </span>
    <span class="seg" id="r_lsCols" role="group" aria-label="Columns"><button type="button" data-cols="2" aria-pressed="true" aria-label="Two columns" title="The image beside the rest"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M12 4v16"/></svg></button><button type="button" data-cols="1" aria-pressed="false" aria-label="One column" title="One column, as when the phone is upright"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/></svg></button></span>
    <div id="r_srcbar" class="srcbar">Source: —</div>
  </div>
  <div id="r_load" class="loadbar" style="display:none"><div class="track"><i></i></div><span></span></div>
  <div id="r_imgBox" style="position:relative; overflow:hidden; display:flex; align-items:center; justify-content:center; background:#000; border:1px solid var(--line); border-radius:4px">
    <canvas id="r_img" style="display:block; max-width:100%; max-height:100%; width:auto; height:auto; background:#000"></canvas>
    <div id="r_fsBar" class="transport tb" hidden></div>
    <span id="r_fsBtns" style="position:absolute; right:.4rem; bottom:.4rem; display:flex; gap:4px; z-index:3">
      <button class="btn" type="button" id="r_fsBarBtn" hidden style="padding:1px 8px; opacity:.75"></button>
      <button class="btn" type="button" id="r_imgFs" title="The image in full screen, with the playback and display tools on one line at the bottom (Esc or this button to come back; the keys still work: space, ← →, n / p, h...)" style="padding:1px 8px; opacity:.75">⛶</button>
    </span>
  </div>
  <div id="r_transport">
  <div class="transport">
    <span class="tside">
      <span class="gt-grip" id="r_tpGrip" data-adv="only" title="Drag the playback bar above the image (at the right of the toolbar, compact) or back under it">⠿</span>
      <button class="btn" id="r_live" title="follow the newest frame of the running night (l)" style="display:none">● Live</button>
      <label id="r_periodL" data-adv style="display:none" title="How often a new image is shown. Live (a running night followed, a camera preview): the newest frame, that often. Playback of a night: one frame every that long, at the Speed chosen (the frames in between are skipped). native: as often as the camera made images (its frame rate), nothing faster exists; half native: one image out of two. The two choices are remembered apart: live starts at 1 s (faster = more CPU on the machine that records, one image made per refresh, and more network traffic), the playback at native. The number beside is what this page really shows, in images per second: when what is asked is not held it becomes a warning, and a slower refresh, a smaller Resolution or a Transfer compress (Image ▾) is the answer; a click on it tells where the time goes.">refresh<select id="r_period"><option value="native" title="every frame of the camera: use Image ▾ Resolution 1/2 or 1/4 and a Transfer compress, at 1/1 an image may take longer than that to come">native</option><option value="half" title="one frame of the camera out of two">half native</option><option value="0.04">1/25 s</option><option value="0.0625">1/16 s</option><option value="0.125">⅛ s</option><option value="0.25">¼ s</option><option value="0.5">½ s</option><option value="1" selected>1 s</option><option value="2">2 s</option><option value="5">5 s</option></select></label>
      <button type="button" id="r_fps" data-adv="only" class="btn rfps" aria-haspopup="true" aria-expanded="false" hidden></button>
      <div id="r_fpsPop" class="pop rfpspop" role="status" hidden></div>
    </span>
    <span class="tgrp" id="r_pvgrp" role="group" aria-label="Camera preview" style="display:none">
      <button class="btn" id="prevStart" data-op title="Opens this camera (settings of the Camera panel below) into RAM only; the previews of the other cameras go on">▶ Start preview</button>
      <button class="btn" id="prevStop" data-op title="Stops the preview of this camera">■ Stop preview</button>
      <button class="btn" id="prevStopAll" data-op title="Stops the preview of every camera" hidden>■ Stop all</button>
    </span>
    <span class="tgrp rnav" role="group" aria-label="Playback">
      <button class="btn rnav" id="r_prevm" title="previous meteor (p)">⏮</button>
      <button class="btn rnav" id="r_back" title="back one step (←): 1 frame at ×1, 2 at ×2, 10 at ×10 (Speed); 25 steps with Shift"><ui-icon name="chevron-left"></ui-icon></button>
      <button class="btn primary rnav" id="r_play" title="play / pause (space)">▶ Play</button>
      <button class="btn rnav" id="r_fwd" title="forward one step (→): 1 frame at ×1, 2 at ×2, 10 at ×10 (Speed); 25 steps with Shift"><ui-icon name="chevron-right"></ui-icon></button>
      <button class="btn rnav" id="r_nextm" title="next meteor (n)">⏭</button>
    </span>
    <span class="tside end">
      <span class="lvl warn" id="prevMsg"></span>
      <label id="r_pvMin" style="display:none" title="A preview stops by itself after this many minutes (0.5 to 30): the camera is never left open">Stops by itself after (min)<input id="p_min" type="number" value="10" min="0.5" max="30" size="4"></label>
      <label class="rnav" title="Playback speed">Speed<select id="r_speed"><option value="0.25">×0.25</option><option value="0.5">×0.5</option><option value="1" selected>×1</option><option value="2">×2</option><option value="10">×10</option></select></label>
    </span>
  </div>
  </div>
  </div>
  <div class="vsplit" id="r_splitR" style="display:none" title="Drag: width of the panels at the right (double-click: default width)"></div>
  <div id="gt_dockR" class="gt-dock" style="display:none"><div class="hsplit" title="Drag: share of the height between the two panels (double-click: half each)"></div></div>
  <div id="gt_dropHint"></div>
  </div>
  <div class="hsplit" id="r_splitH" title="Drag: height of the preview and of the panels beside it (double-click: default height)"></div>
  <div id="r_below">
  <div class="below" data-b="tb"><div id="tl_dockB">
  <div id="tl_bar">
  <div class="tl-head">
    <span class="gt-grip" title="Drag the timeline to the left or the right of the image, or under it, before or after another block; with two panels at the same side, drop it in the upper or the lower half to put it above or below the other.">⠿</span>
    <b>Timeline</b><span class="fold-sum" data-sum="tb"></span><button class="btn foldbtn" type="button" data-fold="tb" aria-expanded="true" title="Fold the timeline to one line, or unfold it (or click the title)" aria-label="Fold or unfold the timeline"><ui-icon name="chevron-up"></ui-icon></button>
    <button class="btn" type="button" data-adv="state" data-fold="tl" aria-pressed="false" title="A lower timeline: more room for the rest (again: as high as before)">↕ Low</button>
    <button class="btn" type="button" data-adv="only" id="tl_det" aria-pressed="true" title="Show or hide the details under the timeline: its legend, and the line that says which frame is shown (time, segment, frame, levels...)">Details</button>
    <button class="btn" type="button" data-adv="state" id="r_wheel" title="Zoom of the timeline with the mouse wheel: on / off (off: the wheel scrolls the page as usual; the ↑ ↓ keys still zoom, with Shift after a click on a row of the list)">Wheel zoom: on</button>
    <span class="tl-marks rnav" role="group" aria-label="Passage to download">
      <button class="btn" type="button" id="tl_ma" aria-pressed="false" title="Start of the passage to download: the frame shown (i)">⟦ Start</button>
      <button class="btn" type="button" id="tl_mb" aria-pressed="false" title="End of the passage to download: the frame shown (o). Video, frames and metadata are then of this passage">End ⟧</button>
      <button class="btn" type="button" id="tl_mx" hidden title="Remove the two marks" aria-label="Remove the two marks">✕</button>
      <span id="tl_passage" class="note mono" role="status"></span>
    </span>
    <span class="gt-docks" title="Where the timeline goes (stored in this browser)"><button class="btn" type="button" data-dock="left" title="left of the image">◧</button><button class="btn" type="button" data-dock="below" title="under the image">⬓</button><button class="btn" type="button" data-dock="right" title="right of the image">◨</button></span>
  </div>
  <canvas id="r_tl" style="width:100%; height:84px; display:block; margin-top:6px; cursor:pointer; border:1px solid var(--line); border-radius:4px"></canvas>
  <canvas id="r_map" hidden title="The whole night, with the part the timeline shows: drag it to move along the night, or click where to go"></canvas>
  <div class="note" id="r_legend" style="display:flex; flex-wrap:wrap; gap:4px 16px; margin-top:4px">
    <span class="lg-night"><span style="display:inline-block;width:14px;height:9px;background:var(--c-fmdt-meteor);vertical-align:middle"></span> <span id="r_lgNight">meteor detected by FMDT during the night</span></span>
    <span class="lg-live"><span style="display:inline-block;width:12px;height:7px;border:1.5px solid var(--c-fmdt-meteor);vertical-align:middle"></span> meteor detected, approximate (only its clip is known yet)</span>
    <span><span style="display:inline-block;width:14px;height:9px;background:var(--c-meteor);vertical-align:middle"></span> ground truth: meteor</span>
    <span><span style="display:inline-block;width:14px;height:9px;background:var(--c-false);vertical-align:middle"></span> ground truth: false positive</span>
    <span><span style="display:inline-block;width:14px;height:9px;background:var(--c-plane);vertical-align:middle"></span> plane</span>
    <span><span style="display:inline-block;width:14px;height:9px;background:var(--c-satellite);vertical-align:middle"></span> satellite</span>
    <span><span style="display:inline-block;width:14px;height:9px;background:var(--c-star);vertical-align:middle"></span> star (label or FMDT)</span>
    <span><span style="display:inline-block;width:14px;height:9px;background:var(--c-other);vertical-align:middle"></span> other</span>
    <span class="lg-stars"><span style="display:inline-block;width:14px;height:8px;background:var(--c-star);vertical-align:middle"></span> star <span style="display:inline-block;width:14px;height:8px;background:var(--c-noise);vertical-align:middle"></span> noise (bottom lane, click one to label it)</span>
    <span><span style="display:inline-block;width:2px;height:12px;background:var(--tl-playhead);vertical-align:middle"></span> current frame</span>
    <span class="lg-live"><span style="display:inline-block;width:2px;height:12px;background:var(--tl-live);vertical-align:middle"></span> newest frame (running night)</span>
  </div>
  <p class="note mono" id="r_info" data-adv="state">—</p>
  </div>
  </div><div class="hsplit bsplit" title="Drag: height of the block above (double-click: the usual height)"></div></div>
  <div class="below" data-b="dl"><div id="dl_dockB"></div><div class="hsplit bsplit" title="Drag: height of the block above (double-click: the usual height)"></div></div>
  <div class="below" data-b="gt"><div id="gt_dockB">
  <div id="gt_bar" style="display:none; border:1px solid var(--line); border-radius:6px; padding:8px 10px; margin-bottom:10px">
    <div class="row gt-head" style="align-items:center; margin-bottom:6px">
      <span class="gt-grip" id="gt_grip" title="Drag this panel to the left or the right of the image (or under it, before or after another block); with two panels at the same side, drop it in the upper or the lower half to put it above or below the other. The bars between the panels resize them.">⠿</span>
      <b>Ground truth</b><span class="fold-sum" data-sum="gt"></span><button class="btn foldbtn" type="button" data-fold="gt" aria-expanded="true" title="Fold the ground truth to one line, or unfold it (or click the title)" aria-label="Fold or unfold the ground truth"><ui-icon name="chevron-up"></ui-icon></button>
      <span class="gt-docks" title="Where this panel goes (stored in this browser)"><button class="btn" type="button" data-dock="left" title="left of the image">◧</button><button class="btn" type="button" data-dock="below" title="under the timeline">⬓</button><button class="btn" type="button" data-dock="right" title="right of the image">◨</button></span>
      <button class="btn" id="gt_add" data-op title="Add an object FMDT did not detect, starting at the current frame (a)">＋ Add object here</button>
      <button class="btn" id="gt_undo" data-op title="Undo the last change of the ground truth (Ctrl+Z: the last 10 changes made in this page)" aria-label="Undo"><ui-icon name="undo-2"></ui-icon></button>
      <button class="btn" id="gt_redo" data-op title="Redo the change just undone (Ctrl+Shift+Z)" aria-label="Redo"><ui-icon name="redo-2"></ui-icon></button>
      <button class="btn" id="gt_export" data-adv="only" title="Download the ground truth as an fmdt-check / fmdt-visu --gt-path file">⤓ fmdt-check file</button>
    </div>
    <div class="gt-body">
    <div id="gt_review"></div>
    <div id="gt_edit"></div>
    <div class="note" id="gt_hint"></div>
    <details class="gtmore" data-adv="only"><summary>Files</summary><div class="note mono" id="gt_file"></div></details>
    </div>
  </div>
  </div><div class="hsplit bsplit" title="Drag: height of the block above (double-click: the usual height)"></div></div>
    <div id="r_left" class="below" data-b="ol">
      <div id="ol_dockB">
      <div id="ol_bar">
        <div class="ol-head">
          <span class="gt-grip" title="Drag this panel to the left or the right of the preview (or under it, before or after another block); with two panels at the same side, drop it in the upper or the lower half to put it above or below the other. The bars between the panels resize them.">⠿</span>
          <b>Objects list</b><span class="fold-sum" data-sum="ol"></span><button class="btn foldbtn" type="button" data-fold="ol" aria-expanded="true" title="Fold the list to one line, or unfold it (or click the title)" aria-label="Fold or unfold the list"><ui-icon name="chevron-up"></ui-icon></button>
          <span class="ol-tools">
          <span class="setw"><button class="btn" type="button" id="ol_showBtn" title="Which kinds of objects are listed">Show ▾</button>
            <div id="ol_showPop" class="pop" hidden style="right:auto; left:0"><b>Objects listed</b><div id="r_filt" class="filt"></div></div></span>
          <span class="setw" data-adv="only"><button class="btn" type="button" id="ol_colsBtn" title="Which columns are shown (one choice for the panel under the timeline, another one for the panel at a side)">Columns ▾</button>
            <div id="ol_colsPop" class="pop" hidden style="right:auto; left:0"></div></span>
          <span class="setw" data-adv="only"><button class="btn" type="button" id="ol_statsBtn" title="Precision, recall, tracking rate, number of objects of each kind">Stats ▾</button>
            <div id="ol_statsPop" class="pop" hidden style="right:auto; left:0; white-space:normal; max-width:min(640px, 90vw)"><div id="r_sum" class="sumbox"></div></div></span>
          </span>
          <span class="gt-docks" title="Where this panel goes (stored in this browser)"><button class="btn" type="button" data-dock="left" title="left of the preview">◧</button><button class="btn" type="button" data-dock="below" title="under the timeline">⬓</button><button class="btn" type="button" data-dock="right" title="right of the preview">◨</button></span>
        </div>
        <p class="note" id="r_listNote"></p>
        <div id="r_listBox"><table id="r_list"></table></div>
      </div>
      </div><div class="hsplit bsplit" title="Drag: height of the block above (double-click: the usual height)"></div>
    </div>
  </div>
  <div id="cs_dockB"><div id="r_right" data-r-slot style="display:none"></div></div>
`;

// What runs once when the page starts: the page has an element #r_mount where the viewer goes, and its slots in #r_slots.
export function init() {
  const at = document.getElementById('r_mount'), holder = document.getElementById('r_slots');
  if (!at) return;
  mountReplay(at, holder ? [...holder.children] : []);
  if (holder) holder.remove();
}

export function mountReplay(at, slots = []) {
  at.insertAdjacentHTML('beforebegin', HTML);
  at.remove();
  for (const el of slots) {   // an element of the page with the id of a slot replaces the empty one
    const ph = document.querySelector(`[data-r-slot]#${el.id}`);
    if (ph) ph.replaceWith(el);
  }
}
