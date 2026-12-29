"""The page's own Markdown: it must be readable, and text from others must stay text."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

PAGE = (Path(__file__).resolve().parent.parent / "board.html").read_text(encoding="utf-8")


def show(kind, *texts):
    esc = re.search(r"\besc=.*?;(?=\s*(?:\n|const|let|//))", PAGE)[0]
    code = PAGE[PAGE.index("const URLS="):PAGE.index("const snip=")]
    js = f"const {esc}\nconst paint=t=>esc(t);\n{code}\nconsole.log(JSON.stringify({json.dumps(texts)}.map(t=>{kind}(t))))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


@unittest.skipUnless(shutil.which("node"), "needs node")
class Markdown(unittest.TestCase):
    def test_what_people_write_is_shown_nicely(self):
        self.assertEqual(show("inline", "**Bold** and `a_b*c*`", "[the **page**](https://example.com/a_b_c)", "see https://example.com/x?a=1&b=2.", "two\nlines", "snake_case_name 2 * 3 * 4"), [
            "<b>Bold</b> and <code>a_b*c*</code>",
            '<a href="https://example.com/a_b_c" target="_blank" rel="noopener">the <b>page</b></a>',
            'see <a href="https://example.com/x?a=1&amp;b=2" target="_blank" rel="noopener">https://example.com/x?a=1&amp;b=2</a>.',
            "two<br>lines", "snake_case_name 2 * 3 * 4"])
        page = show("md", "# Top\ntext\n- one\n  - below\n- two\n\n> said\n\n| a | b |\n|---|---|\n| 1 | `2` |\n\n3. third\n```js\n<b>\n```")[0]
        for part in ("<p><b>Top</b></p>", "<li>one</li><li class=\"in\">below</li><li>two</li>", "<blockquote>said</blockquote>", "<th>a</th>", "<td><code>2</code></td>", '<ol start="3">', "&lt;b&gt;"):
            self.assertIn(part, page)

    def test_text_of_others_stays_text(self):
        bad = ["<img src=x onerror=alert(1)>", "[a](javascript:alert(1))", "**<script>x</script>**", "`<b>`", "[<i>x</i>](https://example.com)",
               'https://example.com/"onmouseover="x', "[a](https://x[y](https://example.com/ onclick=x))", "[`a`](https://example.com/`b`\" onclick=x)", "\u00000\u0000 `x`", "| <u> | b |\n|---|---|\n| <u> | c |"]
        for kind in ("inline", "inline1", "md"):
            for text, html in zip(bad, show(kind, *bad)):
                with self.subTest(kind=kind, text=text):
                    left = re.sub(r'</?(?:b|i|p|code|table|tr|th|td|br|del)>|<table class="tbl">|<a href="https?://[^"<>\s]*" target="_blank" rel="noopener">|</a>', "", html)
                    self.assertNotRegex(left, '[<>"\u0000]')
        self.assertNotIn("<a", "".join(show("inline1", "[a](https://example.com) https://example.com")))

    def test_lists_show_only_the_words(self):
        self.assertEqual(show("plain", "**Fix** `total` in [the list](https://example.com)", "# <b> & more"), ["Fix total in the list", "<b> & more"])


if __name__ == "__main__":
    unittest.main()
