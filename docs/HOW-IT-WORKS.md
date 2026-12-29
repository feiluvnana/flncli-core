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
4. flncli builds one command from `agents.json` and gives the terminal to that agent. It gives the agent two texts: `assistant.md` (how to behave) and the flow to follow
5. The agent starts in your `work_dir`, runs `flncli board resume` to see what is open, then `flncli board wait` in the background, and the page shows "Your assistant is listening". It tells you what to do first, and continues what the last chat left unfinished

## Setup is done by your agent

`flncli setup` creates a nearly empty folder and starts your agent with `flows/setup.md`. The agent uses what it already knows about you (its memory, your instructions, your connected tools), asks a few questions, and writes `flncli.json`, your flows and your sources. `flncli check` then tests the result. Run it again when your work changes.

## Chats

Every `flncli` starts a new chat, because a long one makes every message cost more and forgets more. Nothing is lost: each item has a short note on where it is (`now`), an event counts as read only after it was printed, and `resume` hands both to the next chat. What you want to be remembered always is in `learned.md`; you can edit it in Settings.

**A fresh chat by itself.** With Claude on Mac and Linux, flncli stays the parent of the agent (`session.py`). When the chat has more than 80,000 tokens, no helper runs, no event or Allow waits, there is no question in the assistant's last message, and you typed nothing for 10 minutes, flncli ends that chat and starts a new one, which goes on from the page. One line in the terminal says so, with the command to open the old one. At most once in 30 minutes. When anything is unclear, for example after `/clear`, the old chat stays. A text that you began to type and left for 10 minutes is lost, and so is a permission mode or model that you chose inside that chat. Settings, Tools, Assistant turns this off or changes the size.

What was said only in the terminal would be lost with a chat, so the assistant writes it down with `flncli board said`, and `resume` hands that on too. When a chat of Claude was summarized, it gets `flncli board resume --short`: what is open now counts, not what the summary says.

**When it stops with an error**, such as a usage limit, Claude Code tells `guard.py` the reason, and the page shows it on the items that your assistant was working on. It goes away when the chat goes on. This needs a chat that stays open: `claude -p`, which `flncli run` uses, ends before the reason is written.

**One sweep a day.** When a mode of your work flow, such as a morning check, was done to its end, the assistant says so with `flncli board swept MODE`. The next chat of that day looks only at what came since, with 30 minutes of overlap. A sweep that only began does not count.

The Chat tab is something else: talk with the assistant that is about no item. You can start a new one there, and open any older one and go on with it. The assistant is told which chat a message is from and what was said there before, and its answer goes back to that chat (`chats.py`).

## One question, from start to end

```mermaid
sequenceDiagram
  participant A as Agent
  participant F as State file
  participant P as Page
  participant Y as You
  A->>F: flncli board put KEY (question with options, turn = you)
  P->>F: reads every 4 seconds
  P->>Y: shows the question, the icon notifies you
  Y->>P: picks an option or types an answer
  P->>F: saves it and adds an event to the inbox
  F-->>A: flncli board wait prints the event and ends
  A->>F: goes on with the work and puts what it did, and why
  A->>A: runs flncli board wait again
```

Code comments, test results and buttons travel the same way. Challenge questions do not: the page marks them itself. What both sides said stays in the discussion of the item (`history.py`).

## The one-minute check

`watch.py` compares what it reads with what it saw last time.

- The first look wakes nobody. It shows what is assigned to you or asked of you now, and at most 30 other finds
- A row is news when it is new, or its `sig` (signature) changed
- All news from one check is sent together, so the agent wakes once
- News is saved as "seen" only after it is on the page. A crash repeats it instead of losing it
- A row that is gone is forgotten when its source says that it is closed or settled. So a ticket that is opened again is news again, and its item comes back. Work assigned to you, a failed check or a conflict is also forgotten after three complete reads over 30 minutes without it. A shorter gap or an incomplete read is no news
- A row that is older than the last check, such as issue 51 that moves into a list of 50, goes on the page quietly and is not called new
- One bad row, a slow source or a mistake in your script stops nothing else. Settings shows the error, and after three failures the icon does too
- Failing checks on a PR wake the agent three times. After that it is your turn
- Each kind of news has a fixed model size (`RULES` in `watch.py`), so no model spends tokens on deciding
- Approvals, review requests and merges appear on the page without waking the agent

