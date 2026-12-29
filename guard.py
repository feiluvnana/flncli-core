"""Hooks for the Claude chats that flncli starts. Claude Code runs this file with the event as JSON on standard input.

  guard.py tool STATE      before a command or a connection: does it send something out of this computer without an open Allow?
  guard.py compact STATE   after a summary of the chat: what is open now, in short
  guard.py failed STATE    the chat stopped with an error: write the reason down for the page

The first one is a seat belt, not a sandbox. It reads the names of programs and tools, so a script, an alias or a browser gets past it.
It never says yes: it says nothing, and Claude's normal permission questions go on, or it asks the user in the terminal.
It runs before every command, so it imports as little as possible and never the rest of flncli."""
import fnmatch
import json
import os
import re
import sys

KEYS = (".browser-key", ".grant-key", ".grants")  # who has one of these could act as the user's click
FAILED = ".failed"
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
FIRST = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "time", "command", "builtin", "exec", "nohup", "setsid", "caffeinate", "stdbuf", "env", "nice", "ionice", "sudo", "doas",
         "timeout", "gtimeout", "xargs", "rtk", "npx", "bunx", "function", "watch", "arch", "parallel"}  # words that may stand before the real command
VALUE = {"watch": "n", "parallel": "jN", "env": "uCS", "nice": "n", "sudo": "ugphCDRTrt", "doas": "uC", "timeout": "ks", "gtimeout": "ks", "xargs": "IELnPsdaRSJ", "stdbuf": "ioe", "ionice": "cnp", "exec": "a", "caffeinate": "tw"}  # their short options that take the next word
GIT_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix", "--config-env", "--attr-source"}
GH_READ = {"list", "view", "status", "diff", "checks", "checkout", "download", "clone", "watch", "verify", "verify-asset", "browse", "search", "token", "login", "logout", "refresh", "setup-git", "switch", "get", "set-default", "ports", "logs",
           "ssh", "code", "field-list", "item-list", "repos", "issues", "prs", "commits", "check"}
GH_HERE = {"alias", "auth", "browse", "completion", "config", "extension", "ext", "help", "search", "status", "version", "attestation", "licenses", "co"}  # nothing of these changes GitHub
CURL_VALUE = "AbceEhHKmoPQrtuUwxyYzC"  # short options with a value, apart from those that send
CURL_SEND = {"--data", "--data-raw", "--data-ascii", "--data-binary", "--data-urlencode", "--json", "--form", "--form-string", "--upload-file"}
CURL_LONG = {"--header", "--output", "--user", "--user-agent", "--cookie", "--cookie-jar", "--referer", "--max-time", "--connect-timeout", "--proxy", "--write-out", "--cacert", "--cert", "--key", "--resolve", "--retry", "--retry-delay",
             "--retry-max-time", "--range", "--limit-rate", "--dump-header", "--interface", "--output-dir", "--noproxy", "--proxy-user", "--unix-socket", "--stderr", "--trace", "--trace-ascii", "--ciphers", "--max-redirs", "--create-file-mode"}
