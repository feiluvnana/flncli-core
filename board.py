#!/usr/bin/env python3
"""The local page, and the commands that read and write what it shows.

  flncli board start [--port N]        start the page in the background and print its URL
  flncli board stop                    stop the page this tool started
  flncli board put KEY < patch.json    merge into one item. Lists with ids merge by id; null removes a field
  flncli board judge KEY QID pass|partial|wrong < feedback.txt   mark the last answer
  flncli board practice [topic]        start a new practice and print what to repeat and the weak subjects
  flncli board answer KEY QID < answer.txt     save an answer given in the chat
  flncli board wait [KEY] [--seconds N]   wait for input from the page, print it as JSON
  flncli board show KEY | list         read the state

State: <state_dir>/<KEY>.json. The page listens on 127.0.0.1 only and checks Host and a
per-start token. GitHub is only read.
"""
import argparse
import ast
import contextlib
import datetime
import hmac
import http.server
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True
import agents  # noqa: E402
import config  # noqa: E402
import practice  # noqa: E402
import recap  # noqa: E402
import stats  # noqa: E402
import system  # noqa: E402
import watch  # noqa: E402

HERE = Path(__file__).resolve()
SD = config.STATE
_lang = HERE.with_name("lang") / f"{config.CFG.get('interface', 'en')}.json"
LANG = json.loads(_lang.read_text()) if _lang.exists() else {}  # English needs no file
PIDFILE = SD / ".board.pid"
LISTEN = SD / ".listening"  # fresh only while `wait` runs
KEY_RE = re.compile(r"^[A-Za-z0-9][\w.-]{0,79}$")
MAX_FILE, MAX_DIFF = 500_000, 4_000_000  # larger than this freezes the page
QUERY = """{viewer{open:pullRequests(states:OPEN,first:30,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{
number title url isDraft updatedAt createdAt reviewDecision mergeable mergeStateStatus repository{nameWithOwner}
reviewThreads(first:100){nodes{isResolved}}
comments(last:5){nodes{createdAt author{__typename login}}} reviews(last:5){nodes{createdAt state author{__typename login}}}
commits(last:1){nodes{commit{oid statusCheckRollup{state}}}}}}
login
merged:pullRequests(states:MERGED,first:30,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{number title mergedAt repository{nameWithOwner}}}}
assigned:search(query:"is:open is:issue assignee:@me archived:false",type:ISSUE,first:50){nodes{... on Issue{
number title url repository{nameWithOwner}}}}
asked:search(query:"is:open is:pr review-requested:@me archived:false",type:ISSUE,first:30){nodes{... on PullRequest{
number title url createdAt additions author{login} repository{nameWithOwner}}}}}"""


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


@contextlib.contextmanager
def locked(key):
    """Read and write one item under a lock, so the page and the commands never lose each other's changes."""
    if not KEY_RE.match(key):
        raise ValueError(f"KEY may only contain letters, digits and . _ -: {key!r}")
    SD.mkdir(parents=True, exist_ok=True)
    path = SD / f"{key}.json"
    with system.lock(SD / ".lock"):
        state = json.loads(path.read_text()) if path.exists() else {"key": key}
        was = state.get("stage")
        yield state
        if state.get("stage") != was and not state.get("kind"):
            stats.log("stage", key=key, was=was, to=state.get("stage"), title=state.get("title", "")[:80])
        state["updated"] = now()
        system.save(path, json.dumps(state, ensure_ascii=False, indent=1))


def read(key):
    if not KEY_RE.match(key) or not (SD / f"{key}.json").exists():
        sys.exit(f"No item called {key}. Check with `flncli list`.")
    return json.loads((SD / f"{key}.json").read_text())


def merge(old, new):
    if isinstance(old, dict) and isinstance(new, dict):
        out = dict(old)
        for k, v in new.items():
            if v is None:
                out.pop(k, None)
            else:
                out[k] = merge(old.get(k), v)
        return out
    has_ids = lambda x: isinstance(x, list) and x and all(isinstance(i, dict) and "id" in i for i in x)
    if has_ids(old) and has_ids(new):
        by = {i["id"]: i for i in old}
        for i in new:
            by[i["id"]] = merge(by.get(i["id"]), i)
        return list(by.values())
    return new


def find(items, id_):
    for i in items or []:
        if i.get("id") == id_:
            return i
    raise ValueError(f"no id {id_!r}")


