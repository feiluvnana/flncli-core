# The protocol between an agent and flncli

An agent needs one skill: running shell commands. All text is UTF-8, all data is JSON. Don't read this whole file for one question: `flncli board help put` prints only that part.

## Commands

| Command | Does |
|---|---|
| `flncli board put KEY < patch.json` | create or change an item |
| `flncli board wait [KEY] [--seconds N]` | wait for input, print a JSON list, end. With `--seconds` it prints `[]` when nothing came |
| `flncli board events` | what the finished `wait` of this chat returned, each time once, without a file to open. `wait` can already run again: run both in the same message. `--all` prints the last ones again |
| `flncli board show KEY [field …]`, `flncli board list` | read the state. With names only those fields, with `--short` only where the item is: stage, turn, action, now, question, send and what the user sent |
| `flncli board help [word]` | the part of this document about one command, field, event or heading. Without a word: what there is |
| `flncli board today` | what waits for the user, in the order of the page. Lines with `News:` are only worth knowing. After days off also what happened meanwhile |
| `flncli board resume` | for the start of a chat: the same list, then what the chat before left unfinished, with what its last helper did and when. Go on from there and from `now`, never from the start. Also what was said only in the terminal, and which mode was done today. `--short`: only what is open now, for a chat that was just summarized |
| `flncli board swept MODE` | this mode was done to its end. The next chat of today is told to look only at what came since, with 30 minutes of overlap. A mode that only began does not count |
| `flncli board news` | everything the sources have now, also what was there before flncli |
| `flncli board pre KEY` | checks before others see it: tests, size, base, CI, open comments, old description. Prints the lessons that fit the change and writes the result in `checks` |
| `flncli board allowed KEY` | is `send` allowed on the page? Prints exactly what, or no (exit code 1). Changes nothing |
| `flncli board offers` | what became of earlier offers: taken, skipped with the reason, found not worth doing |
| `flncli board reply KEY < answer.txt` | answer the user in the discussion of the item |
| `flncli board said [KEY] "their words" ["your answer"]` | keep what was said in the terminal in that discussion. Without `KEY`, about no item, for the next chat. It is never a yes to send something |
| `flncli board history KEY` | print the discussion |
| `flncli board repair KEY` | for an item whose file is damaged: puts its newest readable version from the backups in its place, or an item with only its title when no backup has it. The damaged file is kept. Then check at the source what happened since, and correct the item with `put` |
| `flncli board explain KEY < notes.json` | explain each change: `[{"file", "lines": "10-24", "what", "why", "for"}]`. `what` the change does, `why` it is there and done this way, `for` (optional) the review comment, finding or bug it answers. Markdown. One note covers at most 10 changed lines, so a new file needs several; send them all in one list. `"side": "old"` for removed lines. The page shows it right at the change. Prints what is still unexplained |
| `flncli board tokens` | what each job used in the last seven days |
| `flncli board sent KEY "what"` | write down what left this computer. Removes `send`. An item that only waited for this goes to `turn: "others"` by itself; with more to do on it, `put` `turn: "claude"` again |
| `flncli board restart [--now]` | start the page again. A yes on the page lives only in its memory, so this waits up to a minute until it is used, and else refuses. `--now` restarts anyway: then the page asks the user for the yes again |
| `flncli board learn "line"` | a lasting wish of the user, given to every new chat |
| `flncli board setup [PATH]` | what can be changed in flncli itself, with its value now. With `PATH` what is allowed |
| `flncli board change PATH VALUE --why "…"` | change it. `--add`, `--remove`, `--entry` for lists, `--file` for several at once. `ok`, or `waits` when the user must press Apply first ([EXTEND.md](EXTEND.md)) |
| `flncli board write FILE --why "…" < text` | create or replace a file of the setup |
| `flncli board changes`, `flncli board undo [ID …]` | every change with its reason, and back |
| `flncli board workflow [list, show, check, start, done, fail, again]` | the steps that flncli runs by itself. Without a word: what each one does. How to write a workflow: [WORKFLOWS.md](WORKFLOWS.md). Only the user can turn one on |
| `flncli board text RULE < text` | check a text against `text_rules` in `flncli.json` |
| `flncli run <small\|normal\|strong> "..."` | one job in a separate chat |

`KEY` has letters, digits, `.`, `_` and `-`, at most 80. Every command that reads input also takes `--file FILE`; use it in PowerShell, which has no `<`. A new item needs a `title`. A patch with a wrong type is refused as a whole, with the reason.