LOCAL = re.compile(r"(?i)(?:https?://)?(?:[^/@\s]*@)?(?:localhost|[\w-]+\.localhost|127(?:\.\d{1,3}){3}|0\.0\.0\.0|10\.0\.2\.2|host\.docker\.internal|\[::1\])(?::[\w${}]*)?(?:[/?#].*)?")
PROGRAMS = {  # others that send, and by which words: the first ones that are no options
    "npm": "(un)?publish|deprecate", "pnpm": "publish", "yarn": "(npm )?publish", "bun": "publish", "cargo": "publish|yank", "gem": "push", "poetry": "publish", "uv": "publish", "twine": "upload", "docker": "((image|compose) )?push", "podman": "push",
    "glab": r"(mr|issue|release|repo|ci|variable|label|snippet) (?!list|view|diff|status|checkout|download|clone|get|trace|lint)\w+", "firebase": r"deploy|\S+:(set|delete|deploy|send|disable)", "vercel": "deploy|promote|remove|rollback|$", "netlify": "deploy", "wrangler": "deploy|publish", "fly": "deploy", "flyctl": "deploy", "heroku": r"create|destroy|run|\S+:(set|unset|add|create|destroy|restart|scale|promote|rollback)",
    "kubectl": "apply|create|delete|patch|scale|rollout|replace|edit|exec|set|annotate|label|cordon|drain", "helm": "install|upgrade|uninstall|rollback|push", "terraform": "apply|destroy|import|state (rm|mv|push)", "pulumi": "up|destroy",
    "aws": r"s3 (rm|mv|rb|mb)|s3 (cp|sync) .*\bs3:\S+$|(?!s3 )\S+ (?!get|list|describe|head|wait|help|filter|lookup|search|batch-get|query|scan|login|configure)\S+", "gcloud": r"(\S+ )*(create|delete|deploy|update|submit|set-iam-policy|add-iam-policy-binding)\b", "ssh": r"\S+ \S",
}
MAYBE = re.compile(r"(?s)\bgit\b.*\b(?:push|send-email)\b|\bgh\b.*\b(?:pr|issue|release|api|repo|gist|workflow|run)\b|\bcurl\b|\bwget\b")  # for a command that cannot be read
READS = {"get", "list", "search", "read", "find", "fetch", "query", "count", "show", "describe", "view", "lookup", "download"}
WRITES = {"send", "post", "create", "add", "update", "delete", "merge", "reply", "upload", "edit", "remove", "publish", "push", "close", "reopen", "respond", "schedule", "share", "trash", "submit", "approve", "transition", "invite", "write", "save", "set", "assign", "move", "resolve", "unresolve", "deploy", "apply", "archive", "react", "reset"}
NOUNS = {"comment", "run", "trigger", "request", "fork", "label", "link", "mark", "execute", "rerun", "cancel", "dispatch"}  # often no action, such as in `pull_request_read`. They count only without a word such as `read`
BROWSER = re.compile(r"(?i)browser|chrome|playwright|puppeteer|devtools")  # its tools open and close pages here. What a click sends, no name says
ALWAYS = {"send", "create", "delete", "upload"}  # also after a word such as `get`
WRITERS = {"rm", "mv", "tee", "touch", "chmod", "chown", "truncate", "ln", "unlink", "shred", "install", "dd"}  # change a file without showing it
QUIET = {"ls", "stat", "test", "[", "[[", "echo", "printf", "basename", "dirname", "git", "gh", "cd", "flncli", "find"}  # don't show what is in a file


def _end(s, i, close):
    """Where the bracket that was opened just before `i` closes."""
    depth, quote, texts = 1, "", []
    while i < len(s):
        c = s[i]
        if c == "\\" and quote != "'":
            i += 1
        elif quote == '"' and s.startswith("$(", i):
            i = _end(s, i + 2, ")")
        elif quote:
            quote = "" if c == quote else quote
        elif s.startswith("<<<", i):
            i += 2
        elif m := re.compile(r"<<(-?)[ \t]*(['\"]?)([\w.-]+)\2").match(s, i):
            texts.append((m[3], m[1]))
            i = m.end() - 1
        elif c == "\n" and texts:  # the texts of <<EOF: a bracket or an apostrophe there means nothing
            for mark, tabs in texts:
                while i < len(s):
                    to = (s.find("\n", i + 1) + len(s) + 1) % (len(s) + 1)
                    line, i = s[i + 1:to], to
                    if (line.lstrip("\t") if tabs else line) == mark:
                        break
            texts = []
            continue
        elif c == close and depth == 1:
            return i
        elif c in "'\"":
            quote = c
        elif c == "(" and close == ")":
            depth += 1
        elif c == close:
            depth -= 1
        i += 1
    raise ValueError("a bracket is not closed")


WINDOWS = os.name == "nt"


