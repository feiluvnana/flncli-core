# Work

Takes one piece of work, of any kind, from the request to delivered, and stops where the user must decide.

Show every step on the page with `flncli board put <KEY>`; the format is in `docs/PROTOCOL.md` of the core. Always give the `url` of the source, keep `now` up to date, and say in `did` what you did and why.

0. **Is it settled?** Before you make anything, ask yourself: who decided this and where? Was the cause seen, or only guessed? What does it need from others, and does that exist? What is the simplest version that would do? Write only what is unknown, in `now`. If it would change the work, don't build on a guess: put the question in `send` with `"turn": "you"`, and when it was sent, `"turn": "others"`
1. **Make it** (`code`): read the whole request. Make the change or the draft on this computer only. For code, use a separate git worktree, add tests, and put `repos` on the page. For anything else, put the text in `draft` (and in `source` what it was made from), or the file in `refs`. If one part must wait for others, deliver the finished part first. For code, run `flncli board pre <KEY>` and fix what it finds, so the user reads it only once. Then stop: the user reads it on the page. Add `"guess": {"ask": true}` when it touches money, login, personal data or more than three files: the user first writes in a line what they think changed
2. **Try it** (`test`): if it can be tried, start it, put `env` and `tests` on the page and stop. A step that comes back with `null` was not tried: ask about it, never count it as passed. If it can't be tried, skip this stage
3. **Check it** (`review`): test or check the facts yourself, then let a light helper that does not know your reasoning review it strictly. Check each finding yourself and put it in `review`
4. **Challenge** (`quiz`), only if the user wants it for this kind of work: put hard questions about it on the page, all at once and each with choices, so that they can defend it alone. The page marks them and sends `challenge` at the end. "I'm in a hurry" skips this at once; record it as skipped, never as passed
5. **Deliver** (`ready`): run `flncli board pre <KEY>`. Put `do`, `to`, `text` and `why` in `send`, `"turn": "you"` and `"action": "Read the message to Ana and allow it"` with the real name. The yes is Allow on the page, for exactly that text, or a yes in the terminal. After Allow, run `flncli board allowed <KEY>` right before you act. Then send it or open the PR, then `flncli board sent <KEY> "what, to whom"`. Never merge or publish by yourself

Must-do work (assigned to the user, or comments on their work) starts without asking, on this computer only. A comment starts work only when it comes from a person the user works with; otherwise show it and ask. Optional work waits as `candidate`.
For comments on something already delivered, do the same in short, and send the new version and the reply last.
When work waits for another PR or issue, set `"turn": "others"` and `"after": ["owner/repo#12"]`. You are told when it is finished.
