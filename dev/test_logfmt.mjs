// Tests of static/app/logfmt.js, which lays out the logs of the Logs tab. Run: node dev/test_logfmt.mjs
import {logHtml, markLog, parseLog} from '../static/app/logfmt.js';

let ok = 0, bad = 0;
const check = (what, cond, detail = '') => { cond ? ok++ : bad++; console.log(`  ${cond ? 'ok  ' : 'FAIL'}  ${what}${cond ? '' : '   ' + JSON.stringify(detail).slice(0, 500)}`); };
const J = (who, msg, t = '2026-12-31T15:49:24+00:00') => `${t} meteorlink ${who}: ${msg}`;

let e = parseLog([J('python3[45411]', 'ready')]);
check('a line of a journal: its time, its program, its process, its message', e.length === 1 && e[0].t === Date.UTC(2026, 11, 31, 15, 49, 24) && e[0].prog === 'python3' && e[0].pid === '45411' && e[0].msg === 'ready' && e[0].level === '', e);
e = parseLog([J('systemd[1]', 'x', '2026-12-31T16:49:24+01:00'), J('(gpsd)[1042]', 'y', '2026-12-31T16:49:24+0100')]);
check('a machine in another time zone: the time in UTC', e.every(x => x.t === Date.UTC(2026, 11, 31, 15, 49, 24)) && e[1].prog === 'gpsd', e);
e = parseLog(['LATE: 3 segment(s) wait to be encoded', 'seg_0001: not encoded, its raw file stays: frame 12 is too far', 'no longer late'].map(x => '[2026-12-31T15:49:20Z] encoder: ' + x));
check('the encoder, in the log of the night: late, a file not encoded are warnings', e.map(x => x.level).join() === 'warn,warn,', JSON.stringify(e));
e = parseLog([J('python3[9]', '[2026-12-31T15:49:20Z] (WW) disk: 3 h left')]);
check('a line of ours in a journal: its own time and its own level, both taken out of the message', e[0].t === Date.UTC(2026, 11, 31, 15, 49, 20) && e[0].level === 'warn' && e[0].msg === 'disk: 3 h left', e);
e = parseLog(['[2026-12-29T16:42:11Z] (II) FMDT run 1 ended (exit code 0)', '1 run(s)', '[2026-12-29T16:42:12Z] (EE) stopped']);
check('a log of the runner: no program; a line without a time goes under the one above', e.length === 2 && e[0].prog === '' && e[0].more[0] === '1 run(s)' && e[1].level === 'error', e);
check('a text of another form (the console of FMDT) is not laid out', parseLog(['# FMDT', '', 'frame 12']) === null && parseLog([]) === null);

const TRACE = ['-'.repeat(40), "Exception occurred during processing of request from ('192.0.2.7', 5)", 'Traceback (most recent call last):', '  File "a.py", line 1, in f', '    g()',
  'ConnectionResetError: [Errno 104] Connection reset by peer', '-'.repeat(40)];
e = parseLog([J('p[1]', 'before'), ...TRACE.map(x => J('p[1]', x)), J('p[1]', 'after')]);
const t = e.find(x => x.level === 'error');
check('a trace of Python is one entry: its last line, and all the others under it', t && t.msg.startsWith('ConnectionResetError') && t.more.length === TRACE.length && e.length === 3 && e.at(-1).msg === 'after' && e[0].msg === 'before', e);
e = parseLog(TRACE.slice(3).map(x => J('p[1]', x)));
check('... also when the lines asked start in the middle of it', e.length === 1 && e[0].msg.startsWith('ConnectionResetError'), e);
e = parseLog([...TRACE.map(x => J('p[1]', x)), ...TRACE.map(x => J('p[1]', x))]);
check('the same trace twice in a row: one entry, counted, with the lines of both', e.length === 1 && e[0].n === 2 && e[0].more.length === 2 * TRACE.length, e);
e = parseLog([...TRACE.map(x => J('p[1]', x)), ...TRACE.map(x => J('p[1]', x.replace('ConnectionResetError', 'ValueError')))]);
check('two traces that differ: an entry each', e.length === 2 && e[1].msg.startsWith('ValueError') && e.every(x => x.more.length === TRACE.length), e);
e = parseLog([TRACE[0], TRACE[1], TRACE[0], TRACE[1], TRACE[2], TRACE[2], TRACE[3], TRACE[3], TRACE[4], TRACE[5], TRACE[6], TRACE[4], TRACE[5], TRACE[6], 'after'].map(x => J('p[1]', x)));
check('two traces written at the same time, line by line: both told as errors, and the next line is not under them', e.length <= 4 && e.at(-1).msg === 'after' && !e.at(-1).more.length && e.filter(x => x.level === 'error' && x.msg.startsWith('ConnectionResetError')).length === 2, e);
e = parseLog([J('p[1]', '-'.repeat(20)), J('p[1]', 'a title'), J('p[1]', '-'.repeat(20))]);
check('a line of dashes that comes before no trace is a line as another', e.length === 3 && e[1].msg === 'a title' && e.every(x => !x.level), e);
e = parseLog([J('p[1]', 'Traceback (most recent call last):'), J('q[2]', 'elsewhere'), J('p[1]', 'fine')]);
check('a trace of a program does not take the line of another', e.some(x => x.prog === 'q' && x.msg === 'elsewhere'), e);

