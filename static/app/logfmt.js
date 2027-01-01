// The text of a log, line by line -> entries that a page can lay out: the time, the program, the level, the message.
// Two forms are known, and the first may hold the second:
//
//     2026-12-30T09:46:26+00:00 meteorlink python3[1913682]: message      the journal of a systemd service (short-iso)
//     [2026-12-30T09:46:26Z] (II) message                                 the night runner, the camera drivers, the tools
//
// Nothing of a line is lost: what is left out of the message (the name of the machine, the number of the process) is in
// `raw`, the line as it is. Nothing here touches the page (dev/test_logfmt.mjs).

const JOURNAL = /^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:[+-]\d\d:?\d\d|Z)) (\S+) ([^\s:\[]+|\([^)]*\))(?:\[(\d+)\])?: ?(.*)$/;
const STAMP = /^\[(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z)\] ?(.*)$/;
const BOOT = /^-- (?:Boot|Reboot)\b.*--$/;
const TAG = /^\((II|WW|EE)\) ?/, LEVELS = {II: 'info', WW: 'warn', EE: 'error'};
// The words that tell a level where nothing says it: a service writes what it wants. "0 failed", "no error" are none
const BAD = /\b(?:\w*errors?|failed|failure|fatal|\w*exception|traceback|critical|denied|refused)\b/ig;
const ODD = /\b(?:warn(?:ing)?|timed out|timeout|wrong|retry(?:ing)?|unset|deprecated|killed|not encoded)\b|\blate:/i;
// The trace of an error of Python: many lines, of which the last one is what matters
const TB_START = /^(?:Traceback \(most recent call last\):|Exception (?:occurred|ignored|in thread)\b.*)/;
const TB_CHAIN = /^(?:During handling of the above exception|The above exception was the direct cause)/;
const RULE = /^-{10,}$/;

const levelOf = m => {   // (what comes before and after the word is looked at apart: an older browser has no lookbehind)
  for (const x of m.matchAll(BAD)) if (!/\b(?:0|no|without) $/i.test(m.slice(Math.max(0, x.index - 9), x.index)) && !/^\s?[:=]\s?0\b(?!\.)/.test(m.slice(x.index + x[0].length, x.index + x[0].length + 6))) return 'error';
  return ODD.test(m) ? 'warn' : '';
};

