#!/usr/bin/env python3
"""flncli: your own work assistant. One command opens the page and starts your AI agent.

  flncli                      open the page and your assistant, always in a new chat
  flncli <mode>               a mode of your work flow. Settings, About shows which you have
  flncli <flow> [words]       another flow of yours. Each flow has its own tab
  flncli <link or ticket>     take one piece of work through the whole flow
  flncli add "..." [--due 2030-01-31] [--assistant]
                              put a task on the page, for you or for your assistant
  flncli run [small|normal|strong] "..."
                              one small job in a separate chat, such as a draft comment. It is told never to send anything
  flncli web                  only the page, no agent
  flncli list | stop          what is on the page | stop the page and the menu bar or tray icon

  flncli setup [folder]       your agent asks about your work and writes your setup (default ~/flncli). Again: change it
  flncli check                test your setup
  flncli improve [done FILE]  what flncli found to improve in itself | close that run
  flncli missed               compare everything that is open for you with the page, and show what was on no list
  flncli tidy                 move stale data to the archive, and list what may be out of date
  flncli install | update     put flncli on your PATH and build the icon | get the newest core
  flncli use <folder>         switch to another setup
  flncli board ...            the commands an agent uses to update the page

  --agent NAME  claude, codex, cursor or agy. Without it, flncli asks you when it starts a chat
  --model NAME  model for the assistant: small, normal, strong or a real model name (default normal)
  --no-open     don't open the browser
"""
import json
import os
import re
import shutil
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
    port = board.start(8770)
    url = board.address(port) + (f"#{item}" if item else "")
    print(f"Page: http://127.0.0.1:{port}/" if show else f"Page: {url}", flush=True)
    system.icon(board.SD)
    if show:
        system.browser(url)


def new_chat(root, name):
    """Every chat is new: a long one makes each message cost more and forgets more. `flncli board resume` hands it what the last one left unfinished."""
    how, sid = agents.ALL[name], str(uuid.uuid4())
    if how.get("make_id"):  # this agent chooses the ID of a chat itself
        p = subprocess.run(system.program(how["make_id"]), capture_output=True, text=True, cwd=root)
        sid = (p.stdout.split() or [""])[-1]
        if p.returncode or not re.fullmatch(r"[\w-]{8,}", sid):
            return []
    return [x.replace("{id}", sid) for x in how["new"]]


