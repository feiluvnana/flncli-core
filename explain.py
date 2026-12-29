"""Explanations: why each changed line is there, and what the assistant did.

A note belongs to the changed lines themselves, not to a line number: `flncli board explain` stores the code it was
written for. When the change moves, the note moves with it. When that code changed, the note counts as outdated and its
new lines count as not explained. It never lands on other lines.
"""
import json
import os
import re
import subprocess
from pathlib import Path

import config

MAX_FILE = 500_000  # larger than this freezes the page
MAX_LINES = {"explain_lines": 10, **config.CFG.get("limits", {})}["explain_lines"]  # one note may cover this many changed lines
GENERATED = re.compile(r"\.(g|gen|freezed|generated)\.\w+$|\.(lock|snap)$|\.min\.(js|css)$|(^|/)(package-lock\.json|pnpm-lock\.yaml|npm-shrinkwrap\.json|go\.sum)$|routes\.g\.")


def git(repo, *args, ok=(0,)):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, timeout=60,
                       env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})  # read only, so it never collides with git at work
    if p.returncode not in ok:
        raise ValueError(p.stderr.decode(errors="replace").strip()[:300])
    return p.stdout.decode(errors="replace")


def patch(entry):
    """The change as one unified diff, from where the branch left its base to the working tree: committed, uncommitted and new files."""
    repo, base = entry["dir"], entry["base"]
    if base.startswith("-"):
        raise ValueError("bad base")
    start = git(repo, "merge-base", "HEAD", base).strip()
    flags = ("--no-color", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/", "-M", "-U6")
    out = [git(repo, "-c", "core.quotepath=off", "diff", *flags, start)]
    new = [f for f in git(repo, "ls-files", "-z", "--others", "--exclude-standard").split("\0") if f and not (Path(repo) / f).is_symlink()]
    for f in new[:300]:  # links placed by a harness (CLAUDE.md and so on) are not changes
        out.append(f"diff --git a/{f} b/{f}\nnew file mode 100644\n")
        try:
            data = (Path(repo) / f).read_bytes() if os.path.getsize(os.path.join(repo, f)) <= MAX_FILE else None
        except OSError:
            continue
        if data is None or b"\0" in data[:8000]:
            out.append("Binary files differ\n" if data else "Binary files (too large to show)\n")
        elif data:
            lines = data.decode(errors="replace").split("\n")
            end = [] if lines[-1] else [lines.pop()]
            out.append(f"--- /dev/null\n+++ b/{f}\n@@ -0,0 +1,{len(lines)} @@\n" + "".join(f"+{x}\n" for x in lines) + ("" if end else "\\ No newline at end of file\n"))
    if len(new) > 300:
        out.append(f"diff --git a/more b/more\nBinary files: {len(new) - 300} more new files are not shown\n")
    return "".join(out)


def parse(text):
    """{file: {"whole": why one note is enough, "rows": [(sign, number, code, hunk)]}} with the lines around the changes too. The page reads names the same way."""
    out, f, todo = {}, None, [0, 0]
    hunk = old = new = 0
    for l in text.split("\n"):
        if todo[0] > 0 or todo[1] > 0:
            sign, code = l[:1], l[1:]
            if sign == "+":
                f["rows"].append(("+", new, code, hunk))
                new, todo[1] = new + 1, todo[1] - 1
            elif sign == "-":
                f["rows"].append(("-", old, code, hunk))
                old, todo[0] = old + 1, todo[0] - 1
            elif sign != "\\":
                f["rows"].append((" ", new, code, hunk))
                old, new, todo = old + 1, new + 1, [todo[0] - 1, todo[1] - 1]
        elif l.startswith("diff --git "):
            name = l[11:].split(" b/")[-1]
            f = out[name] = {"whole": "generated" if GENERATED.search(name) else "", "rows": []}
        elif f is not None and (m := re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", l)):
            old, new, hunk = int(m[1]), int(m[3]), hunk + 1
            todo = [int(m[2] or 1), int(m[4] or 1)]
        elif f is not None and l.startswith("deleted file"):
            f["whole"] = "deleted"
        elif f is not None and l.startswith("Binary"):
            f["whole"] = "binary"
        elif f is not None and l.startswith("rename from"):
            f["note"] = "renamed"
    for f in out.values():
        if not f["whole"] and not changed(f["rows"]):
            f["whole"] = f.get("note") or "no lines"  # new permissions, only blank lines, an empty file
    return out


def changed(rows):
    """Positions of the changed lines. A blank line needs no note."""
    return [n for n, (sign, _, code, _) in enumerate(rows) if sign != " " and code.strip()]


def around(rows, first, last):
    """The nearest lines with text before and after, inside the same hunk."""
    near = lambda steps, hunk: next((rows[n][2].strip() for n in steps if rows[n][3] == hunk and rows[n][2].strip()), "")
    return near(range(first - 1, -1, -1), rows[first][3]), near(range(last + 1, len(rows)), rows[last][3])


def places(rows, code):
    """Every run of changed lines that is exactly this code, as lists of positions."""
    at = changed(rows)
    text = [rows[n][0] + rows[n][2] for n in at]
    return [at[n:n + len(code)] for n in range(len(at) - len(code) + 1) if text[n:n + len(code)] == code]


def settle(rows, notes):
    """{id of a note: the positions it explains}. A note that fits nowhere for certain is left out."""
    found = []
    for x in notes:
        options = places(rows, x["code"])
        for at in options:
            before, after = around(rows, at[0], at[-1])
            same = [w for w, was in ((before, x["before"]), (after, x["after"])) if w == was]
            moved = x["only"] and len(options) == 1 and len("".join(x["code"])) > 25  # the only such code then and now, so it is the same code
            if len(same) == 2 or any(re.search(r"\w", w) for w in same) or moved:
                found.append((-len(same), abs(rows[at[0]][1] - x["line"]), x["id"], at))
    out, used = {}, set()
    for _, _, id_, at in sorted(found):  # two notes never explain the same place when the same code is there twice
        if id_ not in out and not used & set(at):
            out[id_] = at
            used |= set(at)
    return out


def spans(rows, at):
    """Positions as short text: 10-14, 20, removed 7-9."""
    out = []
    for sign, word in (("+", ""), ("-", "removed ")):
        run = []
        for n in [*(rows[n][1] for n in at if rows[n][0] == sign), None]:
            if run and (n is None or n > run[1] + 1):
                out.append(word + (f"{run[0]}-{run[1]}" if run[1] > run[0] else str(run[0])))
                run = []
            if n is not None:
                run = [run[0], n] if run else [n, n]
    return ", ".join(out)


def placed(text, notes):
    """What the page and the checks need, for each file of the change:
    {"notes": [{"id", "text", "why", "for", "rows": ["n10", "o7"]}], "whole": [notes], "old": [notes whose code changed], "missing": ["n12"], "at": "12, removed 7"}"""
    out, say = {}, lambda x: {k: x[k] for k in ("text", "why", "for") if x.get(k)}
    for name, f in parse(text).items():
        rows, mine = f["rows"], [x for x in notes if x["file"] == name]
        mark = lambda n: ("n" if rows[n][0] == "+" else "o") + str(rows[n][1])
        spot = settle(rows, [x for x in mine if not x.get("whole")])
        whole = [x for x in mine if x.get("whole") and x["whole"] == f["whole"]]
        seen = {n for at in spot.values() for n in at}
        left_ = [] if whole else [n for n in changed(rows) if n not in seen]
        out[name] = {"notes": [{"id": x["id"], **say(x), "rows": [mark(n) for n in spot[x["id"]]]} for x in mine if x["id"] in spot],
                     "whole": [say(x) for x in whole],
                     "old": [{**say(x), "code": x.get("code", [])[:6]} for x in mine if x["id"] not in spot and x not in whole],
                     "missing": [mark(n) for n in left_],
                     "at": "" if whole else "the whole file" if f["whole"] and (left_ or not rows) else spans(rows, left_)}
    return out


def left(text, notes):
    """The changed lines that nothing explains, one line for each file."""
    return [f"{name}: {x['at']}" + (f" ({len(x['old'])} outdated note{'s' if len(x['old']) > 1 else ''})" if x["old"] else "")
            for name, x in placed(text, notes).items() if x["at"]]


def add(text, repo, old, new):
    """The notes of the item after new ones for one repo came in. Raises ValueError, and then nothing is saved."""
    files, bad, fresh = parse(text), [], []
    ids = max([int(x["id"][1:]) for x in old] or [0])
    for x in new:
        name, where = str(x.get("file") or ""), str(x.get("lines") or "").strip()
        said, why, answers = (str(x.get(k) or "").strip() for k in ("what", "why", "for"))
        f, label = files.get(name), f"{name}:{where}"
        if f is None:
            bad.append(f"{name or 'a note without file'}: not part of this change")
            continue
        if not said or not why or why == said:
            bad.append(f"{label}: say what this change does (what) and what it is for (why), not the code in other words")
            continue
        note, rows = {"file": name, "repo": repo, "text": said, "why": why, **({"for": answers} if answers else {})}, f["rows"]
        if not where:
            if not f["whole"]:
                bad.append(f"{name}: say which lines. One note for a whole file is only for a deleted, generated, binary or renamed file")
                continue
            note["whole"] = f["whole"]
        else:
            m = re.fullmatch(r"(\d+)(?:-(\d+))?", where)
            if not m:
                bad.append(f"{label}: write lines as 10 or 10-24")
                continue
            a, b, sign = int(m[1]), int(m[2] or m[1]), "-" if x.get("side") == "old" else "+"
            at = [n for n in changed(rows) if rows[n][0] == sign and a <= rows[n][1] <= b]
            if not at:
                bad.append(f"{label}: no changed line there" + ("" if sign == "-" else '. For removed lines add "side": "old"'))
                continue
            first = at[0]
            while sign == "+" and first and rows[first - 1][0] == "-" and rows[first - 1][3] == rows[first][3]:
                first -= 1  # the removed lines that these replace belong to them
            for start in (first, at[0]):  # too many removed lines get notes of their own ("side": "old")
                part = [n for n in changed(rows) if start <= n <= at[-1]]
                if len(part) <= MAX_LINES:
                    break
            at = part
            if len(at) > MAX_LINES or len({rows[n][3] for n in at}) > 1:
                bad.append(f"{label}: {len(at)} changed lines in one note. Explain each part that does one thing by itself, at most {MAX_LINES} lines and not across separate places")
                continue
            before, after = around(rows, at[0], at[-1])
            code = [rows[n][0] + rows[n][2] for n in at]
            note.update(code=code, line=rows[at[0]][1], before=before, after=after, only=len(places(rows, code)) == 1)
        ids += 1
        fresh.append({"id": f"e{ids}", **note})
    if bad:
        raise ValueError("nothing saved. " + "; ".join(bad))
    keep = []
    for name, f in files.items():  # new notes replace those on the same lines, and what was outdated in that file
        mine, now = ([x for x in some if x["repo"] == repo and x["file"] == name] for some in (old, fresh))
        if now:
            spot = settle(f["rows"], [x for x in mine if not x.get("whole")])
            taken = {n for at in settle(f["rows"], [x for x in now if not x.get("whole")]).values() for n in at}
            mine = [x for x in mine if x["id"] in spot and not taken & set(spot[x["id"]])]
        keep += mine + now
    return [x for x in old if x["repo"] != repo] + keep


WHERE = {"What your assistant did, and why": "did", "Why this is your turn": "why", "Why this text should be sent": "send.why", "What was done about your comments": "comments[].reply",
         "Why each review finding matters, and what was done about it": "review[].why, review[].fix"}


def _sign(entry):
    return json.dumps(entry, sort_keys=True, default=str)


def patches(c):
    """{sign of a repo entry: its change} of one item, for `unsaid`. None for one that cannot be read."""
    out = {}
    for e in c.get("repos") if isinstance(c.get("repos"), list) else []:
        try:
            out[_sign(e)] = patch(e)
        except (KeyError, TypeError, OSError, ValueError, subprocess.SubprocessError):
            out[_sign(e)] = None
    return out


def unsaid(c, known=None):
    """What stops an item from going to the user as code to read: changed lines and review findings that nothing explains."""
    out = [f"the finding {x.get('id') or x.get('text', '')[:40]!r} needs why (why it matters){' and fix (what you did about it, and why so)' if answered(x) else ''}" for x in c.get("review") or [] if not told(x)]
    for e in c.get("repos") or []:
        try:
            text = known[_sign(e)] if known and _sign(e) in known else patch(e)
            if text is None:
                continue
            out += [f"{Path(e['dir']).name}: {x}" for x in left(text, [n for n in c.get("explain") or [] if n["repo"] == e["dir"]])]
        except (KeyError, OSError, ValueError, subprocess.SubprocessError):
            continue  # a change that cannot be read cannot be shown either, and the page says so
    return out


def answered(x):
    return str(x.get("status") or "open").strip().lower() not in ("open", "new")


def told(x):
    """Does a review finding say why it matters, and once it is settled what was done about it?"""
    return bool(x.get("why") and (x.get("fix") or not answered(x)))


def gaps(c):
    """What an item does not explain yet: what the assistant did, why the user must act, why a text is worth sending."""
    if c.get("kind") in ("practice", "news") or c.get("run") or c.get("auto") or c.get("skipped") or c.get("stage") == "candidate" or c["key"].startswith("routine-"):
        return []
    did, why, send, reply, found = WHERE
    done, out = c.get("stage") == "done", []
    worked = any(c.get(k) for k in ("repos", "draft", "send", "review", "tests")) or bool(c.get("seen")) and not done
    if worked and not c.get("did") and not (c.get("turn") == "claude" and c.get("now")):
        out.append(did)
    from_github = c.get("stage") == "ready" and c.get("pr") and not c.get("hold")  # GitHub decides the action, and the page explains it
    if c.get("turn", "you") == "you" and not done and not c.get("why") and not from_github and (worked or c.get("from") != "You"):
        out.append(why)
    if c.get("send") and not c["send"].get("why"):
        out.append(send)
    if any(isinstance(x, dict) and x.get("status") == "done" and not x.get("reply") for x in c.get("comments") or []):
        out.append(reply)
    if not done and not all(told(x) for x in c.get("review") or [] if isinstance(x, dict)):
        out.append(found)
    return out
