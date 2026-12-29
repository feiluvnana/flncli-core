# Modules (on the page: Tools)

Design. Not built yet: the code still works as `HOW-IT-WORKS.md` says.

flncli is a frame for anyone's own way of working. The core runs modules and keeps the gate. A way of working is a module too, also the one behind the tab Today.

## The rule

- **Core**: what nobody needs to change, and what nobody may change
- **Module**: everything a person may want different, or not at all

So the core has no settings. Every setting belongs to a module, also the general ones such as language and working hours. First-class modules are in `modules/` of this repository. A user's own modules are in `modules/` of their flncli folder and have the same shape.

## What stays core

| Part | Why |
|---|---|
| The page frame, the item store, events, history | The common ground of all modules. An item has a title, a link, whose turn it is, a step, and is open or done. What the steps are is not core |
| The views: list, changes, things to try, findings, questions, message to send | Modules may not bring HTML, so the core draws. A step names the view it wants |
| **The approval gate** | Must not be changeable, see below |
| The list of what an agent may do without a question | Same reason. No module can add to it |
| The one-minute round, its timeouts and error messages | One bad module must not stop the others |
| Storage, locks, backup, archive | One safe way to write |
| Counts for Statistics: events, stages, tokens (`stats.py`) | Statistics stays as it is, and limits on cost must always work |
| The module loader, settings form and settings check | Needed before any module exists |
| Running an agent, menu bar and tray, install, update | The same for everyone. *Which* agent is a module setting |

When a module is off, the core uses a fixed answer:

| Question | Answer without the module |
|---|---|
| Is it working time? | Yes, always |
| May I notify now? | No notifications |
| Which language? | English page |
| What is on the first tab? | One plain list of open items, so a waiting approval can always be answered |
| Which assistant? | None. The page, checks and lists work, buttons that need an assistant are hidden |

### The gate

Nothing leaves the computer without the user's yes.

- The gate stays as it is: the yes is given on the page, for the exact text, is kept only in the memory of the page's process, and ends after a fixed time
- A module can only *fill in* the item field `send`. No hook gets the list of approvals or can add to it
- **A module has no HTML and no script.** A script on the page could press Approve. Modules give data and the core draws it
- There is no hook that sends. The assistant sends after `flncli board allowed KEY` says yes. A module adds only the text that tells how (`sends`, below)
- Everything a module talks to must be in its `talks`. The test that finds unlisted places also reads `modules/`

The limit, said openly: a module is Python with the user's rights, and Python can open a connection by itself. No gate inside flncli can stop that. So:

1. First-class modules are reviewed and tested here: they only read
2. A user's own module is off until the user turns it on. The page cannot install one or show a field for a path or a command
3. Hooks of a user's module run in a child process with a time limit, so they cannot reach the approvals in memory

## Layout

```
flncli-core/
  board.py config.py loader.py agents.py …     core
  modules/github/
    module.json     what it is, settings, what it talks to
    module.py       hooks (optional)
    prompt.md       lines for the assistant (optional, at most 10)
    *.md            flow files (optional)
    vi.json         translations of its texts, for your own modules too (first-class: required). A missing text stays English
    test_github.py  its tests
your folder/
  flncli.json       "modules": {"github": {"on": true, …}}
  modules/<name>/   your own modules, same files
  sources.py        still works: the short form for a small script
```

- The name is the folder name: small letters, digits, `-`
- Your module with the name of a first-class one replaces it completely. Nothing is mixed
- `sources.py` and `commands` are shown together as one module called "My scripts"

## module.json

```json
{
  "title": "GitHub",
  "about": "Pull requests, reviews and issues that wait for you",
  "page": "module",
  "on": true,
  "talks": [["api.github.com", "reads your pull requests and issues"]],
  "programs": ["gh"],
  "secrets": [],
  "settings": {
    "review_days": {"type": "number", "min": 0, "max": 60, "default": 1,
                    "label": "Remind after this many days without a review", "was": "settings.review_days"},
    "probe": {"type": "text", "file_only": true, "label": "A path only the right account can read", "was": "github_probe"}
  },
  "sends": {"reply": "Post with `gh pr comment`."}
}
```

| Key | Meaning |
|---|---|
| `page` | `overview` or `module`: where the settings are shown |
| `on` | On for a new user? Always treated as `false` for a user's own module |
| `tab` | Name and icon of its own tab |
| `steps` | The steps of its items, see "A way of working" |
| `needs` | Other modules that must be on, only when it cannot work without them |
| `flows` | Same form as `flows` today: file, name, steps, `modes`. Each mode is one suggestion in the scan box |
| `kinds` | Item kinds it adds: name, icon name, model size |
| `uses` | Page parts to count for the usage record |
| `was`, `on_was` | The old key, for the move from 1.0.0. Removed in a later version |