def check():
    """Test the setup. An agent runs this at the end of `flncli setup`."""
    import board
    import config
    import loader
    import watch
    bad = []

    def line(ok, name, text=""):
        print(f"{'ok ' if ok else 'FIX'}  {name}{': ' if text else ''}{text}")
        if not ok:
            bad.append(name)
    line(True, "Your folder", config.ROOT)
    line(config.WORK.is_dir(), "work_dir", config.WORK)
    for k, f in config.flows().items():
        if not f.get("file") and not f.get("skill"):
            line(False, f"Flow {k}", "needs \"file\" or \"skill\"")
            continue
        there = Path(f["file"]).is_file() if f.get("file") else (config.WORK / ".claude" / "skills" / f["skill"] / "SKILL.md").is_file()
        line(there, f"Flow {k}", f.get("file") or f"skill {f['skill']}")
    have = [n for n, ok in agents.installed().items() if ok]
    line(config.setting("agent") in have, "Agent", f"{config.setting('agent')} (installed: {', '.join(have) or 'none'})")
    if config.setting("github_on"):
        ok = shutil.which("gh") and subprocess.run(["gh", "auth", "status"], capture_output=True).returncode == 0
        line(ok, "GitHub", "gh is logged in" if ok else "run `gh auth login`, or turn github_on off")
    try:
        for name, read in {**watch.from_modules(force=True), **config.sources()}.items():
            try:
                rows = read()
                wrong = watch.usable({k: r for k, r in (rows or {}).items() if not (isinstance(r, dict) and r.get("settled"))})[1]
                line(not wrong, f"Source {name}", f"{len(wrong)} bad rows. {wrong[0]}" if wrong else "nothing to read now" if rows is None else f"{len(rows)} rows")
            except (Exception, SystemExit) as e:  # any error in the user's own script
                line(False, f"Source {name}", f"{type(e).__name__}: {str(e)[:200]}")
    except (Exception, SystemExit) as e:
        line(False, "sources", f"{type(e).__name__}: {str(e)[:200]}")
    for x in agents.wrong_helpers("claude"):
        line(False, "Your own helpers", x)
    line(True, "Tools", ", ".join(n for n in loader.modules() if loader.on(n)) or "none is on")
    for ok, name, text in loader.check():
        line(ok, f"Tool {name}", text)
    import routine
    good, wrong = routine.read()
    for r, *_ in good:
        line(True, "Routine", f"{r['title']} ({r['at']})")
    for x in wrong:
        line(False, "Routine", x)
    if config.CFG.get("lessons"):
        import pre
        try:
            line(True, "Lessons", f"{len(pre.sections())} with a condition")
        except ValueError as e:
            line(False, "Lessons", e)
    for x in board.well():  # the same list as on the page
        line(False, "Health", f"{x['what']}{f' (since {t[:16]})' if (t := x['since']) else ''}. {x['do']}")
    if (HOME / ".git").exists():
        git = lambda *a: subprocess.run(["git", "-C", str(HOME), *a], capture_output=True, text=True).stdout.split("\n")[:-1]
        note = [f"{len(n)} {t}" for n, t in ((git("status", "--porcelain"), "changed files not committed"), (git("log", "--oneline", "@{u}..HEAD"), "commits not pushed")) if n]
        print(f"{'!  ' if note else 'ok '}  Core: {', '.join(note) or 'no local changes'} ({HOME})")
    return 1 if bad else 0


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
    if cmd == "--version":
        at = subprocess.run(["git", "-C", str(HOME), "log", "-1", "--format= (%h, %cs)"], capture_output=True, text=True).stdout.rstrip()
        return print(f"flncli {system.VERSION}{at}")
    flags = {"--no-open", "--model", "--agent", "--due", "--assistant"}
    if cmd != "board" and (wrong := [a for a in args if a.startswith("--") and a not in flags]) and cmd != "run":
        sys.exit(f"Unknown option: {wrong[0]}. See flncli --help")
    if cmd == "install":
        return system.install()
    if cmd == "update":
        if subprocess.run(["git", "-C", str(HOME), "pull", "--ff-only"]).returncode:
            sys.exit("Not updated. Nothing was changed")
        system.install()
        return print("The next `flncli` uses the new version")
    try:
        import config
    except LookupError as e:
        if cmd not in ("", "setup", "use") and not cmd.startswith("--") or "damaged" in str(e) and cmd != "use":  # who has a folder must not get a new one
            sys.exit(str(e))
        os.environ["FLNCLI_HOME"] = str(HOME / "flows" / "new")  # an empty setup, only to be able to start
        import config
        if cmd != "use":
            print("Welcome. flncli has no setup yet, so your agent will help you make one.")
            args[:0] = [] if cmd == "setup" else ["setup"]
            cmd = "setup"
    if cmd == "use":
        return config.use(args[1] if len(args) > 1 else ".")
    os.environ["FLNCLI_HOME"] = str(config.ROOT)  # the agent and your scripts use this same setup
    global agents
    import agents
    import board
    import improve
    import loader
    import missed
    import session
    import stats
    import tidy
    if cmd == "check":
        sys.exit(check())
    if cmd == "board":
        sys.argv = ["flncli board", *args[1:]]
        return board.main()
    show, model = not take(args, "--no-open"), take(args, "--model", True)
    chosen = take(args, "--agent", True)
    cfg, flows = config.CFG, config.flows()
    cmd = args[0] if args else flows["work"].get("default", "")
    if cmd == "setup":
        fresh = config.ROOT == HOME / "flows" / "new"
        folder = Path(args[1] if len(args) > 1 else "~/flncli" if fresh else config.ROOT).expanduser().resolve()
        name = agents.pick(chosen or agents.choose())
        config.create(folder)
        config.ROOT, config.STATE = folder, folder / "state"
        os.environ["FLNCLI_HOME"] = str(folder)
        prompt = f"Read {HOME / 'flows' / 'setup.md'} and follow it. My flncli folder is {folder}. The core is {HOME}."
        os.chdir(folder)
        system.become(agents.command(name, "chat", prompt, "", model or "normal"))

    here = lambda n: loader.has(n) and "command" not in loader.modules().get(n, {}).get("hooks", [])  # not the command of a module
    if cmd == "add":
        due, assistant = take(args, "--due", True), take(args, "--assistant")
        print("Added: " + board.add_task(" ".join(args[1:]), due or "", not assistant))
    elif cmd == "missed":
        print(missed.report(board.Github()))
    elif cmd == "tidy" and here("tidy"):
        print(tidy.report())
    elif cmd == "improve" and here("improve"):
        if args[1:2] != ["done"]:
            return print(improve.report())
        try:
            text = Path(args[2]).read_text(encoding="utf-8-sig") if args[2:] else sys.stdin.read()
            improve.done(json.loads(text))
        except (OSError, ValueError) as e:
            sys.exit(f"Error: {e}")
        print("ok")
    elif cmd == "web":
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
        name = agents.pick(chosen)
        os.environ.update(agents.environment(name))
        line, known = agents.command(name, "job", " ".join(rest), DRAFT_ONLY, model or size), "json" in agents.ALL[name]["job"]
        p = subprocess.run(system.program(line), cwd=config.WORK, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if known else None, text=True)
        if known:  # log what it used, then print only the answer
            try:
                d = json.loads(p.stdout)
                stats.usage(name, agents.model(name, model or size), d, "run")
                print(str(d.get("result") or "").strip() or p.stdout)
            except ValueError:
                print(p.stdout)
        sys.exit(p.returncode)
    elif cmd in cfg.get("commands", {}):  # your own scripts
        sys.exit(subprocess.run(system.program([*cfg["commands"][cmd], *args[1:]]), cwd=config.ROOT).returncode)
    elif cmd not in flows and loader.command(cmd, args[1:]):
        pass
    elif not cmd or cmd in flows or cmd in flows["work"].get("modes", []) or re.search(r"[:/#_-]|\s", cmd) and not cmd.startswith("-"):
        name = agents.pick(chosen or agents.choose())
        flow = cmd if cmd in flows else "work"
        if args and args[0] == flow:
            args.pop(0)
        open_page(board, show, "" if flow == "work" else flow)
        ids = new_chat(config.WORK, name)
        sizes = ", ".join(f"{k} = {v}" for k, v in agents.ALL[name]["models"].items()) or "use your own default for all"
        text, more = (HOME / "assistant.md").read_text(), loader.prompt()
        at = text.find("\n## ", text.find("\n## Work") + 1)  # what the modules add is about the work, so it stands at the end of that part
        role = (f"{text[:at].rstrip()}\n{more}\n{text[at:]}" if more else text).replace("{flows}", "\n".join(f"- `{k}`: {f.get('file') or 'the skill ' + f['skill']}" for k, f in flows.items())).replace("{models}", sizes).replace("{helpers}", agents.helper_names(name)).replace("{max_helpers}", str(agents.setting("max_helpers", 4))).replace("{languages}", ", ".join(config.setting("languages"))).replace("{core}", str(HOME)).replace("{home}", str(config.ROOT))
        role += f"\n## What the user taught you\n\n{board.learned()}" if board.learned().strip() else ""
        words = " ".join(args) or (flows[flow].get("default", "") if cmd == flow else cmd)
        if goes_on := "FLNCLI_SINCE" in os.environ:  # a fresh chat after a long one. It starts no sweep by itself
            words = "what is open. `flncli board resume` says it. This chat goes on after a long one, so start no new search"
        prompt = agents.ask(name, flow, words)
        if not goes_on and words in (*(flows[flow].get("modes") or []), flows[flow].get("default")):
            prompt += "\n\n" + board.sweep_note(words)
            board.sweep_starts(words)
        stats.log("chat", agent=name, id=ids[-1] if ids else "", flow=flow)
        if loader.has("improve") and improve.start():
            prompt += "\n\n" + improve.ASK
        if loader.has("tidy") and tidy.start():
            prompt += "\n\n" + tidy.ASK
        full = bool(flows[flow].get("skill")) and "skill" in agents.ALL[name]
        line = agents.command(name, "chat", prompt, role, model or config.setting("assistant_model"), ids, full=full)
        if not config.WORK.is_dir():
            sys.exit(f"{config.WORK} does not exist. Correct work_dir in {config.ROOT / config.NAME}")
        os.chdir(config.WORK)
        if flow == "work" and not full and session.possible(name):
            session.run(line, ids[-1], name, ["--model", model] if model else [])
        os.environ.update(agents.environment(name))
        system.become(line)  # the agent's normal screen, with its normal permission questions
    else:
        sys.exit(f"Unknown: {cmd}\n{__doc__}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # a bug: keep where it happened, so flncli can improve itself
        try:
            import improve
            improve.crash(e)
        except Exception:
            pass
        raise
