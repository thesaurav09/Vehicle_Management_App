#!/usr/bin/env python3
"""
fix_imports.py - repair Python imports after files or folders were moved.

Run it from the folder your app is started from (the "import root": the folder where
`uvicorn app.main:app` or `python -m app.main` works):

    python fix_imports.py            # dry run: only shows what it would change
    python fix_imports.py --apply    # writes the changes

How it decides
  An import is "broken" when its module is neither one of your project's files nor an
  installed / standard-library package. For each broken import it looks for the module's
  new location inside the project:
    1. the same path written with different upper/lower case,
    2. the same path, now inside another folder (services.x -> app.services.x),
    3. the same file or folder name somewhere else.
  It rewrites an import only when exactly ONE candidate exists and, for
  `from X import a, b`, that candidate really defines a and b. Anything uncertain is
  listed for you instead of being changed. pip packages and the standard library are
  never touched. Commit your work first, so `git checkout .` can undo it.
"""
import argparse
import ast
import importlib.util
import os
import re
import sys
from collections import defaultdict

SKIP_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "env", "ENV", "__pycache__", "node_modules",
    "site-packages", "build", "dist", ".tox", ".mypy_cache", ".pytest_cache", ".idea",
    ".vscode", ".eggs",
}
CONFIG_EXT = {".yml", ".yaml", ".toml", ".cfg", ".ini", ".sh", ".env", ".json"}
CONFIG_NAMES = {"Dockerfile", "Procfile", "Makefile"}


# ---------------------------------------------------------------- project scan

def walk(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if d not in SKIP_DIRS and not d.endswith(".egg-info")
        )
        yield dirpath, filenames


def read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def collect_modules(root):
    """known: dotted module/package name -> path. no_init: folders with .py but no __init__.py."""
    known = {}
    no_init = []
    for dirpath, filenames in walk(root):
        rel = os.path.relpath(dirpath, root)
        parts = [] if rel == "." else rel.split(os.sep)
        if not all(p.isidentifier() for p in parts):
            continue
        pys = [f for f in filenames if f.endswith(".py")]
        if parts and pys and "__init__.py" not in pys:
            no_init.append(rel)
        for f in pys:
            mod_parts = parts if f == "__init__.py" else parts + [f[:-3]]
            if not mod_parts or not all(p.isidentifier() for p in mod_parts):
                continue
            known[".".join(mod_parts)] = dirpath if f == "__init__.py" else os.path.join(dirpath, f)
            for i in range(1, len(parts) + 1):  # parent folders are importable too
                known.setdefault(".".join(parts[:i]), os.path.join(root, *parts[:i]))
    return known, sorted(no_init)


