"""What a reviewer would notice first, found by a script before anyone is asked: `flncli board pre KEY`. No model is used.

It also picks the lessons that fit the change. In flncli.json: "lessons": "lessons.md". A section of that file says when it applies:

    ## Dialogs over the lock screen
    when: **/card/**, showDialog

An entry with a / or a * is compared with the changed files, any other with the added lines.
"""
import datetime
import fnmatch
import re
import subprocess

import config
import explain
import loader

LIMITS = {"code_lines": 500, "open_days": 5, "need_tests_from": 20, **config.CFG.get("limits", {})}
TEST = re.compile(r"(^|/)(tests?|__tests__|spec|integration_test)/|[._-](test|spec)\.\w+$|(^|/)test_[^/]*$")
TEXT = re.compile(r"\.(md|txt|json|ya?ml|lock|svg|csv|arb|po|snap|xml|html?)$|(^|/)[^/]*\.g\.\w+$|\.freezed\.")


def git(repo, *args):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, timeout=60)
    return p.stdout.decode(errors="replace") if p.returncode == 0 else ""


def change(entry):
    """{"files": {path: added lines}, "added": text, "days": …} of everything since the branch left its base."""
    repo, base = entry["dir"], entry["base"]
    if base.startswith("-"):
        raise ValueError("bad base")
    start = git(repo, "merge-base", "HEAD", base).strip()
    if not start:
        raise ValueError(f"cannot compare {repo} with {base}. Do the folder and the branch exist?")
    files, added, path, head = {}, [], "", True
    for line in git(repo, "-c", "core.quotepath=off", "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/", "-U0", start).splitlines():
        if line.startswith("diff --git "):
            head, path = True, ""
        elif line.startswith("@@"):
            head = False
        elif head and line.startswith("+++ "):
            path = line[6:].rstrip("\t") if line.startswith("+++ b/") else ""
            if path:
                files[path] = 0
        elif not head and line.startswith("+") and path:
            files[path] += 1
            added.append(line[1:])
    new = [f for f in git(repo, "ls-files", "-z", "--others", "--exclude-standard").split("\0") if f]
    for f in new[:300]:
        try:
            with open(f"{repo}/{f}", "rb") as h:
                data = h.read(200_000)
        except OSError:
            continue
        lines = [] if b"\0" in data[:8000] else data.decode(errors="replace").splitlines()
        files[f] = len(lines)
        added += lines
    first = git(repo, "log", "--format=%cs", f"{start}..HEAD").split()
    return {"files": files, "added": "\n".join(added), "behind": int(git(repo, "rev-list", "--count", f"HEAD..{base}").strip() or 0),
            "open": git(repo, "status", "--porcelain").count("\n"), "since": first[-1] if first else ""}


def sections():
    """[(title, [conditions], text)] of the lessons file."""
    name = config.CFG.get("lessons")
    if not name:
        return []
    try:
        text = (config.ROOT / name).read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        raise ValueError(f"cannot read the lessons: {e}") from None
    out = []
    parts, depth = re.split(r"^(#{2,4}) ", text, flags=re.M)[1:], 0
    for level, part in zip(parts[::2], parts[1::2]):
        title, _, body = part.partition("\n")
        if out and depth and len(level) > depth and not re.search(r"^(?:<!-- *)?when: ", body, re.M):  # a heading inside a lesson
            out[-1] = (*out[-1][:2], f"{out[-1][2]}\n{level} {part}".strip())
            continue
        depth = 0
        when = re.search(r"^(?:<!-- *)?when: *(.+?)(?: *-->)?$", body, re.M)
        if when:
            depth = len(level)
            out.append((title.strip(), [x.strip() for x in when[1].split(",") if x.strip()], body.replace(when[0], "").strip()))
    return out


def lessons(c):
    """The lessons whose condition fits, with the reason. ** also matches no folder at all."""
    def hit(w):
        if "/" in w or "*" in w:
            return next((f for f in c["files"] if fnmatch.fnmatch("/" + f, "*/" + w.removeprefix("**/")) or fnmatch.fnmatch(f, w)), None)
        return w if w in c["added"] else None
    out = []
    for title, when, text in sections():
        why = next((h for h in map(hit, when) if h), None)
        if why:
            out.append({"title": title, "why": why, "text": text})
    return out


