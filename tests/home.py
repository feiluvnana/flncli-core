"""One made-up setup for all test files, so they also run together in one process. Never the real one of the user."""
import json
import os
import sys
import tempfile
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
ROOT = Path(tempfile.mkdtemp()).resolve()
(ROOT / "src.py").write_text('''
def tickets():
    """My tickets."""
    return {"issue:T-1": {"kind": "issue", "from": "Tracker", "ref": "T-1", "title": "First", "url": "https://example.com/1", "sig": "a"}}
def read(url):
    return "text of " + url
SOURCES = {"tickets": tickets}
''')
(ROOT / "flncli.json").write_text(json.dumps({
    "state_dir": "state", "lessons": "lessons.md", "text_rules": {"note": {"start": "Hi", "lines": 2, "never": ["maybe"]}}, "sources": "src.py", "flows": {"study": {"name": "Study", "file": "study.md"}},
    "agents": {"fake": {"chat": [sys.executable, "{session}", "{prompt}"], "new": [], "resume": ["--again"], "job": [sys.executable, "-c", "print('did it')"],
                        "text": [sys.executable, "-c", "import sys;print(sys.argv[1].upper())", "{prompt}"], "models": {}}},
    "work_dir": "work", "settings": {"agent": "fake", "github_on": False}}))
(ROOT / "work").mkdir()
(ROOT / "lessons.md").write_text("# L\n## Names\nwhen: **/báo*\nCheck names\n\n## Money\nwhen: **/pay/**, price\nCheck money\n", encoding="utf-8")
(ROOT / "study.md").write_text("# Study\n\nLearn one thing a day.\n")
os.environ["FLNCLI_HOME"] = str(ROOT)
sys.path.insert(0, str(CORE))
