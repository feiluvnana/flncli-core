# flncli

A work assistant for one person: a local page, a menu bar or tray icon with notifications, a free check every minute, and the AI agent you choose. It fits any kind of work, because your agent sets it up with you.

This is only the core. Your work, your company and your data stay in your own folder.

Works with **Claude Code, Cursor, Antigravity and Codex**, and with any agent that can run a shell command. Runs on macOS, Windows and Linux.

## Install

Needs Python 3.10 or later, `git` and one agent. [`gh`](https://cli.github.com) with a login if you use GitHub. No Python packages.

```bash
git clone https://github.com/feiluvnana/flncli-core
python3 flncli-core/flncli.py install     # Windows: python flncli-core\flncli.py install
flncli setup                              # or: flncli setup ~/Desktop/flncli
```

If `install` says that the folder is not on your PATH, paste the line it prints and open a new terminal.

`flncli setup` asks which agent to use. The agent then looks at what it knows about you, asks a few questions and writes your setup. After that:

```bash
flncli          # opens the page and starts your assistant
flncli add "Call the bank" --due 2030-01-31
flncli check    # tests your setup
flncli update   # gets the newest core. Your folder is not touched
flncli --help   # everything else
```

The icon uses only what the system has: Swift from Xcode's command line tools on macOS, PowerShell on Windows. Linux has the page without an icon.

## What it does

- **Today**: one thing to do first, what is coming, and a daily note to copy
- **Finds work**: GitHub, folders, feeds, Sentry and your own scripts, without a model. Slack and your Google Calendar, read by a small model (with Claude Code)
- **Takes work through your stages**: you check, you try, the assistant checks strictly, you answer questions about it, it goes out after your yes
- **Brings things back**: put away for later, no answer, no review, waiting for another PR, calendar routines
- **Catches you up after days off**: what needs you now, what others did to your work, and the news by channel
- **Does your routine work**: a list of steps with scripts, a model, your assistant and you, started by the calendar, a new file or news
- **Checks before others do**: tests, size, old base, open comments, and your own lessons that fit the change
- **Makes you better**: multiple-choice questions about your own work and your projects, checked on this computer, and your weak points
- **Continues**: a new chat picks up where the last one stopped
- **Nothing is posted or sent to other people without your yes**, and Statistics shows what was. The AI service of your agent reads what it works on
- **Says what it does in the background**: Settings starts with what is checked, what a model reads, what was sent today, and the button that stops flncli

## Workflows

Tell your assistant what you do again and again, under **Workflows** on the page:

> On the last workday of each month: collect my numbers, write a summary, let me read it, then put it in the shared folder.

It becomes a list of steps:

| Step | Who does it |
|---|---|
| Collect the numbers | a script |
| Write a summary | a model |
| You read it | you |
| Put it in the shared folder | a script, after your yes |

You read what it runs, press **Try it** to see it without sending anything, and **Turn on**. From then on it starts by itself and comes to you only when a step needs you. [How to write one](docs/WORKFLOWS.md).

## Two folders

| | Core (this repository) | Your flncli folder |
|---|---|---|
| Content | the program | `flncli.json`, `flows/`, `sources.py`, `state/` |
| Same for everyone | yes | no |
| Change it when | the change would help other people too | it is only about you |

Never copy core code into your folder. `flncli check` warns when the core has changes that are not committed or pushed.

## flncli.json

Your agent writes it, with `flncli board change`. `{}` is enough to start. To change something, say it in the chat; Settings, Changes shows it, together with what you set on the page, and can undo it.

| Field | Meaning |
|---|---|
| `work_dir` | where your agent works, such as your code folder (default: your flncli folder) |
| `flows` | your ways of working. `{"work": {"file": "flows/work.md", "default": "morning", "modes": {"morning": "What I must do today"}}}` |
| `watch` | folders and feeds to follow, without a script |
| `routines`, `daily` | what comes back by the calendar, the form of the daily note |
| `modules` | settings of the tools (a tool is a folder in `modules/`), such as your working days, hours and holidays: `{"hours": {"days_off": ["2030-01-01"]}}`. You can also set them on the page. The older `days_off` outside `modules` still works |
| `lessons`, `checklists`, `limits`, `text_rules`, `reminder`, `follow_up` | what to check before others see your work |
| `sources` | a Python file with your own sources of news |
| `commands` | your own commands: `{"collect": ["python3", "scripts/collect.py"]}`. They run in your flncli folder |
| `github_probe` | an API path only the right `gh` account can read, if you have several accounts |
| `agents` | more agents |
| `helpers` | your own light helpers for the assistant, such as one with a single connection |
| `models` | model size for each kind of news |
| `interface` | language of the page |
| `state_dir` | where the page's data goes (default `state`) |
| `settings` | written by the Settings tab |

## Learn how it works

- [How it works](docs/HOW-IT-WORKS.md): every part, what costs tokens, safety, problems
- [Workflows](docs/WORKFLOWS.md): what a workflow can do, and how one is written
- [Protocol](docs/PROTOCOL.md): how an agent talks to flncli
- [Extend](docs/EXTEND.md): add agents, sources, routines, lessons, languages and flows

## Test

```bash
python3 -m unittest discover -s tests
```

The icons are [Octicons](https://github.com/primer/octicons) by GitHub, under the MIT License. The notice is in `board.html`.