**Setting types**, and no others: `yes_no`, `number` (min, max), `choice` (options), `text` (one line, max length), `list` (of text), `dates`, and `json` for a form that is richer than that, such as checklists per repository. `json` is always `file_only`; the page says only that it is set.

- The page draws the form from this. No module writes form code
- The core checks each value against the type when it is saved and when it is read. A wrong value in the file gives the default and a message in `flncli check`
- `file_only` settings are shown but cannot be changed on the page. **Paths, commands and addresses are always `file_only`**: the page must not be able to run or read something new
- For every module with a `read` hook the core adds one setting, `every`: seconds between checks, 60 to 14400

## Hooks

A hook is a function in `module.py`, found by its name. Data in, data out. Each one is needed by a feature of today; there is no other.

| Hook | Gives | Used today by |
|---|---|---|
| `read()` | Rows, the same form as a source in `PROTOCOL.md`; `None` = nothing to read | github, slack, feeds |
| `read_url(url)` | Text of a link, or `None` if it is not its link | github, a ticket system |
| `settle(refs)` | Which of these are merged or closed | github |
| `page()` | Its data for the page | github, daily |
| `changed(item)` | Nothing. Called after an item changed | slack |
| `clicked(item, event)` | The new item after a click in one of its views, such as an answer to mark. Never called for `allow` | challenge |
| `before(item)` | Lines to look at before the user reviews or sends | work, github |
| `tick(now)` | Nothing. Once each round, for work at a set time | hours, daily |
| `tidy()` | What it cleaned of its own data | work, recap |
| `signals()` | Facts for the improve helper: errors, tokens, unused parts | all with something to report |
| `check()` | Lines for `flncli check` | github, work |
| `command(args)` | Runs `flncli <name> …` | daily, tidy, improve |
| `working(now)`, `quiet(now)` | Yes or no | only hours and notify |

- No base class, no registry, no events between modules. `loader.each("read")` calls the hook of every enabled module
- Every call has a time limit. An error is shown on the page with the module's name, and the round goes on
- Modules never import each other. They ask the core: `config.setting("hours.from")`, `loader.working()`
- **Buttons**: a module sets the existing item fields (`action`, `choices`, `send`), or adds a scan mode. New button types are a core change, so the page stays simple

`gitlab` as an example needs `read`, `read_url`, `settle` and `sends`: one folder and no change in the core.

## A way of working

A module with `tab`, `steps` and a flow file is a complete way of working. It needs no Python:

```json
{
  "title": "Articles",
  "tab": {"name": "Articles", "icon": "pencil"},
  "steps": [{"id": "draft", "name": "Write", "view": "text"},
            {"id": "facts", "name": "Check the facts", "view": "findings"},
            {"id": "send", "name": "Send to the editor", "view": "send"}],
  "flows": {"articles": {"file": "articles.md", "modes": {"ideas": "Find new topics"}}}
}
```

- `view` is one of the core's views: `text`, `changes`, `try`, `findings`, `questions`, `send`. A new view is a core change
- The flow file tells the assistant how to do each step. A person can start from an empty module, from a copy of `work`, or change only the steps of `work` in their `flncli.json`
- Several can be on at the same time, each with its tab. A source gives rows, and `takes` in the module's settings says which kinds go to which tab. Without it, all go to the first one
- Whatever the steps are, everything that leaves the computer goes through the `send` view and the gate

`work` is the first-class one, for any kind of job: **Make, Check, Deliver**. "The user tries it" and "Challenge" are ready-made steps that a person adds. Challenge needs the `challenge` module; without it the step is left out.

## Private process, public modules

A first-class module gives the *form*. A person's own steps, order, rules, sources, hours, texts and names are *values*, and stay in their folder.

| In `modules/` here | In the user's folder |
|---|---|
| "There are steps, each with a view", three neutral ones | Which steps, in what order, who does what |
| "There are working hours, days off, tasks at a set time" | The hours, the days, the tasks |
| "A message has rules" and how to check them | The rules |
| How to read a service | Which channels, projects, accounts, people |

How it is kept:

1. **Neutral defaults.** A default must fit someone with another job, country and language. If it does not, there is no default and setup asks. The page language comes from the system when a translation exists, else English
2. **One direction.** flncli never writes into the core's folder, and nothing copies a value from a user's folder to a default here. Examples in documents and tests are made up from nothing, not a real setup with other names
3. **A check before each commit and push of the core**: `flncli check --public`. It compares the files *and the commits not pushed yet* with the user's own folder: names, hosts, ids, paths, titles, times of tasks, step lists, and any six words in a row. It prints file and line. It runs only on that computer, because the words it looks for must not be in this repository either
4. **`improve`** gets counts and error places, not texts of items or flows. When a wish comes from one person's process, it changes that person's folder. It runs the check before it commits, and a push needs a yes
5. What was pushed once stays readable in the history. So the check runs before, not after

