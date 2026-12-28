# How flncli works

Read this once and you know every part. The exact message formats are in [PROTOCOL.md](PROTOCOL.md). To add to it, read [EXTEND.md](EXTEND.md).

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

1. `config.py` finds your flncli folder: `FLNCLI_HOME`, else the one from `flncli use`. If there is none, `flncli setup` starts. A folder is never used just because you are in it: a setup can run code, and a downloaded folder may bring one
2. flncli asks which agent to use. Enter takes the default
3. `board.py` starts the page in the background, and the icon starts. A page that still runs with an older program or setup is replaced. What you typed stays
4. flncli builds one command from `agents.json` and hands the terminal to that agent. It gives the agent two texts: `assistant.md` (how to behave) and the flow to follow
5. The agent starts in your `work_dir`, runs `flncli board resume` to see what is open, then `flncli board wait` in the background, and the page shows "Your assistant is listening". It tells you what to do first, and continues what the last chat left unfinished

## Setup is done by your agent

`flncli setup` creates a nearly empty folder and starts your agent with `flows/setup.md`. The agent uses what it already knows about you (its memory, your instructions, your connected tools), asks a few questions, and writes `flncli.json`, your flows and your sources. `flncli check` then tests the result. Run it again when your work changes.

## Chats

The same day, `flncli` continues the same chat. The next day starts a new one, because a long chat makes every message cost more. Nothing is lost: each item has a short note on where it is (`now`), an event counts as read only after it was printed, and `resume` hands both to the next chat. What you want to be remembered always is in `learned.md`; you can edit it in Settings.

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
- All news from one check is sent together, so the agent wakes once
- News is saved as "seen" only after it is on the page. A crash repeats it instead of losing it
- One bad row, a slow source or a mistake in your script stops nothing else. Settings shows the error, and after three failures the icon does too
- Failing checks on a PR wake the agent three times. After that it is your turn
- Each kind of news has a fixed model size (`RULES` in `watch.py`), so no model spends tokens on deciding
- Approvals, review requests and merges appear on the page without waking the agent

GitHub can be turned off in Settings. It is one query a minute. It costs about 1 of the 5,000 points GitHub gives you each hour.

## What comes back by itself

| What | When |
|---|---|
| Something you put away with "Later" | at the time you chose, or when something new happens to it |
| Work that waits for others | after the days in Settings, with a text to copy. "I reminded them" lets it wait again, "They answered" gives it to your assistant, "Drop it" closes it |
| Your PR that nobody reviews | after the days in Settings, with a reminder to copy |
| Work that waits for another PR (`after`) | when that one is merged or closed |
| Routines | on their day and time |
| Questions you missed | see Practice |

Closing works the same way: a merged PR and a closed issue leave the list by themselves. "Put back" undoes it, and then it stays until you close it.

## Before others see your work

`flncli board pre KEY` looks at what a reviewer would notice first: no tests, too large, old base, failing CI, open comments, a description older than the last commit. It also picks the lessons from your own `lessons.md` that fit the changed files. A script does all of it, so it costs no tokens.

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
| Work | **Today** (what to do first, what only needs your yes, what is ready to check, what is coming, your daily note), everything that waits for you, and what your assistant is doing |
| Practice | questions, and your weak points |
| Statistics | work done, answers, tokens, a record you can copy, and what left this computer |
| Settings | scans you start yourself, all settings, and **About flncli**: every tab, flow, connection and agent you have now |
| your own flows | one tab each |

## Practice

`practice.py` keeps each question you missed, in practice or in a PR challenge. A pass moves it one step: 1, 3, 7, 16, 35, then 90 days. A miss puts it back to tomorrow. Getting it right just after a miss does not count as learned, and it moves at most one step a day. You can say that you are sure: a sure answer that is wrong comes first. "Drop" stops a question for good.

## Safety

- The page listens on `127.0.0.1` only. It checks the `Host` header and a random token made at each start, so another website can't use it
- The first time, a browser needs the key that `flncli web` and the icon put in the address. It is kept in a cookie. So other users of the same computer can't read your work, and the data folder is closed to them
- Everything shown is escaped, and the page can load nothing from outside
- Input on the page is **never** approval to push, post or merge. The agent must ask in the terminal
- Settings can't change paths or commands, so the page can't make the computer run something new
- Text from issues and messages is treated as data. Recap and Translate run with no tools (Claude) or in the agent's read-only mode, in an empty folder
- Settings, About lists every place your computer talks to
- The Slack check runs in an empty folder, can only search, and shows only links that Slack really returned
- flncli stores no passwords. It uses the logins of `gh` and your agent

## Files

| In the core | Job |
|---|---|
| `flncli.py` | the command |
| `config.py` | finds your folder, flows, settings |
| `agents.py`, `agents.json` | turns "start a chat" into each agent's command |
| `board.py`, `board.html` | server, `flncli board` commands, page |
| `watch.py`, `ready.py` | the one-minute check, and sources that need no script |
| `pre.py` | checks and lessons before others see your work |
| `routine.py` | what comes back by the calendar |
| `recap.py`, `practice.py`, `stats.py` | what their names say |
| `system.py` | every difference between macOS, Windows and Linux |
| `menubar.swift`, `tray.ps1` | the icon on macOS and Windows |
| `assistant.md`, `flows/` | what the agent is told |

| In your flncli folder | Content |
|---|---|
| `flncli.json` | your setup |
| `flows/` | your ways of working |
| `sources.py`, `scripts/` | your own connections |
| `lessons.md`, `learned.md` | what you learned from mistakes, and what your assistant must remember |
| `state/` | the data below |

| In `state/` | Content |
|---|---|
| `<KEY>.json` | one item on the page |
| `news.json` | news waiting for the agent |
| `hunt/watch.json` | what the check saw last time |
| `practice/cards.json` | questions and when they return |
| `stats/log.jsonl` | one line for each thing that happened |
| `recaps/` | saved recaps and translations |
| `archive/` | items finished more than 30 days ago |
| `backup/` | one zip a day, the newest 14. To go back, stop flncli and unpack one in your flncli folder |
| `.board.log` | errors of the server |

## Statistics

Every change of stage and every click that matters writes one line to `stats/log.jsonl`. Jobs of `flncli run` are not counted. Tokens come from three places: Claude's own chat files (for chats flncli started, with their helpers), and the numbers that Claude and Cursor return for small jobs. Tokens of `agy`, `codex` and Cursor chats are not counted, because flncli can't read them.

## When something is wrong

| You see | Do |
|---|---|
| "Your assistant is off" | run `flncli`. What you sent is saved |
| "The page server is not running" | `flncli web` |
| "Open this page from flncli" | run `flncli web` once in this browser |
| "No progress for 45 minutes" | look in the terminal: your agent may wait for a permission, or its limit is reached |
| "This item cannot be read" | the file in `state/` is damaged. Ask your assistant to repair it, or take it from `backup/` |
| Old data | Settings shows the last read and the error of each source |
| The page does not start | read `.board.log` in the state folder |
| A chat that went wrong | `flncli --new` |
