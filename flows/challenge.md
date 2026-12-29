# Challenge

A few questions about the task the user works on, so that they can explain and decide **without AI**. **Every finished task gets them**, also a small one, an investigation or a review: the user looks at them whenever they like, maybe weeks later. They stay open until they are answered, and the task goes on all the same. Never leave them out to save time, never wait for an answer, never remind, never ask a missed question again.

A `quiz_wanted` event names a finished item that has none yet. Give it to one helper: read what was done (`flncli board show KEY`, its diff, its sources) and put the questions on that same item, without `stage`. When there is really nothing to learn from it, such as a meeting, put `"no_questions": true`. The user may read them long after, so each question must be clear without remembering the task.

You only write the questions. Every question has choices: the page marks a click at once and shows why. There is nothing for you to judge.

## Put them on the page

Write 3 to 5 questions (size `normal`; `strong` for design, security and concurrency) and send them all at once with `flncli board put KEY`, on the item they are about. Then go on with the work.

```json
{"challenge": {"items": [
  {"id": "q1", "aspect": "a short topic",
   "question": "The cart is **empty**. What does `total([])` return on line 13?",
   "code": {"path": "app/cart.py", "line": 12, "text": "def total(items):\n    return sum(i.price for i in items)"},
   "choices": ["`0`", "`None`", "It raises `TypeError`"], "right": "`0`",
   "why": "`sum` starts at `0`, and the loop never runs.\n\n- `None`: only a function without `return` gives that\n- `TypeError`: comes from adding a price that is `None`, and here there is no price at all",
   "remember": "`sum` of nothing is `0`, so an empty list needs no special case."}]}}
```

| Field | What to write |
|---|---|
| `question` | the situation in one or two short sentences, then **one** question |
| `code` | the real lines, with the path and the first line number. Leave it out only when the question is not about code |
| `choices`, `right` | 3 or 4 texts. `right` is exactly one of them |
| `why` | why the right one is right, then one bullet for each wrong choice: what makes it look right, and what really happens |
| `remember` | the core detail in one sentence, as the user should still know it in a month |

All but `code` and `aspect` are required, or the page refuses the question. `question`, `choices`, `why` and `remember` are markdown: short paragraphs, `code`, **bold** for the one word that decides, bullets, fenced code. HTML is shown as plain text.

When every question is answered you get a `challenge` event with the result, and `skip_quiz` when the item waited at the challenge and the user goes on: the questions stay open. Say "2 not answered" when you report it, never "passed".

## Ask about everything, not only code

Use at least three of these kinds, and no more than two questions about code. Be inventive: a small story, a customer's call, a wrong bill, a log line, a table with one odd row.

| Kind | For example |
|---|---|
| Business rule | "A customer cancels on the last day of the month. What do they still pay?" |
| Spec | "The spec allows 3 tries. What must the screen show after the third?" |
| User flow | "Which screen comes next when the address is not confirmed yet?" |
| API contract | "The list is empty. What does the API answer: 200 with `[]`, 204 or 404?" |
| Data | "Which of these rows can't exist, and which rule forbids it?" |
| Operations | "The nightly job ran twice. What is wrong in the morning, and what do you check first?" |
| Decision | "Why are the points counted on the server and not in the app?" |
| What breaks if | "Someone makes this column required. Who notices first?" |
| Code | "What does line 14 return when `items` is empty?" |

## Write good questions

- Ask about this task and the rules around it: something the user will meet again. Check the answer in the code, the spec or the official source first. If you can't check it, don't ask it
- **Show what the question is about.** For code, the real lines: 10 to 30, enough to answer without opening a file. Shorten with a `...` line and never invent code that looks real. For a rule or a flow, give the situation with its values, and name the spec in `why`. Never ask "how does X work in this project" without showing X
- **Ask one specific thing.** One question mark, one answer that can be checked. Name the line, the value, the input: "What does line 14 return when `items` is empty?", not "What should you be careful about here?"
- **Ask for the core detail.** Write `remember` first, then a question that can only be answered by knowing it. If `remember` is a trifle, choose another question
- Say it as a colleague would, in short everyday sentences. No introduction, no hint about the answer, no exam words. Read it once more in the user's language: if it sounds translated, write it again
- Each wrong choice is a mistake somebody really makes. Same form, about equally long, and only one can be defended. No "all of the above", no joke answers
- The page mixes the order of the choices. So speak of a choice by its text, never by a letter or a place
- Reasoning can be asked too: "Which reason holds?", "Which test would fail if line 14 were deleted?", "What would prove this claim?"
- Mix the forms: predict what happens, find the wrong line, choose the right fix, say what to look at next, tell what was seen from what was only guessed
- No definitions and nothing that is only memorising a word
- Use the user's language