GitHub is one question a minute (cost about 5 of the 5,000 points an hour): your PRs, assigned issues and new comments on them, review requests, places that name you, and PRs you reviewed where the author answered or pushed since. Comments and mentions count for 14 days, bots never, and your own answer ends them. A review request that you skipped comes back when it is asked again. A list that is longer than its page is read on, at most five pages. When something is still missing, the page says so ("30 of 42 assigned issues read"). GitHub can be turned off in Settings.

## Nothing gets lost

Once a day, `missed.py` compares everything that is really open with the page, the archive and the log of what was left out. It uses no model, and trusts none of the memory of the one-minute check. `flncli missed` does it at once and prints a table. What is on no list goes to the page, marked "Found by the daily check": what is assigned to you or names you directly, everything else after the check whether it is worth doing, at most 20 a day. The numbers go into `state/stats/log.jsonl` (kind `missed`), so you can see over time how much was found late.

`state/hunt/left_out.json` holds the newest 200 things that did not become work: time, link and reason, no text. Settings, Tools shows both.

## What comes back by itself

| What | When |
|---|---|
| Something you put off until a day | on that day, or when something new happens to it |
| Work that waits for a named person or event | after the days in Settings, with a text to copy. "I reminded them" lets it wait again, "They answered" gives it to your assistant, "Skip this task" ends it. The last two are in the menu of the item |
| Your PR that nobody reviews | after the days in Settings, with a reminder to copy |
| Work that waits for another PR (`after`) | when that one is merged or closed |
| Routines | on their day and time. They are listed under Workflows, as Reminders |

Closing works the same way: a merged PR and a closed issue leave the list by themselves. "Put back" undoes it, and then it stays until you close it.

"Skip" is for what you will not do. It is next to "I did this" and "Start this", and in the menu of work that has begun. What you skip goes to its own list, Skipped, and never counts as done. Your assistant stops work on it, and news about it wakes nobody. A review you skipped stays away for good, also when the PR changes. A skipped routine comes back at its next time. "Put back" undoes a skip.

## While you were away

After days off (`days_off` of the tool Work hours), or three days and more without a check, the first thing under Today is **While you were away**: what needs you now, what others did to your own PRs, issues and tickets, and the news of these days by channel, with what was asked of everybody or of your group. The channels you write in come first. A normal weekend is nothing special. You do nothing for it, and no model writes it (`away.py`).

- It is there after the first minute and grows while Slack is still read, oldest first: "Still reading Slack, up to …". After days off the checks follow each other at once. 1,500 messages take 20 to 30 minutes
- All news of these days is kept, not only the newest few, and it is not in the usual list a second time
- **Seen** puts the summary and its news away. What Slack brings later from these days is shown again, alone. Without a click it goes after three workdays. When GitHub could not be asked before, its part is shown once more
- The days begin where Slack was last read, so what was written on the last evening is in it too
- A chat gets the same with `flncli board today`

## Before others see your work

`flncli board pre KEY` looks at what a reviewer would notice first: no tests, too large, old base, failing CI, open comments, a description older than the last commit. It also picks the lessons from your own `lessons.md` that fit the changed files. A script does all of it, so it costs no tokens.

## What costs tokens

| Costs nothing | Costs tokens |
|---|---|
| the page, the icon, notifications | the chat in your terminal and its helpers |
| the one-minute check of GitHub and your sources | the Slack check, if turned on (Haiku, through Claude) |
| diffs, statistics, which question comes back | Recap: once for each new item, a small model, with a limit a day. Again only when the source changed or you click |
| | `flncli run` |

Sizes keep cost down: `small` for reading and drafts, `normal` for most work, `strong` for hard code and reviews. `agents.json` says which model each size means.

Every call reads the whole chat again, so a chat that starts small stays cheap. The assistant only hands out work: in Claude Code its chat has no tool to read or change a file (`main` in `agents.json`), only `flncli` commands and helpers. Each helper does one step of one item, writes the result on the page and answers in a few lines. The next helper continues from the page. A general helper loads all your tools, skills and connections first. The light helpers in `agents.json` (`flncli-read`, `flncli-work`, `flncli-check`) have only the few tools they need. You can add your own light helpers, for example one with a single connection ([EXTEND.md](EXTEND.md)).