def add_event(state, **event):
    stats.log("event", type=event["type"], n=len(event.get("items", [])) or 1)
    state["seq"] = state.get("seq", 0) + 1
    state.setdefault("inbox", []).append({"seq": state["seq"], "at": now(), **event})


def add_answer(state, qid, text, source):
    q = find(state.get("challenge", {}).get("items"), qid)
    q.setdefault("answers", []).append({"text": text, "at": now()})
    q["verdict"] = "answered"
    if source == "page":
        add_event(state, type="answer", id=qid, text=text)


# ---- page -------------------------------------------------------------

class Github:
    """Keeps reading your own PRs and the reviews asked of you."""

    def __init__(self):
        self.env, self.wake, self.seen = None, threading.Event(), {}
        self.fails, self.sources, self.ready = {}, watch.sources(), False
        self.data, self.error, self.at = {"open": [], "merged": [], "asked": [], "issues": []}, None, None

    def token_env(self):
        base = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
        st = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True, env=base)
        for name in dict.fromkeys(re.findall(r"account (\S+)", st.stdout + st.stderr)):
            t = subprocess.run(["gh", "auth", "token", "-u", name], capture_output=True, text=True, env=base)
            env = {**base, "GH_TOKEN": t.stdout.strip()}
            probe = config.CFG.get("github_probe")  # a path only the right account can read
            ok = subprocess.run(["gh", "api", probe or "user", "--jq", "length"], capture_output=True, text=True, env=env)
            if ok.returncode == 0 and ok.stdout.strip() not in ("", "0"):
                return env
        raise RuntimeError("no gh account can read this project")

    def loop(self):
        env = None
        while True:
            on = config.setting("github_on")
            try:
                if not on:
                    raise StopIteration
                self.env = env = env or self.token_env()
                p = subprocess.run(["gh", "api", "graphql", "-f", f"query={QUERY}"],
                                   capture_output=True, text=True, env=env, timeout=60)
                if p.returncode:
                    raise RuntimeError(p.stderr.strip()[:200])
                d = json.loads(p.stdout)["data"]
                ref = lambda n: f"{n['repository']['nameWithOwner']}#{n['number']}"
                self.data = {
                    "open": [self.pr(n, ref(n), d["viewer"]["login"]) for n in d["viewer"]["open"]["nodes"]],
                    "issues": [{"ref": ref(n), "title": n["title"], "url": n["url"]} for n in d["assigned"]["nodes"] if n],
                    "merged_on": [{"ref": ref(n), "title": n["title"], "day": n["mergedAt"][:10]} for n in d["viewer"]["merged"]["nodes"]],
                    "merged": [ref(n) for n in d["viewer"]["merged"]["nodes"]],
                    "asked": [{"ref": ref(n), "title": n["title"], "url": n["url"], "since": n["createdAt"][:10],
                               "size": n["additions"], "author": (n["author"] or {}).get("login", "?")}
                              for n in d["asked"]["nodes"] if n]}
                self.error, self.at = None, now()
            except StopIteration:  # turned off in Settings
                self.error = self.at = None
                self.data = {k: [] for k in ("open", "merged", "merged_on", "asked", "issues")}
            except Exception as e:  # keep the page up, and show that the data is old
                self.error, env = str(e)[:200], None
            fresh = [] if self.error or not on else self.changed("github", lambda: watch.github(self.data))
            for name, read_source in self.sources.items():
                fresh += self.changed(name, read_source)
            self.tell(fresh)
            self.ready = True
            self.wake.wait(config.setting("check_seconds"))  # no model is used, so this costs nothing
            self.wake.clear()

    def changed(self, source, read_source):
        try:
            now_ = read_source()
            self.fails.pop(source, None)
            if now_ is not None:
                self.seen[source] = {"at": now(), "found": len(now_)}
            return watch.changes(source, now_) if now_ is not None else []
        except Exception as e:
            self.fails[source] = self.fails.get(source, 0) + 1
            self.seen[source] = {"at": now(), "error": str(e)[:200]}
            if self.fails[source] >= 3:  # short failures are not worth showing
                self.error = f"{source}: {str(e)[:150]}"
            return []

    def tell(self, new):
        """Pass only news to `wait`, one batch per check, so the agent is woken once."""
        for x in new:  # on the page first, so it shows even with no chat open
            key = re.sub(r"[^\w.-]", "-", x["ref"].split("/")[-1])[:80]
            if x["kind"] in ("issue", "ask") and KEY_RE.match(key) and not (SD / f"{key}.json").exists():
                with locked(key) as s:
                    s.update(title=x["title"], url=x["url"], **(
                        {"from": x["from"], "stage": "action", "turn": "you", "action": x["title"][:90]} if x["kind"] == "ask" else
                        {"from": x["from"], "stage": "code", "turn": "claude",
                         "action": "New and assigned to you. Your assistant starts it when flncli is open"}))
        if new:
            with locked("news") as s:
                s["kind"] = "news"
                add_event(s, type="news", items=new[:20], more=max(len(new) - 20, 0))
                s["inbox"] = s["inbox"][-50:]

    @staticmethod
    def pr(n, ref, me):
        # When someone else last wrote. Bots do not count. Replies on lines are reviews on GitHub too
        said = max(((c["createdAt"], c["author"]["login"]) for g in
                    [n["comments"], n["reviews"]] for c in g["nodes"]
                    if c.get("author") and c["author"]["__typename"] == "User" and c["author"]["login"] != me
                    and c.get("state") != "APPROVED"), default=("", ""))
        open_threads = sum(not t["isResolved"] for t in n["reviewThreads"]["nodes"])
        ci = ((n["commits"]["nodes"] or [{}])[0].get("commit", {}).get("statusCheckRollup") or {}).get("state")
        s = f"{open_threads} open comment thread" + ("s" if open_threads != 1 else "")
        if n["mergeable"] == "CONFLICTING":
            turn, action = "you", "Fix the merge conflict"
        elif ci in ("FAILURE", "ERROR"):
            turn, action = "you", "Fix the failing CI"
        elif n["isDraft"]:
            turn, action = "you", "Finish this draft"
        elif n["reviewDecision"] == "APPROVED" and open_threads:
            turn, action = "you", f"Approved. Close {s}, then merge"
        elif open_threads or n["reviewDecision"] == "CHANGES_REQUESTED":
            turn, action = "you", f"Answer the review ({s})"
        elif n["reviewDecision"] == "APPROVED":
            turn, action = "you", "Approved. Merge it"
        else:
            turn, action = "others", "Waiting for review"
        return {"ref": ref, "title": n["title"], "url": n["url"], "turn": turn, "action": action, "ci": ci,
                "threads": open_threads, "draft": n["isDraft"], "decision": n["reviewDecision"],
                "updated": n["updatedAt"][:10], "said": said[0], "said_by": said[1],
                "conflict": n["mergeable"] == "CONFLICTING",
                "head": (n["commits"]["nodes"] or [{}])[0].get("commit", {}).get("oid", "")}