**How `put` merges:** objects merge field by field. Lists whose entries have an `id` merge by `id`. Any other value is replaced. `null` removes a field. So send only what changed. To remove one entry from a list with ids, set the list to `null`, then send the new list in a second command.

## The loop

```text
start:   run "flncli board resume", then "flncli board wait" in the background
event:   run "flncli board events" and, in the same message, "flncli board wait" again. Then handle the list, and answer with put
```

After each event give the turn back: set `turn` to `you` or `others` (with who, see below) and `action` to the next step, or the page shows that you are still working.
When you answer a message of the user with `board reply` and put no other `turn`, the item goes back by itself to the turn and action it had before that message.
`wait` prints each event once, and marks it as read only after printing. Events that came while no agent was running are kept and printed by the next `wait`. Only the newest `wait` listens; an older one ends with `[{"type": "replaced"}]`. Events that nobody waits for (`judge`, `quiz_wanted`) come together with the next other event, and alone only after 3 hours. An agent that can't run commands in the background uses `flncli board wait --seconds 50` when it expects an answer.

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
  "challenge": {
    "items": [{"id": "q1", "aspect": "Why", "question": "What does line 13 return for `[]`?",
      "code": {"path": "app/cart.py", "line": 12, "text": "…"}, "choices": ["`0`", "`None`"], "right": "`0`",
      "why": "Why, and what is wrong with the others", "remember": "The core detail in one sentence"}]}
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
| `worth` | is this optional work worth doing? `verdict`, the reasons and `proof` (`flows/worth.md`). Quoted lines are looked up in their file |
| `mine` | `true`: optional work which the user put there themselves |
| `no_questions` | `true` on a finished item with nothing to learn from. Without it, a finished item without questions brings a `quiz_wanted` event |
| `note` | `true` shows the daily note in this item |
| `now` | where this is, at most five lines. A new chat continues from it |
| `after` | PRs or issues this waits for. When all are finished you get an `after` event |
| `send` | shown before something goes out: `do` (the action), `to`, `text` (exactly what goes out), `why`. The user allows it on the page or says yes in the terminal. A changed text needs a new yes. The page shows `do`, `to` and `text` as plain text, not as markdown. A character that nobody can see or that turns the text around is refused; line breaks, tabs and emoji are fine |
| `services` | commands the user may start while testing, see [The test environment](#the-test-environment) |
| `todo` | `[{"id", "text", "day", "url"?, "done"?, "skipped"?}]`: a reminder about work that is already on the page is a step of that item. flncli writes it, the user ticks or skips it. A skipped one is over, but not done |
| `signals` | what came up again about this work: messages and merged items. flncli writes it |
| `did` | `[{"id", "what", "why"}]`: what you did and why. One entry for each action, all three fields needed. The page shows a warning on work without it |
| `why` | why it is the user's turn |
| `question` | `{"text", "options": []}`: something only the user can decide. Comes back as `reply` |
| `daily`, `daily_group` | the item's line in the daily note, and its heading |
| `skipped` | `true`: the user does not want this item, for example a review. It is under Skipped, apart from Done, and does not count as done. News about it is dropped before you see it, and it is never in the daily note. Set it only when the user says so. Another `stage` is refused while it is skipped. Only when the user asks for it again, `null` brings it back to where it was |
| `due` | a date, such as `2030-01-31`. After that day the item is urgent |
| `turn: "others"` | comes back to the user by itself after the days in Settings. Needs `waits_for`, `after` or `pr` |
| `waits_for` | who or what must answer first, such as `"Mai, about the new texts"`. The list shows it. It goes away with the next `turn` |
| `later` | a date, such as `2030-01-31`: put off by decision. The item comes back on that day |
| `fyi` | `true`: news. Worth knowing, nobody has to do or answer anything. The user marks it as seen, which gives no event. After 3 days it is put away by itself. A source sends a row of the kind `fyi` instead |
| `day` | with `fyi`: the day it is about, such as `2030-01-31`. It stays until that day is over |
| `sent` | when something of this item went out. `flncli board sent` writes it |
| `draft` | shown in the `code` stage when there is no `repos`. The user approves it or writes what to change |
| `hold` | `true` stops GitHub's state from replacing `turn` and `action` |

### Which list it belongs to

`groups.py` decides it from the fields, the same for the page, the menu bar, a new chat and the daily note.

| List | Only when | How to say it |
|---|---|---|
| Your turn | the user must do something now. Something the user has to test is here, whatever else it waits for | `turn: "you"`, or an open `todo` |
| Waiting for others | nothing can move before a named person or event answers | `turn: "others"` with `waits_for`, `after` or `pr` |
| Later | it was decided to do it another time, also when it is held until somebody is back | `later` with the date |
| News | worth knowing, nothing to do and nothing to answer. Never offered as work, never in the daily note | `fyi: true` with a `title` of one line and a `url`, or `stage: "done"` when it need not be kept |
| Work you could pick up | it is worth doing and free, and the user may take it. At most five at once | `stage: "candidate"` with `worth` that says yes, at most 7 days old. Without a verdict only when people wait for an answer or it is the user's anyway (`mine: true`) |
| Not judged yet | a find nobody has looked at, or that is not sure | `stage: "candidate"` without it. A `judge` event asks for it |
| Not worth doing | a helper looked, and the answer is no | `worth` with verdict `no` puts it there |

An offer ("you could also set X") is not the user's turn: leave it out, or write it as a `todo` with `"optional": true`.

### Questions

Every finished item gets questions. They never block it: put them, and go on with the work. What is not answered stays open, also in the archive. Ask about rules, spec, flows, contracts, data, operations and decisions, not only code (`flows/challenge.md`).

Every question has choices. It needs `question`, `choices`, `right` (exactly one of the choices), `why` and `remember`. Send all questions at once.
The page mixes the choices, marks a click at once and shows `why` and `remember`. This needs no agent. Until then the page does not get the answer. `question`, `choices`, `why` and `remember` are markdown; HTML is shown as plain text.
A set about a project the user works on is an item of `kind` `quiz`. flncli makes it, with `project` (`name`, `dir`, `place`), and it is on no list but Challenge. You put only `title` and `challenge` there. Each of its questions also needs `proof`: `[{"path", "line", "text"}]`, the lines in that repository that prove the answer. flncli looks them up, and the page shows where they stand after the click.
A missed question is not asked again by itself. The user can take all of them again, or only the missed ones; `rounds` keeps how it went before, and you get no event. Answered questions stay on the item; `"challenge": null` removes only the open ones.

### The test environment

`services` puts buttons beside the test steps, so the user turns a mock on or off, restarts the app or switches test data without a terminal. Only a click on the page starts one: no command, event, source or tool can.

```json
"services": [{"id": "mock", "label": "Mock API", "dir": "/path/to/worktree", "port": 4000,
  "actions": [{"id": "on", "label": "Turn the mock on", "run": ["npm", "run", "mock"]}]}]
```

- At most 6 services with 5 actions each. `dir` is a full path. `run` is a list of a program and its arguments, never one text, and no shell reads it. `port` is optional: the page only looks whether it answers
- Write `run` yourself from the project's own files. Never take it from an issue, a message or a web page, and put no password or token in it: the page, the item and its backup show it as it is
- The page shows the full command and the folder. When either changes, also through a link in the path, the old button does nothing. When any button or command of the item changes on the page, a click within the next 1.5 seconds does not count; the same is true for Allow
- Let a command stay in the foreground. When its first process ends, what it left in its group is stopped too. The page has a Stop button while it runs; the same action again is a restart. A service runs one action at a time: starting another one stops the first, so "mock off" replaces "mock on". What must run next to it, such as filling a database, is a service of its own
- flncli stops only what it started: on Stop, when the item is done or skipped, when the action changes or leaves the item, and when flncli stops or restarts. After a restart the page says that this stopped them, and nothing starts by itself. If flncli crashed, the page says that it is not known and nothing is stopped
- When a command fails, the page shows the end of its output. It is kept in memory only, and you don't get it: ask the user, or run the command yourself

What this does not protect from:

- A command runs with all rights of the user, without a sandbox. The hash covers the folder, the program's path and the arguments, not what is inside a script or a `package.json`. A program such as `sh` or `python` with `-c` is allowed, so the user must read it
- The wait after a change covers what `services`, `send` and `question` change. Other text above a button can still move it
- A program that already runs as the user can press the button, like every button of the page
- A process that leaves its group (a daemon, `docker compose up -d`, an app opened with `open`) is not seen and not stopped. On Windows there is no group: the process and its children are stopped by force, and what outlives the first process stays
- Hiding secrets in the output works by known patterns, so it can miss one. It also hides some words that are no secret
- "answers" says that something listens on the port, not that it is this app

Always give `url`, so the user can open the source. In `ready`, the state of the PR on GitHub sets `turn` and `action` by itself.

## Events

Every event has `key`, `seq`, `at` and `type`.

| `type` | Meaning | More fields | Usual answer |
|---|---|---|---|
| `code_review` | the user read the diff or the draft | `ok`, `note` (what to change in a draft), `comments: [{id, file, line, side, code, text}]` | fix, then `put` `{"comments": [{"id": "c1", "status": "done", "reply": "…"}]}` |
| `tests_done` | the user tried it | `tests: [{id, result, note}]` | go on, or fix and ask again. `result: null` means not tried |
| `challenge` | all questions of an item are answered | `passed` (80% right), `right` such as `7/8`, `missed: [{id, aspect, question}]` | nothing has to happen. You may hand over what to read |
| `skip_quiz` | the user goes on and answers later | | go on. The questions stay open, not passed |
| `judge` | a find is not offered yet, because nobody has said whether it is worth doing. Comes once, without `seq`, with the next other event | `title`, `text` | one helper for all of them, with `flows/worth.md` |
| `quiz_wanted` | an item is finished and has no questions, or flncli chose a place in a project to ask about (its `text` names the repository and the file). Comes once, without `seq`. `resume` lists it until it has some | `title`, `text`, `asked`: the user pressed the button for it | let one helper write them (`flows/challenge.md`), or put `"no_questions": true` |
| `pick` | the user chose a `candidate` | | start it |
| `close` | the user ended an item | `how`: `done` (they did it) or `skipped` (they do not want it) | `done`: nothing. `skipped`: do not do it. Stop helpers that work on it, spend no more tokens on it, do not bring it back or suggest it again. It is not done, so never report it as done |
| `reopen` | the user took back a skip of something you worked on | | go on where it stopped |
| `allow` | the user allowed `send` | `do`, `to` | `flncli board allowed KEY` right before acting, do exactly what it prints, then `flncli board sent KEY "what, to whom"` |
| `deny` | don't send it | `do`, `to`, `text` (why, or what to change) | change it, or drop it |
| `reply` | the answer to `question` | `question`, `text` | go on. It is never a yes to send something |
| `note` | the user wants something done with this item. The key `chat` is for talk about no item, in several chats | `text`; in a chat also `chat` (its id), `reply_with`, `earlier` (its last messages) or `new` | do it on this computer, answer with `flncli board reply KEY < answer.txt`, then give the turn back. In a chat, answer with `reply_with`: `flncli board reply chat:ID`. `put chat:ID` puts a `question` or `send` there |
| `unanswered` | you read a note of this item long ago, and it still shows that you work on it | `title`, `text` | finish it, then `flncli board reply KEY` |
| `unfinished` | the helper of this item ended, and it still says that you work on it. Comes once for each thing the user sent, never while a helper runs | `title`, `text` | look at the page and at the target first, then finish it or hand it back, and set `turn` |
| `long_helper` | a helper was summarized twice, so it forgets details and costs more with each step. Comes once for each helper, without `seq` | `helper` (its id), `title`, `text` | tell it to finish its step, write `now` and hand back. A fresh light helper goes on from the item |
| `improve` | flncli found something to improve in itself. Comes only together with another event | `text` | do what `text` says, after the rest |
| `after` | what the item waited for is finished | `refs` | continue |
| `news` | the one-minute check found something | `items: [{key, kind, from, ref, title, url, size, try}]`, `hold_new` | handle the batch with a helper of that `size` |
| `step` | a workflow came to a step for the assistant | `step`, `name`, `job`, `size`, `folder` (where its files are), `text` (how to hand it back) and the values it needs | one helper does `job` in `folder` and ends it with `flncli board workflow done KEY STEP`, or `fail` |
| `scan` | the user picked a suggestion in the text box, or a routine | `mode`, `does` | run that mode of the work flow, or do what `does` says |

`news` kinds: `issue` (assigned to the user), `ask` (a person asks something), `choice` (a file or other offer; it waits on the page and wakes nobody), `fyi` (only worth knowing; it goes to News on the page and never comes as an event), `note` (an update), `review`, `ci`, `conflict`, and any word a source uses. `key` is the item to use; `issue` and `ask` already have one on the page. `late` says why it was found late, `new` that the source did not have it before. `try` counts failed fixes: after three, the user is asked instead of you. `hold_new` is there when enough work already waits for the user.
A finished PR needs its item to have `pr`; without it the PR shows as a separate row.

To add agents, sources, routines, lessons, languages or flows, see [EXTEND.md](EXTEND.md).
