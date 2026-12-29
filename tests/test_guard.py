"""The hook that stops what would leave the computer without a yes. Standard library only, no agent needed."""
import json
import subprocess
import sys
import tempfile
import threading
import http.server
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from home import CORE  # noqa: E402
import guard  # noqa: E402

OUT = ["git push", "git push origin main --force", "git -C /tmp/x push", "git -c user.name=a --no-pager push", "command git push", "/usr/bin/git push", "GIT_SSH=x git push", "env A=b git push", "sudo -u ann git push",
       "cd /x && git push", "git add . ; git push", "make || git push", "true | git push", "git status\ngit push", "(git push)", "{ git push; }", "if git diff; then git push; fi", "for i in 1 2; do git push; done", "! git push",
       "bash -c 'git push'", 'sh -lc "cd x && git push"', "bash -c \"bash -c 'git push'\"", "echo $(git push)", 'echo "a $(git push) b"', "echo `git push`", "eval 'git push'", "echo git push | sh", "bash <<'EOF'\ngit push\nEOF",
       "timeout 60 git push", "nohup git push &", "xargs -n 1 git push < list", "find . -name x -exec git push {} \\;", "vault run -- git push", "gi\\t push", "'git' \"push\"", "git \\\n  push", "git -c alias.x=push x", "git lfs push origin",
       "git commit -m \"it's (done\" && git push", "true # don't\ngit push", "cat <<EOF > a\nx\nEOF\ngit push", "x=$(cat a) git push",
       "gh pr create --fill", "gh pr merge 3", "gh pr comment 3 -b hi", "gh pr review 3 --approve", "gh pr edit 3", "gh pr close 3", "gh pr reopen 3", "gh pr ready 3", "gh -R a/b issue create", "gh issue comment 1", "gh issue edit 1", "gh issue close 1",
       "gh release create v1", "gh release upload v1 a.zip", "gh workflow run x", "gh repo delete a/b",
       "gh api repos/a/b/issues -f title=x", "gh api -X PATCH repos/a/b", "gh api --method=DELETE repos/a/b", "gh api repos/a/b/issues --input a.json", "gh api graphql -f query='mutation { x }'", "gh api graphql -F query=@/not/there",
       "curl -d a=b https://example.com", "curl -sXPOST https://example.com", "curl -X DELETE https://example.com/1", "curl --json '{}' https://example.com", "curl -T a.zip https://example.com", "curl -F f=@a example.com", "curl -d x $URL",
       "curl -d x http://localhost --next https://example.com", "curl -d x http://localhost.example.com", "curl -d x http://localhost@example.com", "curl --upload-file a https://example.com", "wget --post-data=a https://example.com", "wget --method=PUT https://example.com",
       "Invoke-RestMethod -Method Post https://example.com",
       "G=\"git push\"; $G", "G=gh; $G pr close 1", "watch -n 5 git push", "npm exec -- gh pr close 1", "npm publish", "pnpm --filter a publish", "yarn npm publish", "cargo publish", "twine upload dist/*", "docker push a/b", "glab mr create", "scp a.txt ann@host:/tmp/", "rsync -a dist/ host:/srv", "ssh host 'rm a'", "aws s3 cp a s3://b/a", "aws lambda invoke --function-name a out",
       "firebase deploy", "kubectl -n a apply -f b", "terraform apply", "rtk proxy git push", "npx --yes gh pr comment 1 -b x", "function f { git push; }; f", "cat <<'EOF' | bash\ngit push\nEOF", "cmd=\"git push\"; eval \"$cmd\"", "BASE=https://example.com; curl -X POST \"$BASE/x\"",
       "BASE=http://localhost; BASE=https://example.com; curl -d x $BASE", "BASE=https://example.com; [ $D ] && BASE=http://localhost; curl -d x $BASE", "[ $D ] && F=--dry-run; git push $F", "A=--dry-run git status; git push $A",
       "for F in --dry-run --force; do git push $F; done", "curl https://example.com \\\n -d 'Plan B:\\nDone'", "git -C /x \\\n push origin main # from C:\\work", "echo \"$(cat <<'EOF'\nit's (here\nEOF\n)\" && git push"]
