# How to write a tool

The page says **tool**, the code and this document say **module**: a tool is a folder in `modules/`.
Why it is built this way: [MODULES.md](MODULES.md). This page is the contract between `loader.py` and a module. The worked example is `modules/hours/`.

## Start

1. Make a folder: `modules/<name>/` in this repository, or `<your flncli folder>/modules/<name>/` for one that is only yours. The name has small letters, digits and `-`
2. Write `module.json`. With only this file the module is already in the list
3. Write `module.py` with the hooks you need. Leave out the rest
4. Turn it on in `flncli.json`: `"modules": {"<name>": {"on": true}}`

| File | Needed | What it is |
|---|---|---|
| `module.json` | yes | What the module is and its settings. Read without running anything |
| `module.py` | for hooks | Imported only when the module is on. Other `.py` files next to it: `from . import other` |
| `prompt.md` | no | Added to the role of the assistant while the module is on. 10 lines at most |
| `<flow>.md` | no | A flow named in `flows` |
| `vi.json` | in this repository | `{"English text": "translation"}` for every text the page shows |

## module.json

Only `title` and `about` are required. An unknown key is an error, so a typing mistake is found.

```json
{
  "title": "Tracker",
  "about": "Reads the tickets that are assigned to you.",
  "icon": "pr",
  "page": "module",
  "on": false,
  "talks": [["tracker.example.com", "Reads tickets"]],
  "secrets": ["TRACKER_TOKEN"],
  "settings": {
    "projects": {"type": "list", "label": "Projects", "default": []},
    "every": {"default": 300}
  },
  "sends": {"tracker": "A comment on a ticket"}
}
```

| Key | Meaning |
|---|---|
| `title`, `about` | Name, and one line on what it does |
| `icon` | The name of an icon the page already has |
| `page` | Where its settings are: `overview` or `module` (default) |
| `on` | On from the start. Counts only for a module of this repository |
| `talks` | `[place, what it does there]` for each connection it makes |
| `programs` | Programs it needs. If one is missing it does not run |
| `install` | How to get such a program: `{"gh": {"about": "The official …", "darwin": "brew install gh", "win32": "…"}}`, with `darwin`, `linux` and `win32` as far as there is one simple official command. The page then offers it, and it runs only after Allow. Counts only for a module of this repository |
| `secrets` | Names it may ask for with `loader.secret` |
| `needs` | Modules that must be on |
| `settings` | See below |
| `seconds` | Another time limit for a hook, such as `{"read": 300}`. 600 at most |
| `sends`, `tab`, `steps`, `kinds`, `uses`, `flows` | Data for the core: see MODULES.md. `view` of a step is `text`, `changes`, `try`, `findings`, `questions` or `send` |
| `always` | `true`: it cannot be turned off. Counts only for a module of this repository |
| `on_was` | The old key that turned it on, such as `settings.github_on` |

## Settings

Each has `type`, `label` and `default`. It may have `help` (one line under the label), `file_only` (the page cannot change it: use it for paths and commands), `was` (the old key) and `times` (the old number times this).

| Type | Value | Also |
|---|---|---|
| `yes_no` | true or false | |
| `number` | A whole number | `min`, `max`, both required |
| `choice` | One of `options` | `options`, required |
| `text` | One line, 300 characters at most | `max` |
| `list` | Texts, 200 at most | `options`, `max` for each text |
| `dates` | `2030-01-31` or `2030-01-31..2030-02-02` | |
| `json` | A list or an object, always `file_only` | |

- Read one with `loader.setting("tracker.projects")`. Read it when you need it, not at import: it can change without a restart. An edit of `modules` in `flncli.json` by hand counts from the next round, about a minute later
- The value comes from `modules.<name>` in `flncli.json`, else from the old key in `was`, else it is the default. A wrong value gives the default and a line in `flncli check`
- A module with `read` gets the setting `every` by itself: seconds between two checks, 60 to 14400

## Hooks

A hook is a function at the top level of `module.py`: a plain `def` at the start of a line. There is no class and no registration. The loader finds the names by reading the text, so a hook that is imported or assigned is not seen.

