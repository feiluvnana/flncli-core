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

`flncli setup` asks which agent to use. The agent then looks at what it knows about you, asks a few questions and writes your setup. After that:

```bash
flncli          # opens the page and starts your assistant
flncli check    # tests your setup
flncli update   # gets the newest core. Your folder is not touched
flncli --help   # everything else
```

The icon uses only what the system has: Swift from Xcode's command line tools on macOS, PowerShell on Windows. Linux has the page without an icon.

## Two folders

| | Core (this repository) | Your flncli folder |
|---|---|---|
| Content | the program | `flncli.json`, `flows/`, `sources.py`, `state/` |
| Same for everyone | yes | no |
| Change it when | the change would help other people too | it is only about you |

Never copy core code into your folder. `flncli check` warns when the core has changes that are not committed or pushed.

## flncli.json

Your agent writes it. `{}` is enough to start.

| Field | Meaning |
|---|---|
| `work_dir` | where your agent works, such as your code folder (default: your flncli folder) |
| `flows` | your ways of working. `{"work": {"file": "flows/work.md", "default": "morning", "modes": {"morning": "What I must do today"}}}` |
| `sources` | a Python file with your own sources of news |
| `commands` | your own commands: `{"collect": ["python3", "scripts/collect.py"]}`. They run in your flncli folder |
| `subjects` | practice subjects |
| `github_probe` | an API path only the right `gh` account can read, if you have several accounts |
| `agents` | more agents |
| `models` | model size for each kind of news |
| `interface` | language of the page |
| `state_dir` | where the page's data goes (default `state`) |
| `settings` | written by the Settings tab |

## Learn how it works

- [How it works](docs/HOW-IT-WORKS.md): every part, what costs tokens, safety, problems
- [Protocol](docs/PROTOCOL.md): how an agent talks to flncli, and how to add agents, sources and languages

`flncli practice "how flncli works"` asks you questions about it.

## Test

```bash
python3 tests/test_core.py
```
