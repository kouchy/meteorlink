#!/usr/bin/env python3
"""Static check of the names used by the Python files of the dashboard (standard library only).

Moving a function from one file to another can leave a name behind: Python only complains when the line runs, which
may be a button nobody presses before the night. This reads the files without running them and reports:

  - a name used in a function or at module level that is neither defined in the file, imported, nor a builtin;
  - `module.name` where `module` is another file of the dashboard and `name` is not defined at its top level;
  - `from module import name` where `module` is another file of the dashboard and does not define `name`;
  - a function that rebinds, with `global`, a name the file got with `from module import name` (the other files would
    keep the old value);
  - an import cycle between the files of the dashboard;
  - an import that goes against the layers of the package: `meteorlink.recording` reads recorded nights and must work
    without the rest, so it imports only itself and `meteorlink.core` (what it needs from the application comes
    through `recording/host.py`); `meteorlink.catalog` never imports `meteorlink.campaign` nor `meteorlink.machine`.

    python3 dev/check_names.py            campaign.py, catalog.py, tools/*.py, the meteorlink package, drivers/
    python3 dev/check_names.py a.py b.py  these files only (the others are still read to resolve `module.name`)

Exit status 0 when nothing is reported, 1 otherwise.
"""

import ast
import builtins
import glob
import os
import symtable
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILTINS = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__builtins__", "__spec__", "__package__"}


def top_names(table):
    """Names bound at the top level of a module: assignments, imports, functions and classes."""
    return {s.get_name() for s in table.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}


def scopes(table):
    yield table
    for c in table.get_children():
        yield from scopes(c)


class File:
    def __init__(self, path, known):
        self.path = path
        self.name = module_name(path)
        with open(path, encoding="utf-8") as f:
            self.src = f.read()
        self.tree = ast.parse(self.src, path)
        self.table = symtable.symtable(self.src, path, "exec")
        self.top = top_names(self.table)
        self.star = any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names)
                        for n in ast.walk(self.tree))
        # local name -> module of the dashboard it stands for (import x, import x as y, from package import module),
        # and the names taken from a module with from ... import
        self.mods, self.taken, self.deps = {}, {}, set()
        for n in ast.walk(self.tree):
            top = n.col_offset == 0 if hasattr(n, "col_offset") else False
            if isinstance(n, ast.Import):
                for a in n.names:
                    self.mods[a.asname or a.name.split(".")[0]] = a.name
                    self.deps.add((a.name, n.lineno, top))
            elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
                for a in n.names:
                    sub = "%s.%s" % (n.module, a.name)
                    if sub in known:   # from package import module
                        self.mods[a.asname or a.name] = sub
                        self.deps.add((sub, n.lineno, top))
                    else:
                        self.taken[a.asname or a.name] = (n.module, a.name, n.lineno)
                        self.deps.add((n.module, n.lineno, top))


def module_name(path):
    """Dotted name of a file of the dashboard: campaign.py -> campaign, meteorlink/recording/segz.py -> meteorlink.recording.segz."""
    rel = os.path.splitext(os.path.relpath(path, ROOT))[0].split(os.sep)
    if rel[:2] == ["drivers", "common"]:   # the drivers put drivers/common on their path: imported as mldriver
        return rel[-1]
    if rel[-1] == "__init__":
        rel = rel[:-1]
    return ".".join(rel)


def is_python_program(path):
    """A file without the .py extension that starts with a python shebang: the executables of the camera drivers."""
    try:
        with open(path, "rb") as f:
            first = f.readline()
    except OSError:
        return False
    return first.startswith(b"#!") and b"python" in first


def sources():
    """The Python files of the dashboard itself: the ones next to campaign.py, tools/, the meteorlink package, and the camera
    drivers (drivers/*/: their .py files and their Python executables)."""
    drivers = [p for p in glob.glob(os.path.join(ROOT, "drivers", "**", "*"), recursive=True)
               if os.path.isfile(p) and (p.endswith(".py") or ("." not in os.path.basename(p) and is_python_program(p)))]
    return sorted(glob.glob(os.path.join(ROOT, "*.py")) + glob.glob(os.path.join(ROOT, "tools", "*.py"))
                  + glob.glob(os.path.join(ROOT, "meteorlink", "**", "*.py"), recursive=True)
                  + drivers)