def git(repo, *args, ok=(0,)):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, timeout=60,
                       env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})  # read only, so it never collides with git at work
    if p.returncode not in ok:
        raise ValueError(p.stderr.decode(errors="replace").strip()[:300])
    return p.stdout.decode(errors="replace")


def diff(entry):
    """From where the branch left its base to the working tree: committed, uncommitted and new files."""
    repo, base = entry["dir"], entry["base"]
    if base.startswith("-"):
        raise ValueError("bad base")
    start = git(repo, "merge-base", "HEAD", base).strip()
    flags = ("--no-color", "--no-ext-diff", "--no-textconv", "-M", "-U6")
    out = [git(repo, "diff", *flags, start)]
    for f in git(repo, "ls-files", "-z", "--others", "--exclude-standard").split("\0"):
        if f and (Path(repo) / f).is_symlink():  # links placed by a harness (CLAUDE.md and so on) are not changes
            continue
        if f and os.path.getsize(os.path.join(repo, f)) <= MAX_FILE:
            out.append(git(repo, "diff", *flags, "--no-index", "--", "/dev/null", f, ok=(0, 1)))
        elif f:
            out.append(f"diff --git a/{f} b/{f}\nBinary files (too large to show)\n")
    text = "".join(out)
    behind = git(repo, "rev-list", "--count", f"HEAD..{base}").strip()
    return {"dir": repo, "base": base, "branch": git(repo, "branch", "--show-current").strip(), "behind": int(behind),
            "text": text[:MAX_DIFF], "cut": len(text) > MAX_DIFF}


