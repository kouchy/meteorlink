// The script of the page: every file of this folder is a module, and this one starts them.
// A module only declares (functions, constants, state); what must run when the page starts is in its init().
// The init() functions are called here, in this order: it is the order in which the page has always started.
import {init as core} from './core.js';
import {init as datetime} from './datetime.js';
import {init as machine} from './machine.js';
import {init as shell} from './shell.js';
import {init as roles} from './roles.js';
import {init as monitorStatus} from './monitor/status.js';
import {init as sounds} from './sounds.js';
import {init as availability} from './availability.js';
import {init as replayPanels} from './replay/panels.js';
import {init as header} from './header.js';
import {init as startForm} from './start/form.js';
import {init as logs} from './logs.js';
import './replay/source.js';
import {init as replayGroundtruth} from './replay/groundtruth.js';
import {init as replayLoad} from './replay/load.js';
import './replay/list.js';
import './replay/draw.js';
import {init as replayOverlays} from './replay/overlays.js';
import {init as replayNavigate} from './replay/navigate.js';
import {init as startDemo} from './start/demo.js';
import {init as startPresets} from './start/presets.js';
import {init as monitorEnd} from './monitor/end.js';
import './start/kind.js';
import {init as startOptions} from './start/options.js';
import {init as clip} from './clip.js';
import {formData} from './datetime.js';
import {R} from './replay/source.js';

core();
datetime();
machine();
shell();
roles();
monitorStatus();
sounds();
availability();
replayPanels();
header();
startForm();
logs();
replayGroundtruth();
replayLoad();
replayOverlays();
replayNavigate();
startDemo();
startPresets();
monitorEnd();
startOptions();
clip();

// For the console of the browser and the regression bench (dev/regress): the state of the Replay, the values of a form.
window.__meteorlink = {R, formData};
