#!/usr/bin/env python3
"""flncli: your own work assistant. One command opens the page and starts your AI agent.

  flncli                      open the page and your assistant. Later the same day it continues the chat
  flncli <mode>               a mode of the project's work flow, such as full or review
  flncli <flow> [words]       another flow of the project. Each flow has its own tab
  flncli <link or ticket>     take one piece of work through the whole flow
  flncli practice [topic]     questions that strengthen your knowledge. No topic: your weak points
  flncli run [small|normal|strong] "..."
                              one small job in a separate chat, such as a draft comment. It never sends anything
  flncli web                  only the page, no agent
  flncli list | stop          what is on the page | stop the page and the menu bar or tray icon
  flncli board ...            the commands an agent uses to update the page
  flncli use <folder>         the project to use when you are not inside one
  flncli install              put flncli on your PATH and build the menu bar or tray icon

  --new         start a new chat instead of continuing today's
  --agent NAME  claude, codex, cursor or agy. Without it, flncli asks you when it starts a chat
  --model NAME  model for the assistant: small, normal, strong or a real model name (default normal)
  --no-open     don't open the browser
"""
import datetime
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

HOME = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HOME))
import system  # noqa: E402

DRAFT_ONLY = ("Do only this one job and return only the result. Don't send, post, push, change a status or edit a file. "
              "Say so if you did not check something.")


def open_page(board, show, item=""):
    url = f"http://127.0.0.1:{board.start(8770)}/" + (f"#{item}" if item else "")
    print(f"Page: {url}", flush=True)
    system.icon(board.SD)
    if show:
        system.browser(url)


def session(state, root, new, name):
    """One chat a day for each agent. Carrying old days along would make every message cost more."""
    path, today = state / f".session-{name}", datetime.date.today().isoformat()
    how = agents.ALL[name]
    try:
        day, sid = path.read_text().split()
    except (OSError, ValueError):
        day = sid = None
    # Claude names its chat files, so check that the chat really started
    saved = name != "claude" or (Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(root)) / f"{sid}.jsonl").exists()
    again = day == today and not new and saved
    if not again:
        sid = str(uuid.uuid4())
        system.save(path, f"{today} {sid}")
    return [p.replace("{id}", sid) for p in how["resume" if again else "new"]], again


def take(args, flag, value=False):
    if flag not in args:
        return None if value else False
    i = args.index(flag)
    if value and i + 1 >= len(args):
        sys.exit(f"{flag} needs a value")
    out = args[i + 1] if value else True
    del args[i:i + (2 if value else 1)]
    return out


def main():
    system.utf8()
    args = sys.argv[1:]
    cmd = args[0] if args else ""
    if cmd in ("-h", "--help", "help"):
        return print(__doc__)
    if cmd == "install":
        return system.install()
    import config
    if cmd == "use":
        return config.use(args[1] if len(args) > 1 else ".")
    global agents
    import agents
    import board
    import stats
    if cmd == "board":
        sys.argv = ["flncli board", *args[1:]]
        return board.main()
    new, show, model = take(args, "--new"), not take(args, "--no-open"), take(args, "--model", True)
    chosen = take(args, "--agent", True)
    cfg, flows = config.CFG, config.flows()
    cmd = args[0] if args else flows["work"].get("default", "")

    if cmd == "web":
        open_page(board, show)
    elif cmd in ("list", "stop"):
        if cmd == "stop":
            system.icon(board.SD, stop=True)
        sys.argv = ["flncli", cmd]
        board.main()
    elif cmd == "run":
        rest = args[1:]
        size = rest.pop(0) if rest and rest[0] in agents.SIZES else "small"
        if not rest:
            sys.exit('Say what to do. Example: flncli run small "draft a reply to the review on PR 12"')
        line = agents.command(agents.pick(chosen), "job", " ".join(rest), DRAFT_ONLY, model or size)
        sys.exit(subprocess.run(system.program(line), cwd=config.ROOT, stdin=subprocess.DEVNULL).returncode)
    elif cmd in cfg.get("commands", {}):  # the project's own scripts
        sys.exit(subprocess.run(system.program([*cfg["commands"][cmd], *args[1:]]), cwd=config.ROOT).returncode)
    elif not cmd or cmd in flows or cmd in flows["work"].get("modes", []) or re.search(r"[:/#_-]|\s", cmd) and not cmd.startswith("-"):
        name = agents.pick(chosen or agents.choose())
        flow = cmd if cmd in flows else "work"
        if args and args[0] == flow:
            args.pop(0)
        open_page(board, show, "" if flow == "work" else flow)
        ids, resumed = session(board.SD, config.ROOT, new, name)
        sizes = ", ".join(f"{k} = {v}" for k, v in agents.ALL[name]["models"].items()) or "use your own default for all"
        role = (HOME / "assistant.md").read_text().replace("{skill}", flows["work"].get("skill") or flows["work"]["file"]).replace("{models}", sizes).replace("{core}", str(HOME))
        words = " ".join(args) or (flows[flow].get("default", "") if cmd == flow else cmd)
        prompt = agents.ask(name, flow, words)
        stats.log("chat", agent=name, id=ids[-1] if ids else "", flow=flow)
        if resumed and not args and flow == "work":
            prompt = "I opened flncli again. Start listening to the page again, and tell me briefly what is my turn now"
        line = agents.command(name, "chat", prompt, role, model or config.setting("assistant_model"), ids)
        os.chdir(config.ROOT)
        system.become(line)  # the agent's normal screen, with its normal permission questions
    else:
        sys.exit(f"Unknown: {cmd}\n{__doc__}")


if __name__ == "__main__":
    main()
