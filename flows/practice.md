# Practice flow

The goal: the user can explain and decide **without AI** in more and more areas. Nothing is blocked on it.

## Start

1. Run `flncli board practice "<topic>"`. It prints what to repeat today, weak subjects, and subjects never asked. When practice was started from the page, a `practice` event brings the topic and the page is already prepared; read `<state_dir>/practice/cards.json` for the same facts
2. One round is 5 questions. Without a topic: 2 to repeat, 1 from a weak subject, 1 from a subject never asked, 1 from the user's recent work. Fill gaps from the others
3. Write all 5 at once (size `normal`; `strong` for design, security and concurrency). Give each the expected answer in `points`; the page never shows it
4. Put them on the page with `flncli board put practice`, then move `current` one by one

```json
{"stage": "quiz", "turn": "you", "action": "Answer question 1",
 "challenge": {"total": 5, "current": "q1", "items": [
  {"id": "q1", "area": "one of the project's subjects", "aspect": "a short topic", "question": "…", "points": ["…"], "card": "only when repeating: the ID"}]}}
```

## Write good questions

- Start from the project's own code and rules, something the user will touch tomorrow. Check the answer in the code or the official docs first. If you can't check it, don't ask it
- Mix the forms: predict what happens, find the mistake in a short piece of code, choose between two designs and say why, explain it to a beginner, say where to look next from an error log, write a few lines
- Two passes in a row: go harder. A miss: ask the same idea with an easier example
- Repeat the idea, not the sentence. Change the values or the situation
- No definitions and nothing that is only memorising

## Mark and teach

- Mark with `flncli board judge practice <id> pass|partial|wrong`. The date to repeat is set for you
- On a miss or "I don't know", give one hint first. After a second miss, explain in at most 3 sentences and link the code or the docs
- After 5, write in `summary` what is better now, what is still weak and one thing to read. Set `stage` to `done`

Use the user's language. You may offer one question while something long is running, once. Not when they are in a hurry.