What else keeps it small: `flncli board events` gives the chat what `wait` found, so no helper is needed to read it. Finds and missing questions wait for the next real event, three hours at most. `flncli board help WORD` prints one part of the protocol instead of the whole file. Output of a command over 12,000 characters goes to a file (`env` in `agents.json`, unless you set `BASH_MAX_OUTPUT_LENGTH` yourself). At most four helpers run at once. A helper whose conversation was summarized hands back, and a fresh one goes on; `wait` names a helper that was summarized twice.

`flncli board tokens` shows what each job used in the last seven days, how big chats and helpers were at the start, and how often one got too long and was summarized.

## Improving itself

`improve.py` reads, without a model: crashes (`.board.log` and uncaught errors of commands, only the type and the line in flncli), new lines of `learned.md`, what the user wrote on the page about flncli, unused parts of the page, facts about how the page is used (below), tokens by job (start size, cache reads, summarizing, trend), size and age of stored data, failing checks, jobs without result and repeated events. When there is something new, the next `flncli` adds one sentence to the assistant's first message, at most once a day. A chat that stays open for days gets the same sentence with the next event it reads; it is never woken for it. One helper then follows `flows/improve.md`, and `flncli improve done` puts what changed and why on the page.

## Flows

A **flow** tells your assistant how to work with you: your written instructions for one kind of work, plus a tab. The core has none of its own. (A **workflow** is something else: steps that flncli runs, see [WORKFLOWS.md](WORKFLOWS.md).)

- `work`: your own `flows/work.md`, or the core's general one
- your own: add it to `flows` in `flncli.json` and it gets a tab and the command `flncli <flow>`

## Workflows

A **workflow** is something you do again and again, as a list of steps: a script, a model, your assistant or you. flncli starts it at its time, does what it can, and stops where it needs you. The core has none: yours are in `workflows/` of your folder, and [WORKFLOWS.md](WORKFLOWS.md) says how one is written.

1. Under Workflows, say what you do again and again. Your assistant writes it. It does nothing yet
2. Open it. You see when it starts, who does each step and what leaves your computer. Below is what it runs: every command and every file
3. **Turn on** works after all commands, or all changes since your last yes, were on your screen. It is a yes to exactly these files. **Try it** runs it once, and what would be sent is only shown
4. Each run is an item under Today. It is your turn only when a step needs you: a question, a text that waits for Allow, or an error

The server starts the scripts itself (`runner.py`), so a workflow of scripts costs no tokens and needs no assistant. Steps for a model or your assistant cost tokens.

## The tabs

The menu has four tabs for daily work, and one for everything else. What is not healthy shows at the top right, on every tab.

| Tab | For |
|---|---|
| Today | **Overview** (what to do first, what only needs your yes, what is ready to check, what is coming, your daily note), everything that waits for you, and what your assistant is doing |
| Workflows | what you do again and again: turn on, try, run and turn off, the last runs, and your reminders (`routines`) |
| Challenge | questions about your tasks, see below |
| Chat | talk with your assistant about anything, also about flncli itself |
| your own flows | one tab each, when you added some |
| Settings | what runs in the background with the button that stops it, the settings of flncli, and beside them **Tools** (each part with its switch and settings; those that are always on are folded at the end), **Memory** (what shapes your assistant), **Changes** (what your assistant or you on the page changed in flncli and in its memory, with undo; a setting that was changed again can be set back to its old value), **Statistics** (work finished, answers, tokens, what you use in flncli, what left this computer) and **About flncli** (every flow, connection and agent you have now) |

## Challenge

A challenge is a few questions about the task you work on: its rules, its spec, what users see, its data, its code. Every finished task gets one. No task waits for it, and nobody reminds you: the questions stay under Challenge until you answer them, also when the task has gone to the archive.