def short(i):
    """One line for the menu bar: the decision, and where. Everything else is on the page."""
    p = (i.get("prs") or [None])[0]
    where = i.get("from", "")
    if p or "#" in i["key"]:
        where = (p["ref"] if p else i["key"]).split("/")[-1].replace("#", " #")
    elif i.get("repos"):
        where = i["repos"][0]["name"]
    what = i.get("short") or {"code": "Review code", "test": "Test", "quiz": "Answer a question", "review": "Decide on the review"}.get(i.get("stage"))
    if not what and p:
        what = ("Fix conflict" if p["conflict"] else "Fix CI" if p["ci"] in ("FAILURE", "ERROR") else "Finish draft" if p["draft"]
                else "Merge" if p["decision"] == "APPROVED" else "Answer review")
    return (what or i.get("action") or i["title"])[:34], where


def menu_loop(port, gh):
    """Write what the menu bar shows, only when it changed."""
    path, last = SD / ".menu-state", None
    while True:
        try:
            snap = snapshot(gh)
            row = lambda i: {"key": i["key"], **dict(zip(("title", "sub"), short(i))), "urgent": bool(i.get("urgent"))}
            live = [i for i in snap["items"] if i.get("stage") not in ("done", "candidate")]
            you = sorted((row(i) for i in live if i.get("turn") == "you"), key=lambda r: not r["urgent"])
            you += [{"key": f"ask:{p['ref']}", "title": "Review PR", "sub": p["ref"].split("/")[-1].replace("#", " #"), "urgent": False} for p in snap["asked"]]
            text = json.dumps({"url": f"http://127.0.0.1:{port}/", "you": you, "working": [row(i) for i in live if i.get("turn") == "claude"],
                               "notify": config.setting("notify"), "candidates": sum(i.get("stage") == "candidate" for i in snap["items"]), "listening": snap["listening"]}, ensure_ascii=False)
            if text != last and gh.ready:  # before the first GitHub read, everything would look new
                system.save(path, text)
                last = text
        except (OSError, ValueError, KeyError):
            pass  # a half-written item; the next round fixes it
        time.sleep(3)


def begin_practice(topic, waiting):
    """Start a new practice. Old questions stay in practice.py's records, so clear them from the page."""
    path = SD / "practice.json"
    if not path.exists():
        SD.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"key": "practice"}))
    with locked("practice") as s:
        s.pop("challenge", None)
        s.update(title="Practice", kind="practice", steps=False, stage="quiz", topic=topic, turn="claude",
                 action="Preparing your questions")
        if waiting:  # a new choice replaces one that nobody has read yet
            s["inbox"] = [e for e in s.get("inbox", []) if e["type"] != "practice" or e["seq"] <= s.get("seen", 0)]
            add_event(s, type="practice", topic=topic)


def snapshot(gh):
    prs, items, linked = {p["ref"]: p for p in gh.data["open"]}, [], set()
    for path in sorted(SD.glob("*.json")):
        try:
            c = json.loads(path.read_text())
        except ValueError:
            continue
        if c.get("kind") == "news":
            continue
        refs = c.get("pr") or []
        refs = [refs] if isinstance(refs, str) else refs
        linked.update(refs)
        c["prs"] = [prs[r] for r in refs if r in prs]
        c.pop("inbox", None)
        c["recap"] = recap.get(c["key"])
        for q in (c.get("challenge") or {}).get("items", []):
            q.pop("points", None)  # the expected answer; never sent to the page
        # once in review, the real state on GitHub decides the next action
        if c.get("stage") == "ready" and not c.get("hold"):
            if c["prs"]:
                p = next((p for p in c["prs"] if p["turn"] == "you"), c["prs"][0])
                c["turn"], c["action"] = p["turn"], p["action"]
            elif refs and all(r in gh.data["merged"] for r in refs):
                c["stage"], c["turn"], c["action"] = "done", "done", "Merged"
        items.append(c)
    items += [{"key": p["ref"], "title": p["title"], "url": p["url"], "stage": "ready", "turn": p["turn"],
               "action": p["action"], "prs": [p], "auto": True, "recap": recap.get(p["ref"])} for r, p in prs.items() if r not in linked]
    listening = LISTEN.exists() and time.time() - LISTEN.stat().st_mtime < 10
    return {"items": items, "practice": practice.summary(), "weak": practice.weak(),
            "flows": [{"id": k, "name": f["name"], "steps": f.get("steps"), "modes": f.get("modes") or []} for k, f in config.flows().items()], "listening": listening, "languages": config.setting("languages"), "settings": {k: config.setting(k) for k in config.SETTINGS},
            "agents": agents.installed(), "checks": {**{k: {} for k in gh.sources}, **gh.seen, **({"github": {"at": gh.at, "error": gh.error} if gh.error or gh.at else {}} if config.setting("github_on") else {})},
            "project": str(config.ROOT), "lang": LANG,
            "asked": [{**p, "recap": recap.get(f"ask:{p['ref']}")} for p in gh.data["asked"]], "github_at": gh.at, "github_error": gh.error}


