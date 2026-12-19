#!/usr/bin/env python3
"""Static check of the scripts of the page: syntax, and names that are used but defined nowhere.

A name left behind when a function moves to another file only fails when its line runs. This reads the scripts of
static/index.html in the order of the page, without running them:

  - classic scripts (inline, or <script src>) share one global scope: they are checked together, in page order;
  - module scripts (<script type="module" src>) are checked with everything they import (static/app/main.js brings
    the whole script of the page): a name that is not imported, an import of a name that the other file does not
    export, an assignment to an imported name, what a module does not accept (it is always in strict mode);
  - the modules of static/app follow more rules, checked by check_modules.js: outside its init() a module only
    declares, so that the order in which the modules load never matters; and they are in layers (base/, replay/,
    the rest), a layer importing only itself and the ones before it.

`node --check` gives the syntax errors. The names are checked by the TypeScript compiler, used on the JavaScript as it
is (nothing is converted, no type is required); only its messages about names are kept. It is a development tool, run
through npx on the machine where the page is edited: nothing is installed on the observing machine.

    python3 dev/check_page.py           syntax and names
    python3 dev/check_page.py --syntax  syntax only (node is enough)
    python3 dev/check_page.py --fix-imports
                                        after moving a function to another file: rewrite the import lines and the
                                        export keywords of the modules of static/app (the names are then checked)

Exit status 0 when nothing is reported, 1 otherwise, 2 when a tool is missing.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(os.path.dirname(HERE), "static")
SCRIPT_RE = re.compile(r"<script\b([^>]*)>(.*?)</script>", re.S)
# TypeScript messages that are about names, not about types
NAME_CODES = {
    "TS2304": "name not found",
    "TS2552": "name not found (a close one exists)",
    "TS2305": "imported name is not exported by that file",
    "TS2614": "imported name is not exported by that file",
    "TS2724": "imported name is not exported by that file",
    "TS2459": "imported name is not exported by that file",
    "TS1117": "key written twice in an object (the second one wins)",
    "TS2307": "imported file not found",
    "TS2300": "declared twice",
    "TS2451": "declared twice",
    "TS2393": "function written twice",
    "TS2632": "assignment to an imported name (the file that declares it must do it: give it a setter)",
    "TS2588": "assignment to a constant",
    "TS1100": "not accepted in a module (strict mode)",
    "TS1101": "not accepted in a module (strict mode)",
    "TS1102": "not accepted in a module (strict mode)",
    "TS1121": "not accepted in a module (strict mode)",
    "TS1212": "not accepted in a module (strict mode)",
    "TS1213": "not accepted in a module (strict mode)",
    "TS1214": "not accepted in a module (strict mode)",
    "TS2448": "used before its declaration",
    "TS2450": "used before its declaration",
}
TSC = ["npx", "--yes", "-p", "typescript@5", "tsc", "--allowJs", "--checkJs", "--noEmit", "--pretty", "false",
       "--target", "es2022", "--module", "es2022", "--moduleResolution", "bundler", "--lib", "es2023,dom,dom.iterable"]


def page_scripts():
    """(kind, name, path or None, text) of every script of the page, in order; kind is 'classic' or 'module'."""
    with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as f:
        html = f.read()
    out, n = [], 0
    for m in SCRIPT_RE.finditer(html):
        attrs, body = m.group(1), m.group(2)
        kind = "module" if re.search(r'type\s*=\s*["\']module["\']', attrs) else "classic"
        src = re.search(r'src\s*=\s*["\']([^"\']+)["\']', attrs)
        if src:
            path = os.path.join(STATIC, src.group(1).split("?")[0])
            with open(path, encoding="utf-8") as f:
                out.append((kind, src.group(1), path, f.read()))
        else:
            n += 1
            line = html.count("\n", 0, m.start(2)) + 1
            out.append((kind, "index.html script %d (line %d)" % (n, line), None, body))
    return out


def main():
    syntax_only = "--syntax" in sys.argv[1:]
    if not shutil.which("node"):
        print("node not found: the scripts of the page cannot be checked")
        return 2
    if "--fix-imports" in sys.argv[1:]:   # first, so that the names are checked on the rewritten files
        r = subprocess.run(["node", os.path.join(HERE, "fix_imports.js"), ts_lib(), os.path.join(STATIC, "app")],
                           capture_output=True, text=True)
        print((r.stdout + r.stderr).strip())
        if r.returncode:
            return 1
    scripts = page_scripts()
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        classic, labels = [], {}
        for i, (kind, name, path, text) in enumerate(scripts):
            if path is None or kind == "classic":   # a copy, so that an inline script is a file like the others
                p = os.path.join(tmp, "s%02d.%s" % (i, "mjs" if kind == "module" else "js"))
                with open(p, "w", encoding="utf-8") as f:
                    f.write(text)
            else:
                p = path
            labels[os.path.basename(p) if p.startswith(tmp) else os.path.relpath(p, STATIC)] = name
            r = subprocess.run(["node", "--check", p], capture_output=True, text=True)
            if r.returncode:
                bad += 1
                print("%s: syntax error\n%s" % (name, r.stderr.strip()))
            if kind == "classic":
                classic.append(p)
        modules = [path for kind, _, path, _ in scripts if kind == "module" and path]
        print("%d script(s): %d classic, %d module(s)" % (len(scripts), len(classic), len(scripts) - len(classic)))
        if syntax_only or bad:
            print("%d problem(s)%s" % (bad, "" if syntax_only else " (names not checked: fix the syntax first)"))
            return 1 if bad else 0
        if not shutil.which("npx"):
            print("npx not found: names not checked")
            return 2
        # classic scripts are compiled together (one global scope); the modules on their own, from static/ (imports resolve)
        for group, cwd in ((classic, tmp), (modules, STATIC)):
            if not group:
                continue
            r = subprocess.run(TSC + [os.path.relpath(p, cwd) for p in group], capture_output=True, text=True, cwd=cwd)
            if r.returncode and "error TS" not in r.stdout:
                print("the TypeScript compiler did not run:\n%s" % (r.stderr or r.stdout).strip())
                return 2
            for line in r.stdout.splitlines():
                m = re.match(r"^(.*?)\((\d+),\d+\): error (TS\d+): (.*)$", line)
                if m and m.group(3) in NAME_CODES:
                    bad += 1
                    print("%s:%s: %s" % (labels.get(m.group(1), m.group(1)), m.group(2), m.group(4)))
        bad += check_modules()
    bad += check_selectors()
    print("%d problem(s)" % bad)
    return 1 if bad else 0


SELECTOR_RE = re.compile(r"""(?:\$|querySelector(?:All)?|closest|matches)\(\s*(?:'([^'`$]*)'|"([^"`$]*)")\s*\)""")