## Settings pages

The settings area has four subpages:

| Subpage | Content |
|---|---|
| **Settings**, first page (`overview`) | The main settings page. Forms of modules with `"page": "overview"`, and what the assistant learned |
| **Module** (new) | One row per module: icon, name, one line, state, switch. Opening a row shows its settings, missing secrets or programs, what it talks to, last check and tokens in the last 7 days |
| Statistics | As now |
| About | As now. Its lists of flows, sources and connections come from the manifests |

- Each setting is shown in one place only. Overview modules are in the Module list too, with a link to it
- Groups in the list: On, Off, Needs something. No other buttons
- Icons are names from the icon set the page already has. A module cannot bring its own drawing

## On and off

- State: `modules.<name>.on` in `flncli.json`. A change works from the next round, without a restart
- **Off means**: `module.py` is not imported, no hook, no lines in a prompt, no tab, button, command or signal. Only `module.json` is read, for the list
- Off deletes nothing. Its settings, items and state files stay. Open items stay in the list and can be finished
- A module whose `needs` are off shows "needs …" and does not run

## Secrets

- Never in `module.json`, `flncli.json`, state, events or a prompt
- First choice: the tool that already has the login (`gh`, the agent's own connections). Then flncli never sees a secret
- Otherwise the module names it in `secrets`, and `loader.secret(name)` reads the environment, then the system's key store. Only a name the module listed is given
- The page and `flncli check` show "found" or "missing", never the value. The page has no field to type one

## First-class modules

Shown on the first page of Settings:

| Module | From | Settings |
|---|---|---|
| `language` | `lang/`, `config.py` | Page language, languages for translation |
| `assistant` | `agents.json`, `assistant.md`, `learned.md` | Agent, model; own agents (`file_only`) |
| `hours` | `routine.py` | Working days, from, to, days off, tasks at a set time |
| `notify` | part of `board.py` | Notifications, quiet hours, remind after days, follow-up text |
| `usage` | part of `stats.py` | Keep a record of how the page is used |

Shown in Module:

| Module | From | Settings |
|---|---|---|
| `github` | half of `board.py`, part of `watch.py` | Review reminder and its text, account check |
| `slack` | `slack.py` | Groups, bots |
| `calendar` | new | How many days ahead. Reads through the claude.ai connection of Google Calendar, a few times a day, with a tool that can only list |
| `sentry` | new | Projects, smallest number of users. Reads through the official `sentry` program |
| `feeds` | `ready.py` | Folders and feeds (`file_only`) |
| `work` | The tab Today: part of `board.py`, `flows/work.md`, `pre.py` | Review limit, checklists, text rules, lessons; steps, modes, work folder (`file_only`) |
| `challenge` | `challenge.py`, `topics.py`, `flows/challenge.md` | None. Optional questions on a task or, with its setting `projects`, about a project; never blocks anything |
| `chat` | `chats.py`, part of `board.py` | None. The chat with the assistant and its past sessions, about anything, not only work |
| `memory` | `memory.py` | Folders of lessons, flows, memory files and skills (`file_only`) |
| `daily` | part of `board.py` | Form of the daily note |
| `recap` | `recap.py` | None. Off = no Recap and Translate buttons |
| `tidy` | `tidy.py` | None |
| `improve` | `improve.py`, `flows/improve.md` | None |

Why some are where they are:

- **Core rules, not modules**: one task only once (`same.py`), Skip for good, closing what is no longer true, and no code handed over without an explanation. Every module gets them, and none can switch them off
- **Progress** is core too (`progress.py`). A module reports what it is doing, and the page shows it in the same way for all
- **Working hours**: a module by the rule, but on the first page of Settings, because slack, daily, reminders and tasks at a set time all use it. Today slack has its own hours and one count ignores the days off. After this there is one answer for all
- **Language and assistant**: they differ per person, so they are modules. The part that must be the same stays core: running an agent and the list of what it may do without a question
- **Hunt** is not a module. It is the scan modes of `work` plus the sources of the enabled modules
- **Ticket systems** are modules in the user's folder today (a script, and a scan mode), and so are error trackers other than Sentry. One becomes first-class when it is general enough for others. Then it needs no change in the core

## Move from 1.0.0

No data may be lost, and an old setup must work without a change by hand.

| Old in `flncli.json` | New |
|---|---|
| `settings.interface`, `settings.languages` | `language.page`, `language.languages` |
| `settings.agent`, `settings.assistant_model`, `agents` | `assistant.*` |
| `settings.slack_from`, `settings.slack_to`, `days_off`, `routines` | `hours.*` |
| `settings.notify`, `quiet_from`, `quiet_to` | `notify.*` |
| `settings.nudge_days`, `review_limit`, `checklists`, `text_rules` | `work.*`. Reminders on the page also come with notifications off |
| `settings.usage_on` | `usage.on` |
| `settings.github_on`, `review_days`, `github_probe`, `reminder` | `github.*` |
| `settings.slack_on`, `slack_minutes`, `slack_groups`, `slack_bots` | `slack.*` (`slack_minutes` is `slack.minutes`) |
| `settings.check_seconds` | `every` of github and feeds |
| `watch` | `feeds.places` |
| `work_dir`, `lessons`, `flows.work` | `work.*` |
| `daily` | `daily.*` |
| `tidy`, `improve` set to `false` | `tidy.on`, `improve.on` |
| `commands`, other `flows`, `sources.py` | Stay. Shown as "My scripts" |

1. On reading, old keys are changed to the new form in memory. So nothing breaks before the file is written
2. The next `flncli web` writes the new form once, after a copy to `flncli.json.1.0.0`. Both steps use the same function
3. A key that no module knows stays where it is, and `flncli check` names it
4. **State files keep their place and name.** A moved file would make every old row look new. Only a new module uses `state/<name>/`
5. **New defaults do not change an old setup.** Where 1.0.0 used a default that is now different (page language, languages, hours, the five steps of Work), the move writes the old value into the user's file
6. A source in `sources.py` with the name of a module still replaces that module's `read`

Test: a made-up 1.0.0 setup with every old key gives the same settings, rows and items before and after, and a second run changes nothing.

## Tokens

- A module that is off costs nothing: its `prompt.md` is not in the role and its flows are not listed
- The role is the short core text plus the `prompt.md` of enabled modules, in a fixed order, so the prompt cache keeps working. A flow file is read only when the flow starts
- `sends` text is printed by `flncli board allowed KEY` together with the yes. It costs tokens only when something is really sent
- Hooks use no model. The one exception is slack's search with a small model; its tokens are counted under its name
- Tokens are recorded per module, so the Module page and `improve` can say "costs much, used little"
- Tests: no text of a disabled module is in the role; with all modules on, the role is not longer than in 1.0.0

## Build plan

The full test suite is green after every step. Start only when no other work on the core is open.

**Step 1, one agent: the loader, no change to see**
`loader.py`, all `module.json` files, setting types, old keys in memory, `config.setting("module.key")`. Split `tests/test_core.py` by feature, so later parts do not edit the same file. The version hash includes `modules/`. `flncli check --public` and the neutral defaults come first, so every later commit is checked.

**Step 2, one agent: `board.py`, `flncli.py` and `watch.py` call only hooks**
Each module gets a thin `module.py` that calls the old file. Code that is inside `board.py` today (GitHub, Work, daily, notify) goes straight into its `module.py`. Split the class that is both the round and the GitHub reader. Cut `assistant.md` into the core text and the `prompt.md` files. The fixed list of stages in `board.py` becomes the steps of `work`; the ids stay, so old items stay valid. After this the core names no feature. This is the hard step: do github first, then one module at a time, with the tests after each.

**Step 3, up to six agents in parallel: move the code**
Each owns only these files. `board.py`, `config.py`, `loader.py`, `flncli.py` and `tests/home.py` are frozen; a needed change there is written down for step 4.

| Part | Folders in `modules/` | Old files it empties |
|---|---|---|
| A | github | `watch.py` (its GitHub part) |
| B | slack, feeds, hours | `slack.py`, `ready.py`, `routine.py` |
| C | challenge | `challenge.py`, `flows/challenge.md` |
| D | work, daily, recap, chat, memory | `pre.py`, `recap.py`, `chats.py`, `memory.py`, `flows/work.md` |
| E | tidy, improve, usage | `tidy.py`, `improve.py`, `flows/improve.md`, `stats.py` (only its page parts) |
| F | language, assistant, notify | `board.html` and `lang/` (first page of Settings, Module page, forms), `agents.json` |

**Step 4, one agent: finish**
Remove the old files and make the changes written down in step 3. Child process for users' modules. Write the new `flncli.json` form. Update `EXTEND.md`, `HOW-IT-WORKS.md`, `PROTOCOL.md` and the test workflow.

**Step 5: prove it**
A made-up module in the tests uses only this document: it has a setting, a source, a `sends` text and an error. It appears in the list, works, and disappears when off. It tries to approve its own `send` and fails. A second one is a way of working without Python, with its own tab and steps. Then move the user's folder, with a backup and their yes.

## Not included

A module store, installing from the page, versions and dependencies between modules, module HTML, hooks that nobody uses yet. Add one of these when a real module needs it.