def commands(s, deep=0):
    """The simple commands of a shell text: [(words, files it writes, text it gets on standard input)], also those inside $( ), ` ` and ( )."""
    if deep > 8:
        raise ValueError("too deep")
    out, words, word, writes, target, i, waiting, fed = [], [], None, [], "", 0, [], [""]
    inner = lambda text: out.extend(commands(text, deep + 1))

    def close():  # a word ends
        nonlocal word, target
        if word is not None:
            if target == ">":
                writes.append(word)
            elif target == "<<<":
                fed[0] += word
            elif target.startswith("<<"):
                waiting.append((word, target == "<<-", fed))
            elif not target or words:  # also a file that it reads
                words.append(word)
            word, target = None, ""

    def end():  # a command ends
        nonlocal words, writes, fed, target
        close()
        if words or writes:
            out.append((words, writes, fed))
        words, writes, fed, target = [], [], [""], ""

    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            word = word if s[i + 1] == "\n" else (word or "") + s[i + 1]
            i += 2
        elif c == "'" or s.startswith("$'", i):
            at = i + 1 + (c == "$")
            to = _end(s, at, "'") if c == "$" else s.index("'", at)
            word, i = (word or "") + s[at:to], to + 1
        elif c == '"':
            word, i = word or "", i + 1
            while s[i:i + 1] != '"':
                if i >= len(s):
                    raise ValueError("a quote is not closed")
                if s[i] == "\\":
                    word, i = word + s[i + 1:i + 2], i + 2
                elif s.startswith("$(", i) or s[i] == "`":
                    at = i + (2 if s[i] == "$" else 1)
                    to = _end(s, at, ")" if s[i] == "$" else "`")
                    inner(s[at:to])
                    word, i = word + "$()", to + 1
                else:
                    word, i = word + s[i], i + 1
            i += 1
        elif s.startswith(("$(", "<(", ">("), i) or c == "`":
            at = i + (1 if c == "`" else 2)
            to = _end(s, at, "`" if c == "`" else ")")
            inner(s[at:to])
            word, i = (word or "") + "$()", to + 1
        elif c == "#" and word is None:
            i = (s.find("\n", i) + len(s) + 1) % (len(s) + 1)  # to the end of the line, or of the text
        elif c == "\n":
            end()
            i += 1
            for mark, tabs, box in waiting:  # the texts of <<EOF stand here. They are no commands
                while i < len(s):
                    line, i = s[i:(s.find("\n", i) + len(s) + 1) % (len(s) + 1)], (s.find("\n", i) + len(s) + 1) % (len(s) + 1) + 1
                    if (line.lstrip("\t") if tabs else line) == mark:
                        break
                    box[0] += line + "\n"
            waiting = []
        elif c in " \t\r":
            close()
            i += 1
        elif c in ";|()" or c == "&" and s[i + 1:i + 2] != ">" and not (target == ">" and word is None):
            end()
            i += 1
        elif c in "<>" or c == "&" and s[i + 1:i + 2] == ">":
            if word is not None and word.isdigit():
                word = None  # the 2 of 2>
            close()
            sign = re.match(r"&?>>?\|?|<<<|<<-|<<|<>?", s[i:])[0]
            target, i = sign if sign.startswith("<<") else ">" if ">" in sign else "<", i + len(sign)
        else:
            word, i = (word or "") + c, i + 1
    end()
    return [(w, o, f if isinstance(f, str) else f[0]) for w, o, f in out]


def _name(word):
    return re.sub(r"\.(exe|cmd|bat)$", "", word.replace("\\", "/").rpartition("/")[2].lower())


