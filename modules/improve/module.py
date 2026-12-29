"""`flncli improve [done FILE]`. What it looks for is in improve.py of the core, which also keeps errors when this module is off."""
import json
import sys
from pathlib import Path

import improve


def command(args):
    if args[:1] != ["done"]:
        return print(improve.report())
    try:
        text = Path(args[1]).read_text(encoding="utf-8-sig") if args[1:] else sys.stdin.read()
        improve.done(json.loads(text))
    except (OSError, ValueError) as e:
        sys.exit(f"Error: {e}")
    print("ok")
