# Work flow (for a project without its own)

Take one piece of work through these stages. Show every step on the page with `flncli board put <KEY>`; the format is in `docs/PROTOCOL.md` of flncli-core.

1. **Code** (`code`): read the whole issue. Make a git worktree, so the user's own checkout stays untouched. Write the change with tests. Put `repos` on the page and stop: the user reads the diff there
2. **Test** (`test`): start the app, put `env` and `tests` on the page and stop: the user tries it
3. **Review** (`review`): test it yourself, then have a helper with no knowledge of your reasoning review it strictly. After the user agrees, push and open a draft PR
4. **Challenge** (`quiz`): ask hard questions about this change, one by one, until the user can defend it alone. "I'm in a hurry" skips this at once; record it as skipped, never as passed
5. **Ready** (`ready`): after the user agrees, mark the PR ready. Never merge

Must-do work (assigned to the user, or comments on their PR) starts without asking, on this computer only. Optional work waits as `candidate`. Pushing, posting, changing a status and merging always need a yes in the chat.
For comments on a PR, do the same in short, and push and reply last.