| Hook | Returns | Seconds |
|---|---|---|
| `read()` | Rows for the list: `[{"id", "kind", "from", "ref", "title", "url", "sig"}]`, all texts and all needed. `sig` changes when there is news; the kinds are in `watch.py`. An optional `at` (ISO time) says when it happened: a new row from long before the last check is shown quietly. The kind `fyi` is for News: worth knowing, nothing to do, wakes nobody; an optional `day` (`2030-01-31`) says when it is over. `{id: row}` also works. `None` = did not look | 120 |
| `missed()` | Everything that is open for the user now, in the form of `read`, also what was told before. Called once a day and by `flncli missed`; what is on no list then goes to the page | 120 |
| `read_url(url)` | One row for a link the user pasted, or `None` if it is not yours | 60 |
| `settle(refs)` | `{ref: "merged" or "closed"}` for what is finished elsewhere | 120 |
| `page()` | Data for its page | 10 |
| `changed(item)` | The item, after another part changed it | 10 |
| `clicked(item, event)` | The item after a click in one of its views. Never called for the user's yes or no to a message | 10 |
| `before(item)` | Text the assistant gets before it starts on the item | 60 |
| `tick(now)` | Nothing. Once each round | 60 |
| `tidy()` | What it cleaned of its own data | 120 |
| `signals()` | Counts for `improve`. No texts of items | 30 |
| `check()` | Lines for `flncli check`: `[(ok, text)]` | 60 |
| `command(args)` | Runs `flncli <name> …` in the terminal and may print. A command of the core or a flow with that name comes first | none |
| `working(now)` | Only `hours`: is it working time? `now` can be a date, which asks about the whole day | 5 |
| `quiet(now)` | Only `notify`: must notifications wait? | 5 |

- The core calls `read`, `missed`, `tick`, `check`, `command`, `working` and `quiet`. **The others are not called yet**: their form is decided, but a module cannot rely on them in 1.0.1. The same is true for `sends`, `tab`, `steps`, `kinds` and `uses` in `module.json`
- Arguments are copies. What you return must be plain data that fits in JSON; `(a, b)` becomes `[a, b]`
- Raise an error with a text a person can read. The core shows it at the module, keeps the old data and goes on with the other modules. Do not catch an error only to return an empty list: then every row looks finished
- A hook that takes too long is left behind and is not started again until it ends
- Hooks use no model

## What a module may use

`import loader` gives `setting(path)`, `secret(name)`, `working(when)` and `quiet(when)`. Also free to use: `config.ROOT`, `config.STATE`, `system.save`, `system.lock`, `system.program`. Keep data in `config.STATE / "<name>"`.

- The words of `prompt.md` stand at the end of the part "Work" of the role, so write bullets without a heading
- Never import `board` or another module. Ask the core, or use `needs`
- `loader.secret` works in the thread that runs the hook. Read it first, then start your own threads
- Send nothing by yourself. Anything that leaves the computer in the user's name is a draft in the `send` view and waits for the user's yes
- Give no HTML and no script. The page draws the data

## On, off and your own modules

- Off: `module.py` is not imported, and the module has no hook, prompt, button or command. Its settings and data stay
- Your own module is off until you turn it on, whatever its `module.json` says
- Your own `github` or `slack` with a `read` hook also stops the built-in reader. A source with the same name in `sources.py` wins over a module
- With the name of a built-in one, yours replaces it completely. Then `"on": true` is not enough, because that was your yes to the other code: write `"on": "own"` (`flncli board change NAME.on yes` does)
- Turned on from the chat, it waits until the user presses Apply on the page, which shows its code. While it is on, so does every change of its code
- Your own module runs in its own process for every hook except `command`, so nothing stays in memory between two calls. Keep what you need in `config.STATE / "<name>"`
- This separation protects the approvals and the page from mistakes. It is not a sandbox: the code runs with your rights. Read a module before you turn it on
- Only the two `modules/` folders are ever looked at. No setting, link, item text or work folder can add another one, and a link that leads out of them is refused

## What the core calls

| Call | For |
|---|---|
| `refresh()` | Once each round: look at the folders again |
| `sources()` | The `read` hooks, in the form of `config.sources()` |
| `each(hook, *args)` | `{module: answer}` of all that are on. Failures are in `loader.errors` |
| `call(name, hook, *args)` | One module. Raises `RuntimeError` |
| `has(name)` | For code of a module that is still in the core: is it on? Yes when the folder is missing or broken |
| `working(when)`, `quiet(when)` | One answer for everybody. Without the module, or when it fails, both are yes |
| `data(key)`, `flows()`, `prompt()`, `words(language)` | What the modules add. Only those that are on. `words` also has the first-class ones that are off, for the list |
| `listing()`, `save(name, values)` | The settings pages |
| `check()`, `command(name, args)` | The terminal |

## Tests

`tests/test_loader.py` checks each folder in `modules/`: the manifest, the translations, no import of `board`, no connection that is not listed. Put the tests of a module in `tests/test_<name>.py`. A module that opens a connection itself goes in `Rules.TALKS` there and has `talks`.

## Before you say it is done

- [ ] `python -m unittest discover -s tests` is green
- [ ] With the module off nothing of it is left on the page, in the role or in the commands
- [ ] Defaults fit a person with another job, country and language
- [ ] No name, company, link or path of a real person, also not in tests
- [ ] Only files of this module are changed. A change you need in the core is written in your report

## Questions while working

There is no separate practice module. `challenge` is one optional module: it adds questions to a task, in the `questions` view, while the user works on it. It never blocks: a task can be sent, finished or skipped with every question open, and no other module may wait for an answer. When it is off, no question is made or shown.