for (const last of ['socket.gaierror: [Errno -2] Name or service not known', 'queue.Empty', 'StopIteration', 'struct.error: x']) {
  e = parseLog(['Traceback (most recent call last):', '  File "a.py", line 1', last, 'the next line', 'and another'].map(x => J('p[1]', x)));
  check('a trace ends at its last line, whatever the error (' + last.split(':')[0] + '): what follows is not under it', e.length === 3 && e[0].msg === last && e[0].more.length === 3 && e[2].msg === 'and another', e);
}
e = parseLog(['[2026-12-29T16:42:11Z] (II) started', 'Traceback (most recent call last):', '  File "k.py", line 3', 'KeyError: 7', '[2026-12-29T16:42:12Z] (II) next', 'ffmpeg: error: no such file']);
check('in a log that is no journal, a trace and a line that tells an error are entries of their own', e.length === 4 && e[1].msg === 'KeyError: 7' && e[1].level === 'error' && e[3].level === 'error' && e[0].more.length === 0, e);
e = parseLog([J('g[1]', 'no fix'), J('g[1]', 'no fix'), J('g[1]', 'no fix', '2026-12-31T15:50:00+00:00'), J('g[1]', 'fix')]);
check('the same line again and again: one entry, counted', e.length === 2 && e[0].n === 3, e);
e = parseLog([J('g[1]', 'a'), '-- Boot 8319700eabf6464fb28a27960c646464 --', J('g[2]', 'a')]);
check('a restart of the machine is told between the two', e.length === 3 && e[1].boot, e);
const lv = m => parseLog([J('p[1]', m)])[0].level;
check('a level read in the words', lv('open failed: No such file') === 'error' && lv('gpsd:ERROR: SER') === 'error' && lv('System clock wrong by 2 s') === 'warn'
  && lv('1 run(s), 0 failed.') === '' && lv('Started x.service') === '' && lv('no error found') === '' && lv('errors: 0') === '' && lv('gaps=0 failed=0') === '' && lv('errors: 3') === 'error' && lv('KeyError: 3') === 'error', [lv('1 run(s), 0 failed.'), lv('no error found')]);

check('a message is text, never HTML', !markLog('<img src=x onerror=alert(1)> "<b>" a=<i> /x/<u>').match(/<(?!\/?span)/), markLog('<img src=x onerror=alert(1)> "<b>" a=<i> /x/<u>'));
const strip = h => h.replace(/<[^>]*>/g, '').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&amp;/g, '&');
for (const m of ['grabbed=12 gaps=0 | disk: written=11 (24.78 fps) free=31.2GB', "read '/a b/c' in 0.4 s, exit code -3", 'http://0.0.0.0:8765/ (state in ~/.local)', 'a & b = c == "d"'])
  check('marked, a message says the same: ' + m, strip(markLog(m)) === m, markLog(m));

const L = [J('a[1]', 'one'), J('b[2]', 'two failed'), J('a[1]', 'three', '2027-01-01T00:00:01+00:00')];
let h = logHtml(parseLog(L));
check('laid out: a head for each day, a row for each entry', (h.html.match(/class="lgsep"/g) || []).length === 2 && h.shown === 3 && h.bad === 1, h);
check('only the problems; only the lines that hold the words asked, the program included', logHtml(parseLog(L), {bad: true}).shown === 1 && logHtml(parseLog(L), {text: 'A three'}).shown === 1 && logHtml(parseLog(L), {text: 'zzz'}).html === ''
  && logHtml(parseLog([...L, J('b[2]', 'a said')]), {prog: 'a'}).shown === 2);
h = logHtml(parseLog([`2026-12-31T15:49:24+00:00 h "><script>[1]: x`, J('a[1]', 'y')]));
check('the name of a program is text too', !h.html.includes('<script'), h.html);
const T0 = Date.now(); parseLog(Array.from({length: 5000}, (_, i) => J('p[1]', 'grabbed=' + i + ' ' + '"'.repeat(50) + "'a".repeat(200) + '/x'.repeat(100)))).forEach(x => markLog(x.msg));
for (const x of ['a-'.repeat(40000), 'a.'.repeat(40000), "'".repeat(80000), '/:'.repeat(40000), '1.'.repeat(40000), '"a'.repeat(40000)]) { parseLog([J('p[1]', x)]); markLog(x); }
check('no lookbehind: a browser of before 2023 would not start the page', !/\(\?<[!=]/.test((await import('fs')).readFileSync(new URL('../static/app/logfmt.js', import.meta.url), 'utf8')));
check('5000 long lines, and hostile ones, in a moment', Date.now() - T0 < 1500, Date.now() - T0);

console.log(`${ok + bad} checks, ${bad} failed`);
process.exit(bad ? 1 : 0);
