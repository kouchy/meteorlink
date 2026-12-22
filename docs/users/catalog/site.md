# What visitors see

The pages of the Catalog, from the home page to the viewer of a night: what each shows and how it is made.

## Timelines

The home page shows the datasets in time, over whole years: a campaign is a band of its colour, from its `start` to
its `end` stretched to its recordings (the same period on its page), holding its datasets; a dataset of no campaign stands alone, in
orange; the events (showers) are shaded behind, from their `start` to their `end`. The pointer or the focus on one of
them shows a bubble (the thumbnail and the figures of a dataset; the place, the team and the datasets of a campaign;
the dates of an event); a click opens the page of the dataset or of the campaign, a click on an event shows its
datasets in the list. On a touch screen, a first touch shows the bubble (never over the item) and a second one opens.
The `start` and `end` of an event or a campaign are dates (`2026-12-13`, without quotes): `check` refuses others. The filters of the
list fade what they leave out. Zoom with the buttons or ⌘/Ctrl + wheel, from the whole period to the hours of a night.

The page of a campaign has its own timeline: one line per dataset, its nights on it, a click opening the viewer of
that night. A campaign is shown only if one of its datasets is public.

## The map of the places

On the home page and on the page of a campaign or an event (`static/catalog/map.js`):
the campaigns that say where they were, and the datasets whose `[position]` says it (on the home page, those whose
campaign has no coordinates; on the page of a campaign, its datasets: the stations of a triangulation). Places
closer than a few pixels at the zoom shown are one pin, which lists them. Dragged with the mouse or a finger, zoomed
with its buttons, Ctrl / ⌘ + wheel or + and − (the wheel alone scrolls the page). With the tiles of `[map]` it is a
map; without, a grid of latitudes and longitudes in the same projection (Mercator). *Places* frames the map on the
places, *World* shows the whole world, *3D* the Earth as a globe (WebGL, drawn by the page: `globe.js`), turned with
the mouse, the places on the side seen; the choice is kept for the next pages. The bar under the map sets its
height (dragged, or ↑ / ↓; a double-click: its usual height), kept for each map. On the home page the map shows the places of the period
the timeline above shows (zoomed or scrolled; *All*: every place), and says how many of them it shows. When none
is in that period it says so on the map. A click on a dataset or a campaign of the timeline opens its bubble and
keeps it, with its links: its page, its campaign, and *Show on the map*, which centres the map on its place (that of
its campaign when the dataset has none of its own) and marks it a while. Escape or a click elsewhere closes it. Without tiles, the land under the grid
and on the globe is Natural Earth 1:110m (public domain, `static/catalog/world.js`, made by `dev/world_map.py`).

## The viewer of a session

The viewer is the one of MeteorLink Campaign (Camera / Replay): the same image and its settings, the same timeline,
the same list of objects and statistics, the same ground truth panel, the same keys (`?` lists them). The files are
shared, not copied: `static/app/base/` and `static/app/replay/` serve both pages, the markup of the viewer is in
`static/app/replay/markup.js`, and `static/catalog/viewer.js` mounts it in the Catalog. What differs:

- the source is named by ids, `{kind: 'catalog', d, s}`, and the server finds the folder: the viewer asks
  `/api/replay/info`, `/api/replay/frame.png`, `/api/replay/progress` and `/api/gt` with `d=` and `s=` where
  MeteorLink Campaign sends `folder=`;
