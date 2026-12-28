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
| `flncli run <small\|normal\|strong> "..."` | one job in a separate chat |

`KEY` has letters, digits, `.`, `_` and `-`, at most 80.

**How `put` merges:** objects merge field by field. Lists whose entries have an `id` merge by `id`. Any other value is replaced. `null` removes a field. So send only what changed.

## The loop

```text
start:   run "flncli board wait" in the background
event:   handle everything in the list, answer with put or judge, then run wait again
```

`wait` prints each event once. Events that came while no agent was running are kept and printed by the next `wait`. An agent that can't run commands in the background uses `flncli board wait --seconds 50` when it expects an answer.

## An item

```json
{
  "title": "Fix the login timeout",
  "from": "GitHub",
  "url": "https://github.com/me/app/issues/12",
  "refs": [{"name": "Design", "url": "https://…"}],
  "stage": "code", "turn": "you",
  "action": "Review the change", "short": "Review code",
  "why": "One or two sentences", "how": ["Step 1", "Step 2"],
  "due": "2030-01-31", "urgent": false,
  "pr": ["me/app#13"], "branch": "fix/login",
  "draft": "Text to review, for work that is not code",
  "repos": [{"name": "app", "dir": "/path/to/worktree", "base": "origin/main"}],
  "reading": [{"file": "src/login.ts", "look": "what to look at"}],
  "checks": [{"id": "unit", "name": "Unit tests", "ok": true, "note": "120 passed"}],
  "env": {"urls": ["http://localhost:3000"], "notes": ["Log in as test"]},
  "tests": [{"id": "t1", "do": "Wait 5 minutes", "expect": "Still logged in"}],
  "review": [{"id": "r1", "severity": "HIGH", "text": "…", "status": "Fixed"}],
  "challenge": {"total": 5, "current": "q1", "must_know": ["…"],
    "items": [{"id": "q1", "aspect": "Why", "question": "…", "points": ["expected answer, never shown"], "hint": "a file"}]}
}
```

| Field | Values |
|---|---|
| `stage` | `candidate` (optional work), `action` (only the user can do it), `code`, `test`, `review`, `quiz`, `ready`, `done` |
| `turn` | `you`, `claude` (the agent, whichever it is), `others` |
| `action` | the one next thing, starting with a verb |
| `short` | the same for the menu bar, at most 24 characters |
| `kind` | the id of a flow other than `work`. The item then shows in that flow's tab |
| `steps` | `false` hides the progress steps |
| `draft` | shown in the `code` stage when there is no `repos`. The user approves it or writes what to change |
| `hold` | `true` stops GitHub's state from replacing `turn` and `action` |

Always give `url`, so the user can open the source. In `ready`, the state of the PR on GitHub sets `turn` and `action` by itself.

## Events

Every event has `key`, `seq`, `at` and `type`.

| `type` | Meaning | More fields | Usual answer |
|---|---|---|---|
| `code_review` | the user read the diff or the draft | `ok`, `note` (what to change in a draft), `comments: [{id, file, line, side, code, text}]` | fix, then `put` `{"comments": [{"id": "c1", "status": "done", "reply": "…"}]}` |
| `tests_done` | the user tried it | `tests: [{id, result, note}]` | go on, or fix and ask again |
| `answer` | an answer to a question | `id`, `text` | `judge`, then the next question |
| `skip_quiz`, `resume_quiz` | in a hurry, or back again | | go on without arguing, or ask the next question |
| `pick` | the user chose a `candidate` | | start it |
| `close` | the user closed an `action` | `how`: `done` or `skipped` | nothing |
| `practice` | the user started a practice | `topic` | write 5 questions |
| `news` | the one-minute check found something | `items: [{kind, from, ref, title, url, size}]`, `more` | handle the batch with a helper of that `size` |
| `scan` | a scan button in Settings | `mode` | run that mode of the work flow |

`news` kinds: `issue` (assigned to the user), `ask` (a person asks something), `note` (an update), `review`, `ci`, `conflict`.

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

It runs every minute, so keep it fast and read only. Return `None` when there is nothing to read now. A row is news when its `sig` changes. Don't put a secret in an error message: errors are shown on the page.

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
