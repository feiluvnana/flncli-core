"""Everything that differs between macOS, Windows and Linux, in one place."""
import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

VERSION = "1.0.2"
CHAT = "FLNCLI_CHAT"
WINDOWS, MAC = os.name == "nt", sys.platform == "darwin"
HOME = Path(__file__).resolve().parent
PYTHON = [sys.executable, "-X", "utf8"]  # Windows would otherwise read and write files in an old encoding
PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>CFBundleIdentifier</key><string>local.flncli.menu</string><key>CFBundleName</key><string>flncli</string>
<key>CFBundleExecutable</key><string>flncli-menu</string><key>CFBundlePackageType</key><string>APPL</string><key>LSUIElement</key><true/></dict></plist>
"""


def utf8():
    """Start again in UTF-8 mode on Windows."""
    if WINDOWS and not sys.flags.utf8_mode:
        sys.exit(subprocess.call([*PYTHON, *sys.argv]))


WAIT = 60  # seconds for a lock. Nobody needs one for long, so then its holder hangs, and whoever waits must say so instead of hanging too


@contextlib.contextmanager
def lock(path, seconds=None):
    """One at a time, also between programs. It ends with its process."""
    with open(path, "a+") as f:
        end = time.monotonic() + (WAIT if seconds is None else seconds)
        while not _take(f):
            if time.monotonic() > end:
                raise TimeoutError(f"another flncli command holds {path} and does not end. Look for one that hangs, then try again")
            time.sleep(0.01)
        try:
            yield
        finally:
            if WINDOWS:
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def _take(f):
    try:
        if WINDOWS:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    except OSError:
        if not WINDOWS:  # there every refusal means that somebody else has it
            raise
        return False
    return True


def save(path, text):
    """Replace a file in one step, so nobody ever reads half of it. It is on the disk before it gets its name, so a power cut leaves the old file or the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.part")
    try:
        with open(tmp, "wb" if isinstance(text, bytes) else "w") as f:  # bytes: exactly these, also the line ends on Windows
            f.write(text)
            f.flush()
            _sync(f.fileno())
        for left in range(20, -1, -1):
            try:
                tmp.replace(path)
                break
            except PermissionError:  # Windows, while someone reads the old file
                if not left:
                    raise
                time.sleep(0.02)
    except OSError:  # such as a full disk: the half file would only take more room
        tmp.unlink(missing_ok=True)
        raise
    if not WINDOWS:  # the new name is kept by the folder
        with contextlib.suppress(OSError):  # some network folders cannot do it
            at = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(at)
            finally:
                os.close(at)


def _sync(fd):
    """The Mac may write in another order than asked unless it gets a barrier (F_BARRIERFSYNC). A full flush would take five times as long."""
    if MAC:
        import fcntl
        with contextlib.suppress(OSError):
            return fcntl.fcntl(fd, 85)
    os.fsync(fd)


def append(path, text):
    """Add whole lines. A last line that was cut off when the computer stopped gets its end first, so it never swallows the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "ab+") as f:
        if f.seek(0, os.SEEK_END):
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                text = "\n" + text
        f.write(text.encode())


def lines(path):
    """The lines of a file that `append` writes, [] when it is not there. Only a real line end ends one: a text can hold other signs that `splitlines` takes for one."""
    try:
        return [x for x in path.read_text(encoding="utf-8", errors="replace").split("\n") if x.strip()]
    except OSError:
        return []


def stored(path):
    """A small file of flncli's own as a dict. Missing or damaged it is {}: what it knew can be found out again, and nothing stops because of it."""
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def alive(pid):
    """Does this process run? None of ours is asked anything, and nothing is sent to it."""
    if WINDOWS:  # os.kill would end it there
        import ctypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x100000, False, pid)
        if not h:
            return k.GetLastError() == 5  # it is there and belongs to somebody else
        try:
            return k.WaitForSingleObject(ctypes.c_void_p(h), 0) == 258
        finally:
            k.CloseHandle(ctypes.c_void_p(h))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (OSError, OverflowError):
        pass
    return True


def background(args, log, **more):
    apart = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if WINDOWS else {"start_new_session": True}
    return subprocess.Popen(args, **{"stdout": log, "stderr": log, "stdin": subprocess.DEVNULL, **apart, **more})


def program(args):
    """The full path of a command: Windows needs it for .cmd files."""
    return [shutil.which(args[0]) or args[0], *args[1:]]


def is_script(name):
    """A .cmd file loses everything after the first line of an argument."""
    return WINDOWS and (shutil.which(name) or "").lower().endswith((".cmd", ".bat"))


def become(args):
    """Hand the terminal over to another program. What the chat runs later knows its process by CHAT, so the page sees when the terminal was closed."""
    args = program(args)
    os.environ[CHAT] = str(os.getpid())  # on Windows this process stays until the chat ends
    if WINDOWS:
        sys.exit(subprocess.call(args))
    os.execvp(args[0], args)


def browser(url):
    """On a Mac the address goes in as text, because everybody on the computer can see the arguments of a program."""
    if MAC:
        ok = not subprocess.run(["osascript", "-"], input='open location "{}"'.format(url.replace("\\", "%5C").replace('"', "%22")), capture_output=True, text=True).returncode
    else:
        ok = webbrowser.open(url)
    if not ok:
        print("The browser did not open. Use the flncli icon, or run: flncli web --no-open")