def handler(port, token, gh, owner):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype="application/json"):
            data = body.encode()
            self.send_response(code)
            for k, v in (("Content-Type", f"{ctype}; charset=utf-8"), ("Content-Length", str(len(data))),
                         ("Cache-Control", "no-store"), ("X-Frame-Options", "DENY"),
                         ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
                          "script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'"),
                         ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def allowed(self, need_token=True):
            if self.headers.get("Host") not in hosts:
                return False
            return not need_token or hmac.compare_digest(self.headers.get("X-Board-Token", ""), token)

        def do_GET(self):
            if self.path in (f"/ping?{owner}", f"/stop?{owner}") and self.allowed(False):
                self.send(200, "flncli", "text/plain")
                if self.path.startswith("/stop"):
                    threading.Thread(target=self.server.shutdown).start()
                return None
            if self.path == "/" and self.allowed(False):
                html = HERE.with_name("board.html").read_text().replace("__TOKEN__", token)
                return self.send(200, html, "text/html")
            if self.path == "/about" and self.allowed():
                return self.send(200, json.dumps(about(), ensure_ascii=False))
            if self.path == "/stats" and self.allowed():
                return self.send(200, json.dumps({**stats.summary(), "merged": gh.data.get("merged_on", [])}, ensure_ascii=False))
            if self.path == "/data" and self.allowed():
                return self.send(200, json.dumps(snapshot(gh), ensure_ascii=False))
            url = urllib.parse.urlsplit(self.path)
            if url.path == "/diff" and self.allowed():
                q = urllib.parse.parse_qs(url.query)
                try:
                    key = q["key"][0]
                    if not KEY_RE.match(key):
                        raise ValueError("bad key")
                    entry = json.loads((SD / f"{key}.json").read_text())["repos"][int(q["repo"][0])]
                    return self.send(200, json.dumps(diff(entry), ensure_ascii=False))
                except (KeyError, IndexError, ValueError, OSError, subprocess.SubprocessError) as e:
                    return self.send(400, json.dumps({"error": str(e)[:300]}))
            self.send(403 if url.path in ("/", "/data", "/diff", "/stats", "/about") else 404, "{}")

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            if self.path != "/act" or not self.allowed() or size > 100_000:
                return self.send(403, "{}")
            try:
                b = json.loads(self.rfile.read(size))
                if b.get("type") == "practice":
                    begin_practice(str(b.get("topic", ""))[:300], True)
                    return self.send(200, "{}")
                if b.get("type") == "settings":
                    config.save(b["values"])
                    gh.wake.set()
                    return self.send(200, "{}")
                if b.get("type") == "check":
                    watch._scan["now"] = True
                    gh.wake.set()
                    return self.send(200, "{}")
                if b.get("type") == "scan":
                    with locked("news") as s:
                        s["kind"] = "news"
                        add_event(s, type="scan", mode=str(b.get("mode", ""))[:40])
                    return self.send(200, "{}")
                if b.get("type") == "recap":
                    snap = snapshot(gh)
                    known = {**{i["key"]: i for i in snap["items"]}, **{f"ask:{p['ref']}": p for p in snap["asked"]}}
                    recap.start(b["key"], known[b["key"]], b["kind"], b["lang"], gh.env)
                    return self.send(200, "{}")
                if not (SD / f"{b['key']}.json").exists():
                    raise ValueError("unknown item")
                with locked(b["key"]) as s:
                    if b["type"] == "test":
                        t = find(s.get("tests"), b["id"])
                        if b["result"] not in ("pass", "fail", None):
                            raise ValueError("bad result")
                        t["result"], t["note"] = b["result"], str(b.get("note", ""))[:4000]
                    elif b["type"] == "tests_done":
                        for id_, note in (b.get("notes") or {}).items():
                            find(s.get("tests"), id_)["note"] = str(note)[:4000]
                        add_event(s, type="tests_done",
                                  tests=[{k: t.get(k) for k in ("id", "result", "note")} for t in s.get("tests", [])])
                        s["turn"], s["action"] = "claude", "Reading your test results"
                    elif b["type"] == "answer":
                        text = str(b["text"]).strip()[:8000]
                        if not text:
                            raise ValueError("empty answer")
                        add_answer(s, b["id"], text, "page")
                        s["turn"], s["action"] = "claude", "Checking your answer"
                    elif b["type"] == "close" and s.get("stage") in ("action", "candidate"):
                        if b["how"] not in ("done", "skipped"):
                            raise ValueError("bad value")
                        add_event(s, type="close", how=b["how"])
                        s.update(stage="done", turn="done", action="Skipped" if b["how"] == "skipped" else "You did this")
                    elif b["type"] == "comment":
                        text = str(b["text"]).strip()[:4000]
                        if not text:
                            raise ValueError("empty comment")
                        s["cseq"] = s.get("cseq", 0) + 1
                        s.setdefault("comments", []).append({
                            "id": f"c{s['cseq']}", "repo": int(b["repo"]), "file": str(b["file"])[:500],
                            "line": int(b["line"]), "side": "old" if b.get("side") == "old" else "new",
                            "code": str(b.get("code", ""))[:300], "text": text, "status": "new"})
                    elif b["type"] == "uncomment":
                        c = find(s.get("comments"), b["id"])
                        if c["status"] != "new":
                            raise ValueError("already sent")
                        s["comments"].remove(c)
                    elif b["type"] == "code_review":
                        fresh = [c for c in s.get("comments", []) if c["status"] == "new"]
                        for c in fresh:
                            c["status"] = "sent"
                        note = str(b.get("note", "")).strip()[:8000]  # what to change in a draft
                        ok = not fresh and not note and bool(b["ok"])
                        add_event(s, type="code_review", ok=ok, comments=[dict(c) for c in fresh], **({"note": note} if note else {}))
                        s.update(turn="claude", action="Preparing the next step" if ok else "Making your changes")
                    elif b["type"] in ("skip_quiz", "resume_quiz") and s.get("challenge"):
                        skip = b["type"] == "skip_quiz"
                        s["challenge"].pop("skipped", None)
                        if skip:
                            s["challenge"]["skipped"] = now()
                        add_event(s, type=b["type"])
                        s.update(turn="claude", action="Moving on without the challenge" if skip else "Preparing the next question")
                        if skip and s.get("kind") == "practice":
                            s.update(stage="done", turn="done", action="Practice finished")
                        if not skip:
                            s["stage"] = "quiz"
                    elif b["type"] == "pick" and s.get("stage") == "candidate":
                        add_event(s, type="pick")
                        s.update(stage="code", turn="claude", action="Reading the issue before starting")
                    else:
                        raise ValueError("unknown action")
                self.send(200, "{}")
            except (ValueError, KeyError, TypeError) as e:
                self.send(400, json.dumps({"error": str(e)}))

    return H


