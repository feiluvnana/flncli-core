"""Ready-made sources, so nobody has to write a script for the simple cases.

flncli.json:  "modules": {"feeds": {"places": [{"folder": "~/Inbox"}, {"rss": "https://example.com/feed.xml", "name": "News"}]}}
The old key "watch" still works.
Every new file, or every new entry of a feed, becomes one row. A file is offered as work to pick up, a feed entry is only told to the assistant. "kind" changes that (see watch.py).
"""
import html
import re
import time
import urllib.request
from pathlib import Path

import config
import loader

RSS_EVERY = 15 * 60  # be kind to other people's servers
LAST = {}  # {(name, address): when it was read}. The sources are made anew each round, so it cannot be kept in them
UNFINISHED = (".part", ".crdownload", ".download", ".tmp")


def _folder(name, path, kind):
    def read():
        out = {}
        for f in sorted(path.iterdir()):
            if f.name.startswith((".", "~$")) or f.suffix in UNFINISHED:
                continue
            out[f"{path}/{f.name}"] = {"kind": kind, "from": name, "ref": f.name, "title": f"New file: {f.name}", "url": "", "path": str(f), "sig": "new"}
        return out
    read.__doc__ = f"New files in {path}"
    return read


def _rss(name, url, kind):
    def read():
        if time.time() - LAST.get((name, url), 0) < RSS_EVERY:
            return None
        LAST[name, url] = time.time()  # also when it fails
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "flncli"}), timeout=20) as r:
            text = r.read(3_000_000).decode(errors="replace")
        if not re.search(r"<(rss|feed|rdf:RDF|channel)\b", text):  # such as a login page. Zero entries would look like a quiet feed
            raise ValueError("this address gives no RSS or Atom feed now")
        out = {}
        for e in re.findall(r"<(?:item|entry)\b.*?</(?:item|entry)>", text, re.S)[:50]:  # no XML parser: some Python installs lack a working one
            clean = lambda m: html.unescape(re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", m[1], flags=re.S)).strip() if m else ""
            title = clean(re.search(r"<title\b[^>]*>(.*?)</title>", e, re.S))
            to = clean(re.search(r"<link\b[^>]*>([^<]+|<!\[CDATA.*?)</link>", e, re.S)) or clean(re.search(r"<link\b[^>]*\bhref=[\"']([^\"']+)", e))
            if re.match(r"https?://", to):
                out[to] = {"kind": kind, "from": name, "ref": to, "title": " ".join(re.sub(r"<[^>]+>", "", title).split())[:200] or to, "url": to, "sig": "new"}
        return out
    read.__doc__ = f"New entries of {url}"
    return read


def sources():
    out = {}
    m = loader.modules().get("feeds", {})
    if not loader.has("feeds") or m.get("own") and not m.get("error"):  # your own module "feeds" replaces this one, but not while it is broken
        return out
    for w in config.given("watch", []):
        if "folder" in w:
            path = (config.ROOT / Path(w["folder"]).expanduser()).resolve()
            name, read = w.get("name", path.name), None
            read = _folder(name, path, w.get("kind", "choice"))
        elif re.match(r"https?://", w.get("rss", "")):
            name = w.get("name", w["rss"].split("/")[2])
            read = _rss(name, w["rss"], w.get("kind", "note"))
        else:
            raise ValueError(f'each place in "feeds" needs a folder or an rss address: {w}')
        out[name] = read
    return out
