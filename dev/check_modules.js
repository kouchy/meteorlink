// The rule of the modules of static/app, checked without running them (called by check_page.py):
//
//   Outside its init() function, a module only declares: imports, functions, and constants or variables whose
//   value does not depend on anything that can change (no call, no read of the page, of the storage of the browser
//   or of a value of another module). Whatever must run when the page starts is in init(), and main.js calls the
//   init() of every module that has one.
//
// Why: the modules import each other in circles. A function can be imported in a circle without harm, but a value
// that is computed while a module loads depends on which module loaded first. With this rule nothing is computed
// while the modules load, so that order never matters, and the only order left is the one written in main.js.
//
// usage: node check_modules.js <path of typescript.js> <static/app>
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
const prog = ts.createProgram(files, { allowJs: true, checkJs: false, noEmit: true, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022, moduleResolution: ts.ModuleResolutionKind.Bundler });
const ck = prog.getTypeChecker();
const rel = f => path.relative(app, f);
const PURE_NEW = /^(Map|Set|WeakMap|WeakSet|Array|Object|RegExp|Uint8Array|Uint16Array|Int32Array|Float32Array|Float64Array|Intl\.\w+)$/;
const PURE_CALL = /^(Object\.(freeze|keys|values|entries|fromEntries|assign|create)|Array\.(from|of)|Math\.\w+|Number|String|Boolean|parseInt|parseFloat|Symbol)$/;
const CHANGING = new Set(['document', 'window', 'localStorage', 'sessionStorage', 'location', 'navigator', 'history', 'screen', 'performance', 'Date']);
const problems = [];
const say = (sf, node, msg) => problems.push(rel(sf.fileName) + ':' + (sf.getLineAndCharacterOfPosition(node.getStart()).line + 1) + ': ' + msg);

function eager(n, out) {   // what an initializer evaluates right away: the names it reads, the calls it makes
  if (!n || ts.isFunctionLike(n) || ts.isClassLike(n)) return;
  if (ts.isIdentifier(n)) { out.ids.push(n); return; }
  if (ts.isCallExpression(n) || ts.isNewExpression(n)) {
    const t = n.expression.getText();
    if (!(ts.isNewExpression(n) ? PURE_NEW.test(t) : PURE_CALL.test(t))) out.calls.push(n);
    else { (n.arguments || []).forEach(a => eager(a, out)); return; }
  }
  if (ts.isTaggedTemplateExpression(n)) out.calls.push(n);
  if (ts.isPropertyAccessExpression(n)) { eager(n.expression, out); return; }
  if (ts.isPropertyAssignment(n)) { if (ts.isComputedPropertyName(n.name)) eager(n.name, out); eager(n.initializer, out); return; }
  ts.forEachChild(n, c => eager(c, out));
}
function isFunction(sym) {   // the name stands for a function declaration, here or in the module it is imported from
  if (sym && sym.flags & ts.SymbolFlags.Alias) sym = ck.getAliasedSymbol(sym);
  return !!(sym && sym.declarations && sym.declarations.some(d => ts.isFunctionDeclaration(d)));
}
function isImported(sym) { return !!(sym && sym.flags & ts.SymbolFlags.Alias); }
function setInInit(sf) {     // the top-level variables that init() assigns
  const names = new Set();
  const init = sf.statements.find(s => ts.isFunctionDeclaration(s) && s.name && s.name.text === 'init');
  if (init) (function walk(n) {
    if (ts.isBinaryExpression(n) && n.operatorToken.kind === ts.SyntaxKind.EqualsToken && ts.isIdentifier(n.left)) names.add(n.left.text);
    ts.forEachChild(n, walk);
  })(init);
  return names;
}