// [{t: ms or null, prog, pid, level: '' | 'info' | 'warn' | 'error', msg, raw, more: [lines under it], n: how many times
//   in a row, boot: a restart of the machine}]; null when no line has one of the two forms (another kind of text).
export function parseLog(lines) {
  const out = [];
  let known = 0, trace = null;   // trace: the entry of the trace being read, {e, deep: its indented lines came, ended: its last one too, rule: only a line of dashes so far}
  for (const raw of lines) {
    if (BOOT.test(raw)) { out.push({boot: true, t: null, prog: '', pid: '', level: '', msg: 'the machine restarted', raw, more: [], n: 1}); trace = null; continue; }
    let m = JOURNAL.exec(raw), t = null, prog = '', pid = '', msg = raw;
    if (m) { known++; t = Date.parse(m[1].replace(/([+-]\d\d)(\d\d)$/, '$1:$2')); prog = m[3].replace(/^\((.*)\)$/, '$1'); pid = m[4] || ''; msg = m[5]; }
    const own = STAMP.exec(msg);   // (its own time is the one of the event: the journal has the one it was told)
    if (own) { if (!m) known++; t = Date.parse(own[1]); msg = own[2]; }
    const tag = TAG.exec(msg);
    if (tag) msg = msg.slice(tag[0].length);
    // a trace, as long as it goes on: its lines go under one entry, whose message is its last line
    const plain = !own && !tag, indented = /^\s/.test(msg);
    if (trace && plain && trace.e.pid === pid && trace.e.prog === prog) {
      const {e} = trace;
      if (trace.rule) {   // (the server of Python draws a line before a trace, and one after)
        if (TB_START.test(msg)) { Object.assign(e, {level: 'error', msg: 'an error of Python', more: [e.msg, ...e.more, msg], trace: true}); trace = {e, deep: false}; continue; }
        if (RULE.test(msg)) { e.more.push(msg); continue; }   // (two traces written at once)
      } else if (!msg || indented) { e.more.push(msg); if (indented && !trace.ended) trace.deep = true; continue; }
      else if (TB_START.test(msg) || TB_CHAIN.test(msg)) { e.more.push(msg); trace.deep = trace.ended = false; continue; }   // (another one follows: its last line counts)
      else if (RULE.test(msg)) { e.more.push(msg); if (trace.ended) trace = null; continue; }   // (not ended: the one of another trace, written at the same time)
      else if (trace.deep && !trace.ended) { e.more.push(msg); e.msg = msg; trace.ended = true; continue; }   // the first line at the margin after the indented ones: what the error is
    }
    trace = null;
    const starts = plain && (TB_START.test(msg) || m && /^\s+(?:File "|~*\^|return |raise |self\.)/.test(msg)), level = tag ? LEVELS[tag[1]] : levelOf(msg);   // (the lines asked may start in the middle of one)
    if (plain && !starts && (indented || (!m && known && !level)) && out.length && !out[out.length - 1].boot && (m ? out[out.length - 1].pid === pid : true)) {
      out[out.length - 1].more.push(msg); continue;   // the rest of the entry above (a line that tells a problem is one of its own)
    }
    if (starts || (RULE.test(msg) && plain && m)) {
      const e = starts ? {t, prog, pid, level: 'error', msg: 'an error of Python', raw, more: [msg], n: 1, trace: true} : {t, prog, pid, level: '', msg, raw, more: [], n: 1};
      out.push(e); trace = {e, deep: starts && indented, rule: !starts}; continue;
    }
    const last = out[out.length - 1];
    if (last && !last.boot && !last.more.length && last.msg === msg && last.prog === prog && last.level === level) { last.n++; last.to = t; continue; }
    out.push({t, prog, pid, level, msg, raw, more: [], n: 1});
  }
  if (!known) return null;
  return out.filter((e, i) => {   // the same trace again and again: one entry, counted, with the lines of them all
    let k = i - 1; while (k >= 0 && out[k].into) k--;
    const p = out[k];
    if (!e.trace || !p || !p.trace || p.msg !== e.msg || p.prog !== e.prog) return true;
    p.n++; p.to = e.t; p.more.push(...e.more); e.into = true;
    return false;
  });
}

const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
// What stands out in a message: 'quoted text', a path or an address, key=value, a number with its unit. Each other word is
// taken whole, so that nothing is found inside it (no lookbehind: an older browser would refuse the whole page)
const PARTS = /("[^"\n]{1,200}"|'[^'\n]{1,200}')|((?:https?:\/\/|(?:~|\.{1,2})?\/)(?:[^\s,;:)'"]|:(?=[^\s,;)'"]))+)|([A-Za-z_][\w.-]*)=((?:"[^"]*"|[^\s,;)]+)?)|(-?\d+(?:\.\d+)?(?:\s?(?:%|[kMGT]?B(?:\/s)?|GB\/h|fps|ms|min|s|h)(?![\w])|(?![\w:.-]|\.\d)))|\w[\w.:\/'-]*/g;
export function markLog(msg) {   // -> HTML
  let out = '', at = 0;
  for (const m of msg.matchAll(PARTS)) {
    out += esc(msg.slice(at, m.index));
    at = m.index + m[0].length;
    if (m[1]) out += `<span class="lk-s">${esc(m[1])}</span>`;
    else if (m[2]) out += `<span class="lk-p">${esc(m[2])}</span>`;
    else if (m[3]) out += `<span class="lk-k">${esc(m[3])}=</span><span class="lk-v">${esc(m[4] || '')}</span>`;
    else out += m[5] ? `<span class="lk-n">${esc(m[5])}</span>` : esc(m[0]);
  }
  return out + esc(msg.slice(at));
}

const iso = t => new Date(t).toISOString();
// The entries -> HTML. keep: {text: lower case, all of it is looked for; bad: the warnings and the errors only; prog: the lines of
// this program only; open: the
// entries (their first line) whose lines are shown}. Returns {html, shown, bad}: how many are shown, how many are not well.
export function logHtml(entries, keep = {}) {
  const words = (keep.text || '').toLowerCase().split(/\s+/).filter(Boolean), open = keep.open || new Set();
  const one = entries.every(e => !e.prog);   // no program is named: no room for it
  let html = '', day = '', shown = 0, bad = 0, boot = '';
  for (const e of entries) {
    if (e.boot) { boot = `<div class="lgsep boot">${esc(e.msg)}</div>`; continue; }
    const wrong = e.level === 'warn' || e.level === 'error';
    if (wrong) bad++;
    if (keep.bad && !wrong || keep.prog && e.prog !== keep.prog) continue;
    if (words.length) { const all = [e.raw, e.msg, ...e.more].join('\n').toLowerCase(); if (!words.every(w => all.includes(w))) continue; }
    shown++;
    html += boot; boot = '';
    const s = e.t != null && !isNaN(e.t) ? iso(e.t) : '';
    if (s && s.slice(0, 10) !== day) { day = s.slice(0, 10); html += `<div class="lgsep">${day} <span>UTC</span></div>`; }
    let h = 0; for (const c of e.prog) h = (h * 31 + c.charCodeAt(0)) % 6;
    const msg = `<span class="lgmsg">${markLog(e.msg)}${e.n > 1 ? ` <span class="lgn" title="${e.n} times in a row, the last at ${e.to ? iso(e.to).slice(11, 19) : '?'}">×${e.n}</span>` : ''}`;
    html += `<div class="lgrow ${e.level}"><span class="lgt" title="${esc(e.raw)}">${s.slice(11, 19)}</span>` +
      (one ? '' : `<span class="lgp">${e.prog ? `<button type="button" class="p${h}" data-prog="${esc(e.prog)}" aria-pressed="${keep.prog === e.prog}" title="${esc(e.prog)}${e.pid ? ', process ' + e.pid : ''}: ${keep.prog === e.prog ? 'show the lines of every program again' : 'show only its lines'}">${esc(e.prog)}</button>` : ''}</span>`) +
      msg + (e.more.length ? `<details data-key="${esc(e.raw)}"${open.has(e.raw) ? ' open' : ''}><summary>${e.more.length} line${e.more.length > 1 ? 's' : ''}</summary><pre>${esc(e.more.join('\n'))}</pre></details>` : '') + '</span></div>';
  }
  return {html, shown, bad};
}
