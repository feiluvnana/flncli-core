# The protocol between an agent and flncli

An agent needs one skill: running shell commands. All text is UTF-8, all data is JSON.

## Commands

| Command | Does |
|---|---|
| `flncli board put KEY < patch.json` | create or change an item |
| `flncli board wait [KEY] [--seconds N]` | wait for input, print a JSON list, end. With `--seconds` it prints `[]` when nothing came |
| `flncli board judge KEY QID pass\|partial\|wrong < feedback.txt` | mark the last answer |
| `flncli board answer KEY QID < answer.txt` | save an answer given in the chat |
| `flncli board practice [topic]` | start a practice round and print what to repeat |
| `flncli board show KEY`, `flncli board list` | read the state |
| `flncli board today` | what waits for the user, in the order of the page |
| `flncli board resume` | for the start of a chat: the same list, then what the chat before left unfinished |
| `flncli board news` | everything the sources have now, also what was there before flncli |
| `flncli board pre KEY` | checks before others see it: tests, size, base, CI, open comments, old description. Prints the lessons that fit the change and writes the result in `checks` |
| `flncli board sent KEY "what"` | write down what left this computer. Removes `send` |
| `flncli board learn "line"` | a lasting wish of the user, given to every new chat |
| `flncli board text RULE < text` | check a text against `text_rules` in `flncli.json` |
| `flncli run <small\|normal\|strong> "..."` | one job in a separate chat |

`KEY` has letters, digits, `.`, `_` and `-`, at most 80. Every command that reads input also takes `--file FILE`; use it in PowerShell, which has no `<`. A new item needs a `title`. A patch with a wrong type is refused as a whole, with the reason.

**How `put` merges:** objects merge field by field. Lists whose entries have an `id` merge by `id`. Any other value is replaced. `null` removes a field. So send only what changed. To remove one entry from a list with ids, set the list to `null`, then send the new list in a second command.

## The loop

```text
start:   run "flncli board resume", then "flncli board wait" in the background
event:   handle everything in the list, answer with put or judge, then run wait again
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
  "send": {"to": "Reviewer, on the PR", "text": "Exactly what will be sent"},
  "guess": {"ask": true},
  "repos": [{"name": "app", "dir": "/path/to/worktree", "base": "origin/main"}],
  "reading": [{"file": "src/login.ts", "look": "what to look at"}],
  "checks": [{"id": "unit", "name": "Unit tests", "ok": true, "note": "120 passed"}],
  "env": {"urls": ["http://localhost:3000"], "notes": ["Log in as test"]},
  "tests": [{"id": "t1", "do": "Wait 5 minutes", "expect": "Still logged in"}],
  "review": [{"id": "r1", "severity": "HIGH", "text": "…", "status": "Fixed"}],
  "notes": ["What you decided, and what you rejected"], "summary": "One paragraph at the end",
  "challenge": {"total": 5, "current": "q1", "must_know": ["…"], "rules": ["One question at a time"],
    "items": [{"id": "q1", "area": "subject for the weak points", "card": "only when repeating", "aspect": "Why", "question": "…", "points": ["expected answer, never shown"], "hint": "a file"}]}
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
| `send` | shown before something goes out. The yes is given in the terminal |
| `guess` | `{"ask": true}`: before the change is shown, the user writes what they think it does. Comes back in `code_review` |
| `due` | a date, such as `2030-01-31`. After that day the item is urgent |
| `turn: "others"` | comes back to the user by itself after the days in Settings |
| `draft` | shown in the `code` stage when there is no `repos`. The user approves it or writes what to change |
| `hold` | `true` stops GitHub's state from replacing `turn` and `action` |

Always give `url`, so the user can open the source. In `ready`, the state of the PR on GitHub sets `turn` and `action` by itself.

## Events

Every event has `key`, `seq`, `at` and `type`.

| `type` | Meaning | More fields | Usual answer |
|---|---|---|---|
| `code_review` | the user read the diff or the draft | `ok`, `guess`, `note` (what to change in a draft), `comments: [{id, file, line, side, code, text}]` | fix, then `put` `{"comments": [{"id": "c1", "status": "done", "reply": "…"}]}` |
| `tests_done` | the user tried it | `tests: [{id, result, note}]` | go on, or fix and ask again. `result: null` means not tried |
| `answer` | an answer to a question | `id`, `text`, `sure` | `judge`, then the next question |
| `skip_quiz`, `resume_quiz` | in a hurry, or back again | | go on without arguing, or ask the next question |
| `pick` | the user chose a `candidate` | | start it |
| `close` | the user closed an `action` | `how`: `done` or `skipped` | nothing |
| `note` | the user wants something done with this item | `text` | do it on this computer, then give the turn back |
| `after` | what the item waited for is finished | `refs` | continue |
| `practice` | the user started a practice | `topic` | write 5 questions |
| `news` | the one-minute check found something | `items: [{key, kind, from, ref, title, url, size, try}]`, `hold_new` | handle the batch with a helper of that `size` |
| `scan` | a scan button in Settings, or a routine | `mode`, `does` | run that mode of the work flow, or do what `does` says |

`news` kinds: `issue` (assigned to the user), `ask` (a person asks something), `choice` (a file or other offer; it waits on the page and wakes nobody), `note` (an update), `review`, `ci`, `conflict`, and any word a source uses. `key` is the item to use; `issue` and `ask` already have one on the page. `try` counts failed fixes: after three, the user is asked instead of you. `hold_new` is there when enough work already waits for the user.
A finished PR needs its item to have `pr`; without it the PR shows as a separate row.

To add agents, sources, routines, lessons, languages or flows, see [EXTEND.md](EXTEND.md).
