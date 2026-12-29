# The protocol between an agent and flncli

An agent needs one skill: running shell commands. All text is UTF-8, all data is JSON.

## Commands

| Command | Does |
|---|---|
| `flncli board put KEY < patch.json` | create or change an item |
| `flncli board wait [KEY] [--seconds N]` | wait for input, print a JSON list, end. With `--seconds` it prints `[]` when nothing came |
| `flncli board practice [topic]` | start a practice round and print what to repeat |
| `flncli board show KEY`, `flncli board list` | read the state |
| `flncli board today` | what waits for the user, in the order of the page |
| `flncli board resume` | for the start of a chat: the same list, then what the chat before left unfinished |
| `flncli board news` | everything the sources have now, also what was there before flncli |
| `flncli board pre KEY` | checks before others see it: tests, size, base, CI, open comments, old description. Prints the lessons that fit the change and writes the result in `checks` |
| `flncli board allowed KEY` | is `send` allowed on the page? Prints exactly what, or no (exit code 1). Changes nothing |
| `flncli board reply KEY < answer.txt` | answer the user in the discussion of the item |
| `flncli board said KEY "their words" ["your answer"]` | keep what was said in the terminal in that discussion |
| `flncli board history KEY` | print the discussion |
| `flncli board explain KEY < notes.json` | explain each change: `[{"file", "lines": "10-24", "what", "why", "for"}]`. `what` the change does, `why` it is there and done this way, `for` (optional) the review comment, finding or bug it answers. Markdown. `"side": "old"` for removed lines. The page shows it right at the change. Prints what is still unexplained |
| `flncli board tokens` | what each job used in the last seven days |
| `flncli board sent KEY "what"` | write down what left this computer. Removes `send` |
| `flncli board learn "line"` | a lasting wish of the user, given to every new chat |
| `flncli board text RULE < text` | check a text against `text_rules` in `flncli.json` |
| `flncli run <small\|normal\|strong> "..."` | one job in a separate chat |

`KEY` has letters, digits, `.`, `_` and `-`, at most 80. Every command that reads input also takes `--file FILE`; use it in PowerShell, which has no `<`. A new item needs a `title`. A patch with a wrong type is refused as a whole, with the reason.

**How `put` merges:** objects merge field by field. Lists whose entries have an `id` merge by `id`. Any other value is replaced. `null` removes a field. So send only what changed. To remove one entry from a list with ids, set the list to `null`, then send the new list in a second command.

## The loop

```text
start:   run "flncli board resume", then "flncli board wait" in the background
event:   handle everything in the list, answer with put, then run wait again
```

After each event give the turn back: set `turn` to `you` or `others` and `action` to the next step, or the page shows that you are still working.
`wait` prints each event once, and marks it as read only after printing. Events that came while no agent was running are kept and printed by the next `wait`. Only the newest `wait` listens; an older one ends with `[{"type": "replaced"}]`. An agent that can't run commands in the background uses `flncli board wait --seconds 50` when it expects an answer.

## An item

```json
{
  "title": "Fix the login timeout",
  "from": "GitHub",
  "url": "https://github.com/me/app/issues/12",
  "refs": [{"name": "Design", "url": "https://…"}, {"name": "Notes", "path": "/path/to/notes.txt"}],
  "stage": "code", "turn": "you",
  "action": "Review the change", "short": "Review code",
  "why": "One or two sentences", "how": ["Step 1", "Step 2"],
  "now": "Done: …\nNext: …\nOpen: …",
  "after": ["me/api#7"],
  "due": "2030-01-31", "urgent": false,
  "pr": ["me/app#13"], "branch": "fix/login",
  "draft": "Text to review, for work that is not code", "source": "The text it was made from",
  "send": {"do": "Reply on GitHub", "to": "Reviewer, on the PR", "text": "Exactly what will be sent", "why": "They asked for it"},
  "repos": [{"name": "app", "dir": "/path/to/worktree", "base": "origin/main"}],
  "reading": [{"file": "src/login.ts", "look": "what to look at"}],
  "checks": [{"id": "unit", "name": "Unit tests", "ok": true, "note": "120 passed"}],
  "env": {"urls": ["http://localhost:3000"], "notes": ["Log in as test"]},
  "tests": [{"id": "t1", "do": "Wait 5 minutes", "expect": "Still logged in"}],
  "review": [{"id": "r1", "severity": "HIGH", "text": "…", "why": "Why it matters", "fix": "What you did about it, and why so", "status": "Fixed"}],
  "notes": ["What you decided, and what you rejected"], "summary": "One paragraph at the end",
  "challenge": {"total": 5, "current": "q1", "must_know": ["…"], "rules": ["Shown above the questions"],
    "items": [{"id": "q1", "area": "subject for the weak points", "aspect": "Why", "question": "What does line 13 return for `[]`?",
      "code": {"path": "app/cart.py", "line": 12, "text": "…"}, "choices": ["`0`", "`None`"], "right": "`0`",
      "why": "Why, and what is wrong with the others", "remember": "The core detail in one sentence"},
      {"id": "q2", "card": "ID of a question to repeat as it is"}]}
}
```

