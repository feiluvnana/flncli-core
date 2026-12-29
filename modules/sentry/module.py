"""Sentry: errors assigned to the user, and new ones in their projects. Read only, through the official `sentry` program (cli.sentry.dev) and its login."""
import datetime
import json
import os
import re
import subprocess

import config
import loader
import system

SHOWN = config.STATE / "sentry" / "shown.json"  # {id of an error: {"ref", "url", "org", "n": its item, "day" it was offered, "over": why it is finished}}
QUIET = {"SENTRY_CLI_NO_TELEMETRY": "1", "SENTRY_CLI_NO_UPDATE_CHECK": "1", "SENTRY_DISABLE_TIPS": "1", "NO_COLOR": "1"}
FRESH = {"new": "New error", "regressed": "Was solved and came back", "escalating": "Happens much more often now"}
OVER = {"resolved": "Resolved in Sentry", "ignored": "Archived in Sentry"}
A_DAY, SECONDS = 10, 45


def _ask(*args):
    """The output of one command. No terminal is given, so it can never start a login by itself."""
    try:
        p = subprocess.run(system.program(["sentry", *args]), cwd=config.ROOT, env={**os.environ, **QUIET}, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=SECONDS)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"no answer from the sentry program after {SECONDS} seconds") from None
    if p.returncode in (10, 11, 12):  # not logged in, expired, refused: cli.sentry.dev/exit-codes
        raise RuntimeError("no valid login. Run `sentry auth login` in a terminal")
    if p.returncode:
        said = [x.strip() for x in p.stderr.splitlines() if x.strip()]
        raise RuntimeError(next((x for x in said if x.lower().startswith("error")), said[0] if said else f"the sentry program ended with code {p.returncode}")[:200])
    return p.stdout


def _errors(target, query, period, sort):
    try:
        got = json.loads(_ask("issue", "list", target, "-q", query, "-n", "100", "-t", period, "-s", sort, "--json", "--fresh"))
    except ValueError:
        got = None
    rows = got.get("data") if isinstance(got, dict) else got  # {"data": [...], "hasMore": ...}, or only the list
    good = [x for x in rows if isinstance(x, dict) and re.fullmatch(r"\d+", str(x.get("id"))) and isinstance(x.get("shortId"), str) and x["shortId"]] if isinstance(rows, list) else []
    if not isinstance(rows, list) or rows and not good:
        raise RuntimeError("the answer of the sentry program could not be read. Is it up to date?")
    return good


def _projects():
    """{organization: "organization/project,project"}"""
    out = {}
    for x in loader.setting("sentry.projects"):
        if not re.fullmatch(r"[A-Za-z0-9][\w-]*/[A-Za-z0-9][\w-]*", x):
            raise RuntimeError("write each project as organization/project, such as shop/web")
        org, _, project = x.partition("/")
        out.setdefault(org, []).append(project)
    if not out:
        raise RuntimeError("no project is chosen yet. Choose them in Settings, Tools, such as shop/web")
    return {org: f"{org}/{','.join(dict.fromkeys(names))}" for org, names in out.items()}


def _users(x):
    return int(x["userCount"]) if str(x.get("userCount")).isdigit() else 0


def _row(x, kind, org, shown, **more):
    """An error that comes back after it was finished gets an item of its own: the old one is closed."""
    id_ = str(x["id"])
    old = shown.pop(id_, {})
    n = old.get("n", 1) + bool(old.get("over"))
    ref = f"sentry-{x['shortId']}" + (f".{n}" if n > 1 else "")  # never the bare id: another ticket system may use the same letters
    url = x.get("permalink") if str(x.get("permalink")).startswith(("https://", "http://")) else ""
    shown[id_] = {"ref": ref, "url": url, "org": org, "n": n, **{k: old[k] for k in ("day",) if k in old}, **more}
    title = " ".join("".join(c if c.isprintable() else " " for c in str(x.get("title") or x["shortId"])).split())
    return {"id": f"{kind}:{ref}", "kind": kind, "from": "Sentry", "ref": ref, "title": title if len(title) <= 200 else title[:199] + "…", "url": url, "sig": "assigned" if kind == "issue" else x["substatus"],
            **({"named": True} if n > 1 else {})}  # like a request by name: the finished item with the same link does not keep it away, but a skip does


def read():
    try:
        shown = json.loads(SHOWN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        shown = {}
    rows, today, least = {}, datetime.date.today().isoformat(), loader.setting("sentry.users")
    for org, target in _projects().items():
        for x in _errors(target, "is:unresolved assigned:me", "90d", "date"):
            rows[str(x["id"])] = _row(x, "issue", org, shown)
        for x in _errors(target, f"is:unresolved substatus:[{','.join(FRESH)}]", "14d", "user"):
            id_, users, who = str(x["id"]), _users(x), x.get("assignedTo")
            if id_ in rows or x.get("substatus") not in FRESH or users < least and (users or x["substatus"] != "escalating") or isinstance(who, dict) and who.get("type") == "user":  # somebody else has it
                continue
            known = id_ in shown and not shown[id_].get("over")
            if not known and sum(s.get("day") == today for s in shown.values()) >= A_DAY:
                continue
            why = FRESH[x["substatus"]] + (f", {users} user{'s' if users > 1 else ''}" if users else "")
            rows[id_] = {**_row(x, "choice", org, shown, **({} if known else {"day": today})), "why": why}
        if left := [i for i, s in shown.items() if i not in rows and not s.get("over") and s.get("org") == org][-100:]:
            try:
                ended = [x for x in _errors(target, f"issue.id:[{','.join(left)}]", "90d", "date") if str(x["id"]) in left and x.get("status") in OVER]
            except RuntimeError:  # a finished error that stays a little longer must not hide the new ones
                ended = []
            for x in ended:
                shown[str(x["id"])]["over"] = OVER[x["status"]]
    system.save(SHOWN, json.dumps(dict(list(shown.items())[-300:])))
    return [*rows.values(), *({"id": f"over:{s['ref']}", "ref": s["ref"], "url": s["url"], "settled": s["over"]} for s in shown.values() if s.get("over"))]


def check():
    try:
        got = json.loads(_ask("auth", "status", "--json"))
    except ValueError:
        got = {}
    test = got.get("verification") if isinstance(got, dict) else None
    ok = not isinstance(test, dict) or test.get("success") is not False
    return [(ok, "logged in" if ok else f"the login does not work: {' '.join(str(test.get('error')).split())[:200]}")]