const hasInit = [];
for (const f of files) {
  const sf = prog.getSourceFile(f), me = rel(f);
  if (me === 'main.js') continue;
  const late = setInInit(sf);
  for (const st of sf.statements) {
    if (ts.isImportDeclaration(st) || ts.isEmptyStatement(st)) continue;
    if (ts.isFunctionDeclaration(st)) {
      if (st.name && st.name.text === 'init') {
        hasInit.push(me);
        if (!(st.modifiers || []).some(m => m.kind === ts.SyntaxKind.ExportKeyword)) say(sf, st, 'init() is not exported: main.js cannot call it');
      }
      continue;
    }
    if (ts.isClassDeclaration(st)) { say(sf, st, 'a class at the top of a module: it does not exist before the module has loaded, unlike a function'); continue; }
    if (ts.isExportDeclaration(st) || ts.isExportAssignment(st)) { say(sf, st, 'export of this kind: write `export` in front of the declaration'); continue; }
    if (!ts.isVariableStatement(st)) { say(sf, st, 'runs while the module loads: move it into init()'); continue; }
    for (const d of st.declarationList.declarations) {
      const out = { ids: [], calls: [] }; eager(d.initializer, out);
      const name = d.name.getText();
      if (out.calls.length) { say(sf, d, name + ' is computed by a call while the module loads (' + out.calls[0].getText().slice(0, 40) + '): declare it with `let` and set it in init()'); continue; }
      for (const id of out.ids) {
        if (ts.isShorthandPropertyAssignment(id.parent) && false) continue;
        const sym = ts.isShorthandPropertyAssignment(id.parent) ? ck.getShorthandAssignmentValueSymbol(id.parent) : ck.getSymbolAtLocation(id);
        if (CHANGING.has(id.text) && !(sym && sym.declarations && sym.declarations.some(x => x.getSourceFile() === sf))) { say(sf, d, name + ' reads ' + id.text + ' while the module loads: set it in init()'); break; }
        if (isFunction(sym)) continue;
        if (isImported(sym)) { say(sf, d, name + ' reads ' + id.text + ', a value of another module, while the module loads: set it in init()'); break; }
        if (late.has(id.text)) { say(sf, d, name + ' reads ' + id.text + ', which only gets its value in init(): set it in init() too'); break; }
      }
    }
  }
}

// main.js: only imports, calls of init(), and assignments to window; every init() is called, once
const mainSf = prog.getSourceFile(path.join(app, 'main.js'));
if (!mainSf) problems.push('main.js is missing');
else {
  const inits = {}, called = [];
  for (const st of mainSf.statements) {
    if (ts.isImportDeclaration(st)) {
      const from = rel(path.resolve(app, st.moduleSpecifier.text));
      const nb = st.importClause && st.importClause.namedBindings;
      if (nb && ts.isNamedImports(nb)) for (const e of nb.elements) if ((e.propertyName || e.name).text === 'init') inits[e.name.text] = from;
      continue;
    }
    if (ts.isExpressionStatement(st) && ts.isCallExpression(st.expression) && ts.isIdentifier(st.expression.expression) && inits[st.expression.expression.text] && !st.expression.arguments.length) { called.push(inits[st.expression.expression.text]); continue; }
    if (ts.isExpressionStatement(st) && ts.isBinaryExpression(st.expression) && /^window\.\w+$/.test(st.expression.left.getText())) continue;
    say(mainSf, st, 'main.js only imports the modules, calls their init() and gives names to the console');
  }
  for (const m of hasInit) {
    const n = called.filter(c => c === m).length;
    if (n === 0) problems.push('main.js: the init() of ' + m + ' is never called');
    if (n > 1) problems.push('main.js: the init() of ' + m + ' is called ' + n + ' times');
  }
  const imported = new Set(mainSf.statements.filter(ts.isImportDeclaration).map(st => rel(path.resolve(app, st.moduleSpecifier.text))));
  for (const f of files) if (rel(f) !== 'main.js' && !imported.has(rel(f))) problems.push('main.js: ' + rel(f) + ' is not imported (every module is listed there, in the order the page starts)');
}
problems.forEach(p => console.log(p));
console.log('MODULES ' + (files.length - 1) + ' ' + hasInit.length + ' ' + problems.length);
