# Workflows of your own

A workflow is something you do again and again: a list of steps, each with who does it. flncli starts it, does what a script can do, asks your assistant or a model for the rest, and stops where it needs you. You can have as many as you like. You don't have to write one by hand: tell your assistant in the chat what you want, and it writes the files, tests them and shows them to you.

It is one folder for each workflow in your flncli folder:

```
workflows/
  monthly-report/
    workflow.json     what happens, step by step
    collect.py        its scripts, if it has any
```

## An example

```json
{
  "name": "Monthly report",
  "about": "Collects the numbers of the last month, writes a summary and puts it in the shared folder",
  "when": [{"at": "first workday 10:00"}],
  "steps": [
    {"id": "collect", "name": "Collect the numbers", "do": "run", "run": ["python3", "collect.py", "{last_month}"], "gives": ["total", "numbers.csv"], "retry": 2},
    {"id": "summary", "name": "Write the summary", "do": "write", "ask": "Summarize these numbers in five lines. The total is {collect.total}", "reads": ["numbers.csv"], "to": "summary.md"},
    {"id": "check", "name": "You read the summary", "do": "you", "shows": ["summary.md"], "how": ["Is the total {collect.total} right?"], "choices": ["Right", "Wrong"]},
    {"id": "share", "name": "Put it in the shared folder", "do": "run", "run": ["python3", "share.py", "summary.md"], "if": {"value": "check.choice", "is": "Right"},
     "sends": {"do": "Upload the summary", "to": "the shared folder", "shows": ["summary.md"]}}
  ]
}
```

## Turning it on

A new workflow does nothing by itself. On the page, under **Workflows**, you see every step, every command and the text of every script. **Turn on** is your yes to exactly these files. From then on it starts by itself at its time. When one letter of the definition or a script changes, that yes is over, and the page asks again.

- **Run once** is a yes for one run only
- **Try it** runs everything with the newest real row or file, but a step with `sends` only shows what it would send. It is no cage: a script that sends without saying so in `sends` still sends. A script can ask for `FLNCLI_TRIAL`
- When something changed since your last yes, the page shows only the difference
- No command, no file and no assistant can turn one on. The yes is kept as a signed line in `state/.grants.json`, and a line that something else wrote counts for nothing. The limit is the same as for Allow: a program that already runs as you could do what you can do
- A run keeps a copy of the files it began with, so a change never touches a run in the middle

## When it starts

`when` is a list. Without it, the workflow starts only by hand, on the page or with `flncli board flow start ID`.

| Entry | Starts |
|---|---|
| `{"at": "weekdays 09:00", "within": 12}` | At that time. The same words as for routines: `daily`, `weekdays`, `mon,thu`, `first workday`, `last workday`, `day 25`, a date, `thu every 2 weeks from 2030-01-10`. When the computer slept then, it starts later, up to `within` hours (12 when you say nothing) |
| `{"news": {"from": "GitHub", "kind": "issue", "title": "invoice"}}` | For each new row of a source that fits. `title` and `ref` are patterns. Gives `{title}`, `{url}`, `{ref}`, `{from}`, `{by}` |
| `{"file": "~/Inbox/*.csv"}` | For each new or changed file, once it stopped growing. Gives `{file}` |
| `{"after": "other-workflow"}` | When a run of another one is finished. Gives `{before}`, the folder with its files |

What was there before you turned it on starts nothing. One workflow has one run at a time: what comes while the last run is open waits. A time that waits longer than `within` is left out, and the page says which day and why. A run that starts late has the dates of its planned day, so `{month}` stays right. News and files start at most 20 runs a day. After three runs in a row that ended with an error, it starts no more by itself until you turn it on again.

`inputs` are values that a start by hand asks for: `[{"id": "place", "label": "Which place?", "default": "north"}]`. A workflow that starts by itself needs a `default` for each.

## Steps

Each step has `id` (small letters, digits, `_`), `name` (what the page shows) and `do`:

