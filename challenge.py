"""The questions about one task, so that you know your own work. Always optional: a task goes on with every question open.

Every question has choices. The page marks a click here at once, so no model reads an answer. An answered question stays on
its task with the explanation. A missed one is not asked again. One that is not answered stays open for as long as the user
likes, also when the task is finished or in the archive. The user can take all of them again, or only the missed ones.
"""
import datetime
import random

import stats

MARKS = ("pass", "partial", "wrong")  # "partial" comes only from written answers, before 1.0.1
ANSWER = ("points", "right", "why", "remember")  # what the page only gets once a question is settled
WORK = ("did", "repos", "branch", "pr", "review", "tests", "draft")  # what a task has when there is something to ask about
DAYS = 7  # how long after its end a task still gets questions
NEEDED = ("question", "choices", "right", "why", "remember")


def _items(item):
    return (item.get("challenge") or {}).get("items") or []


def hidden(q):
    """Is this question still to be answered?"""
    return q.get("verdict") not in MARKS


def left(item):
    """The questions that have no mark yet."""
    return [q for q in _items(item) if hidden(q) and q.get("question")]


def wanted(item):
    """A finished piece of work without any question. The assistant writes some then, for whenever the user looks at it again. `no_questions`: there is nothing to ask."""
    if item.get("stage") != "done" or item.get("skipped") or item.get("dropped") or item.get("fyi") or item.get("run") or item.get("kind") or item.get("from") == "Routine" or item.get("no_questions") or _items(item):
        return False
    since = (datetime.datetime.now().astimezone() - datetime.timedelta(days=DAYS)).isoformat(timespec="seconds")
    return any(item.get(k) for k in WORK) and str(item.get("updated") or "") > since


def view(item):
    """The questions as the page gets them: mixed choices, and no answer before the click."""
    if _items(item):
        item["challenge"]["items"] = [q for q in _items(item) if q.get("question")]
    for q in _items(item):
        shuffle(item["key"], q, len(item["challenge"].get("rounds") or []))
        if hidden(q):
            for k in (*ANSWER, "answers"):  # what was picked the last time would give it away
                q.pop(k, None)


def answer(item, qid, pick, at):
    """Mark one click. `pick` is the text of a choice, or None for "I don't know". True when it was the last question."""
    q = next((x for x in _items(item) if x["id"] == qid), None)
    if q is None:
        raise ValueError("no such question")
    if not hidden(q):
        raise ValueError("this question is answered already")
    if not q.get("choices"):
        raise ValueError("this question has no choices. Ask your assistant to write it again")
    if pick is not None and pick not in q["choices"]:
        raise ValueError("that is not one of the choices")
    q["verdict"] = "pass" if pick is not None and pick == q["right"] else "wrong"
    q.setdefault("answers", []).append({"text": "I don't know" if pick is None else pick, "pick": pick, "at": at, "verdict": q["verdict"]})
    item["challenge"]["current"] = qid
    stats.log("mark", mark=q["verdict"], key=item["key"])
    return not left(item)


def go_on(item):
    """To the next open question."""
    items, now = _items(item), item["challenge"].get("current")
    at = next((n for n, q in enumerate(items) if q["id"] == now), -1)
    if at >= 0 and hidden(items[at]):
        return  # a second click on `Next`
    if after := [q for q in items[at + 1:] + items[:at + 1] if hidden(q) and q.get("question")]:
        item["challenge"]["current"] = after[0]["id"]


def redo(item, missed, at):
    """Open the questions again, all or only the `missed` ones. How it went before stays in `rounds`, and every click in `answers`."""
    items = [q for q in _items(item) if q.get("choices")]
    again = [q for q in items if not missed or q.get("verdict") != "pass"]
    if left(item) or not again:
        raise ValueError("there is nothing to take again")
    item["challenge"].setdefault("rounds", []).append({"at": at, "right": sum(q["verdict"] == "pass" for q in items), "total": len(items)})
    for q in again:
        del q["verdict"]
    item["challenge"]["current"] = again[0]["id"]


def result(item):
    """How it went, once all are answered. Passed: 80% right."""
    items = [q for q in _items(item) if q.get("choices")]
    missed = [q for q in items if q.get("verdict") != "pass"]
    right = len(items) - len(missed)
    return {"passed": right * 5 >= len(items) * 4, "right": f"{right}/{len(items)}",
            "missed": [{"id": q["id"], "aspect": q.get("aspect", ""), "question": q["question"]} for q in missed]}


def shuffle(key, q, rounds=0):
    """Another order than written, the same one each time the page is drawn, also after the click. Taken again, it is another one."""
    if q.get("choices"):
        q["choices"] = random.Random(f"{key}:{q['id']}" + (f":{rounds}" if rounds else "")).sample(q["choices"], len(q["choices"]))


def complete(items, was):
    """Refuse a new question that the page could not mark or explain, and one that would take the place of an answered one. `was`: the questions before."""
    old = {q["id"]: q for q in was or []}
    for q in items:
        before = old.get(q["id"], {})
        if before and all(q.get(k, before.get(k)) == before.get(k) for k in NEEDED):
            continue
        if before and not hidden(before):
            raise ValueError(f"question {q['id']} is answered already. Give the new one another id")
        now = {**before, **q}
        if lost := [k for k in NEEDED if not now.get(k)]:
            raise ValueError(f"question {q['id']} needs {', '.join(lost)}")
        if now["right"] not in now["choices"]:
            raise ValueError(f"question {q['id']}: right must be exactly one of the choices")


def answered(item):
    """The challenge with only its answered questions, or None. They stay on the task when the open ones are taken away."""
    done = [q for q in _items(item) if not hidden(q) or q.get("answers")]
    return {**{k: v for k, v in item["challenge"].items() if k == "rounds"}, "items": done} if done else None