HERE = ["git status", "git log --grep push", "git stash push", "git commit -m 'git push later'", "git checkout push", "git push --dry-run", "git fetch", "git log | grep push", "echo 'git push'", "echo git push", "grep -rn 'gh pr create' docs",
        "cat <<'EOF' > notes.md\nrun git push\nand gh pr create\nEOF", "git log -- push", "rg 'curl -d' .", "# git push", "ls # git push", "python3 -c 'print(\"git push\")'",
        "gh pr view 3 --comments", "gh pr list", "gh pr diff 3", "gh pr checks 3 --watch", "gh pr checkout 3", "gh issue view 1", "gh issue list --search 'create'", "gh release list", "gh run view 5 --log", "gh auth status", "gh search prs x", "gh pr create --help",
        "gh api user", "gh api repos/a/b/pulls --paginate", "gh api -X GET search/issues -f q=x", "gh api graphql -f query='query { viewer { login } }' -F n=5", "gh repo view a/b", "gh repo clone a/b", "gh project item-list 1",
        "curl https://example.com", "curl -sSL -o a https://example.com", "curl -G -d q=x https://example.com", "curl -H 'X: POST' https://example.com", "curl -d x http://127.0.0.1:8000/a", "curl -XPOST localhost:3000/x?a=b", "curl -s -d x http://localhost:$PORT/", "curl -d x 'http://[::1]:80/'",
        "wget https://example.com/a.zip", "wget --post-data=a http://localhost:1/", "flncli board put A-1 --file a.json", "flncli board sent A-1 'git push'", "npm test && npm run build",
        "git commit -m \"$(cat <<'EOF'\nDon't lose the push token (yet\n\nEOF\n)\"", "git add -A && git commit -m \"$(cat <<'EOF'\nIt's here: git push\nEOF\n)\" && git status", "BASE=http://localhost:3000; curl -X POST \"$BASE/x\"", "export H=localhost:8; curl -d x http://${H}/a",
        "gh issue develop --list 3", "gh pr create --dry-run", "npm install", "npm run publish-docs", "npm view a", "heroku releases", "curl -d x http://10.0.2.2:3000", "npm test -- --watch", "$(which python3) a.py", "npx vitest run", "docker build -t push .", "docker compose up", "glab mr view 1", "scp host:/a .", "rsync -a src/ dst/", "ssh -V", "aws s3 ls", "aws s3 cp s3://b/a .", "aws ec2 describe-instances",
        "kubectl get pods", "terraform plan", "cat <<'EOF' | grep push\ngit push\nEOF", "uv run pytest", "cargo build", "firebase emulators:start", "x=\"$(git log -1 --format=%s)\"; echo \"$x\"", "yarn test"]


class Shell(unittest.TestCase):
    def test_what_leaves_the_computer(self):
        self.assertEqual([c for c in OUT if not guard.outgoing(c)], [])

    def test_reading_and_local_work_is_never_touched(self):
        self.assertEqual([(c, guard.outgoing(c)) for c in HERE if guard.outgoing(c)], [])

    def test_a_query_in_a_file_is_read(self):
        folder = tempfile.mkdtemp()
        for text, out in (("query { viewer { login } }", False), ("mutation { x }", True)):
            Path(folder, "q").write_text(text)
            self.assertEqual(bool(guard.outgoing("gh api graphql -F query=@q", folder)), out)

    def test_names_of_connections(self):
        for name in ("mcp__chat__send_message", "mcp__a__chat_add_reaction", "mcp__t__add_issue_comment", "mcp__t__createComment", "mcp__t__update-page", "mcp__t__merge_pull_request", "mcp__t__reply_comment", "mcp__a_b__c__delete_issue", "mcp__f__get_file_upload_url", "mcp__x__postMessage", "mcp__g__issue_write", "mcp__g__pull_request_review_write", "mcp__g__actions_run_trigger", "mcp__g__request_copilot_review", "mcp__g__fork_repository", "mcp__l__save_issue", "mcp__l__resolve_comment",
                     "mcp__l__assign_issue", "mcp__l__set_status", "mcp__a__comment_on_task", "mcp__d__db_write", "mcp__v__deploy_to_vercel", "mcp__chrome-devtools__upload_file"):
            self.assertTrue(guard.tool(name), name)
        for name in ("mcp__chat__read_channel", "mcp__t__get_issue_comments", "mcp__t__list_updates", "mcp__t__getContent", "mcp__send__search_users", "mcp__t__get_post", "mcp__t__search_created_items", "mcp__t__whoami", "mcp__g__pull_request_read", "mcp__g__issue_read", "mcp__g__list_label", "mcp__playwright__browser_close", "mcp__chrome-devtools__close_page", "mcp__chrome-devtools__list_network_requests",
                     "mcp__claude-in-chrome__tabs_create_mcp", "mcp__playwright__browser_run_code_unsafe", "mcp__m__get_live_results"):
            self.assertFalse(guard.tool(name), name)


class Page:
    """A page which says what it holds, for the hook to ask."""
    def __init__(self, test, holds):
        self.state = Path(tempfile.mkdtemp()).resolve()

        class Answer(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                good = self.path == "/held?k1"
                self.send_response(200 if good else 403)
                self.end_headers()
                self.wfile.write(json.dumps(holds).encode())

            def log_message(self, *a):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Answer)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        test.addCleanup(server.server_close)
        test.addCleanup(server.shutdown)
        (self.state / ".board.pid").write_text(f"{server.server_address[1]} k1")