Every question has choices. The page mixes them, marks your click at once and shows why, and the one detail to remember. No model is needed for that. The answered questions stay on their task (`challenge.py`), and you can take them again, all or only the missed ones. Questions from before 1.0.1 are kept in `state/archive/practice/`.

**About the project.** Now and then there is also a set of 3 questions on one topic of a project you work on: how something works from end to end, which rule holds, why it is built that way. Challenge shows it as "About the project", next to "About your tasks", and it works the same way.

- **When:** at most one new set a workday, in your work hours, while a chat is open, and only when fewer than two such sets are open. "Ask me something" in the Challenge tab asks for one at once. Settings, Tools, Challenge turns it off
- **About what:** code chooses, without a model (`topics.py`). A repository in your work folder counts once for each of your items and PRs in it. The file to start at is taken by chance from what changed in the last 120 days, one time in three from the documents. The same file never comes twice, because the key of a set is made from it
- **Who writes it:** one light helper reads there, at most 8 files, and changes nothing. Every answer must name the lines that prove it, and flncli refuses one that is not in the file. The page shows where they stand
- **What it costs:** about 27,000 new tokens, 116,000 read again from the cache and 11,000 written, by the small model (average of six real sets), and two short turns of your chat. The request waits for the next real event like other questions, three hours at most
- The code is read as it is in your checkout now, so it may be that of a branch

## Explanations

Each item says what the assistant did and why (`did`), why it is your turn (`why`), and what each code change does and what it is for, right at the change (`flncli board explain`, `explain.py`). Code with an unexplained change or review finding is not handed to the user. Notes belong to the text of the lines, not to their numbers. When the code changes, an old note is marked and the new lines count as unexplained. The page shows what is missing.

## Language

The page, the icon and the notifications are in Vietnamese or English (Settings). The program is written in English; `lang/vi.json` holds the translation. A text that is missing there stays English, and a test fails. A `lang/<code>.json` in your flncli folder wins over it.

## Slack

`slack.py` searches every channel, group and chat you are in for messages since the last check, page by page, and a small model sorts them. The mark moves only as far as everything was read, so nothing between two checks is lost, and the page says when it is behind.

| A request | Where it goes |
|---|---|
| names you, comes in a private chat, or answers you in a thread you take part in | Your turn |
| names one of your groups and nobody else | Your turn, marked "Team request", below the direct ones |
| names one of your groups next to a person | the same, unless the group is in `groups_in_copy`: then the quiet line of the channel |
| names you, but the small model saw no request in it | the quiet line of the channel, as "@you: …" |
| is for nobody or for others, but fits your work and is still free | Not judged yet. A helper decides with `flows/worth.md` whether it is worth doing; only then it is under Work you could pick up |
| is for nobody or for others | the quiet line of the channel, which is not counted in Your turn |

Every request shows the PR or issue it is about, with number and title. The link comes from the message, or else it is the newest one above it in the thread, or that of the first message, which is often the post of a bot. When there is none, the item says so. A request whose PR is already approved, merged or closed is closed too, and so is work that somebody else took. When the PR was already over, a request that names you or your group still gets an entry in the quiet line, with the reason.

The same question to the model also marks what asks for nothing but is worth knowing: a decision, a change, a release, an incident, an answer in your area, and who is away. It is under **News**, one line for each thread and one for each day with everybody who is away then. News wakes nobody and is not counted as waiting for you. "Seen" puts it away; else it goes by itself after 3 days, or when the day is over. At most 6 stay (`tidy.py`), but nothing from your days off is put away before you saw it.

"I read them" puts the quiet line away until something new is asked. "Mute this channel" keeps it away; undo it under Skipped. A skipped thread comes back only when a new message names you.

Settings in `flncli.json`:

- `slack_groups`: the ids of your user groups
- `modules.slack.groups_in_copy`: those of them that are only in copy when a person is named too
- `slack_named_only`: ids of busy channels that count only when a message names you. The rest of such a channel is not read by the model
- `slack_bots`: bots that are read only where they name you or write to you directly
- `modules.slack.news`: `false` turns News from Slack off. `modules.slack.news_about`: topics that always count, such as the name of a product. A channel in `slack_named_only` gives no news
- The first check looks back 14 days for what names you or your groups and for private chats, and 4 days for everything else
- `state/hunt/slack-answers.jsonl` keeps the newest answers of the small model (200 KB), to find out why something was not shown
- `pickup`: a line about your team and skills, used to judge what you could pick up