def checks(item, prs):
    """(a list for the item's `checks`, the change of each repo)"""
    out, seen = [], []

    def add(id_, name, ok, note=""):
        out.append({"id": f"pre-{id_}", "name": name, "ok": bool(ok), "note": note})
    for n, e in enumerate(item.get("repos") or []):
        c, name = change(e), e.get("name") or e["dir"].rstrip("/").split("/")[-1]
        seen.append(c)
        code = sum(v for f, v in c["files"].items() if not TEST.search(f) and not TEXT.search(f))
        tests = sum(v for f, v in c["files"].items() if TEST.search(f))
        add(f"tests-{n}", f"{name}: tests came with the change" if tests else f"{name}: no tests", tests or code < LIMITS["need_tests_from"], f"{code} code lines, {tests} test lines" if tests or code >= LIMITS["need_tests_from"] else f"{code} code lines. A small change, so allowed")
        days = (datetime.date.today() - datetime.date.fromisoformat(c["since"])).days if c["since"] else 0
        big = code > LIMITS["code_lines"] or days > LIMITS["open_days"] and code > LIMITS["code_lines"] // 2
        folders = {}
        for f, v in c["files"].items():
            folders[f.rsplit("/", 1)[0]] = folders.get(f.rsplit("/", 1)[0], 0) + v
        most = ", ".join(f"{k} {v}" for k, v in sorted(folders.items(), key=lambda x: -x[1])[:4])
        add(f"size-{n}", f"{name}: small enough to review", not big, f"{code} code lines, open {days} days" + (f". Which part could go in alone? {most}" if big else ""))
        add(f"base-{n}", f"{name}: has the newest base", c["behind"] == 0, f"{c['behind']} commits behind {e['base']}" if c["behind"] else "")
        if c["open"]:
            add(f"open-{n}", f"{name}: everything is committed", False, f"{c['open']} files not committed")
        missing = explain.left(explain.patch(e), [x for x in item.get("explain") or [] if x["repo"] == e["dir"]])
        add(f"explain-{n}", f"{name}: every changed line is explained", not missing, "; ".join(missing)[:600])
    gaps = explain.gaps(item)
    add("explained", "What was done is explained", not gaps, "; ".join(f"{g} ({explain.WHERE[g]})" for g in gaps))
    refs = item.get("pr") or []
    for p in [p for p in prs if p["ref"] in ([refs] if isinstance(refs, str) else refs)]:
        ref = p["ref"].split("/")[-1]
        add(f"ci-{ref}", f"{ref}: CI", p["ci"] not in ("FAILURE", "ERROR"), str(p["ci"] or "none").lower())
        add(f"conflict-{ref}", f"{ref}: no conflict", not p["conflict"])
        add(f"threads-{ref}", f"{ref}: comments answered", not p["threads"], f"{p['threads']} open" if p["threads"] else "")
        if p.get("body_at") and p.get("commit_at"):
            add(f"body-{ref}", f"{ref}: description is newer than the last commit", p["body_at"] >= p["commit_at"], "" if p["body_at"] >= p["commit_at"] else "read it again: does it still say what the change does?")
    return out, seen


def words(rule, text):
    """Check a message against the module Work's "text_rules" in flncli.json: {"message": {"start": "@", "lines": 5, "chars": 600, "never": ["maybe"]}}"""
    rules = loader.setting("work.text_rules")
    if rule not in rules:
        raise ValueError(f"no text rule {rule!r}. Known: {', '.join(rules) or 'none'}")
    r, out = rules[rule], []
    if r.get("start") and not text.startswith(r["start"]):
        out.append(f"must start with {r['start']}")
    n = len([x for x in text.splitlines() if x.strip()])
    if r.get("lines") and n > r["lines"]:
        out.append(f"{n} lines, at most {r['lines']}")
    if r.get("chars") and len(text) > r["chars"]:
        out.append(f"{len(text)} characters, at most {r['chars']}")
    out += [f"must contain: {w}" for w in r.get("must", []) if w not in text]
    out += [f"must not contain: {w}" for w in r.get("never", []) if w.lower() in text.lower()]
    return out