def first_line(tree, name):
    """Line of the first use of a name (the symbol tables do not keep the lines)."""
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and n.id == name:
            return n.lineno
    return 0


def check(f, files):
    out = []
    if not f.star:
        seen = set()
        for sc in scopes(f.table):
            for s in sc.get_symbols():
                n = s.get_name()
                if n in seen or n in f.top or n in BUILTINS or not s.is_referenced():
                    continue
                # a name of the module scope: used there without being bound, or reached from a function as a global
                if (sc is f.table and not s.is_assigned() and not s.is_imported()) or (sc is not f.table and s.is_global()):
                    seen.add(n)
                    out.append((first_line(f.tree, n), "name '%s' is not defined in this file" % n))
    for n in ast.walk(f.tree):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and f.mods.get(n.value.id) in files:
            other = files[f.mods[n.value.id]]
            if n.attr not in other.top and not other.star:
                out.append((n.lineno, "%s.%s: %s has no top-level '%s'" % (n.value.id, n.attr, other.name, n.attr)))
    for local, (mod, name, line) in f.taken.items():
        if mod in files and name != "*" and name not in files[mod].top and not files[mod].star:
            out.append((line, "from %s import %s: %s has no top-level '%s'" % (mod, name, mod, name)))
    for n in ast.walk(f.tree):
        if isinstance(n, ast.Global):
            for g in n.names:
                if g in f.taken and f.taken[g][0] in files:
                    out.append((n.lineno, "global %s rebinds a name taken with 'from %s import': the other files keep "
                                          "the old value (use %s.%s)" % (g, f.taken[g][0], f.taken[g][0], g)))
    return sorted(out)


def cycles(files):
    """Import cycles made of module-level imports (an import inside a function is the usual way to break one)."""
    graph = {n: sorted({m for m, _, top in f.deps if m in files and top and m != n}) for n, f in files.items()}
    found, state = [], {}

    def visit(n, path):
        state[n] = 1
        for m in graph[n]:
            if state.get(m) == 1:
                found.append(path[path.index(m):] + [m]) if m in path else None
            elif m not in state:
                visit(m, path + [m])
        state[n] = 2

    for n in sorted(graph):
        if n not in state:
            visit(n, [n])
    return found


# package -> the packages of the dashboard it may import (itself is always allowed); a package not listed may import all
LAYERS = {"meteorlink.recording": {"meteorlink.core"},
          "meteorlink.catalog": {"meteorlink.core", "meteorlink.recording"}}


def layer_breaks(files):
    """(file, line, message) for every import, even inside a function, that goes against LAYERS."""
    out = []
    for name, f in files.items():
        pkg = next((p for p in LAYERS if name == p or name.startswith(p + ".")), None)
        if not pkg:
            continue
        for n in ast.walk(f.tree):   # a relative import is not followed by this check: not allowed in a layered package
            if isinstance(n, ast.ImportFrom) and n.level:
                out.append((f, n.lineno, "relative import in %s: write the full name (meteorlink....), the layers are checked on it" % pkg))
        for m, line, _ in sorted(f.deps, key=lambda d: d[1]):
            if m in files and not (m == pkg or m.startswith(pkg + ".")) and not any(m == a or m.startswith(a + ".") for a in LAYERS[pkg]):
                out.append((f, line, "%s imports %s: %s may only import itself and %s"
                            % (name, m, pkg, ", ".join(sorted(LAYERS[pkg])))))
    return out


def main():
    paths = sources()
    known = {module_name(p) for p in paths}
    files = {}
    bad = 0
    for p in paths:
        try:
            f = File(p, known)
            files[f.name] = f
        except SyntaxError as e:
            print("%s:%s: syntax error: %s" % (os.path.relpath(p, ROOT), e.lineno, e.msg))
            bad += 1
    wanted = {module_name(os.path.abspath(a)) for a in sys.argv[1:]} or set(files)
    for name in sorted(wanted & set(files)):
        for line, msg in check(files[name], files):
            print("%s:%d: %s" % (os.path.relpath(files[name].path, ROOT), line, msg))
            bad += 1
    for c in cycles(files):
        print("import cycle: " + " -> ".join(c))
        bad += 1
    for f, line, msg in layer_breaks(files):
        print("%s:%d: %s" % (os.path.relpath(f.path, ROOT), line, msg))
        bad += 1
    print("%d file(s) checked, %d problem(s)" % (len(wanted & set(files)), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