## Google Calendar

The tool `calendar` (off until you turn it on) reads through the claude.ai connection of Google Calendar, a few times a day in your work hours, with a tool that can only list. An invitation you have not answered becomes an item, and goes away when you answer it in the calendar. The meetings of today and your next workday are one line under News. It never answers for you.

## One item for one piece of work

A new signal is matched with the items that exist: by ticket key, by the PR or issue it is mainly about, and by Slack thread. A match updates that item and is kept in its discussion ("Came up again"); no second item appears. A skipped item takes repeats in and stays closed, unless you are named again. A finished one also comes back for a request that is newer than its end; a request to your group then waits as work you could pick up. A link that is only mentioned is not a match, because two tasks can point at the same PR.

A routine whose link or ticket is that of an open item shows up on it as "A step for you", not as an item of its own. `flncli board put` with a new key says when the work is already there. Every minute the tidy rules look for open items that are the same work and fold the newer one into the older: text, links and history move over, and the merged file goes to `state/archive/items`. Two different tickets, or two items with their own code, are never merged.

## Without a terminal

The page can do everything that needs you: start, allow, refuse, answer, review, change settings, restart and stop. Two things stay in a terminal window: the chat of the agent itself, and the permission prompts of that agent. "Open it" at the top of the page opens that window. When flncli is stopped, a double-click on its start file brings the page back; the page shows where the file is.

## Safety

- The page listens on `127.0.0.1` only. It checks the `Host` header and a key that every request must send as a header, so another website, another user of the computer or another local server can't use it. What it gives without the key is an empty page
- A browser gets the key once. `flncli web` and the icon open a link with a code that works one time and for five minutes; the page changes the code for the key and keeps it in `localStorage`, which belongs to this port only. It is not a cookie, because a browser sends the cookies of `127.0.0.1` to every port, and each port has another key. For another browser, `flncli web --no-open` prints a link. The key is never in an address or in the arguments of a program. To lock out every browser, delete `state/.browser-key`
- What remains: a program that runs as you can read the data folder, with the key in it. On Linux another user can see the link for a moment, while the browser starts; if they are faster, your page says that it needs a new link, and then delete `state/.browser-key`. While flncli is stopped, another program can take its port. An open tab notices that: before each request the server must show that it knows the key, else the tab sends nothing and says that it must be opened again. But if you open or reload the address while that program is there, its page can read the key in your browser, and a program that takes the port in the instant between the check and the request can still get it. Then delete `state/.browser-key`
- Everything shown is escaped, and the page can load nothing from outside
- Nothing is pushed, posted or merged without your yes: **Allow** on the page, or a yes in the terminal. Allow covers one item and exactly the text you saw. It ends when the text changes, after some hours, or when the page restarts (which waits for it up to a minute, and else asks you again), and no file or command can create one. Nothing else on the page is a yes
- **The guard** (`guard.py`, on by default, only for Claude): before a command or a connection of a chat that flncli started, a small script looks whether it may send something: `git push`, `gh` commands that write, `curl` and `wget` with data to another computer, `ssh`, `scp`, `rsync`, publishing and deploying with the usual programs, and tools of connections whose name says send, post, create, add, update, delete, merge, reply, upload or the like. When the page holds an unused Allow, Claude's normal permission questions go on. Otherwise you are asked in the terminal. It never says yes for you. It also refuses to print the keys of the page, and asks before they are changed. When your assistant wants to turn the guard off with `flncli board change`, that waits for your Apply on the page
- The guard is a **seat belt, not a sandbox**. It reads the names of programs. A script, a git alias, another program or a browser gets past it, and it does not check that the command is the one you allowed: any unused Allow lets the normal questions go on. If it cannot read a command, it asks only when that command names one of the programs above
- Settings can't change paths or commands, so they can't make the computer run something new
- Your assistant can change everything in your setup when you ask for it. What would run or read something new waits under Settings, Changes until you press **Apply** there: you see the exact difference and the text of every script that would run, and the click counts for exactly that. No command can press it. Which scripts are in use is found by their names, so a script that puts a name together from pieces can take in a file without a click
- When a tool needs a program that is missing, the page can ask for it: an item shows the exact command, which comes from the core and never from a request. Your assistant runs it only after Allow
- The buttons of a test environment run a command that your assistant wrote on the item. The page shows it first, sends back only its hash, and nothing but your click starts it. It then has all your rights, so read it (`services.py`, limits in [PROTOCOL.md](PROTOCOL.md))
- Text from issues and messages is treated as data. Recaps run with no tools (Claude) or in the agent's read-only mode, in an empty folder
- The AI service of your agent gets what it works on. Settings, About flncli lists every place your computer talks to, and which agents are installed but not used
- The Slack check runs in an empty folder, can only search and read threads, and shows only links that Slack really returned
- A program that already runs as you on this computer can do what you can do, also press Allow. flncli can't protect you from that
- flncli stores no passwords. It uses the logins of `gh`, `sentry` and your agent