def _bare(words):
    """The command without what stands in front of it: A=b, env, sudo, timeout 5, do."""
    words = list(words)
    while words:
        name = _name(words[0])
        if re.match(r"[A-Za-z_]\w*\+?=", words[0]):
            words.pop(0)
        elif name in FIRST:
            words.pop(0)
            if name == "function" or name == "rtk" and words[:1] == ["proxy"]:
                words[:1] = []
            while words and words[0].startswith("-") and len(words[0]) > 1:
                option = words.pop(0)
                if option == "--":
                    break
                if name == "env" and option in ("-S", "--split-string") and words:
                    words[:1] = words[0].split()
                    break
                if words and not option.startswith("--") and option[-1] in VALUE.get(name, "") or name == "xargs" and option in ("--max-args", "--max-procs", "--replace"):
                    words.pop(0)
            if name in ("timeout", "gtimeout") and words:
                words.pop(0)  # how long
        else:
            break
    return words


def _git(words):
    i = 1
    while i < len(words) and words[i].startswith("-"):
        if words[i] == "-c" and re.match(r"(?i)alias\.", words[i + 1] if i + 1 < len(words) else ""):
            return "git with an alias made up on the spot"
        i += 2 if words[i] in GIT_VALUE else 1
    rest = words[i:]
    if rest[:1] == ["push"]:
        return "" if {"--dry-run", "-n"} & {*rest} else "git push"
    if rest[:1] == ["send-email"] or rest[:2] in (["lfs", "push"], ["subtree", "push"], ["svn", "dcommit"], ["p4", "submit"]):
        return "git " + " ".join(rest[:2] if rest[0] != "send-email" else rest[:1])
    return ""


def _query(value, cwd):
    """Does a GraphQL query change something? One that cannot be read counts as a change."""
    if value.startswith("@"):
        try:
            with open(os.path.join(cwd or ".", os.path.expanduser(value[1:])), encoding="utf-8") as f:
                value = f.read(200_000)
        except (OSError, ValueError):
            return True
    return "$()" in value or bool(re.search(r"\bmutation\b", value))


def _gh(words, cwd):
    rest, i = [], 1
    while i < len(words):
        if words[i] in ("-R", "--repo") and len(rest) < 2:
            i += 2
        elif words[i].startswith("-") and len(rest) < 2 and rest[:1] != ["api"]:
            i += 1
        else:
            rest.append(words[i])
            i += 1
    if not rest or rest[0] in GH_HERE or {"--help", "--dry-run"} & {*words} or rest[:2] == ["issue", "develop"] and {"--list", "-l"} & {*rest}:
        return ""
    if rest[0] != "api":
        return "gh " + " ".join(rest[:2]) if len(rest) > 1 and rest[1] not in GH_READ and not re.search(r"-(list|view)$", rest[1]) else ""
    method, fields, i = "", [], 1
    while i < len(rest):
        w, value = rest[i], rest[i + 1] if i + 1 < len(rest) else ""
        if w in ("-X", "--method"):
            method, i = value, i + 1
        elif m := re.fullmatch(r"(?:-X|--method=)(.+)", w):
            method = m[1]
        elif w in ("-f", "-F", "--field", "--raw-field", "--input"):
            fields.append("@" + value if w == "--input" else value)
            i += 1
        elif m := re.fullmatch(r"(?:-[fF]|--(?:raw-)?field=)(.+)", w):
            fields.append(m[1])
        elif w.startswith("--input="):
            fields.append("@" + w[8:])
        i += 1
    if "graphql" in rest[1:]:  # always a POST, also to read
        return "gh api graphql with a change" if any(_query(f if f.startswith("@") else f.partition("=")[2], cwd) for f in fields if f.startswith(("query=", "@"))) else ""
    return f"gh api ({(method or 'POST').upper()})" if (method or ("POST" if fields else "GET")).upper() not in ("GET", "HEAD") else ""


