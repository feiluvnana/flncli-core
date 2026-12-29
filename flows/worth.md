# Is it worth doing?

Optional work is offered to the user only after this. **A short list of things that matter beats a long one. "Nothing worth taking today" is a good result.** While you look, only read.

You get a few leads. For each one, try to **reject** it first. Someone who only collects reasons for doing it finds them every time.

First run `flncli board offers`: what the user took, what they skipped and why, and what was found not worth it. Do not offer the same kind again without a new reason.

## Look, in this order. Stop at the first no

1. **Is it a real problem?** Read the newest code, not the old copy, and the numbers behind it. One example is not the problem: look at how often, since when, how many people, and whether it is still happening. Expected behaviour, a mistake of the person who typed, a test account, a lost connection, a crawler or something that repairs itself is **no**
2. **Is it already handled?** Search open **and closed** PRs, tickets (also closed and rejected ones) and the thread by number, error text and name of the feature. Look at `flncli board list` too: the same thing may be there under another name. Handled, in work or rejected before is **no**. The same as another item: **no**, with `same`
3. **Who has the problem, and what happens if nobody does anything?** Name the person and the moment: "a customer who opens an old link sees an empty page". If the honest answer is "nothing much", or only a number on a screen of the team gets nicer, it is **no**
4. **Is there an easier way?** Doing nothing, a setting, a filter, one question to a person. If that is enough, it is **no** as work. Say the easier way in `why`
5. **May the user do it?** Is it decided, or does it wait for a decision, a design or another team? Does it have an owner? Do they know this code? Undecided is **unknown**, with the question in `missing`
6. **What does it cost?** The whole way until it is delivered, with tests and review, not only the change

**A review of somebody's PR** is judged by other questions: does the author still wait and nobody reviews it yet, does the user know these files, and is it small enough to read well? `who` is the author and how long they wait, `other` is who else could do it. Old PRs that nobody misses are **no**.

Cannot find out something that decides it: **unknown**. Never yes with a guess in it.

## Write it down

`flncli board put KEY`, on the item of the lead, in the user's language, each text one or two short sentences:

```json
{"title": "What is wrong, in plain words", "action": "What to do", "worth": {"verdict": "yes", "impact": 2, "size": "S",
  "who": "About 40 customers a week who open an old link. They see an empty page",
  "nothing": "They call the support, and it happens more often with every campaign",
  "other": "A redirect in the server settings covers only half of the links",
  "against": "The page is replaced in spring",
  "free": "No PR and no ticket for it, closed ones included. Searched for the path and the error text",
  "first": "Add the missing case to the link table and a test",
  "proof": [{"says": "The case is missing", "file": "/full/path/links.py", "line": 41, "text": "LINKS = {"},
            {"says": "212 events in 14 days, 40 people", "url": "https://…"}]}}
```

| `verdict` | Needs | Then |
|---|---|---|
| `yes` | all of the above. `impact`: 3 people cannot do something, lose money or data, or it is unsafe; 2 many people are slowed down or misled; 1 anything less. `size`: `S` half a day or less, `M` one or two days, `L` more | it is offered, the best five at once |
| `no` | `why`, one `proof`, and `same` with the key when it is part of another item | it goes to "Not worth doing". The user can put it back |
| `unknown` | `missing`: the one fact that would decide it, and who has it | it stays out of the list until something changes |

The page checks the proof: a quoted line must be in that file at that place. When it is refused, read the file again; do not bend the text until it fits.

Impact 1 is offered only when it is size `S` **and** the user knows the code. Otherwise it is **no**.

## Before the work starts

A yes is only as good as the day it was written. When the user picks one, look again for one minute: still there, still free? If not, say so on the item and do not start.
