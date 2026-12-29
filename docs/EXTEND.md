# Change and extend flncli

## Two folders

The core is the program, the same for everyone. Your flncli folder is your setup: `flncli.json`, `flows/`, `sources.py`, `learned.md`, scripts, `state/`.

- Would another person with other work want this change? Then make it in the core, run `python3 -m unittest discover -s tests` there, update its docs and commit it there. If it is only about one user, change only their folder
- Never copy core code into the user's folder, and never work around a missing core feature there
- The core may be public. Never put names, companies, links, tickets or paths of a user in it. Ask before pushing it
- flncli also improves itself: when it opens the assistant, or a chat stays open, and there is something new (a crash, a wish about flncli, unused parts, a jump in tokens), at most once a day, a helper follows `flows/improve.md`. The check is `improve.py` and costs no tokens. Changes show on the page; nothing is pushed. `"improve": false` in `flncli.json` turns it off.

`flncli check` shows whether the setup works and whether the core has changes that are not committed or pushed

## Change something from the chat

Everything in a setup is changed with commands, never by editing `flncli.json` yourself. They check the value, keep what flncli does not know, write down why, and can be undone.

```bash
flncli board setup                      # what there is, with its value now
flncli board setup hours.from           # one of them: what is allowed, an example. Other words search: setup days off
flncli board change hours.from 10 --why "I start later now"
flncli board change days_off --add 2030-01-01 --why "New year"
flncli board change routines --add '{"at": "weekdays 10:00", "title": "Post the daily note"}' --why "…"
flncli board change routines --entry "Post the daily note" '{"at": "weekdays 09:30"}' --why "…"
flncli board change routines --remove "Post the daily note" --why "…"
flncli board write flows/essays.md --why "…" < essays.md
flncli board changes
flncli board undo                       # the last one, or the ids from the list
```

- `null` as the value takes a setting out, so its default counts again. An entry of a list is named by its title, its text or its number
- What belongs together is one change, all or nothing: `flncli board change --file change.json` with `{"why": "…", "what": "…", "changes": [{"path": "flows.essays", "value": {"file": "flows/essays.md"}}, {"file": "flows/essays.md", "text": "…"}]}`. `"text": null` moves a file to the archive
- `--what` is one line for the list, in the user's language. Without it flncli writes one itself
- It works at once, without a restart, unless the answer says otherwise. Your assistant's own settings and flows count in the next chat
- After each change the checks of `flncli check` run that need no network and none of your scripts. When they find something new, the change is taken back and the reason printed
- Undo takes back only that change. When the same value or file was changed again after it, undo says so and does nothing. Several ids go back in one step

**What makes the computer run or read something new waits for the user.** The command then prints `waits`, nothing is changed yet, and the page shows the exact difference and everything that would run, with Apply and No (Your turn, and Settings, Changes). It is for:

- `commands`, `sources`, `agents`, `work_dir`, and settings that are `file_only`, such as folders and feeds to follow
- turning on a tool of the user, and any change of its code while it is on
- a script that something runs: named by a command or by `sources`, or named by such a script. Also a new file that Python would take instead of one of its own, such as `csv.py`
- instructions or lessons outside the flncli folder, and other words for the buttons of a yes
- turning off the guard (`assistant.guard`), and your own `helpers`, which can bring commands with them
- undo, when it would start one of these again

flncli looks for names. It does not see through a script that builds a file name out of pieces. A new script that nothing runs needs no click, and neither does a file under `workflows/`: a workflow is turned on by itself. When the content changes after the page showed it, Apply does nothing and shows it again. Commands get a script by its program, such as `["sh", "scripts/x.sh"]`: a new file is not executable.

Not possible this way: `state_dir`, files with secrets or permissions, hidden files, links, and everything outside the flncli folder.

## Add an agent

One entry in `agents.json`, or under `agents` in your `flncli.json`:

```json
"myagent": {
  "chat": ["myagent", "{session}", "--model", "{model}", "{prompt}"],
  "new": [],
  "job": ["myagent", "--print", "{prompt}"],
  "text": ["myagent", "--print", "--read-only", "{prompt}"],
  "models": {"small": "…", "normal": "…", "strong": "…"}
}
```

- `chat` opens the normal screen, `job` does one task and prints it, `text` answers from the given text without changing anything
- `{role}` is for standing instructions. Without it they go in front of `{prompt}`
- `{allow}` becomes a permission list in Claude Code's format: read your flncli folder and the core, and run `flncli board`. Everything else keeps the agent's normal questions
- `{helpers}` becomes the entry's `helpers` in Claude Code's `--agents` format: small helpers with few tools, which start with far fewer tokens than a general one. `model` is a size. Without `helpers`, leave it out
- `{settings}` becomes Claude Code's `--settings` with the hooks of `guard.py`. Leave it out for another agent
- `"env": {"NAME": "value"}` is set for this agent only, unless you set the name yourself. `{max_helpers}` is the number from Settings
- `"fresh": true`: flncli may begin a fresh chat by itself. Only for an agent that writes its chats like Claude Code
- `{main}` becomes the name of the chat itself in that same list, from the entry's `main`: its `tools` are all the chat has, so it can only hand out work. When a flow is a skill, the chat keeps all its tools
- `{model}` must follow its option. When a size has no model, both are left out
- `"stdin": true` gives the prompt of `text` through standard input. `{prompt}` must be last
- `"skill": "/{skill} {words}"` if the agent has skills. Otherwise it is told to read the skill's file

### Your own light helpers

