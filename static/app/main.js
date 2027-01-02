// The script of the page: every file of this folder is a module, and this one starts them.
//
// Three layers, each one importing only itself and the ones before it (checked by dev/check_page.py):
//   base/     helpers and state shared by everything: knows nothing of the tabs
//   replay/   shows and annotates a recorded night: knows nothing of the night in progress
//   the rest  drives the campaign: Monitor, Start, Machine, Logs, camera preview, roles, sounds, the tabs themselves
// What a lower layer needs from a higher one goes through base/hooks.js, filled in below.
//
// A module only declares (functions, constants, state); what must run when the page starts is in its init().
// The init() functions are called at the end of this file, in the order in which the page has always started.

// ---- base ----
import {up} from './base/hooks.js';
import './base/theme.js';
import {init as level} from './base/level.js';
import {init as core} from './base/core.js';
import {init as refresh} from './base/refresh.js';
import {formData, init as datetime} from './base/datetime.js';

// ---- replay ----
import {init as replayMarkup} from './replay/markup.js';
import {R} from './replay/source.js';
import {init as replayPanels} from './replay/panels.js';
import {init as replayGroundtruth} from './replay/groundtruth.js';
import './replay/merge.js';
import './replay/passage.js';
import './replay/load.js';
import './replay/list.js';
import './replay/draw.js';
import {init as replayOverlays} from './replay/overlays.js';
import {init as replayMarks} from './replay/marks.js';
import {init as replayNavigate} from './replay/navigate.js';
import './replay/video.js';

// ---- the campaign ----
import {init as machine} from './machine.js';
import {init as storage} from './storage.js';
import {init as timesource} from './timesource.js';
import {init as cpu} from './cpu.js';
import {init as shell} from './shell.js';
import {init as roles, roleDenied, setClose} from './roles.js';
import './monitor/meteors.js';
import {init as monitorStatus} from './monitor/status.js';
import {init as sounds, mixAckErrors, mixPlayB} from './sounds.js';
import {init as availability, updActions} from './availability.js';
import {init as header} from './header.js';
import {init as startForm} from './start/form.js';
import {init as startTabs} from './start/tabs.js';
import './logfmt.js';
import {init as logs} from './logs.js';
import {init as preview, rFetchPreview, rPreviewInfo} from './preview.js';
import {init as startDrivers} from './start/drivers.js';
import {init as startPresets} from './start/presets.js';
import {init as monitorEnd} from './monitor/end.js';
import {init as monitorAgeing} from './monitor/ageing.js';
import './start/camera.js';
import {init as startAgeing} from './start/ageing.js';
import {init as startCodec} from './start/codec.js';
import './start/kind.js';
import {init as startOptions} from './start/options.js';
import {init as clip} from './clip.js';
import {init as proposal, propImage, propTimeline, renumbered, srcChanged} from './proposal.js';
import {init as making} from './making.js';
import {downloadShow, init as downloadBlock} from './download.js';
import {init as phone} from './phone.js';
import {init as schedule} from './schedule.js';

// What base/ and replay/ ask of the campaign (see base/hooks.js): given before anything runs.
up.updActions = updActions;
up.roleDenied = roleDenied;
up.setClose = setClose;
up.mixPlayB = mixPlayB;
up.mixAckErrors = mixAckErrors;
up.previewInfo = rPreviewInfo;
up.fetchPreview = rFetchPreview;
up.srcChanged = srcChanged;
up.renumbered = renumbered;
up.imageOver = propImage;
up.timelineOver = propTimeline;
up.timelineDrawn = downloadShow;

replayMarkup();   // first: the other init() look up its elements
core();
refresh();
datetime();
machine();
storage();
timesource();
cpu();
shell();
roles();
monitorStatus();
sounds();
availability();
replayPanels();
header();
startForm();
startTabs();
logs();
replayGroundtruth();
preview();
replayOverlays();
replayNavigate();
replayMarks();
startDrivers();
startPresets();
monitorEnd();
monitorAgeing();
startOptions();
startAgeing();
startCodec();
clip();
proposal();
downloadBlock();
making();
phone();
schedule();
level();   // last: it looks at what the fields hold

// For the console of the browser and the regression bench (dev/regress): the state of the viewer, the values of a form.
window.__meteorlink = {R, formData};
