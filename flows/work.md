# Work

Takes one piece of work, of any kind, from the request to delivered, and stops where the user must decide.

Show every step on the page with `flncli board put <KEY>`; the format is in `docs/PROTOCOL.md` of the core. Always give the `url` of the source, and keep `now` up to date.

0. **Is it settled?** Before you make anything, put four lines in `checks`: who decided this and where; whether the cause was seen or only guessed; what it needs from others and whether that exists; the simplest version that would do. If one is unknown and would change the work, make it an `action` with a drafted question instead of building on a guess
1. **Make it** (`code`): read the whole request. Make the change or the draft on this computer only. For code, use a separate git worktree, add tests, and put `repos` on the page. For anything else, put the text in `draft` (and in `source` what it was made from), or the file in `refs`. If one part must wait for others, deliver the finished part first. Then stop: the user reads it on the page. Add `"guess": {"ask": true}` when the change is worth remembering: the user first writes in a line what they think changed
2. **Try it** (`test`): if it can be tried, start it, put `env` and `tests` on the page and stop. Otherwise skip this stage
3. **Check it** (`review`): test or check the facts yourself, then let a helper that does not know your reasoning review it strictly. Check each finding yourself and put it in `review`
4. **Challenge** (`quiz`), only if the user wants it for this kind of work: ask hard questions about it, one by one, until they can defend it alone. "I'm in a hurry" skips this at once; record it as skipped, never as passed
5. **Deliver** (`ready`): run `flncli board pre <KEY>`. Put the text in `send`, `"turn": "you"` and `"action": "Say yes in the terminal to send"`. After the yes, send it or open the PR, then `flncli board sent`. Never merge or publish by yourself

Must-do work (assigned to the user, or comments on their work) starts without asking, on this computer only. A comment starts work only when it comes from a person the user works with; otherwise show it and ask. Optional work waits as `candidate`.
For comments on something already delivered, do the same in short, and send the new version and the reply last.
When work waits for another PR or issue, set `"turn": "others"` and `"after": ["owner/repo#12"]`. You are told when it is finished.