A general helper loads every connection. One with only the tools it needs is much smaller. Write it in `flncli.json`, under `helpers` or `modules.assistant.helpers`:

```json
"helpers": {
  "flncli-tickets": {"model": "small", "tools": ["Bash", "mcp__tracker__get_ticket", "mcp__tracker__list_tickets"], "description": "Light helper that reads tickets. Changes nothing."},
  "flncli-check": {"model": "normal"},
  "flncli-read": null
}
```

- They go on top of the ones in `agents.json`, by name: a new name adds one, a known name changes only the fields you give, `null` takes it away. `tools` and `description` are needed for a new one, `model` is a size or a real name
- `mcp__tracker__*` gives every tool of a connection. Name single tools that only read when you can: fewer tokens, and nothing to send with
- Other fields of [Claude Code's helpers](https://code.claude.com/docs/en/sub-agents) work too, such as `maxTurns` and `omitClaudeMd` (starts without your CLAUDE.md files, for a helper that only reads)
- The rules for helpers are added by themselves, unless you give a `prompt`. `flncli check` says what is wrong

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

A row can also have `"path"` (a file on this computer) instead of a `url`, and `"settled": "you answered at 14:10"`, which closes an item that nobody has started. A row that is just missing closes nothing, because a read can be incomplete. A `settled` row is also forgotten, so the ticket is news again when it comes back. `"at"` (ISO time, optional) says when it happened: a new row from long before the last check is shown quietly.

`MISSED = {"tickets": all_my_open_tickets}` is optional: functions of the same form that give everything open for you, also what was told before. Once a day, and with `flncli missed`, it is compared with the page, and what is on no list is added.

Without a script: `"watch": [{"folder": "~/Inbox"}, {"rss": "https://example.com/feed.xml", "kind": "note"}]`.

It runs every minute, so keep it fast and read only. After two minutes without an answer it is skipped, and Settings says so. Return `None` when there is nothing to read now. A row is news when its `sig` changes. Don't put a secret in an error message: errors are shown on the page.

## Routines

```json
"routines": [{"at": "weekdays 10:00", "title": "Post the daily note", "url": "https://…", "within": 2},
             {"at": "last workday 14:00", "title": "Close the timesheet", "how": ["…"]},
             {"at": "mon 09:00", "title": "Plan the week", "to": "assistant", "mode": "morning"},
             {"at": "2030-01-15", "title": "Deadline of the project", "show": true}],
"modules": {"hours": {"days_off": ["2030-01-01", "2030-02-04..2030-02-10"]}},
"daily": {"done": "Yesterday", "today": "Today", "waiting": "", "line": "- {title}"}
```

Holidays belong to the `hours` tool, like the working days and hours (`days`, `from`, `to`). They can be set on the page. A `days_off` outside `modules`, from an older setup, still works until the tool has its own.

`at`: `daily`, `weekdays`, `mon,thu`, `first workday`, `last workday`, `day 25`, a date, or `thu every 2 weeks from 2030-01-10`, then an optional time. `within` is the number of hours after which it is no longer useful. `note: true` shows the daily note in the task. `show` only lists it under "Coming up". `to: "assistant"` starts that mode. `daily` is the form of the note on the Today page; an empty heading leaves that part out. `group` and `sub` are the forms of a heading (`daily_group`) and of the lines below it, and `"only_written": true` lists only items that have a `daily` line.

## Settings of a tool

Each part is a tool with a switch on the page Settings, Tools. Its settings are under `modules` in `flncli.json`. The old keys still work; when both are there, the new place wins:

| Old key | New place |
|---|---|
| `"watch": […]` | `"modules": {"feeds": {"places": […]}}` |
| `"daily": {…}` | `"modules": {"daily": {"form": {…}}}` |
| `"checklists"`, `"text_rules"` | `checklists` and `text_rules` in `"modules": {"work": {…}}` |
| `"memory"` | `places` in `"modules": {"memory": {…}}` |
| `"slack_groups"`, `"slack_named_only"`, `"slack_bots"` | `groups`, `named_only` and `bots` in `"modules": {"slack": {…}}` |
| `"github_probe"` | `probe` in `"modules": {"github": {…}}` |
| `"tidy": false`, `"improve": false` | `"modules": {"tidy": {"on": false}, "improve": {"on": false}}` |

To write a tool of your own: [MODULE-API.md](MODULE-API.md).

## Lessons and limits

`"lessons": "lessons.md"` names a file with one section for each lesson. A line `when: **/login/**, showDialog` says when it fits: a changed file, or a word in the added lines. `pre` and the page show only those.
`"checklists": {"repo name": ["…"]}` shows beside the changes of that repository.
`"limits": {"code_lines": 500, "open_days": 5, "need_tests_from": 20}` are the limits of `pre`. `"explain_lines": 10` is how many changed lines one explanation may cover.
`"text_rules": {"reply": {"start": "Hi", "lines": 5, "chars": 600, "must": [], "never": ["maybe"]}}` are for `board text`.
`"reminder": "Could you review {title}? {url}"` is the text offered when nobody reviews, `"follow_up"` the one when nobody answers.

## Add a language

Recap and Translate: add the name in Settings. The page itself: copy the English phrases into `lang/<code>.json`, such as `{"Your turn": "…", "{0} of {1} passed.": "…"}`, and set `"interface": "<code>"` in `flncli.json`.
To translate the names of your own steps and modes, or to change a text, put the same kind of file in `lang/<code>.json` in your flncli folder. Your texts win.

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