def reveal(path):
    """Show a file in its folder. It is never opened, so nothing can run."""
    if not path.exists():
        raise ValueError(f"{path} is not there any more")
    if WINDOWS:
        subprocess.Popen(["explorer", f"/select,{path}"])
    else:
        subprocess.run(["open", "-R", str(path)] if MAC else ["xdg-open", str(path.parent)], check=False)


def launcher(folder):
    """A file to double-click: it opens a terminal window with the page and the assistant, so nobody has to type a command."""
    py, prog = sys.executable, HOME / "flncli.py"
    if WINDOWS:
        path, text = folder / "Start flncli.cmd", f'@set "FLNCLI_HOME={folder}"\r\n@"{py}" -X utf8 "{prog}"\r\n@if errorlevel 1 pause\r\n'
    else:
        path = folder / ("Start flncli.command" if MAC else "start-flncli.sh")
        text = f"#!/bin/sh\nFLNCLI_HOME={shlex.quote(str(folder))} exec {shlex.quote(py)} {shlex.quote(str(prog))}\n"
    if not path.exists() or path.read_bytes() != text.encode():
        path.write_bytes(text.encode())
        path.chmod(0o755)
    return path


def terminal(path):
    """Run the launcher in a new terminal window. Other systems than Mac and Windows have no common way, so the known terminals are tried."""
    if MAC:
        subprocess.run(["open", str(path)], check=True)
    elif WINDOWS:
        os.startfile(path)
    else:
        for t in (["x-terminal-emulator", "-e"], ["gnome-terminal", "--"], ["konsole", "-e"], ["xterm", "-e"]):
            if shutil.which(t[0]):
                background([*t, str(path)], subprocess.DEVNULL)
                return
        raise ValueError(f"no terminal program found. Run {path}")


def install():
    if WINDOWS:
        link = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WindowsApps" / "flncli.cmd"  # on PATH by default
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.exists() and "flncli.py" not in link.read_text():
            sys.exit(f"{link} already exists and is not mine, so I left it")
        link.write_text(f'@"{sys.executable}" -X utf8 "{HOME / "flncli.py"}" %*\n')
    else:
        link = Path.home() / ".local" / "bin" / "flncli"
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.exists() and not link.is_symlink():
            sys.exit(f"{link} already exists and is not mine, so I left it")
        link.unlink(missing_ok=True)
        link.symlink_to(HOME / "flncli.py")
    icon(None)
    print(f"Installed: {link}")
    if str(link.parent).lower() not in os.environ.get("PATH", "").lower().split(os.pathsep):
        print("One more step, because this folder is not on your PATH yet. Paste this line, then open a new terminal:")
        rc = {"zsh": "~/.zshrc", "bash": "~/.bashrc"}.get(Path(os.environ.get("SHELL", "")).name, "~/.profile")
        print(f"  setx PATH \"%PATH%;{link.parent}\"" if WINDOWS else f"  echo 'export PATH=\"{link.parent}:$PATH\"' >> {rc}")


def icon(state, stop=False):
    """The menu bar (Mac) or tray (Windows) icon. Linux has the page only."""
    if WINDOWS:
        if state and stop:
            save(state / ".menu-quit", "")
        elif state:
            (state / ".menu-quit").unlink(missing_ok=True)
            background(["powershell", "-NoProfile", "-STA", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass",
                        "-File", str(HOME / "tray.ps1"), str(state)], subprocess.DEVNULL)
        return
    if not MAC:
        return
    app = HOME / "build" / "flncli.app"
    exe, src = app / "Contents" / "MacOS" / "flncli-menu", HOME / "menubar.swift"
    if stop:
        subprocess.run(["pkill", "-f", str(exe)], check=False)
        return
    if not exe.exists() or exe.stat().st_mtime < src.stat().st_mtime:
        exe.parent.mkdir(parents=True, exist_ok=True)
        (app / "Contents" / "Info.plist").write_text(PLIST)
        p = subprocess.run(["swiftc", "-O", str(src), "-o", str(exe)], capture_output=True, text=True)
        if p.returncode == 0:
            p = subprocess.run(["codesign", "--force", "-s", "-", str(app)], capture_output=True, text=True)
        if p.returncode:
            print(f"The menu bar icon could not be built. Everything else works.\n{p.stderr.strip()[-300:]}")
            return
        subprocess.run(["pkill", "-f", re.escape(str(exe))], check=False)  # the old version may still run
        time.sleep(0.3)
    seen = lambda what: not subprocess.run(["pgrep", "-f", what], capture_output=True).returncode
    if state and "FLNCLI_HOME" not in os.environ and seen(re.escape(str(exe))) and not seen(re.escape(f"{exe} {state / '.menu-state'}")):
        subprocess.run(["pkill", "-f", re.escape(str(exe))], check=False)  # it shows the setup used before `flncli use`
        for _ in range(20):
            if not seen(re.escape(str(exe))):
                break
            time.sleep(0.1)
    if state and not seen(re.escape(str(exe))):
        subprocess.run(["open", "-g", str(app), "--args", str(state / ".menu-state")], check=False)