def bad_selector(sel):
    """Why sel is not a CSS selector, '' when it looks like one: its start, no '//' and every # or . followed by a
    name (outside [] and ())."""
    bare = re.sub(r"\([^()]*\)", "", re.sub(r"\[[^\]]*\]", "", sel))   # what is inside [] and () may hold anything
    if not sel or not re.match(r"[#.\[:*a-zA-Z]", sel) or "//" in bare:
        return "not a CSS selector"
    if re.search(r"[#.](?![A-Za-z_\\-])", bare) or re.search(r"#-?\d", bare):
        return "a # or . without a name"
    return ""


def check_selectors():
    """Every literal CSS selector of the pages (app/, catalog/, ui/): $('...'), querySelector('...'), closest('...'),
    matches('...') must read as a selector (bad_selector). A wrong one throws only when its line runs (a '//' left by an edit: the box of the video
    of Campaign never downloaded)."""
    bad = 0
    for root in (os.path.join(STATIC, "app"), os.path.join(STATIC, "catalog"), os.path.join(STATIC, "ui")):
        for d, _, names in os.walk(root):
            for n in sorted(names):
                if not n.endswith(".js"):
                    continue
                path = os.path.join(d, n)
                with open(path, encoding="utf-8") as f:
                    for i, line in enumerate(f, 1):
                        for m in SELECTOR_RE.finditer(line):
                            sel = (m.group(1) if m.group(1) is not None else m.group(2)).strip()
                            why = bad_selector(sel)
                            if why:
                                bad += 1
                                print("%s:%d: %s: %r" % (os.path.relpath(path, STATIC), i, why, sel))
    return bad


def ts_lib():
    """Path of the TypeScript compiler that npx provides, as a library (next to the tsc command); '' if not found."""
    r = subprocess.run(["npx", "--yes", "-p", "typescript@5", "-c", "command -v tsc"], capture_output=True, text=True)
    tsc = os.path.realpath(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else ""
    lib = os.path.join(os.path.dirname(os.path.dirname(tsc)), "lib", "typescript.js")
    return lib if os.path.isfile(lib) else ""


def check_modules():
    """The rules of the modules of static/app (see check_modules.js): number of problems, each one printed."""
    app = os.path.join(STATIC, "app")
    if not os.path.isfile(os.path.join(app, "main.js")):
        return 0
    lib = ts_lib()
    if not lib:
        print("the TypeScript library was not found next to tsc: the rules of the modules are not checked")
        return 1
    r = subprocess.run(["node", os.path.join(HERE, "check_modules.js"), lib, app], capture_output=True, text=True)
    lines = r.stdout.strip().splitlines()
    if r.returncode or not lines or not lines[-1].startswith("MODULES "):
        print("check_modules.js did not run:\n%s" % (r.stderr or r.stdout).strip())
        return 1
    for line in lines[:-1]:
        print("app/" + line)
    _, n, inits, bad = lines[-1].split()
    print("%s module(s) of the page, %s with an init(): outside it they only declare" % (n, inits))
    return int(bad)


if __name__ == "__main__":
    sys.exit(main())