- the ground truth is **read only**: no button that changes it, no key, no drag of a label; a click selects. Its panel
  shows what the label is, where it starts and ends, and which [FMDT](https://github.com/alsoc/fmdt) tracks are the same object;
- the address follows the frame shown (`?g=`), so that a publication can cite it;
- *Labels: Published | Mine*: with *Mine* the visitor labels the session with every tool of MeteorLink Campaign, and
  the labels stay in the browser (`static/catalog/layer.js`, IndexedDB, answering the requests of the ground truth
  through the hook `gtApi`). **Export** writes them as a `meteorlink-catalog-labels` file, with the time of each
  first and last frame. Given to an operator of Campaign, this file is what MeteorLink Campaign takes as a **proposal** (Camera /
  Replay, *Proposal…*): compared with the ground truth of the night, every object accepted or refused by an operator,
  never written by itself. Where admins exist (roles), **Propose…** sends them to the validators under a name or pseudonym
  the visitor types (kept in their browser for the next time): see [Proposals of labels](proposals.md);
- *Tracks* (an admin, when the session has runs of the runner): the tracks drawn, listed and paired with the labels
  are those of a run instead of the night's, to see what other settings of FMDT find. FMDT's frames are the
  session's, so a run needs no index; only the begin and end of each track are known (`tracks.txt`), and a run whose
  tracks changed since it ended (sha256 of `run.json`), or of a session whose frames changed since, is not shown. A
  label made from a track of a run says so (`origin.kind` `catalog-run`). The legend of the timeline names the run;
- two hooks of `static/app/base/hooks.js` let a page draw over the image and the timeline (`imageOver`,
  `timelineOver`): in the Catalog the crop and the frames of the thumbnail being chosen, in MeteorLink Campaign the
  objects of a proposal. Two more are the Catalog's: `headers` (the role the page says, on every request of the
  viewer) and `infoQuery` (the run whose tracks are shown).

`dev/check_page.py` checks the modules of both pages: a hook that only the Catalog gives, an export that only it
imports, are known to it (`static/catalog/viewer.js`).

## The search of the labelled objects

`/objects` lists every object labelled by hand in the public datasets: its class, its duration, its time, its
dataset and session, its note; the longest first, or the newest. Filters: the class, a duration (longer than, shorter
than), the event, the campaign, words of the note or of the dataset. Its address keeps the search
(`/objects?class=meteor&min=0.5`: every meteor of more than half a second), to keep or to send. A line opens the
viewer on the object; its number (G1, G2...) is the one the viewer shows, the rank of the object in the session.
A duration runs from the start of the first frame to the end of the last. The objects are listed by `catalog.py index` (index version 3): the search reads no night.

## Thumbnails

The card and the page of a dataset show its thumbnail, by order of preference:

1. **the one an admin chose**, in the viewer of a session (panel *Thumbnail*): a stretch of frames (*From* and *To*:
   the frame shown, or the keys `[` and `]`), a crop drawn on the image (4:3), and a composite image of these frames:
   - *Max*: every pixel at its brightest over the frames, the classic stack (the trail and the stars);
   - *Trail*: the sky (median of frames around the stretch) with what got brighter on top: the trail stands out,
     the sky is not veiled by the noise of the stack;
   - *Time colours*: as *Trail*, the colour telling when each pixel was at its brightest (blue first, red last): the
     direction and the speed of the meteor.

   All of them remove the hot pixels (found in the median sky, where a meteor never is), reduce the image by
   averaging (a thin trail by its maximum, so that it is not lost) and stretch it softly (asinh) from a black level
   of the image itself. *Preview* shows it, *Use as thumbnail* keeps it in `CATALOG/thumbnails/<id>.json`;
2. else **the first meteor labelled** in the ground truth of the dataset: its frames and three more on each side,
   cropped around its trail, in *Trail*;
3. else the middle frame of the first session.

Composite images need numpy (`requirements.txt`). Without it the site works, every thumbnail being the middle frame.
A composite reads at most 1500 frames (one minute at 25 fps); a thumbnail is made once and kept until the recordings
or the choice change (the default one also until a new index: the labels may have changed).

**Roles.** Choosing is for an admin ([Accounts](accounts.md)). For development, `serve --dev-roles` lets the header of the page
choose the role (visitor, annotator, validator, admin): anyone may then be admin, for development only, never on an open site (the server says
so when it starts). Without `--dev-roles`, no route of an admin exists.