def defined_names(path):
    """(names a module defines or re-exports, has `from x import *`)."""
    init = os.path.join(path, "__init__.py") if os.path.isdir(path) else path
    names, wildcard = set(), False
    if not os.path.isfile(init):
        return names, wildcard
    try:
        tree = ast.parse(read(init).lstrip("﻿"))
    except Exception:
        return names, True  # cannot tell, so do not block a match

    def scan(body):
        nonlocal wildcard
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name):
                            names.add(n.id)
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                if isinstance(node.target, ast.Name):
                    names.add(node.target.id)
            elif isinstance(node, ast.Import):
                for a in node.names:
                    names.add((a.asname or a.name).split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                for a in node.names:
                    if a.name == "*":
                        wildcard = True
                    else:
                        names.add(a.asname or a.name)
            elif isinstance(node, ast.If):
                scan(node.body)
                scan(node.orelse)
            elif isinstance(node, ast.Try):
                scan(node.body)
                for h in node.handlers:
                    scan(h.body)
                scan(node.orelse)
                scan(node.finalbody)

    scan(tree.body)
    return names, wildcard


def provides(dotted, names, known, cache):
    path = known[dotted]
    if path not in cache:
        cache[path] = defined_names(path)
    defined, wildcard = cache[path]
    for n in names:
        if n == "*" or wildcard or n in defined or (dotted + "." + n) in known:
            continue
        return False
    return True


def find_candidates(old, names, known, cache):
    low = old.lower()
    tiers = [
        [k for k in known if k.lower() == low and k != old],           # different letter case
        [k for k in known if k.endswith("." + old)],                   # now inside another folder
        [k for k in known if k.split(".")[-1] == old.split(".")[-1]],  # same name elsewhere
    ]
    for tier in tiers:
        if names is not None:
            tier = [k for k in tier if provides(k, names, known, cache)]
        if tier:
            return sorted(tier)
    return []


def is_broken(name, known, local_tops, status_cache):
    if name in known:
        return False
    top = name.split(".")[0]
    if top in local_tops:
        return True  # looks like one of your packages, but that path no longer exists
    if top not in status_cache:
        try:
            status_cache[top] = importlib.util.find_spec(top) is not None
        except (ImportError, ValueError, AttributeError):
            status_cache[top] = False
    return not status_cache[top]


# ---------------------------------------------------------------- rewriting

def apply_edit(lines, edit):
    """Rewrite one import on its own lines. Returns True if the text was changed."""
    kind, first, last, old, new, asname = edit
    if kind == "from":
        pat = re.compile(r"(\bfrom\s+)" + re.escape(old) + r"(\s+import\b)")
        repl = lambda m: m.group(1) + new + m.group(2)
    else:
        pat = re.compile(r"(?<![\w.])" + re.escape(old) + r"(?![\w.])")
        text = new if asname else "%s as %s" % (new, old)  # keep the name the code uses
        repl = lambda m: text
    for i in range(first - 1, last):
        code, hash_, comment = lines[i].partition("#")
        new_code, n = pat.subn(repl, code, count=1)
        if n:
            lines[i] = new_code + hash_ + comment
            return True
    return False


def describe(kind, mod, names):
    return "from %s import %s" % (mod, ", ".join(names)) if kind == "from" else "import " + mod


# ---------------------------------------------------------------- config files

def scan_configs(root, olds):
    pats = []
    for old in olds:
        if "." in old:
            pats.append(re.compile(r"(?<![\w.])" + re.escape(old) + r"(?!\w)"))
            pats.append(re.compile(r"(?<![\w.])" + re.escape(old.replace(".", "/")) + r"(?!\w)"))
        else:
            pats.append(re.compile(r"(?<![\w./-])" + re.escape(old) + r"(?=[:/])"))
    hits = []
    for dirpath, filenames in walk(root):
        for f in filenames:
            if f not in CONFIG_NAMES and os.path.splitext(f)[1] not in CONFIG_EXT:
                continue
            p = os.path.join(dirpath, f)
            try:
                if os.path.getsize(p) > 1_000_000:
                    continue
                text = read(p)
            except (OSError, UnicodeDecodeError):
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if any(pt.search(line) for pt in pats):
                    hits.append((os.path.relpath(p, root), n, line.strip()))
    return hits


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="Repair Python imports after files were moved.")
    ap.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    ap.add_argument("--root", default=".", help="folder the app is started from (default: here)")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    here = os.path.dirname(os.path.abspath(__file__))
    # keep this script's folder and the project out of the search path, so your own
    # modules are never mistaken for installed packages
    sys.path[:] = [p for p in sys.path
                   if os.path.abspath(p or os.getcwd()) not in (here, os.getcwd(), root)]

    known, no_init = collect_modules(root)
    local_tops = {k.split(".")[0] for k in known}
    cache, status_cache = {}, {}

    edits = defaultdict(list)          # file -> [edit tuples]
    fixes = []                         # (rel, line, old text, new text)
    manual = []                        # (rel, line, text, reason)
    missing = defaultdict(list)        # module -> [(rel, line)]
    problems = []

    files = []
    for dirpath, filenames in walk(root):
        files += [os.path.join(dirpath, f) for f in sorted(filenames) if f.endswith(".py")]

    for path in files:
        rel = os.path.relpath(path, root)
        try:
            src = read(path)
            tree = ast.parse(src.lstrip("﻿"))
        except UnicodeDecodeError:
            problems.append("%s: not UTF-8, skipped" % rel)
            continue
        except SyntaxError as e:
            problems.append("%s: cannot parse (%s, line %s), skipped" % (rel, e.msg, e.lineno))
            continue

        for node in ast.walk(tree):
            items = []
            if isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    items.append(("from", node.module, [a.name for a in node.names], None))
            elif isinstance(node, ast.Import):
                items += [("import", a.name, None, a.asname) for a in node.names]
            for kind, mod, names, asname in items:
                if not is_broken(mod, known, local_tops, status_cache):
                    continue
                cands = find_candidates(mod, names, known, cache)
                text = describe(kind, mod, names)
                if len(cands) > 1:
                    manual.append((rel, node.lineno, text,
                                   "several possible new locations: " + ", ".join(cands)))
                elif not cands:
                    loose = find_candidates(mod, None, known, cache) if names else []
                    if loose:  # the file moved, but it does not define everything imported from it
                        manual.append((rel, node.lineno, text,
                                       "found %s, but it does not define all of: %s"
                                       % (", ".join(loose), ", ".join(names))))
                    else:
                        missing[mod].append((rel, node.lineno))
                elif kind == "import" and asname is None and "." in mod:
                    manual.append((rel, node.lineno, text,
                                   "plain dotted import: change it by hand to "
                                   "'from %s import %s' (new path: %s)"
                                   % (cands[0].rsplit(".", 1)[0], mod.rsplit(".", 1)[1], cands[0])))
                else:
                    edits[path].append((kind, node.lineno, node.end_lineno, mod, cands[0], asname))
                    fixes.append((rel, node.lineno, text, describe(kind, cands[0], names)
                                  + (" as %s" % mod if kind == "import" and asname is None else "")))

    # apply (or just test) the edits
    changed_files = 0
    for path, file_edits in edits.items():
        rel = os.path.relpath(path, root)
        src = read(path)
        lines = src.splitlines(keepends=True)
        for e in file_edits:
            if not apply_edit(lines, e):
                manual.append((rel, e[1], describe(e[0], e[3], None),
                               "could not be rewritten automatically (new path: %s)" % e[4]))
                fixes[:] = [f for f in fixes if not (f[0] == rel and f[1] == e[1])]
        new_src = "".join(lines)
        if new_src == src:
            continue
        try:
            ast.parse(new_src.lstrip("﻿"))
        except SyntaxError:
            problems.append("%s: rewrite would break the file, left unchanged" % rel)
            fixes[:] = [f for f in fixes if f[0] != rel]
            continue
        changed_files += 1
        if args.apply:
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(new_src)

    # report
    verb = "Fixed" if args.apply else "Would fix"
    print("Import root: %s" % root)
    print("Python files scanned: %d" % len(files))
    print()
    print("%s %d import(s) in %d file(s):" % (verb, len(fixes), changed_files))
    for rel, ln, old, new in sorted(fixes):
        print("  %s:%d\n      %s\n   -> %s" % (rel, ln, old, new))
    if not fixes:
        print("  (nothing)")

    if manual:
        print("\nNeeds a manual look (%d):" % len(manual))
        for rel, ln, text, why in sorted(manual):
            print("  %s:%d  %s\n      %s" % (rel, ln, text, why))

    if missing:
        print("\nNot found anywhere in the project (%d module name(s)):" % len(missing))
        for mod in sorted(missing):
            rel, ln = missing[mod][0]
            more = " (+%d more)" % (len(missing[mod]) - 1) if len(missing[mod]) > 1 else ""
            print("  %-30s first used at %s:%d%s" % (mod, rel, ln, more))
        print("  If one of these is a normal pip package, it just is not installed in this Python:")
        print("  install it or ignore it. Otherwise the file was renamed or deleted.")

    olds = sorted({e[3] for fe in edits.values() for e in fe})
    hits = scan_configs(root, olds) if olds else []
    if hits:
        print("\nConfig / workflow lines that may still use an OLD path (change by hand):")
        for rel, ln, line in hits[:25]:
            print("  %s:%d  %s" % (rel, ln, line[:110]))

    if no_init:
        print("\nFolders with .py files but no __init__.py (add an empty one if imports "
              "still fail in tests, packaging or CI):")
        for d in no_init:
            print("  " + d)

    for p in problems:
        print("\nWARNING: " + p)

    if fixes and not args.apply:
        print("\nDry run only. Run again with --apply to write these changes.")


if __name__ == "__main__":
    main()