def _curl(words):
    sends, get, urls, i = False, False, [], 1
    while i < len(words):
        w, i = words[i], i + 1
        if w.startswith("--"):
            name, _, value = w.partition("=")
            if name in CURL_SEND or name in ("--request", "--url", "--config") or name in CURL_LONG:
                if "=" not in w:
                    value, i = words[i] if i < len(words) else "", i + 1
            sends |= name in CURL_SEND or name == "--config" or name == "--request" and value.upper() not in ("GET", "HEAD", "OPTIONS")
            get |= name in ("--get", "--head")
            urls += [value] if name == "--url" else []
        elif w.startswith("-") and len(w) > 1:
            for at, x in enumerate(w[1:], 2):  # several short options can stand together, the last one with its value
                get |= x in "GI"
                if x in "dFTXK" or x in CURL_VALUE:
                    value = w[at:]
                    if not value:
                        value, i = words[i] if i < len(words) else "", i + 1
                    sends |= x in "dFTK" or x == "X" and value.upper() not in ("GET", "HEAD", "OPTIONS")
                    break
        else:
            urls.append(w)
    return "curl that sends data" if sends and not get and not (urls and all(LOCAL.fullmatch(u) for u in urls)) else ""


def _wget(words):
    sends = any(re.match(r"--(post-data|post-file|body-data|body-file)\b", w) or re.fullmatch(r"(?i)--method=(?!get$|head$).+", w) for w in words) or "--method" in words
    urls = [w for w in words[1:] if "://" in w or not w.startswith("-") and re.match(r"[\w.-]+(:\d+)?(/|$)", w)]
    return "wget that sends data" if sends and not (urls and all(LOCAL.fullmatch(u) for u in urls)) else ""


def _web(words):
    """The commands of PowerShell."""
    text = " ".join(words)
    sends = re.search(r"(?i)-(?:method|m)[ :]+['\"]?(?!get|head)\w+|-(?:body|infile|form)\b", text)
    urls = [w for w in words if "://" in w]
    return "a web request that sends data" if sends and not (urls and all(LOCAL.fullmatch(u) for u in urls)) else ""


def _copy(words):
    """scp and rsync, when the last place is on another computer."""
    to = [w for w in words[1:] if not w.startswith("-")][-1:]
    return f"{_name(words[0])} to another computer" if to and re.match(r"[\w.@-]{2,}:|rsync://|scp://", to[0]) and "--dry-run" not in words else ""


def _other(name, words):
    if {"--dry-run", "--help", "--version", "-h", "-V"} & {*words}:
        return ""
    rest = [w for w in words[1:] if not w.startswith("-")]
    starts = [rest, rest[1:]] if len(words) > 2 and words[1].startswith("-") and "=" not in words[1] else [rest]  # the first option may have a value
    fits = PROGRAMS[name] if name == "ssh" else rf"(?:{PROGRAMS[name]})(?![\w-])"
    return next((f"{name} {' '.join(x)[:40]}".strip() for x in starts if re.match(fits, " ".join(x))), "")