| Field | Values |
|---|---|
| `stage` | `candidate` (optional work), `action` (only the user can do it), `code`, `test`, `review`, `quiz`, `ready`, `done` |
| `turn` | `you`, `claude` (the agent, whichever it is), `others` |
| `action` | the one next thing, starting with a verb |
| `short` | the same for the menu bar, at most 24 characters |
| `kind` | the id of a flow other than `work`. The item then shows in that flow's tab |
| `steps` | `false` hides the progress steps. The five step names of a flow can change, their ids (`code`, `test`, `review`, `quiz`, `ready`) cannot |
| `note` | `true` shows the daily note in this item |
| `now` | where this is, at most five lines. A new chat continues from it |
| `after` | PRs or issues this waits for. When all are finished you get an `after` event |
| `send` | shown before something goes out: `do` (the action), `to`, `text` (exactly what goes out), `why`. The user allows it on the page or says yes in the terminal. A changed text needs a new yes |
| `todo` | `[{"id", "text", "day", "url"?, "done"?}]`: a reminder about work that is already on the page is a step of that item. flncli writes it, the user ticks it |
| `signals` | what came up again about this work: messages and merged items. flncli writes it |
| `did` | `[{"id", "what", "why"}]`: what you did and why. One entry for each action, all three fields needed. The page shows a warning on work without it |
| `why` | why it is the user's turn |
| `question` | `{"text", "options": []}`: something only the user can decide. Comes back as `reply` |
| `daily`, `daily_group` | the item's line in the daily note, and its heading |
| `skipped` | `true`: the user does not want this item, for example a review. It is under Skipped, apart from Done, and does not count as done. News about it is dropped before you see it, and it is never in the daily note. Set it only when the user says so; `null` brings it back |
| `due` | a date, such as `2030-01-31`. After that day the item is urgent |
| `turn: "others"` | comes back to the user by itself after the days in Settings |
| `draft` | shown in the `code` stage when there is no `repos`. The user approves it or writes what to change |
| `hold` | `true` stops GitHub's state from replacing `turn` and `action` |

### Questions

Practice (`practice`) and the challenge of an item use the same questions and nothing else in common: each has its own tab, progress and history. Ask about rules, spec, flows, contracts, data, operations and decisions, not only code (`flows/practice.md`).

Every question has choices. A new one needs `question`, `choices`, `right` (exactly one of the choices), `why` and `remember`; one with only `id` and `card` is filled from the card. Send all questions at once.
The page mixes the choices, marks a click at once and shows `why` and `remember`. This needs no agent. Until then the page does not get the answer. `question`, `choices`, `why` and `remember` are markdown; HTML is shown as plain text.
A missed question comes back in practice after 1, 3, 7, 16, 35 and 90 days. In the challenge of a PR it is also asked once more at the end. The text of a question is never dropped once it is stored: a question from before 1.0.1 has no choices, is shown as an old one and is not asked again.

Always give `url`, so the user can open the source. In `ready`, the state of the PR on GitHub sets `turn` and `action` by itself.

## Events

Every event has `key`, `seq`, `at` and `type`.

| `type` | Meaning | More fields | Usual answer |
|---|---|---|---|
| `code_review` | the user read the diff or the draft | `ok`, `note` (what to change in a draft), `comments: [{id, file, line, side, code, text}]` | fix, then `put` `{"comments": [{"id": "c1", "status": "done", "reply": "…"}]}` |
| `tests_done` | the user tried it | `tests: [{id, result, note}]` | go on, or fix and ask again. `result: null` means not tried |
| `challenge` | all questions of a PR are answered. A practice sends nothing | `passed` (80% right the first time, and every missed one right in the end), `first_try` such as `7/8`, `missed: [{id, aspect, question, right_in_the_end}]` | go on, or hand over what to read |
| `skip_quiz` | in a hurry | | go on without arguing. The user can still take the questions later; that sends nothing until `challenge` |
| `pick` | the user chose a `candidate` | | start it |
| `close` | the user ended an item | `how`: `done` (they did it) or `skipped` (they do not want it) | `done`: nothing. `skipped`: do not do it. Stop helpers that work on it, spend no more tokens on it, do not bring it back or suggest it again. It is not done, so never report it as done |
| `reopen` | the user took back a skip of something you worked on | | go on where it stopped |
| `allow` | the user allowed `send` | `do`, `to` | `flncli board allowed KEY` right before acting, do exactly what it prints, then `flncli board sent KEY "what, to whom"` |
| `deny` | don't send it | `do`, `to`, `text` (why, or what to change) | change it, or drop it |
| `reply` | the answer to `question` | `question`, `text` | go on. It is never a yes to send something |
| `note` | the user wants something done with this item. The key `chat` is the general chat | `text` | do it on this computer, answer with `flncli board reply KEY < answer.txt`, then give the turn back |
| `after` | what the item waited for is finished | `refs` | continue |
| `practice` | the user started a practice | `topic` | write the round: 5 questions, all at once |
| `news` | the one-minute check found something | `items: [{key, kind, from, ref, title, url, size, try}]`, `hold_new` | handle the batch with a helper of that `size` |
| `scan` | the user picked a suggestion in the text box, or a routine | `mode`, `does` | run that mode of the work flow, or do what `does` says |

`news` kinds: `issue` (assigned to the user), `ask` (a person asks something), `choice` (a file or other offer; it waits on the page and wakes nobody), `note` (an update), `review`, `ci`, `conflict`, and any word a source uses. `key` is the item to use; `issue` and `ask` already have one on the page. `try` counts failed fixes: after three, the user is asked instead of you. `hold_new` is there when enough work already waits for the user.
A finished PR needs its item to have `pr`; without it the PR shows as a separate row.

To add agents, sources, routines, lessons, languages or flows, see [EXTEND.md](EXTEND.md).