## Files

| In the core | Job |
|---|---|
| `flncli.py` | the command |
| `config.py` | finds your folder, flows, settings |
| `agents.py`, `agents.json` | turns "start a chat" into each agent's command |
| `board.py`, `board.html` | server, `flncli board` commands, page |
| `watch.py`, `ready.py` | the one-minute check, and sources that need no script |
| `missed.py` | the daily comparison, and the log of what was left out |
| `pre.py` | checks and lessons before others see your work |
| `routine.py` | what comes back by the calendar |
| `workflows.py` | reads and checks your workflows, and keeps your yes to each |
| `runner.py` | starts them and does their steps |
| `slack.py` | the Slack check |
| `same.py` | finds two items about the same task and merges them |
| `change.py` | changes of flncli itself: checks, history, undo, what waits for a click |
| `chats.py`, `memory.py` | past chats, and what shapes the assistant's behaviour |
| `explain.py`, `history.py` | what each change does, and the discussion of an item |
| `away.py` | what happened while you were away |
| `tidy.py`, `improve.py` | clean up old data, and what flncli could do better |
| `lang/` | the page in other languages |
| `recap.py`, `challenge.py`, `stats.py` | what their names say |
| `topics.py` | which place in which repository the next questions about a project start at |
| `insights.py` | what the usage record says, counted without a model |
| `services.py` | the test environment: starts and stops the commands of an item after a click |
| `progress.py` | what runs right now, from real state: sent, being worked on, ended unfinished, no news, or the assistant is off |
| `helpers.py` | what the helpers of the newest Claude chat do, from Claude Code's own files, read only. With another agent, time alone decides |
| `session.py` | flncli as the parent of the agent, and a fresh chat when the old one is long |
| `guard.py` | the hooks of a Claude chat: asks before something leaves the computer, what is open after a summary, why the chat stopped |
| `manual.py` | `flncli board help`: one part of the protocol |
| `system.py` | every difference between macOS, Windows and Linux |
| `menubar.swift`, `tray.ps1` | the icon on macOS and Windows |
| `assistant.md`, `flows/` | what the agent is told |

| In your flncli folder | Content |
|---|---|
| `flncli.json` | your setup |
| `flows/` | your ways of working |
| `sources.py`, `scripts/` | your own connections |
| `workflows/` | your workflows, one folder each |
| `lang/` | your own translations (optional) |
| `lessons.md`, `learned.md` | what you learned from mistakes, and what your assistant must remember |
| `state/` | the data below |

| In `state/` | Content |
|---|---|
| `<KEY>.json` | one item on the page |
| `news.json` | news waiting for the agent |
| `hunt/watch.json` | what the check saw last time |
| `stats/log.jsonl` | one line for each thing that happened |
| `stats/usage.jsonl` | how the page is used, see Usage record |
| `recaps/` | saved recaps |
| `runs/` | one folder for each run of a workflow: its files, its output and a copy of the scripts it began with |
| `.grants` | which workflows you turned on, signed |
| `chats/` | past chats with the assistant |
| `memory/` | every change to the memory and to your setup, the older versions, and what waits for a click |
| `archive/` | items finished or skipped more than a week ago. What you skipped still does not come back |
| `archive/damaged/` | damaged files that were replaced by an older version |
| `backup/` | one zip a day, the newest 14. To go back, stop flncli and unpack one in your flncli folder |
| `.board.log` | errors of the server. Only its end is kept when it gets larger than 1 MB |