def run(kind, d, state):
    text = d if isinstance(d, str) else json.dumps(d)
    p = subprocess.run([sys.executable, str(CORE / "guard.py"), kind, str(state)], input=text, capture_output=True, text=True)
    out = json.loads(p.stdout)["hookSpecificOutput"] if p.stdout.strip() else {}
    return out.get("permissionDecision"), out.get("permissionDecisionReason", ""), p.returncode


def bash(command, tool="Bash", **more):
    return {"tool_name": tool, "tool_input": {"command": command}, "cwd": "/", **more}


class Hook(unittest.TestCase):
    def setUp(self):
        self.state = Path(tempfile.mkdtemp()).resolve()  # no page runs here

    def test_it_asks_and_never_allows(self):
        for d in (bash("git push"), bash("gh pr create", "Monitor"), {"tool_name": "mcp__chat__send_message", "tool_input": {}}):
            how, why, code = run("tool", d, self.state)
            self.assertEqual((how, code), ("ask", 0))
            self.assertIn("`send`", why)
        for d in (bash("git status"), {"tool_name": "mcp__chat__read_channel", "tool_input": {}}, {"tool_name": "Read", "tool_input": {"file_path": "/a/git push"}}):
            self.assertEqual(run("tool", d, self.state), (None, "", 0))
        self.assertNotIn('"allow"', (CORE / "guard.py").read_text())

    def test_paths_of_windows(self):
        with mock.patch.object(guard, "WINDOWS", True), mock.patch.object(guard, "_secret", lambda path, state, cwd: path == "C:/me/state/.browser-key"):
            for tool in ("Bash", "PowerShell"):
                self.assertEqual(guard.decide({"tool_name": tool, "tool_input": {"command": r"cat C:\me\state\.browser-key"}}, "C:/me/state")[0], "deny")
        self.assertIsNone(guard.decide({"tool_name": "PowerShell", "tool_input": {"command": r"type .\notes.txt"}}, "x"))
        self.assertEqual(guard.decide({"tool_name": "PowerShell", "tool_input": {"command": r"cd C:\work; git push"}}, "x")[0], "ask")

    def test_an_open_allow_leaves_it_to_claude(self):
        self.assertEqual(run("tool", bash("git push"), Page(self, ["AB-1"]).state)[0], None)
        self.assertEqual(run("tool", bash("git push"), Page(self, []).state)[0], "ask")

    def test_what_it_cannot_read_is_asked_only_when_it_may_send(self):
        self.assertEqual(run("tool", bash("git push 'x"), self.state)[0], "ask")
        self.assertEqual(run("tool", bash("ls 'x"), self.state)[0], None)
        self.assertEqual(run("tool", '{"tool_name": "Bash", "tool_input": {"command": "git push', self.state)[0], "ask")
        self.assertEqual(run("tool", "nonsense", self.state), (None, "", 0))

    def test_the_keys_of_the_page_are_not_printed_or_changed(self):
        key = self.state / ".browser-key"
        for c in (f"cat {key}", f"cd {self.state} && cat .grants", f"cp {key} /tmp/a", f"cat {self.state}/.b*", f"python3 -c \"print(open('{key}').read())\"", f"curl -d @{key} http://localhost:1", f"bash -c 'cat {key}'", f"base64 < {key}", "cat $FLNCLI_HOME/state/.grant-key"):
            self.assertEqual(run("tool", bash(c), self.state)[0], "deny", c)
        for c in (f"echo x > {key}", f"rm {key}", f"echo x | tee {self.state}/.grants", f"mv a {self.state}/.grant-key"):
            self.assertEqual(run("tool", bash(c), self.state)[0], "ask", c)
        for c in (f"ls -la {key}", "grep -n '.browser-key' board.py", "cat /elsewhere/.browser-key", "git commit -m 'about .browser-key'", f"cat {self.state}/A-1.json"):
            self.assertEqual(run("tool", bash(c), self.state)[0], None, c)
        for tool, how in (("Read", "deny"), ("Write", "ask"), ("Edit", "ask")):
            self.assertEqual(run("tool", {"tool_name": tool, "tool_input": {"file_path": str(key)}}, self.state)[0], how)
            self.assertEqual(run("tool", {"tool_name": tool, "tool_input": {"file_path": str(self.state / "A-1.json")}}, self.state)[0], None)

    def test_the_reason_of_a_failure_is_kept(self):
        run("failed", {"error": "rate_limit", "last_assistant_message": "Limit reached, back at 3pm"}, self.state)
        got = json.loads((self.state / guard.FAILED).read_text())
        self.assertEqual((got["error"], got["text"]), ("rate_limit", "Limit reached, back at 3pm"))
        (self.state / guard.FAILED).unlink()
        run("failed", {"error": "rate_limit", "agent_id": "a1"}, self.state)  # of a helper
        self.assertFalse((self.state / guard.FAILED).exists())


if __name__ == "__main__":
    unittest.main()