def outgoing(text, cwd="", deep=0):
    """What of this shell text leaves the computer, in a few words, or ""."""
    if deep > 5:
        raise ValueError("too deep")
    said, known = [], {}
    fill = lambda w: re.sub(r"\$(?:\{(\w+)\}|(\w+))", lambda m: known.get(m[1] or m[2]) or m[0], w) if known else w
    for words, _, fed in commands(text):
        before, said = said, []
        words = [*(fill(words[0]).split() or [""] if words and words[0].startswith("$") else map(fill, words[:1])), *map(fill, words[1:])]
        sets = [re.fullmatch(r"(?s)([A-Za-z_]\w*)=(.*)", w) for w in (words[1:] if words[:1] in (["export"], ["local"], ["declare"], ["readonly"]) else words)]
        for m in sets if all(sets) else ():  # not `A=x program`: that is for the program alone
            known[m[1]] = m[2] if known.get(m[1], m[2]) == m[2] and not m[2].startswith("-") else ""  # set twice, or an option that may be set only sometimes: then nobody knows
        if words[:1] in (["for"], ["read"]):
            known.update(dict.fromkeys(words[1:2] if words[0] == "for" else words[1:], ""))
        words = _bare(words)
        if not words:
            continue
        name = _name(words[0])
        found = ""
        if name == "git":
            found = _git(words)
        elif name == "gh":
            found = _gh(words, cwd)
        elif name == "curl":
            found = _curl(words)
        elif name == "wget":
            found = _wget(words)
        elif name in ("invoke-restmethod", "invoke-webrequest", "irm", "iwr"):
            found = _web(words)
        elif name == "eval":
            found = outgoing(" ".join(words[1:]), cwd, deep + 1)
        elif name in SHELLS:
            at = next((i for i, w in enumerate(words[1:], 1) if re.fullmatch(r"-\w*c\w*", w)), 0)
            if at:
                found = outgoing(next((w for w in words[at + 1:] if not w.startswith("-")), ""), cwd, deep + 1)
            elif not [w for w in words[1:] if not w.startswith("-")]:  # it reads its commands from what stands before, such as echo … | sh
                found = outgoing(fed or " ".join(before), cwd, deep + 1)
        elif name in ("echo", "printf"):
            said = words[1:]
        elif name == "cat" and fed:
            said = [fed]
        elif name in ("scp", "rsync"):
            found = _copy(words)
        elif name in PROGRAMS:
            found = _other(name, words) or _again(words[words.index("--") + 1:] if "--" in words else [], cwd, deep)
        elif name == "find":
            for i, w in enumerate(words):
                if w in ("-exec", "-execdir", "-ok") and not found:
                    rest = words[i + 1:]
                    found = _again(rest[:next((n for n, x in enumerate(rest) if x in (";", "+")), len(rest))], cwd, deep)
        elif "--" in words:  # another program that starts one
            found = _again(words[words.index("--") + 1:], cwd, deep)
        if found:
            return found
    return ""


def _again(words, cwd, deep):
    return outgoing(" ".join("'" + w.replace("'", "'\\''") + "'" for w in words), cwd, deep + 1) if words else ""


