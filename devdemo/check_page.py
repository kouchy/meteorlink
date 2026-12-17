#!/usr/bin/env python3
"""Static check of the scripts of the page: syntax, and names that are used but defined nowhere.

A name left behind when a function moves to another file only fails when its line runs. This reads the scripts of
static/index.html in the order of the page, without running them:

  - classic scripts (inline, <script src>, or the files of static/app that the server puts end to end as app.js)
    share one global scope: they are checked together, in page order;
  - module scripts (<script type="module" src>) are checked with what they import, and an import of a name that the
    other file does not export is reported.

`node --check` gives the syntax errors. The names are checked by the TypeScript compiler, used on the JavaScript as it
is (nothing is converted, no type is required); only its messages about names are kept. It is a development tool, run
through npx on the machine where the page is edited: nothing is installed on the observing machine.

    python3 devdemo/check_page.py           syntax and names
    python3 devdemo/check_page.py --syntax  syntax only (node is enough)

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
        if src and src.group(1).split("?")[0] == "app.js":   # put end to end by the server: its files, in order
            app = os.path.join(STATIC, "app")
            with open(os.path.join(app, "ORDER"), encoding="utf-8") as f:
                names = [l.strip() for l in f if l.strip() and not l.lstrip().startswith("#")]
            for name in names:
                with open(os.path.join(app, name), encoding="utf-8") as f:
                    out.append((kind, "app/" + name, os.path.join(app, name), f.read()))
            on_disk = {os.path.relpath(os.path.join(d, x), app) for d, _, fs in os.walk(app) for x in fs if x.endswith(".js")}
            for name in sorted(on_disk - set(names)):
                out.append(("unlisted", "app/" + name, None, ""))
        elif src:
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
    scripts = page_scripts()
    bad = 0
    for kind, name, _, _ in scripts:
        if kind == "unlisted":
            bad += 1
            print("%s is not in static/app/ORDER: the page never gets it" % name)
    scripts = [x for x in scripts if x[0] != "unlisted"]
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
    print("%d problem(s)" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
