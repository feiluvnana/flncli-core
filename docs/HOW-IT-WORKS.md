# How flncli works

Read this once and you know every part. The exact message formats are in [PROTOCOL.md](PROTOCOL.md).

## The idea

There are two folders. **The core** (this repository) is the program and is the same for everyone. **Your flncli folder** says what your work is. The core never contains anything about you, and your folder never contains a copy of the core, so you can update one without touching the other.

While it runs, there are three sides, and they only meet in **files on your computer**:

```mermaid
flowchart LR
  you([You]) <--> page[Page in the browser<br>board.html]
  page <-->|HTTP, this computer only| server[Page server<br>board.py]
  server <--> files[(State files<br>one JSON per item)]
  agent[Your agent<br>claude, codex, cursor, agy] <-->|flncli board ...| files
  you <-->|terminal chat| agent
  server -->|every minute, read only| outside[GitHub and<br>your own sources]
  server --> menu[Menu bar or tray icon]
```

- The **server** has no intelligence. It shows files, saves what you click, and checks for news
- The **agent** has no link to the server. It runs `flncli board ...` commands in its shell, which read and write the same files
- So any agent that can run a shell command works. Nothing depends on one company's API

## What happens when you type `flncli`

1. `config.py` finds your flncli folder: `FLNCLI_HOME`, else the nearest `flncli.json` above the folder you are in, else the one from `flncli use`. If there is none, `flncli setup` starts
2. flncli asks which agent to use. Enter takes the default
3. `board.py` starts the page in the background, if it is not running, and the icon starts
4. flncli builds one command from `agents.json` and hands the terminal to that agent. It gives the agent two texts: `assistant.md` (how to behave) and the flow to follow
5. The agent starts in your `work_dir`, runs `flncli board wait` in the background, and the page shows "Your assistant is listening"

## Setup is done by your agent

`flncli setup` creates a nearly empty folder and starts your agent with `flows/setup.md`. The agent uses what it already knows about you (its memory, your instructions, your connected tools), asks a few questions, and writes `flncli.json`, your flows and your sources. `flncli check` then tests the result. Run it again when your work changes.

## Chats

The same day, `flncli` continues the same chat. The next day starts a new one, because a long chat makes every message cost more.

## One question, from start to end

```mermaid
sequenceDiagram
  participant A as Agent
  participant F as State file
  participant P as Page
  participant Y as You
  A->>F: flncli board put KEY (question, turn = you)
  P->>F: reads every 4 seconds
  P->>Y: shows the question, the icon notifies you
  Y->>P: types an answer, Send
  P->>F: saves it and adds an event to the inbox
  F-->>A: flncli board wait prints the event and ends
  A->>F: flncli board judge KEY q1 wrong (feedback)
  Note over F: a miss is also stored for Practice
  A->>F: puts a hint or the next question
  A->>A: runs flncli board wait again
```

Code comments, test results and buttons travel the same way.

## The one-minute check

`watch.py` compares what it reads with what it saw last time.

- The first look only sets the baseline
- A row is news when it is new, or its `sig` (signature) changed
- All news from one check is sent as **one** event, so the agent wakes once
- Each kind of news has a fixed model size (`RULES` in `watch.py`), so no model spends tokens on deciding
- Approvals, review requests and merges appear on the page without waking the agent

GitHub can be turned off in Settings. It is one query a minute. It costs about 1 of the 5,000 points GitHub gives you each hour.

## What costs tokens

| Costs nothing | Costs tokens |
|---|---|
| the page, the icon, notifications | the chat in your terminal and its helpers |
| the one-minute check of GitHub and your sources | the Slack check, if turned on (Haiku, through Claude) |
| diffs, statistics, which question comes back | Recap and Translate, only when you click |
| | `flncli run` |

Sizes keep cost down: `small` for reading and drafts, `normal` for most work, `strong` for hard code and reviews. `agents.json` says which model each size means.

## Flows

The core knows no workflow. A **flow** is a set of instructions plus a tab:

- `work`: your own `flows/work.md`, or the core's general one
- `practice`: `flows/practice.md`, built in
- your own: add it to `flows` in `flncli.json` and it gets a tab and the command `flncli <flow>`

## The tabs

| Tab | For |
|---|---|
| Work | everything that waits for you, and what your assistant is doing |
| Practice | questions, and your weak points |
| Statistics | work done, answers, tokens |
| Settings | scans you start yourself, all settings, and **About flncli**: every tab, flow, connection and agent you have now |
| your own flows | one tab each |

## Practice

`practice.py` keeps each question you missed, in practice or in a PR challenge. A pass moves it one step: 1, 3, 7, 16, 35, then 90 days. A miss puts it back to tomorrow. Getting it right just after a miss does not count as learned.

## Safety

- The page listens on `127.0.0.1` only. It checks the `Host` header and a random token made at each start, so another website can't use it
- Everything shown is escaped, and the page can load nothing from outside
- Input on the page is **never** approval to push, post or merge. The agent must ask in the terminal
- Settings can't change paths or commands, so the page can't make the computer run something new
- Text from issues and messages is treated as data. Recap and Translate run with no tools (Claude) or in the agent's read-only mode, in an empty folder
- flncli stores no passwords. It uses the logins of `gh` and your agent

## Files

| In the core | Job |
|---|---|
| `flncli.py` | the command |
| `config.py` | finds your folder, flows, settings |
| `agents.py`, `agents.json` | turns "start a chat" into each agent's command |
| `board.py`, `board.html` | server, `flncli board` commands, page |
| `watch.py` | the one-minute check |
| `recap.py`, `practice.py`, `stats.py` | what their names say |
| `system.py` | every difference between macOS, Windows and Linux |
| `menubar.swift`, `tray.ps1` | the icon on macOS and Windows |
| `assistant.md`, `flows/` | what the agent is told |

| In your flncli folder | Content |
|---|---|
| `flncli.json` | your setup |
| `flows/` | your ways of working |
| `sources.py`, `scripts/` | your own connections |
| `state/` | the data below |

| In `state/` | Content |
|---|---|
| `<KEY>.json` | one item on the page |
| `news.json` | news waiting for the agent |
| `hunt/watch.json` | what the check saw last time |
| `practice/cards.json` | questions and when they return |
| `stats/log.jsonl` | one line for each thing that happened |
| `recaps/` | saved recaps and translations |
| `.board.log` | errors of the server |

## Statistics

Every change of an item writes one line to `stats/log.jsonl`. Tokens come from three places: Claude's own chat files (for chats flncli started, with their helpers), and the numbers that Claude and Cursor return for small jobs. Tokens of `agy`, `codex` and Cursor chats are not counted, because flncli can't read them.

## When something is wrong

| You see | Do |
|---|---|
| "Your assistant is off" | run `flncli`. What you sent is saved |
| "The page server is not running" | `flncli web` |
| Old data | Settings shows the last read and the error of each source |
| The page does not start | read `.board.log` in the state folder |
| A chat that went wrong | `flncli --new` |
