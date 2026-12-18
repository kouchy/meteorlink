// Rewrite the `import` lines and the `export` keywords of the modules of static/app from what each file really uses.
// After a function has moved from one file to another, nothing else is to be edited by hand:
//
//     python3 dev/check_page.py --fix-imports
//
// How: a name used in a file and declared in none of its scopes is looked up among the top-level names of the other
// modules; found in exactly one, it is imported from there. A top-level declaration is exported when another module
// uses it (init() always is), and stops being exported when none does. main.js is written by hand: it is read (what
// it imports stays exported) and never rewritten.
//
// usage: node fix_imports.js <path of typescript.js> <static/app>
const fs = require('fs'), path = require('path');
const ts = require(process.argv[2]);
const app = path.resolve(process.argv[3]);
const files = [];
(function scan(d) {
  for (const n of fs.readdirSync(d).sort()) {
    const p = path.join(d, n);
    if (fs.statSync(p).isDirectory()) scan(p); else if (n.endsWith('.js')) files.push(p);
  }
})(app);
const rel = f => path.relative(app, f);
const fail = m => { console.log('ERROR: ' + m); process.exitCode = 1; };

// ---- 1. each file without its import lines ---------------------------------------------------------------------- //
const src = {}, body = {};
for (const f of files) {
  src[f] = fs.readFileSync(f, 'utf8');
  if (rel(f) === 'main.js') { body[f] = src[f]; continue; }
  const sf = ts.createSourceFile(f, src[f], ts.ScriptTarget.ES2022, true);
  let t = src[f];
  for (const st of [...sf.statements].reverse()) if (ts.isImportDeclaration(st)) {
    let e = st.end; if (t[e] === '\n') e++;
    t = t.slice(0, st.getStart()) + t.slice(e);
  }
  body[f] = t.replace(/^\n+/, '');
}
const host = ts.createCompilerHost({});
const read = host.readFile.bind(host), exists = host.fileExists.bind(host);
host.readFile = f => body[path.resolve(f)] ?? read(f);
host.fileExists = f => path.resolve(f) in body || exists(f);
host.getSourceFile = (f, v) => path.resolve(f) in body ? ts.createSourceFile(f, body[path.resolve(f)], v, true) : undefined;
const prog = ts.createProgram(files, { allowJs: true, checkJs: false, noEmit: true, noLib: true, noResolve: true, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022, moduleDetection: ts.ModuleDetectionKind.Force }, host);
const ck = prog.getTypeChecker();

// ---- 2. the top-level names of each file -------------------------------------------------------------------------- //
const tops = {};       // file -> Map(name -> statement)
const where = {};      // name -> [files]
for (const f of files) {
  if (rel(f) === 'main.js') continue;
  const sf = prog.getSourceFile(f); tops[f] = new Map();
  for (const st of sf.statements) {
    const names = ts.isFunctionDeclaration(st) && st.name ? [st.name.text]
      : ts.isVariableStatement(st) ? st.declarationList.declarations.flatMap(d => { const out = []; (function b(n) { if (ts.isIdentifier(n)) out.push(n.text); else n.elements.forEach(e => !ts.isOmittedExpression(e) && b(e.name)); })(d.name); return out; }) : [];
    for (const n of names) { tops[f].set(n, st); if (n !== 'init') (where[n] ||= []).push(f); }
  }
}

