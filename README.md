# flncli

A work assistant for one developer: a local page, a menu bar or tray icon with notifications, a free check every minute, and the AI agent you choose. This is only the core. Your workflow, your company and your secrets stay in your own project.

Works with **Claude Code, Cursor, Antigravity and Codex**, and with any agent that can run a shell command. Runs on macOS, Windows and Linux.

## Install

Needs Python 3.10 or later, `git`, [`gh`](https://cli.github.com) with a login, and one agent. No Python packages.

```bash
git clone https://github.com/feiluvnana/flncli-core
python3 flncli-core/flncli.py install     # Windows: python flncli-core\flncli.py install
```

The icon uses only what the system has: Swift from Xcode's command line tools on macOS, PowerShell on Windows. Linux has the page without an icon.

## Connect a project

Put `flncli.json` in your project's top folder. `{}` is enough to start. Then:

```bash
flncli use path/to/project   # once, so flncli also works outside that folder
flncli                       # asks which agent, opens the page, starts the chat
```

`flncli --help` lists every command.

| Field in `flncli.json` | Meaning |
|---|---|
| `state_dir` | where the page's data goes (default `tmp/flncli`; keep it out of git) |
| `flows` | your workflows: `{"work": {"skill": "my-skill", "default": "morning", "modes": ["morning"]}, "study": {"name": "Study", "file": "study.md"}}`. `steps` changes the progress steps: `[["code", "Read the code"], …]` |
| `sources` | a Python file with your own sources of news |
| `github_probe` | an API path only the right `gh` account can read, if you have several accounts |
| `commands` | your own commands: `{"collect": ["python3", "scripts/collect.py"]}` |
| `subjects` | practice subjects |
| `agents` | more agents |
| `models` | model size for each kind of news |
| `interface` | language of the page |
| `settings` | written by the Settings tab |

To leave a project, delete its `flncli.json` and run `flncli use` on another one.

## Learn how it works

- [How it works](docs/HOW-IT-WORKS.md): every part, what costs tokens, safety, problems
- [Protocol](docs/PROTOCOL.md): how an agent talks to flncli, and how to add agents, sources and languages

`flncli practice "how flncli works"` asks you questions about it.

## Test

```bash
python3 tests/test_core.py
```
