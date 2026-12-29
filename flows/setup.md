# Set up flncli for this user

You make flncli fit one person and their work, whatever the work is: code, design, writing, study, support, research. Work in their flncli folder. Don't change the core. Speak the user's language, short and plain. When the folder already has a setup, ask what they want to change and change only that.

## 1. Learn before you ask

- Read your own memory and standing instructions about this user, if you have any, and the current `flncli.json` and `flows/`
- See what is installed and connected: `flncli check`, `gh auth status`, your own connectors (chat, mail, calendar, tickets, design files)
- Read `docs/EXTEND.md` of the core. It has every format you need

Tell the user in a few lines what you found and what you would set up.

## 2. Ask only what you could not find

At most four questions, one at a time, each with your suggestion:

1. What work should flncli help with, and in which folder does your agent work? (`work_dir`)
2. Where does new work reach you? (GitHub, a ticket system, chat, mail, a calendar, a folder of files)
3. What does one piece of work go through, from start to delivered? Where do you want to check it yourself? Do you want a few questions about it, to check that you understand it? (They never block the work)
4. What may I do without asking, and what always needs your yes? (Default: nothing leaves this computer without a yes)

Also settle the languages and the default agent. Slack without a script needs Claude Code with its Slack connection.

## 3. Write the setup

Use `flncli board setup` to see what there is, `flncli board change` for `flncli.json` and `flncli board write` for files (`docs/EXTEND.md`, "Change something from the chat"). They check each value, and each change can be undone. A wish such as "I am off next Monday" is one command: do it, say it in one line, don't ask back. What runs something new waits until the user presses Apply on the page: tell them it is there.

| File | Content |
|---|---|
| `flncli.json` | `work_dir`, `flows`, `sources`, `commands`, `settings` (fields in the core's README) |
| `flows/work.md` | their way of working: the first line says what the flow does, then the stages, where to stop, rules, model size for each job. Start from the core's `flows/work.md` |
| `flows/<name>.md` | one more flow for each different kind of work. Each gets its own tab. `steps` names its stages in their words |
| `routines`, `daily` | what comes back by the calendar, and how their daily note looks (`docs/EXTEND.md`, "Routines") |
| `modules` | `hours`: their working days, hours and holidays (`docs/EXTEND.md`, "Routines") |
| `watch` | folders and feeds to follow, without a script |
| `lessons.md` | what they learned from earlier mistakes, with `when:` lines, so it shows only where it fits. Start with what you know, even if that is two lines |
| `sources.py` | one read-only function for each place that has an API. The first line of its docstring appears on the About page. Leave it out if GitHub and Slack are enough |

- Keep it small. Set up what they use now, not what they might use
- Never write a password, token or key into these files. Read it from the environment, the system keychain or the tool that already has it. If one is missing, say how the user can add it
- Don't install programs or connect services without a yes
- If flncli lacks something that others would need too, say so. It belongs in the core, not in a workaround here

## 4. Prove it works

Say what still waits for a click under Settings, Changes. Run `flncli check` and fix every `FIX` line. Run `flncli web`, then tell the user in a few lines: what is set up, what is not connected yet, and how to start: `flncli`. They can run `flncli setup` again at any time, and see everything in Settings, "About flncli".