def tool(name):
    """The writing word in the name of a connection's tool, or ""."""
    words = [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", name.rpartition("__")[2])]
    if BROWSER.search(name):
        return next((w for w in words if w in ("upload", "send", "submit")), "")
    first = next((w for w in words if w in READS or w in WRITES), "")
    return first if first in WRITES else next((w for w in words if w in (ALWAYS if first else NOUNS)), "")


def _secret(path, state, cwd):
    """Is this path one of flncli's keys? A pattern that fits one counts too."""
    folder, _, base = os.path.expanduser(path).replace("\\", "/").rpartition("/")
    fits = base in KEYS or base.startswith(".") and re.search(r"[*?\[]", base) and any(fnmatch.fnmatch(k, base) for k in KEYS)
    return bool(fits) and ("$" in folder or os.path.realpath(os.path.join(cwd or ".", folder)) == os.path.realpath(state))


def keys(text, state, cwd):
    """"show" when a command would print one of flncli's keys, "write" when it would change one, else ""."""
    if not re.search(r"browser-|grant|(?:^|[\s/'\"=])\.[\w-]*[*?\[]", text):
        return ""
    worst = ""
    for words, writes, fed in commands(text):
        if any(_secret(w, state, cwd) for w in writes):
            worst = worst or "write"
        words = _bare(words)
        name = _name(words[0]) if words else ""
        if name == "cd" and len(words) > 1:
            cwd = os.path.join(cwd or ".", os.path.expanduser(words[1]))
        if name in SHELLS and (inner := keys("\n".join([*(w for w in words[1:] if " " in w), fed]), state, cwd)):
            worst = "show" if "show" in (inner, worst) else "write"
        args = [w.partition("=")[2] if re.match(r"--?\w[\w-]*=|if=|of=", w) else w for w in words[1:]]
        if name in ("grep", "egrep", "fgrep", "rg", "sed", "awk"):
            args = args[next((i for i, w in enumerate(args) if not w.startswith("-")), -1) + 1:]  # its first word is what to look for
        code = " ".join(w for w in (*words, fed) if re.search(r"[\s(]", w)) if re.match(r"python|node|perl|ruby|php|osascript", name) else ""
        if any(_secret(w.lstrip("@"), state, cwd) for w in args) or any(k in code for k in KEYS):
            if name in WRITERS or name == "sed" and any(re.match(r"-\w*i", w) for w in words):
                worst = worst or "write"
            elif name not in QUIET:
                worst = "show"
    return worst


def held(state):
    """Does the page hold a yes that is not used yet? The same question as `flncli board restart` asks it."""
    import socket
    try:
        with open(os.path.join(state, ".board.pid"), encoding="utf-8") as f:
            port, key = f.read().split()
        with socket.create_connection(("127.0.0.1", int(port)), 1) as s:
            s.sendall(f"GET /held?{key} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
            data = b""
            while part := s.recv(65536):
                data += part
        head, _, body = data.partition(b"\r\n\r\n")
        return b" 200 " in head.split(b"\r\n")[0] and bool(json.loads(body))
    except (OSError, ValueError):
        return False


def decide(d, state):
    """(decision, reason) for one call, or None."""
    name, given, cwd = str(d.get("tool_name") or ""), d.get("tool_input") or {}, str(d.get("cwd") or "")
    path = str(given.get("file_path") or given.get("notebook_path") or given.get("path") or "")
    if name in ("Read", "Grep") and path and _secret(path, state, cwd):
        return "deny", "This file is a key of flncli. Nobody but the page needs it."
    if name in ("Write", "Edit", "NotebookEdit"):
        return ("ask", "This changes a key of flncli, which decides who can say yes for you. Normal work never does this.") if path and _secret(path, state, cwd) else None
    if name.startswith("mcp__"):
        word = tool(name)
        what = f"{name} ({word})" if word else ""
    elif name in ("Bash", "PowerShell", "Monitor"):
        text = str(given.get("command") or "")
        if name == "PowerShell":  # there a backslash is a part of the path, not a sign for the next letter
            text = text.replace("\\", "/")
        elif WINDOWS and re.search(r"\b[A-Za-z]:\\[\w.]", text):  # C:\Users in Bash. One at the end of a line or before a quote is still a sign
            text = re.sub(r"\\(?=[\w.])", "/", text)
        try:
            if (how := keys(text, state, cwd)) == "show":
                return "deny", "This prints a key of flncli. Nobody but the page needs it."
            if how:
                return "ask", "This changes a key of flncli, which decides who can say yes for you. Normal work never does this."
            what = outgoing(text, cwd)
        except Exception:  # not readable. Only what may go out is worth a question
            what = "a command that may send something" if MAYBE.search(text) else ""
    else:
        return None
    if not what or held(state):
        return None
    return ("ask", f"flncli: this may leave your computer, and nothing on your page allows it: {what}. Say yes only if you want exactly this now. "
                   "Assistant: when the user says no, do not try another way. Put the action in `send` with `flncli board put KEY`, give the item to the user (`turn`: `you`) and wait for Allow on the page")


def main(kind, state):
    text = sys.stdin.read()
    if kind == "tool":
        try:
            got = decide(json.loads(text), state)
        except Exception:
            got = ("ask", "flncli could not check this command, and it may send something out.") if MAYBE.search(text) or re.search(r'"tool_name":\s*"mcp__', text) else None
        if got:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": got[0], "permissionDecisionReason": got[1]}}))
        return
    d = json.loads(text)
    if d.get("agent_id"):  # of a helper, not of the chat
        return
    if kind == "failed":
        import datetime
        path = os.path.join(state, FAILED)
        with open(path + ".part", "w", encoding="utf-8") as f:
            json.dump({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "error": str(d.get("error") or "unknown")[:60], "text": str(d.get("last_assistant_message") or "")[:300]}, f)
        os.replace(path + ".part", path)
    elif kind == "compact":
        here = os.path.dirname(os.path.abspath(__file__))
        import subprocess
        sys.exit(subprocess.call([sys.executable, "-X", "utf8", os.path.join(here, "flncli.py"), "board", "resume", "--short"]))


if __name__ == "__main__":
    main(*sys.argv[1:3])