| `do` | Who | Fields |
|---|---|---|
| `run` | A program or script | `run`: a list, one entry for each word. A file beside `workflow.json` is found by its name. No shell reads it: put `\|` and `>` in a script |
| `write` | A model, without any tools | `ask`: what to write. `reads`: files it gets. `to`: the file for the answer. `size`: `small` (default), `normal`, `strong` |
| `assistant` | Your assistant, with one helper | `job`: what to do and when it is done. `file`: instructions, such as `flows/essays.md`. `size`. It needs an open chat, else the step waits |
| `you` | You | `how`: short lines. `shows`: files of this run that you read right there. `choices`: buttons. `text`: a question with a field |
| `wait` | Nobody | `until`: `"09:00"`, or `minutes` |

These fit every step:

- `if`: `{"value": "check.choice", "is": "Right"}`, or with `not`, `over`, `under`. When it does not hold, the step is left out. When the step that gives the value was left out itself, no condition on it holds, also not `not`

And these fit `run` and `write`:

| Field | Meaning |
|---|---|
| `gives` | What the step must deliver: names of values, or files. Without them the step counts as failed. A script gives values in its last line, as JSON: `{"total": 3}`. Also for `assistant` |
| `minutes` | How long it may take. 10 when you say nothing |
| `retry` | How often it is tried again after an error, with growing pauses: 1, 2, 4, 8, 15, 30 minutes |
| `fails` | After the last try: `ask` you (default), `skip` the step, `stop` the run, or let the `assistant` look for the cause |
| `safe` | `true`: a second run does no harm. Then a step that was cut off starts again by itself |
| `sends` | It sends something out of this computer: `do`, `to`, and `shows`, the files you want to read before. See below |
| `secrets` | Names such as `REPORT_TOKEN`. The script gets them as environment variables, from the key store of your system (macOS: `security add-generic-password -s flncli -a REPORT_TOKEN -w`; Linux: `secret-tool store --label flncli service flncli name REPORT_TOKEN`), or from the environment |

## Values

`{name}` is replaced in every text: an input, a value of the event, `{step.name}` from an earlier step, `{today}`, `{yesterday}`, `{month}`, `{last_month}`, `{year}`, `{run}` (the folder of this run, where every step works) and `{flow}` (the folder with the scripts). `{{` and `}}` are the signs themselves. A missing value stops the step. `flow check` finds names that not every start gives, and values of a step that may be left out.

A script also finds all values in the file `$FLNCLI_VALUES`. `$FLNCLI_ONCE` is the same at each try of one step: give it to a service that can refuse a repeat. Values can be the words of other people, such as the title of an issue. So they are only ever arguments: never the program, never inside `sh -c`, and never something that begins with `-`.

## What leaves the computer

Mark such a step with `sends`. The run stops there and shows the exact command and the files in `shows`, with their text. **Allow** covers exactly that, one time. When a file changes after your yes, you are asked again.

If you trust a step, choose **Always allow this step** there. It ends by itself when anything in the workflow changes. `flow check` points at commands that look as if they send something but have no `sends`. It cannot know them all: read a script before you turn it on.

A step for your assistant never sends. It puts the text on the item, and you allow it there as always.

## When something goes wrong

- **A step fails:** the page shows the last lines it printed and what you can do: run again, I did it myself, leave it out, stop
- **The computer or flncli stopped during a step:** nobody can know whether it finished. It is not repeated. You are asked, unless the step is `safe`
- **You corrected a script:** turn the workflow on again, then press "Run again". The open run takes the new files, when the steps that are done are still the same

Every run is in `state/runs/<KEY>/`: `run.json`, the copy of the workflow, and `files/`. What looks like a password, and each value named in `secrets`, is hidden in the output that is kept.

## Commands

`flncli board flow` prints them. The most useful ones: `flow new ID "Name"`, `flow check ID` (finds mistakes without running anything), `flow show ID`, `flow list`.