def about():
    """What this flncli has right now, read from the setup itself so the About page is never out of date."""
    def first_line(f):
        if f.get("about"):
            return f["about"]
        try:  # the first normal line of the instructions
            text = re.sub(r"\A---.*?^---$", "", Path(f["file"]).read_text(), flags=re.S | re.M)
            return next((x.strip() for x in text.splitlines() if x.strip() and x[0] not in "#`|>-"), "")[:300]
        except (KeyError, OSError):
            return ""
    git = subprocess.run(["git", "-C", str(HERE.parent), "log", "-1", "--format=%h, %cs"], capture_output=True, text=True).stdout.strip()
    modes = lambda f: f["modes"] if isinstance(f.get("modes"), dict) else {m: "" for m in f.get("modes", [])}
    return {"version": git or "unknown", "core": str(HERE.parent), "home": str(config.ROOT), "work": str(config.WORK), "state": str(SD),
            "flows": [{"id": k, "name": f["name"], "about": first_line(f), "from": f.get("file") or f"skill {f['skill']}", "modes": modes(f)}
                      for k, f in config.flows().items()],
            "sources": [{"name": k, "about": (f.__doc__ or "").strip().split("\n")[0]} for k, f in config.sources().items()],
            "reader": bool(config.reader()), "commands": {k: " ".join(v) for k, v in config.CFG.get("commands", {}).items()},
            "agents": [{"name": n, "ok": ok, "models": agents.ALL[n]["models"]} for n, ok in agents.installed().items()],
            "subjects": config.AREAS, "help": ast.get_docstring(ast.parse(HERE.with_name("flncli.py").read_text()))}


