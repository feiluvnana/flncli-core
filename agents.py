"""Turns "start a chat", "do one job" and "answer from this text" into the command of the chosen agent.

agents.json holds the commands, so another agent is one more entry there, or in "agents" in the project's flncli.json.
Sizes, not model names, are used everywhere else: small, normal, strong.
"""
import json
import re
import shutil
import subprocess
import sys

import config
import stats
import system

ALL = {**json.loads((config.HOME / "agents.json").read_text()), **config.CFG.get("agents", {})}
SIZES = {"small": "small", "normal": "normal", "strong": "strong", "haiku": "small", "sonnet": "normal", "opus": "strong"}


def pick(name=None):
    name = name or config.setting("agent")
    if name not in ALL:
        sys.exit(f"Unknown agent: {name}. Known: {', '.join(ALL)}")
    if not shutil.which(ALL[name]["chat"][0]):
        sys.exit(f"{ALL[name]['chat'][0]} is not installed")
    return name


def installed():
    return {n: bool(shutil.which(a["chat"][0])) for n, a in ALL.items()}


def choose():
    """Ask which agent to start. Enter takes the default from Settings."""
    have, default = [n for n, ok in installed().items() if ok], config.setting("agent")
    if not have:
        sys.exit(f"No agent is installed. flncli knows: {', '.join(ALL)}")
    if default not in have:
        default = have[0]
    if not sys.stdin.isatty():
        return default
    print("Which agent?")
    for i, n in enumerate(have, 1):
        print(f"  {i}. {n}{'  (default)' if n == default else ''}")
    while True:
        try:
            said = input(f"Number or name [{default}]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            sys.exit("")
        if not said:
            return default
        if said in have:
            return said
        if said.isdigit() and 1 <= int(said) <= len(have):
            return have[int(said) - 1]
        print("Not in the list.")


def model(name, size):
    """A size becomes the agent's model. Any other word is passed on as a model name."""
    return ALL[name]["models"].get(SIZES.get(size, ""), "" if size in SIZES else size)


def allow():
    """What Claude may do without asking: read the two flncli folders and update the local page. Nothing else."""
    folder = lambda p: "//" + re.sub(r"^([A-Za-z]):", lambda m: m[1].lower(), p.as_posix()).lstrip("/")
    return ",".join([f"Read({folder(p)}/**)" for p in (config.ROOT, config.HOME)] + ["Bash(flncli board:*)"])


def command(name, kind, prompt, role="", size="normal", session=()):
    parts = ALL[name][kind]
    if kind != "text" and system.is_script(parts[0]):  # one-line arguments only: leave the instructions in a file
        note = config.STATE / ".prompt.md"
        system.save(note, f"{role}\n\n---\n\n{prompt}")
        prompt, role = f"Read {note} and do what it says.", "Follow the file named in the first message."
    if role and "{role}" not in parts:  # no option for standing instructions: put them first
        prompt = f"{role}\n\n---\n\n{prompt}"
    out, m, known = [], model(name, size), {"{prompt}": prompt, "{role}": role, "{allow}": allow()}
    for p in parts:
        if p == "{session}":
            out += session
        elif p == "{model}":
            if m:
                out.append(m)
            else:  # let the agent use its own default
                out.pop()
        else:
            out.append(known[p] if p in known else p.replace("{home}", config.ROOT.as_posix()).replace("{core}", config.HOME.as_posix()))
    return out


def text(name, prompt, role, why, cwd, timeout=180):
    """Answer from the given text alone, with the small model and no tools. Records the tokens when the agent reports them."""
    line = command(name, "text", prompt, role, "small")
    given = {"stdin": subprocess.DEVNULL}
    if ALL[name].get("stdin"):  # long text goes in through standard input
        given = {"input": line.pop()}
    p = subprocess.run(system.program(line), capture_output=True, text=True, timeout=timeout, cwd=cwd, **given)
    out = p.stdout.strip()
    if p.returncode or not out:
        raise RuntimeError("the model gave no answer")
    if "json" in ALL[name]["text"]:
        d = json.loads(out)
        stats.usage(name, model(name, "small"), d, why)
        out = str(d.get("result", "")).strip()
    return out


def ask(name, flow, words):
    """How to point this agent at a flow: its skill, or a file with the instructions."""
    f = config.flows()[flow]
    if f.get("skill") and "skill" in ALL[name]:
        return ALL[name]["skill"].format(skill=f["skill"], words=words).strip()
    path = f.get("file") or f".claude/skills/{f['skill']}/SKILL.md"
    return f"Read {path} and, when needed, the files it links to. Follow it for: {words or 'what is waiting for me'}"
