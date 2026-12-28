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
| `flncli board resume` | unfinished work of the chat before this one |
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
start:   run "flncli board wait" in the background, then "flncli board resume"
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
| `now` | where this is, at most five lines. A new chat continues from it |
| `after` | PRs or issues this waits for. When all are finished you get an `after` event |
| `send` | shown before something goes out. The yes is given in the terminal |
| `guess` | `{"ask": true}`: before the change is shown, the user writes what they think it does. Comes back in `code_review` |
| `due` | a date. From that day on the item is urgent |
| `turn: "others"` | comes back to the user by itself after the days in Settings |
| `draft` | shown in the `code` stage when there is no `repos`. The user approves it or writes what to change |
| `hold` | `true` stops GitHub's state from replacing `turn` and `action` |

Always give `url`, so the user can open the source. In `ready`, the state of the PR on GitHub sets `turn` and `action` by itself.

## Events

Every event has `key`, `seq`, `at` and `type`.

| `type` | Meaning | More fields | Usual answer |
|---|---|---|---|
| `code_review` | the user read the diff or the draft | `ok`, `guess`, `note` (what to change in a draft), `comments: [{id, file, line, side, code, text}]` | fix, then `put` `{"comments": [{"id": "c1", "status": "done", "reply": "…"}]}` |
| `tests_done` | the user tried it | `tests: [{id, result, note}]` | go on, or fix and ask again |
| `answer` | an answer to a question | `id`, `text`, `sure` | `judge`, then the next question |
| `skip_quiz`, `resume_quiz` | in a hurry, or back again | | go on without arguing, or ask the next question |
| `pick` | the user chose a `candidate` | | start it |
| `close` | the user closed an `action` | `how`: `done` or `skipped` | nothing |
| `note` | the user wants something done with this item | `text` | do it on this computer, then give the turn back |
| `after` | what the item waited for is finished | `refs` | continue |
| `practice` | the user started a practice | `topic` | write 5 questions |
| `news` | the one-minute check found something | `items: [{key, kind, from, ref, title, url, size, try}]`, `hold_new` | handle the batch with a helper of that `size` |
| `scan` | a scan button in Settings | `mode` | run that mode of the work flow |

`news` kinds: `issue` (assigned to the user), `ask` (a person asks something), `note` (an update), `review`, `ci`, `conflict`, and any word a source uses. `key` is the item to use; `issue` and `ask` already have one on the page. `try` counts failed fixes: after three, the user is asked instead of you. `hold_new` is there when enough work already waits for the user.
A finished PR needs its item to have `pr`; without it the PR shows as a separate row.

## Add an agent

One entry in `agents.json`, or under `agents` in your `flncli.json`:

```json
"myagent": {
  "chat": ["myagent", "{session}", "--model", "{model}", "{prompt}"],
  "new": [], "resume": ["--continue"],
  "job": ["myagent", "--print", "{prompt}"],
  "text": ["myagent", "--print", "--read-only", "{prompt}"],
  "models": {"small": "…", "normal": "…", "strong": "…"}
}
```

- `chat` opens the normal screen, `job` does one task and prints it, `text` answers from the given text without changing anything
- `{role}` is for standing instructions. Without it they go in front of `{prompt}`
- `{allow}` becomes a permission list in Claude Code's format: read your flncli folder and the core, and run `flncli board`. Everything else keeps the agent's normal questions
- `{model}` must follow its option. When a size has no model, both are left out
- `"stdin": true` gives the prompt of `text` through standard input. `{prompt}` must be last
- `"skill": "/{skill} {words}"` if the agent has skills. Otherwise it is told to read the skill's file

| Agent | State |
|---|---|
| `claude` | chat, jobs and recaps tested |
| `cursor`, `agy` | jobs tested. Chat uses the options from their `--help` |
| `codex` | written from its documented options, not tested yet |

On Windows, an agent installed as a `.cmd` file can only take one line of text, so flncli puts the instructions in `.prompt.md` in the state folder and tells the agent to read it. Recaps with such an agent need `"stdin": true`.

## Add a source

`sources` in `flncli.json` names a Python file:

```python
def tickets():
    """My tickets."""        # the first line appears on the About page
    return {"issue:T-1": {"kind": "issue", "from": "Tracker", "ref": "T-1",
                          "title": "…", "url": "https://…", "sig": "assigned"}}

def read(url):          # optional: text for Recap and Translate
    return "…" if url.startswith("https://tracker") else None

SOURCES = {"tickets": tickets}
```

A row can also have `"path"` (a file on this computer) instead of a `url`, and `"settled": "you answered at 14:10"`, which closes an item that nobody has started. A row that is just missing closes nothing, because a read can be incomplete.

Without a script: `"watch": [{"folder": "~/Inbox"}, {"rss": "https://example.com/feed.xml", "kind": "note"}]`.

It runs every minute, so keep it fast and read only. After two minutes without an answer it is skipped, and Settings says so. Return `None` when there is nothing to read now. A row is news when its `sig` changes. Don't put a secret in an error message: errors are shown on the page.

## Routines

```json
"routines": [{"at": "weekdays 10:00", "title": "Post the daily note", "url": "https://…", "within": 2},
             {"at": "last workday 14:00", "title": "Close the timesheet", "how": ["…"]},
             {"at": "mon 09:00", "title": "Plan the week", "to": "assistant", "mode": "morning"},
             {"at": "2030-01-15", "title": "Deadline of the project", "show": true}],
"days_off": ["2030-01-01", "2030-02-04..2030-02-10"],
"daily": {"done": "Yesterday", "today": "Today", "waiting": "", "line": "- {title}"}
```

`at`: `daily`, `weekdays`, `mon,thu`, `first workday`, `last workday`, `day 25`, a date, or `thu every 2 weeks from 2030-01-10`, then an optional time. `within` is the number of hours after which it is no longer useful. `show` only lists it under "Coming up". `to: "assistant"` starts that mode. `daily` is the form of the note on the Today page; an empty heading leaves that part out.

## Lessons and limits

`"lessons": "lessons.md"` names a file with one section for each lesson. A line `when: **/login/**, showDialog` says when it fits: a changed file, or a word in the added lines. `pre` and the page show only those.
`"checklists": {"repo name": ["…"]}` shows beside the changes of that repository.
`"limits": {"code_lines": 500, "open_days": 5, "need_tests_from": 20}` are the limits of `pre`.
`"text_rules": {"reply": {"start": "Hi", "lines": 5, "chars": 600, "must": [], "never": ["maybe"]}}` are for `board text`.
`"reminder": "Could you review {title}? {url}"` is the text offered when nobody reviews.

## Add a language

Recap and Translate: add the name in Settings. The page itself: copy the English phrases into `lang/<code>.json`, such as `{"Your turn": "…", "{0} of {1} passed.": "…"}`, and set `"interface": "<code>"` in `flncli.json`.

## Add a flow

Write the instructions in a file. The first normal line says what the flow does. Then add it to `flncli.json`:

```json
"flows": {
  "essays": {"name": "Essays", "file": "flows/essays.md",
             "modes": {"plan": "Plan this week"},
             "steps": [["code", "You read the draft"], ["review", "Assistant checks it"], ["ready", "Hand it in"]]}
}
```

It gets a tab, a line on the About page and the command `flncli essays`. Its items carry `"kind": "essays"`. The modes of `work` become the scan buttons in Settings. A flow can also be `{"skill": "name"}` for an agent with skills.
