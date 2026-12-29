"""Where the next questions about a project start: a repository the user works in, and one file there. No model, only reading.

By chance, but weighted: a repository counts once for each item and PR of the user in it, and a file is taken from what changed
lately, one time in three from the documents. The key of a set is made from its place, so the same place never comes twice.
"""
import hashlib
import random
import re
import subprocess
from pathlib import Path

import config
import explain

CODE = set("c cc clj cpp cs dart ex go graphql h hpp java js jsx kt mjs php proto py rb rs scala sh sql svelte swift tf ts tsx vue".split())
DOCS = set("adoc md mdx rst".split())
# hidden folders, code of others, tests, and texts that say nothing about how the project works
DULL = re.compile(r"(^|/)(\.|(node_modules|vendor|third_party|dist|build|tests?|__tests__|mocks?|__mocks__|fixtures|testdata|e2e)/|test_|(changelog|license|code_of_conduct|contributing|security|claude|agents|gemini|skill)\.)|[._](test|spec|stories|d|config)\.\w+$", re.I)
SMALL, LARGE = 1_500, 80_000  # characters. A smaller file has no rule in it, a larger one is mostly data
LATELY, COMMITS = "120.days", "300"


def _git(folder, *args):
    try:
        return explain.git(str(folder), *args, ok=(0, 1))
    except (ValueError, OSError, subprocess.SubprocessError):
        return ""


def _checkout(folder):
    """The repository that this folder or worktree belongs to, or None."""
    common = Path(_git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir").strip() or ".")
    return common.parent if common.name == ".git" else Path(folder) if common.is_absolute() else None


def _name(folder):
    """`owner/name` of its remote, else the name of its folder."""
    m = re.search(r"([\w.-]+/[\w.-]+?)(\.git)?/?$", _git(folder, "config", "--get", "remote.origin.url").strip())
    return m[1] if m else folder.name


def repos(items, prs=()):
    """{folder: (its name, how often the user works there)}. Without any trace of work: every repository in the work folder."""
    near = [p for p in (config.WORK, *sorted(config.WORK.iterdir())) if (p / ".git").exists()] if config.WORK.is_dir() else []
    names = {p: _name(p) for p in near}
    by_name = {**{p.name: p for p in names}, **{n: p for p, n in names.items()}}
    count, known = {}, {}

    def seen(p):
        if p:
            count[p] = count.get(p, 0) + 1
    for c in items:
        here = set()
        for d in {str(r.get("dir") or "") for r in c.get("repos") or []} - {""}:
            if d not in known:
                known[d] = _checkout(d) or by_name.get(Path(d).name)  # the worktree of a finished task is often gone
            here.add(known[d])
        own = c.get("pr") or []
        here |= {by_name.get(r.partition("#")[0]) for r in ([own] if isinstance(own, str) else own)}
        for p in here:
            seen(p)
    for r in prs:
        seen(by_name.get(r.partition("#")[0]))
    return {p: (names.get(p) or _name(p), n) for p, n in (count or dict.fromkeys(near, 1)).items()}


def _good(folder, path):
    f = folder / path
    if DULL.search(path) or explain.GENERATED.search(path) or f.suffix[1:].lower() not in CODE | DOCS:
        return False
    try:
        return f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(folder.resolve()) and SMALL <= f.stat().st_size <= LARGE
    except OSError:
        return False


def places(folder, rng=random):
    """Files of this repository in a random order, the ones that change often first."""
    said = _git(folder, "-c", "core.quotepath=off", "log", "-n", COMMITS, f"--since={LATELY}", "--no-merges", "--name-only", "--format=%x00")
    commits = [fs for block in said.split("\0") if (fs := [f for f in block.splitlines() if f and _good(folder, f)])]
    all_ = [f for f in _git(folder, "ls-files", "-z").split("\0") if f and _good(folder, f)]
    is_doc = lambda f: f.rsplit(".", 1)[-1].lower() in DOCS
    code = [f for fs in commits if (f := rng.choice(fs)) and not is_doc(f)] or [f for f in all_ if not is_doc(f)]  # one of each commit, so that a huge one does not decide
    docs = [f for f in all_ if is_doc(f)]
    rng.shuffle(code)
    rng.shuffle(docs)
    while code or docs:
        yield (docs if docs and (not code or rng.random() < 1 / 3) else code).pop()


def key(name, place):
    return "project-" + hashlib.sha1(f"{name}:{place}".encode()).hexdigest()[:10]


def pick(items, prs, used, rng=random):
    """{"key", "name", "dir", "place"} of a place that was not asked about yet, or None. `used` says whether a key was."""
    left = repos(items, prs)
    while left:
        folder = rng.choices(list(left), [n for _, n in left.values()])[0]
        name, _ = left.pop(folder)
        for place in places(folder, rng):
            if not used(k := key(name, place)):
                return {"key": k, "name": name, "dir": str(folder), "place": place}
    return None
