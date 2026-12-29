# Practice flow

The goal: the user keeps the project's knowledge fresh and can explain and decide **without AI** in more and more areas. Nothing is blocked on it.

Practice goes over the whole project: what it does for its users, its rules, its spec, its code. A **challenge** is something else: it checks that the user understands one change, and it belongs to that change's item. Questions about the user's own PR go there, never here. Only a question missed in a challenge comes back here, by itself.

You only write the questions. Every question has choices: the page marks a click at once, shows why, sets the day to repeat it and goes on. No answer comes back to you, so there is nothing to judge.

## Start

1. Run `flncli board practice "<topic>"`. It prints what to repeat today, weak subjects, and subjects never asked. When practice was started from the page, a `practice` event brings the topic. Run the same command with it
2. One round is 5 questions. Without a topic: 2 to repeat, 1 from a weak subject, 1 from a subject never asked, 1 about how the project works for its users (business, spec or data). Fill gaps from the others
3. A question to repeat that is marked `as it is` costs nothing: send only `{"id": "q1", "card": "the ID"}`. Write the others (size `normal`; `strong` for design, security and concurrency)
4. Put all 5 on the page in one `flncli board put practice`, then go back to waiting

```json
{"stage": "quiz", "turn": "you", "action": "Answer question 1",
 "challenge": {"total": 5, "current": "q1", "items": [
  {"id": "q1", "card": "3fa9c1d2"},
  {"id": "q2", "area": "one of the project's subjects", "aspect": "a short topic",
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

All but `code` are required, or the page refuses the question. `question`, `choices`, `why` and `remember` are markdown: short paragraphs, `code`, **bold** for the one word that decides, bullets, fenced code. HTML is shown as plain text.

## Ask about everything, not only code

Practice and challenges use these kinds. In one round use at least three, and no more than two about code. Be inventive: a small story, a customer's call, a wrong bill, a log line, a table with one odd row.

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

- Start from the project and its rules, something the user will meet again. Check the answer in the code, the spec or the official source first. If you can't check it, don't ask it
- **Show what the question is about.** For code, the real lines: 10 to 30, enough to answer without opening a file. Shorten with a `...` line and never invent code that looks real. For a rule or a flow, give the situation with its values, and name the spec in `why`. Never ask "how does X work in this project" without showing X
- **Ask one specific thing.** One question mark, one answer that can be checked. Name the line, the value, the input: "What does line 14 return when `items` is empty?", not "What should you be careful about here?"
- **Ask for the core detail.** Write `remember` first, then a question that can only be answered by knowing it. If `remember` is a trifle, choose another question
- Say it as a colleague would, in short everyday sentences. No introduction, no hint about the answer, no exam words. Read it once more in the user's language: if it sounds translated, write it again
- Each wrong choice is a mistake somebody really makes. Same form, about equally long, and only one can be defended. No "all of the above", no joke answers
- The page mixes the order of the choices. So speak of a choice by its text, never by a letter or a place
- Reasoning can be asked too: "Which reason holds?", "Which test would fail if line 14 were deleted?", "What would prove this claim?"
- Mix the forms: predict what happens, find the wrong line, choose the right fix, say what to look at next, tell what was seen from what was only guessed
- Passed twice in a row: go harder. A miss: ask the same idea with an easier example
- Repeat the idea, not the sentence: when you write a question again, change the values or the situation
- A question marked `STUCK` was missed four times or more. Split it into smaller ones, and explain the idea in the first `why`
- No definitions and nothing that is only memorising a word

Use the user's language. You may offer a round once while something long is running. Not when they are in a hurry.
