"""Change one value of a TOML file and leave the rest as a person wrote it: comments, order of the keys, blank lines.

`tomllib` reads TOML and does not write it. The functions here work on the text: the line (or lines) of one key are
replaced, added or removed. They do not promise to understand every way of writing TOML: whoever calls them reads the
new text back with `tomllib` and writes nothing when anything else than the value meant has changed.
"""

import json
import os
import re
import tempfile
import tomllib


def string(v):
    """A TOML basic string: JSON's escapes are TOML's (\\n, \\", \\\\, \\uXXXX), the delete character excepted."""
    return json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")


def value(v):
    """A text, a number, yes/no or a list of them, as TOML writes it."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[%s]" % ", ".join(value(x) for x in v)
    return string(v)


def _comment_of(line):
    """The comment at the end of a line "key = value  # ..." (with the spaces before it), "" when none: the first #
    after which the line before it is still valid TOML (a # inside a text is not one)."""
    for m in re.finditer("#", line):
        try:
            tomllib.loads(line[:m.start()])
        except tomllib.TOMLDecodeError:
            continue
        head = line[:m.start()]
        return line[len(head.rstrip()):]
    return ""


def _last_line(lines, at, end, key):
    """The last line of the value that starts at line `at`: a list or a text may go over several lines."""
    for i in range(at, end):
        try:
            tomllib.loads("\n".join(lines[at:i + 1]))
            return i
        except tomllib.TOMLDecodeError:
            continue
    raise ValueError("%s: a value whose end is not found: edit the file by hand" % key)


def _set(lines, first, end, key, v):
    """Set key between the lines first and end (one table, or what comes before the first table)."""
    new = None if v is None else "%s = %s" % (key, value(v))
    at = next((i for i in range(first, end) if re.match(r"\s*%s\s*=" % re.escape(key), lines[i])), None)
    if at is not None:
        last = _last_line(lines, at, end, key)
        lines[at:last + 1] = [] if new is None else [new + (_comment_of(lines[at]) if last == at else "")]
    elif new is not None:
        j = end   # after the last value: the comments and blank lines before the next table belong to that table
        while j > first and (not lines[j - 1].strip() or lines[j - 1].lstrip().startswith("#")):
            j -= 1
        if j == first:   # nothing but comments: they stay above
            j = end
            while j > first and not lines[j - 1].strip():
                j -= 1
        lines.insert(j, new)
    return "\n".join(lines)


def _heads(lines):
    return [i for i, x in enumerate(lines) if re.match(r"\s*\[", x)]


def set_key(text, key, v):
    """The text with the top-level key set to v (None: removed), the rest as it was."""
    lines = text.split("\n")
    return _set(lines, 0, next(iter(_heads(lines)), len(lines)), key, v)


def set_table_key(text, table, key, v):
    """The text with key of the top-level table [table] set to v (None: removed), the rest as it was; the table is
    added at the end when there is none. ValueError: the table is written another way (dotted keys, inline)."""
    lines = text.split("\n")
    heads = _heads(lines)
    at = next((i for i in heads if re.fullmatch(r"\s*\[\s*%s\s*\]\s*(#.*)?" % re.escape(table), lines[i])), None)
    if at is None:
        if re.search(r"(?m)^\s*%s\s*[.=]" % re.escape(table), text):
            raise ValueError("[%s] is written another way in this file: edit it by hand" % table)
        if v is None:
            return text
        while lines and not lines[-1].strip():
            lines.pop()
        return "\n".join(lines + ([""] if lines else []) + ["[%s]" % table, "%s = %s" % (key, value(v)), ""])
    return _set(lines, at + 1, next((i for i in heads if i > at), len(lines)), key, v)


def write(path, text, mode=0o644):
    """The file written at once (a reader never sees half of it), with the mode it had, else mode."""
    try:
        mode = os.stat(path).st_mode & 0o777
    except FileNotFoundError:
        pass
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix="." + os.path.basename(path)[:-5] + ".", suffix=".toml")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def create(path, text, mode=0o644):
    """A new file; FileExistsError when there is one already: what a person wrote is never replaced."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
    except BaseException:
        os.remove(path)   # the one just made
        raise


def yaml_left(path):
    """The roles and the settings were in YAML before: said when that file is there and the new one is not (what it says
    would be dropped in silence), None otherwise."""
    name = os.path.basename(path)
    old = name[:-5] + ".yaml"
    if os.path.exists(os.path.join(os.path.dirname(path), old)):
        return "%s is not read any more: write %s (TOML) in its place" % (old, name)
    return None