## Statistics

Every change of stage and every click that matters writes one line to `stats/log.jsonl`. Jobs of `flncli run` and trials of a workflow are not counted. "Finished" is one number: tasks, messages and merged PRs, each once. Tokens come from three places: Claude's own chat files (for chats flncli started, with their helpers), and the numbers that Claude and Cursor return for small jobs. Tokens of `agy`, `codex` and Cursor chats are not counted, because flncli can't read them.

## Usage record

flncli records how you use the page, so that it can get better for you. It is on for a new user. The module "Usage record" turns it off, "Clear this list" in Statistics empties it, and nothing of it leaves this computer.

| Recorded in `stats/usage.jsonl` | As |
|---|---|
| each button, view and fold | its name from a fixed list in `stats.py`, the second, and a random number for each time the page was opened |
| how long you looked at a view | seconds while the tab was visible, at most 30 minutes in one go |
| the item you did it on | its key, list, stage, source and kind, and how long it had been your turn. The server looks them up |
| what you decide about a text to send, a draft, a code change, a question, an offer, a step, a reminder | one word: as it is, changed, no, choice, own words, picked, skipped, done, given, back, reminded, answered |
| a text you send, or begin and leave | where, and its length as 1-20, 21-100, 101-400 or 400+ characters |
| a search | whether something was found |
| an error you see, the same button again within 2 seconds, a click on something that is no button | the button, or the sort of thing |
| a setting you change | its name |
| the window | narrow, middle or wide |

What you type, titles, texts, values of settings and names of people are never in it: the server accepts only names from its lists, numbers within limits and keys of items that exist. The page sends the rows together about every 20 seconds. What is left when you close it stays in this browser until the next time. After 90 days only counts for each day are left, and after 400 days nothing. When the file gets larger than 8 MB, younger rows become counts too.

`insights.py` counts facts from the last 30 days, such as "Skipped: 9 of 10 team requests (Slack)", only with enough cases and always with the numbers. Statistics shows them under "What you use in flncli", `flncli board usage` prints them, and those that ask for a change are a reason for a run of `flncli improve`.

## What happens when something breaks

One fault never stops the rest:

- **A part of the minute check fails**, such as one bad row, a damaged item or the backup: the other parts still run. The news that failed comes again in the next round
- **The check ends or hangs for ten minutes**: a guard in the page server starts a new one, at most five times in a row. A computer that slept is no hang
- **A power cut**: every file is on the disk before it takes the place of the old one, so you have the old or the new one, never half
- **`watch.json` or `news.json` is damaged**: flncli goes on with the last backup. Some news may come twice
- **A part of `flncli.json` has the wrong form**: that part does not count, and it is named. When the whole file cannot be read, a running page goes on with the settings from before
- **GitHub is not reachable**: flncli stays with your login. It tries another account of `gh` only when `github_probe` is set, because only that says which one is right
- **You start flncli twice**: one page for one flncli folder

## When something is wrong

| You see | Do |
|---|---|
| "Your assistant is off" | click "Open it" at the top of the page, or run `flncli`. What you sent is saved |
| "The page server is not running" | `flncli web` |
| "Open this page from flncli" | run `flncli web` once in this browser |
| "No sign from your assistant" or "No news" | look in the terminal: your agent may wait for a permission, or its limit is reached |
| A red sign at the top of the page | click it: it lists what is not healthy now, since when, and what helps. `flncli check` prints the same list (`health.py`) |
| "This item cannot be read" | `flncli board repair KEY` takes the newest readable version from the backups. The damaged file stays in `archive/damaged/` |
| "Cannot read flncli.json" | correct the line it names, or take the file from the newest zip in `backup/` |
| "Another page server of this folder runs" | end the process it names, then start flncli again |
| Old data | Settings shows the last read and the error of each source |
| The page does not start | read `.board.log` in the state folder |
| A chat that went wrong | Close it and run `flncli` again |
