"""Is a piece of optional work worth doing? What a source or a search finds is only a lead. It is offered to the user after a helper
has looked at it with flows/worth.md and wrote `worth` on the item. This file says what must be in there, and checks the proof.

verdict  yes      offered as "Work you could pick up"
         no       put away under "Not worth doing", with the reason. It comes back only when its source says something new
         unknown  stays a lead. It says which fact is missing, and is looked at again when something changed
"""
import datetime
from pathlib import Path

VERDICTS = ("yes", "no", "unknown")
SIZES = {"S": "Half a day or less", "M": "One or two days", "L": "More than two days"}
NEEDS = {"yes": ("who", "nothing", "other", "against", "free", "first"), "no": ("why",), "unknown": ("missing",)}
SKIPS = {"no_problem": "Not a real problem", "not_mine": "Not my area", "small": "Not worth the time", "taken": "Somebody has it", "later": "Good, but not now"}
SHOWN = 5  # offers at once. More of them only hide the best one
FRESH = 7  # days a yes holds. Then somebody may have taken it, so it is looked at again
AT_ONCE = 5  # leads in one go, so that one helper can do them well


def asked(c):
    """Work that needs no verdict: it is the user's anyway, they put it there, or people wait for an answer."""
    return bool(c.get("mine") or c.get("kept") or c.get("low") or c.get("digest"))


def _old(at, days=FRESH):
    try:
        return datetime.datetime.now().astimezone() - datetime.datetime.fromisoformat(str(at)) > datetime.timedelta(days=days)
    except (TypeError, ValueError):
        return True


def offered(c):
    """May this candidate be shown as work to pick up?"""
    w = c.get("worth") or {}
    return asked(c) or w.get("verdict") == "yes" and not _old(w.get("at")) and not c.get("over")


def state(c):
    """Why a lead is not offered."""
    v = (c.get("worth") or {}).get("verdict")
    return "Less important than those offered" if c.get("over") else "Checked long ago, so it is checked again" if v == "yes" else "Not sure yet" if v == "unknown" else "Not checked yet"


def due(c):
    """A lead which a helper must look at. Said once for each state it is in."""
    if c.get("stage") != "candidate" or asked(c) or offered({**c, "over": False}):
        return False
    return not c.get("judge_told") or (c.get("worth") or {}).get("verdict") == "yes" and str(c["judge_told"]) <= str(c["worth"].get("at"))


def rank(c):
    """The best first: how much it matters, then the smaller one, then the older one."""
    w = c.get("worth") or {}
    return -(w.get("impact") or 0), list(SIZES).index(w["size"]) if w.get("size") in SIZES else 9, str(c.get("since") or "9")


def limit(items):
    """Mark the offers after the first few. Only on the copy for the page."""
    for c in sorted((c for c in items if c.get("stage") == "candidate" and not asked(c) and offered(c)), key=rank)[SHOWN:]:
        c["over"] = True


def _proof(p):
    """What is wrong with one proof, or an empty text. A quoted line must really be there."""
    if not isinstance(p, dict) or not str(p.get("says") or "").strip():
        return "every proof needs `says`: what it shows"
    if str(p.get("url") or "").startswith("https://"):
        return ""
    if not all(p.get(k) for k in ("file", "line", "text")) or not isinstance(p["line"], int):
        return "a proof is a `url` with https, or `file` (full path), `line` and `text` (the line as it stands there)"
    return quoted(p["file"], p["line"], p["text"])


def quoted(file, line, text):
    """What is wrong with this quote of a file, or an empty text. A few lines off is fine: files change."""
    path, flat = Path(str(file)).expanduser(), lambda t: " ".join(str(t).split())
    try:
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_absolute() else None
    except (OSError, ValueError):
        lines = None
    if lines is None:
        return f"{file} cannot be read. Give the full path"
    near = flat("\n".join(lines[max(0, line - 6):line + 5 + str(text).count("\n")]))
    return "" if flat(text) and flat(text) in near else f"the text is not at {file}:{line}. Read the file again. A proof nobody can find is none"


def wrong(w):
    """Why this verdict cannot be saved, or an empty text."""
    if not isinstance(w, dict) or w.get("verdict") not in VERDICTS:
        return "worth needs verdict: yes, no or unknown (flows/worth.md)"
    v = w["verdict"]
    if lost := [k for k in NEEDS[v] if not isinstance(w.get(k), str) or not w[k].strip()]:
        return f"worth with verdict {v} needs {', '.join(lost)} (flows/worth.md)"
    if v == "yes" and (w.get("size") not in SIZES or w.get("impact") not in (1, 2, 3)):
        return "worth needs size (S, M or L) and impact (1 to 3) (flows/worth.md)"
    if v == "yes" and w["impact"] == 1 and w["size"] != "S":
        return "worth: impact 1 is worth it only with size S. Otherwise the verdict is no (flows/worth.md)"
    proof = w.get("proof") or []
    if not isinstance(proof, list) or v != "unknown" and not proof:
        return "worth needs proof: a list with at least one link or quoted line"
    return next((f"worth: {x}" for x in map(_proof, proof) if x), "")


def offers(items):
    """What became of earlier offers, for the helper that judges new ones."""
    out, was = [], lambda c: (c.get("was") or {}).get("stage") == "candidate"
    skip = [c for c in items if c.get("skipped") and was(c)]
    took, no = [c for c in items if c.get("picked")], [c for c in items if c.get("dropped")]
    late = lambda xs: sorted(xs, key=lambda c: str(c.get("updated") or ""), reverse=True)
    line = lambda c, why="": f"{c['key']} | {c.get('from') or '?'} | {str(c.get('title'))[:100]}{f' | {why}' if why else ''}"
    for name, xs, why in (("Taken by the user", took, lambda c: ""), ("Skipped by the user", skip, lambda c: SKIPS.get(c.get("skip_why"), "no reason given")),
                          ("Found not worth doing", no, lambda c: str((c.get("worth") or {}).get("why") or "")[:160])):
        out += [f"## {name}: {len(xs)}", *(line(c, why(c)) for c in late(xs)[:15])]
    return "\n".join(out)
