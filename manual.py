"""`flncli board help [word]`: only that part of docs/PROTOCOL.md. The whole file costs an agent about 5,000 tokens, one part a few hundred."""
import re
from pathlib import Path

FILE = Path(__file__).resolve().parent / "docs" / "PROTOCOL.md"
MORE = {"put": ["How `put` merges", "An item"], "wait": ["The loop"], "events": ["The loop"], "send": [], "challenge": ["Questions"], "services": ["The test environment"], "turn": ["Which list it belongs to"], "stage": ["Which list it belongs to"]}  # what belongs to a word besides its own rows


def _parts():
    """({heading or start of a bold paragraph: its text}, [rows of the tables])."""
    text, parts, rows = FILE.read_text(encoding="utf-8"), {}, []
    for block in re.split(r"(?m)^(?=#{2,3} )", text)[1:]:
        title, _, body = block.partition("\n")
        table = [x for x in body.splitlines() if x.startswith("| ")]
        rows += [(title.lstrip("# "), x) for x in table[1:]]
        body = re.sub(r"(?m)^\|.*\n?", "", body)  # the rows are asked for one by one
        for m in re.finditer(r"(?m)^\*\*(.+?):?\*\*.*$", body):
            parts[m[1]] = m[0]
        parts[title.lstrip("# ")] = body.strip()
    return parts, rows


def about(word=""):
    """What the protocol says about one command, field, event or heading. Without a word: what there is."""
    parts, rows = _parts()
    names = [(where, re.findall(r"`(?:flncli (?:board )?)?([\w-]+)", x.split(" | ")[0]), x) for where, x in rows]
    if not word:
        of = lambda where: ", ".join(dict.fromkeys(n for w, found, _ in names if w == where for n in found[:1] if n.isascii()))
        return "\n".join([f"Commands: {of('Commands')}", f"Fields of an item: {of('An item')}", f"Events: {of('Events')}", f"Headings: {', '.join(p for p in parts if p not in ('Commands',))}",
                          "Ask for one: `flncli board help put`"])
    mine = [x for _, found, x in names if word in found]
    more = [f"## {p}\n{parts[p]}" for p in MORE.get(word, []) if p in parts] or [f"## {p}\n{t}" for p, t in parts.items() if not mine and word.lower() in p.lower()]
    if not mine and not more:
        near = [x for _, _, x in names if word.lower() in x.lower()][:5]
        return "\n".join([f"Nothing is called {word}. `flncli board help` lists what there is", *near])
    if word == "put":
        more.append("One field in full: `flncli board help FIELD`, such as `help send`")
    return "\n\n".join(["\n".join(mine), *more]).strip()


if __name__ == "__main__":
    import sys
    print(about(*sys.argv[1:2]))