// ---- 3. what each file uses of the others ------------------------------------------------------------------------- //
const uses = {};       // file -> Map(owner file -> Set(names))
const used = {};       // owner file -> Set(names used by another file)
function need(f, name, o) { ((uses[f] ||= new Map()).get(o) || uses[f].set(o, new Set()).get(o)).add(name); (used[o] ||= new Set()).add(name); }
for (const f of files) {
  const sf = prog.getSourceFile(f);
  if (rel(f) === 'main.js') {
    for (const st of sf.statements) if (ts.isImportDeclaration(st) && st.importClause && st.importClause.namedBindings && ts.isNamedImports(st.importClause.namedBindings)) {
      const o = path.resolve(path.dirname(f), st.moduleSpecifier.text);
      if (!tops[o]) { fail('main.js imports ' + st.moduleSpecifier.text + ', which does not exist'); continue; }
      for (const e of st.importClause.namedBindings.elements) {
        const n = (e.propertyName || e.name).text;
        if (!tops[o].has(n)) fail('main.js imports ' + n + ' from ' + rel(o) + ', which does not declare it');
        else (used[o] ||= new Set()).add(n);
      }
    }
    continue;
  }
  (function walk(n) {
    if (ts.isIdentifier(n) && where[n.text]
        && !(ts.isPropertyAccessExpression(n.parent) && n.parent.name === n)
        && !(ts.isPropertyAssignment(n.parent) && n.parent.name === n)
        && !(ts.isBindingElement(n.parent) && n.parent.propertyName === n)
        && !((ts.isMethodDeclaration(n.parent) || ts.isPropertyDeclaration(n.parent) || ts.isLabeledStatement(n.parent) || ts.isBreakOrContinueStatement(n.parent)) && (n.parent.name === n || n.parent.label === n))) {
      const sym = ts.isShorthandPropertyAssignment(n.parent) ? ck.getShorthandAssignmentValueSymbol(n.parent) : ck.getSymbolAtLocation(n);
      if (!sym || !sym.declarations || !sym.declarations.length) {
        const owners = where[n.text].filter(o => o !== f);
        if (owners.length > 1) fail(rel(f) + ' uses ' + n.text + ', declared at the top of several modules: ' + owners.map(rel).join(', '));
        else if (owners.length === 1) need(f, n.text, owners[0]);
      }
    }
    ts.forEachChild(n, walk);
  })(sf);
}
// MeteorLink Catalog uses the viewer too (static/catalog/viewer.js imports base/ and replay/ by absolute paths): what it
// imports stays exported, as for main.js
{
  const other = path.join(app, '..', 'catalog', 'viewer.js');
  if (fs.existsSync(other)) {
    const sf = ts.createSourceFile(other, fs.readFileSync(other, 'utf8'), ts.ScriptTarget.ES2022, true);
    for (const st of sf.statements) if (ts.isImportDeclaration(st) && st.moduleSpecifier.text.startsWith('/app/') && st.importClause && st.importClause.namedBindings && ts.isNamedImports(st.importClause.namedBindings)) {
      const o = path.join(app, st.moduleSpecifier.text.slice('/app/'.length));
      if (!tops[o]) { fail('catalog/viewer.js imports ' + st.moduleSpecifier.text + ', which does not exist'); continue; }
      for (const e of st.importClause.namedBindings.elements) {
        const n = (e.propertyName || e.name).text;
        if (!tops[o].has(n)) fail('catalog/viewer.js imports ' + n + ' from ' + rel(o) + ', which does not declare it');
        else (used[o] ||= new Set()).add(n);
      }
    }
  }
}
if (process.exitCode) process.exit();

// ---- 4. write the files that change ------------------------------------------------------------------------------- //
const rank = f => (rel(f).startsWith('base/') ? '0' : rel(f).includes('/') ? '2' : '1') + rel(f);
function importLine(names, from) {
  const one = 'import {' + names.join(', ') + "} from '" + from + "';";
  if (one.length <= 118) return one;
  const lines = ['import {']; let cur = ' ';
  for (const n of names) { if ((cur + ' ' + n + ',').length > 116) { lines.push(cur); cur = ' '; } cur += ' ' + n + ','; }
  lines.push(cur, "} from '" + from + "';");
  return lines.join('\n');
}
let changed = 0;
for (const f of files) {
  if (rel(f) === 'main.js') continue;
  const sf = prog.getSourceFile(f), edits = [];
  const seen = new Set();
  for (const [name, st] of tops[f]) {
    if (seen.has(st)) continue;
    const names = [...tops[f]].filter(([, s]) => s === st).map(([n]) => n);
    seen.add(st);
    const want = names.includes('init') || names.some(n => used[f] && used[f].has(n));
    const mod = (st.modifiers || []).find(m => m.kind === ts.SyntaxKind.ExportKeyword);
    if (want && !mod) edits.push({ pos: st.getStart(), end: st.getStart(), text: 'export ' });
    if (!want && mod) edits.push({ pos: mod.getStart(), end: mod.end + 1, text: '' });
  }
  let out = body[f];
  for (const e of edits.sort((a, b) => b.pos - a.pos)) out = out.slice(0, e.pos) + e.text + out.slice(e.end);
  const imps = [...(uses[f] || new Map())].sort((a, b) => rank(a[0]) < rank(b[0]) ? -1 : 1).map(([o, names]) => {
    let p = path.relative(path.dirname(f), o); if (!p.startsWith('.')) p = './' + p;
    return importLine([...names].sort((a, b) => a.toLowerCase() < b.toLowerCase() ? -1 : a.toLowerCase() > b.toLowerCase() ? 1 : a < b ? -1 : 1), p);
  });
  out = (imps.length ? imps.join('\n') + '\n\n' : '') + out;
  if (out !== src[f]) { fs.writeFileSync(f, out); changed++; console.log('rewritten: ' + rel(f)); }
}
console.log('FIXED ' + changed);
