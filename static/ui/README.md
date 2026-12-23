# ui/ — the building blocks of the interface

Plain files served as they are (no build step, no dependency, no network): style sheets and JavaScript modules.
Each one can be loaded by another page on its own.

| File | What it is | Depends on |
|---|---|---|
| `tokens.css` | Design tokens: spacing, text sizes, control sizes, radii, and the two themes (`outdoor`, `indoor`) | — |
| `base.css` | Generic elements drawn from the tokens: header, tabs, buttons, fields, cards, tables, bubbles, messages | `tokens.css` |
| `start.css`, `monitor.css`, `machine.css`, `replay.css` | Rules of one tab each | `tokens.css` |
| `phone.css` | Loaded last: everything under `@media (max-width: 700px)`, the layout of a phone (tabs at the bottom, tables as cards, larger controls) | `tokens.css` |
| `dashboard.css` | Rules of the pages as they were inside `index.html`; emptied step by step as components are written | `tokens.css` |
| `icons.js` | `<ui-icon name="…">` and `icon(name)`: one family of icons (Lucide, ISC), embedded | — |
| `settings.js` | `uiSettings`: theme and interface size, stored in the browser, wired to controls by `data-ui-*` attributes | `tokens.css` |
| `glyphs.js` | Transitional: replaces the pictogram characters still written by the pages (▶, 🗑, ⚠…) by `<ui-icon>` | `icons.js` |

## Rules

- A component uses **only tokens**: `var(--…)` for colours, `rem` for lengths. No raw colour, no `px` (except 1px lines).
  That is what makes the themes and the "Interface size" slider work everywhere at once.
- **Themes**: `<html data-theme="outdoor|indoor">`. *Outdoor* is the observing site: nearly black, low luminance, no
  glass. *Indoor* is a lit room: more contrast, vivid colours, frosted glass. Red light and dimming only apply to Outdoor.
- **Interface size**: `--ui-scale` (0.8 to 1.6) multiplies `1rem` (14 px at 100 %).
- **Hierarchy**: four text levels (`--text-strong`, `--text`, `--text-muted`, `--text-faint`), three surface levels
  (`--surface-1..3`); one primary (filled) button per group, the others outlined, toolbar buttons without border.
- **Canvases** cannot follow CSS: read colours with `uiSettings.color('--c-meteor')`, sizes with `uiSettings.px(10)`,
  and redraw in `uiSettings.subscribe(...)`.

## Icons

`icons.js` is generated from the `lucide-static` package (v1.92.0): only the icons listed in the file are embedded.
To add one, take its `<svg>` content from the same package version and add an entry to `ICONS`.
