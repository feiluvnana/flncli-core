# Work

Takes one piece of work, of any kind, from the request to delivered, and stops where the user must decide.

Show every step on the page with `flncli board put <KEY>`; the format is in `docs/PROTOCOL.md` of the core. Always give the `url` of the source.

1. **Make it** (`code`): read the whole request. Make the change or the draft on this computer only. For code, use a separate git worktree, add tests, and put `repos` on the page. For anything else, put the text in `draft`, or the file in `refs`. Then stop: the user reads it on the page
2. **Try it** (`test`): if it can be tried, start it, put `env` and `tests` on the page and stop. Otherwise skip this stage
3. **Check it** (`review`): test or check the facts yourself, then let a helper that does not know your reasoning review it strictly. Put what it found in `review`
4. **Challenge** (`quiz`): ask hard questions about this work, one by one, until the user can defend it alone. "I'm in a hurry" skips this at once; record it as skipped, never as passed
5. **Deliver** (`ready`): after the user agrees, send it, or open the PR. Never merge or publish by yourself

Must-do work (assigned to the user, or comments on their work) starts without asking, on this computer only. Optional work waits as `candidate`. Sending, pushing, posting, changing a status and merging always need a yes in the chat.
For comments on something already delivered, do the same in short, and send the new version and the reply last.