def running(stop=False):
    """The port of the page, if the one this tool started answers. With stop, ask it to end."""
    try:
        port, key = PIDFILE.read_text().split()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/{'stop' if stop else 'ping'}?{key}", timeout=3) as r:
            return int(port) if r.read() == b"flncli" else None
    except (OSError, ValueError):
        return None


def start(port):
    if r := running():
        return r
    SD.mkdir(parents=True, exist_ok=True)
    for p in range(port, port + 20):  # a busy port belongs to something else
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)):
                break
    else:
        sys.exit("No free port. Pass --port.")
    key = secrets.token_hex(16)
    PIDFILE.touch(0o600)
    PIDFILE.write_text(f"{p} {key}")
    with open(SD / ".board.log", "a") as log:
        system.background([*system.PYTHON, str(HERE), "serve", key, "--port", str(p)], log)
    for _ in range(100):
        if running():
            return p
        time.sleep(0.1)
    sys.exit(f"Could not start. See {SD / '.board.log'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["start", "stop", "serve", "put", "judge", "answer", "wait", "show", "list", "practice"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--seconds", type=int, default=0, help="wait: give up after this long and print []")
    ap.add_argument("--port", type=int, default=8770)
    a = ap.parse_args()
    need = {"serve": 1, "put": 1, "judge": 3, "answer": 2, "show": 1}.get(a.cmd, 0)
    if len(a.args) != need and not (a.cmd == "practice" or a.cmd == "wait" and len(a.args) == 1):
        ap.error(f"{a.cmd} takes {need} arguments")
    try:
        if a.cmd == "start":
            print(f"http://127.0.0.1:{start(a.port)}/")
        elif a.cmd == "stop":
            r = running(stop=True)
            print("Stopped" if r else "Not running")
        elif a.cmd == "serve":
            gh = Github()
            threading.Thread(target=gh.loop, daemon=True).start()
            threading.Thread(target=menu_loop, args=(a.port, gh), daemon=True).start()
            http.server.ThreadingHTTPServer(("127.0.0.1", a.port),
                                            handler(a.port, secrets.token_urlsafe(24), gh, a.args[0])).serve_forever()
        elif a.cmd == "put":
            patch = json.load(sys.stdin)
            with locked(a.args[0]) as s:
                merged = merge(s, patch)
                s.clear()
                s.update(merged)
            print("ok")
        elif a.cmd == "judge":
            key, qid, verdict = a.args
            if verdict not in ("pass", "partial", "wrong"):
                ap.error("the mark is pass, partial or wrong")
            with locked(key) as s:
                q = find(s.get("challenge", {}).get("items"), qid)
                if not q.get("answers"):
                    raise ValueError(f"{qid} has no answer yet")
                q["answers"][-1].update(verdict=verdict, feedback=sys.stdin.read().strip())
                q["verdict"] = verdict
                practice.record(key, q, verdict)
            print("ok")
        elif a.cmd == "practice":
            begin_practice(" ".join(a.args), False)
            practice.report()
        elif a.cmd == "answer":
            with locked(a.args[0]) as s:
                add_answer(s, a.args[1], sys.stdin.read().strip(), "chat")
            print("ok")
        elif a.cmd == "wait":
            if a.args:
                read(a.args[0])
            new = []
            end = time.time() + a.seconds if a.seconds else float("inf")
            while not new and time.time() < end:
                LISTEN.touch()
                keys = a.args or [p.stem for p in SD.glob("*.json")]
                for key in keys:
                    st = read(key)
                    new += [{"key": key, **e} for e in st.get("inbox", []) if e["seq"] > st.get("seen", 0)]
                time.sleep(0 if new else 1)
            for key in {e["key"] for e in new}:
                with locked(key) as s:
                    s["seen"] = max(e["seq"] for e in new if e["key"] == key)
            print(json.dumps(new, ensure_ascii=False, indent=1))
        elif a.cmd == "show":
            print(json.dumps(read(a.args[0]), ensure_ascii=False, indent=1))
        else:
            for p in sorted(SD.glob("*.json")):
                c = json.loads(p.read_text())
                print(f"{c['key']} | {c.get('stage')} | {c.get('turn')} | {c.get('action')} | {c.get('title')}")
    except ValueError as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
