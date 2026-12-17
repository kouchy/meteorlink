"""The script of the page: the files of static/app put end to end, in the order of static/app/ORDER.

The page is written as several files but runs as one script, as it always did. Loading them as separate scripts would
let an answer of the server arrive between two files and call a function that is not loaded yet.
"""

import os


def order(app_dir):
    """Names of the files, in order (ORDER: one per line, # starts a comment)."""
    with open(os.path.join(app_dir, "ORDER"), encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not l.lstrip().startswith("#")]


def bundle(static_dir):
    """The whole script, as bytes. Each file is announced by a comment line, to find one's way in the browser."""
    app = os.path.join(static_dir, "app")
    root = os.path.realpath(app) + os.sep
    parts = []
    for name in order(app):
        p = os.path.realpath(os.path.join(app, name))
        if not p.startswith(root) or not p.endswith(".js"):
            raise ValueError("static/app/ORDER: %r is not a script of static/app" % name)
        with open(p, encoding="utf-8") as f:
            parts.append("// ==== app/%s ====\n%s" % (name, f.read().rstrip("\n")))
    return ("\n\n".join(parts) + "\n").encode()
