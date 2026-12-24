#!/usr/bin/env python3
"""Board paper reading, screening and source checking (NHS England, ICB and trust).

  python3 scripts/board_papers.py verify          # check every item not yet checked
  python3 scripts/board_papers.py verify --all    # re-open and re-check every item
  python3 scripts/board_papers.py screen URL      # pages of a paper that match the keywords
  python3 scripts/board_papers.py text URL PAGES  # print pages, e.g. 3,7-9

An item is published only when its verbatim quote is found in the document at
paperUrl. A quote found on a different page has its page corrected to where it
was found. A quote not found, or a document that cannot be opened, moves the
item to data/board-papers-held.json, which no Hub page reads.

A document a site will not give to a script can be read in a real browser and
saved as text to the cache folder (see cache_path); pages are split by form
feed. The check is then the same, and the item records readVia "browser".
"""
import argparse
import concurrent.futures
import datetime
import hashlib
import html
import html.parser
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import unicodedata
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
FILES = ["data/board-papers-news.json", "data/trust-board-papers-news.json"]
HELD = "data/board-papers-held.json"
KEYWORDS = "config/board-papers-keywords.json"
CACHE = pathlib.Path(os.environ.get("BOARD_PAPER_CACHE",
                                    os.path.expanduser("~/.claude/board-paper-cache")))
SCREEN_OVER_PAGES = 60
MAX_BYTES = 150 * 1024 * 1024


def key(url):
    return hashlib.sha256(url.encode()).hexdigest()[:24]


def cache_path(url):
    """Where a browser-read copy of url goes (plain text, pages split by \\f)."""
    return CACHE / (key(url) + ".browser.txt")


class Blocks(html.parser.HTMLParser):
    """Visible text of a web page as numbered blocks (paragraphs, list items,
    headings, table cells). This is the Hub's definition of "paragraph N"."""
    BREAK = {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "div",
             "section", "br", "td", "th", "blockquote", "table", "ul", "ol"}
    SKIP = {"script", "style", "nav", "header", "footer", "noscript", "svg", "form"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.buf, self.skip = [], [], 0

    def flush(self):
        t = " ".join("".join(self.buf).split())
        if t:
            self.blocks.append(t)
        self.buf = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BREAK:
            self.flush()

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BREAK:
            self.flush()

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)


def fetch(url):
    """Bytes at url, cached. curl with its own user agent: nothing is spoofed."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / (key(url) + ".bin")
    if path.exists():
        return path.read_bytes()
    tmp = path.with_suffix(".part%d" % os.getpid())
    cmd = ["curl", "-sSL", "--fail", "--max-time", "180", "--retry", "1",
           "--max-filesize", str(MAX_BYTES), "-o", str(tmp), url]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode or not tmp.exists() or not tmp.stat().st_size:
        tmp.unlink(missing_ok=True)
        raise IOError((p.stderr.strip() or "empty response")[:200])
    os.replace(tmp, path)
    return path.read_bytes()


def docx_blocks(data):
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8", "replace")
    out = []
    for para in re.split(r"</w:p>", xml):
        t = "".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", para)).strip()
        if t:
            out.append(html.unescape(t))
    return out


def pdf_pages(path):
    p = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"], capture_output=True)
    if p.returncode:
        raise IOError("pdftotext failed: " + p.stderr.decode("utf-8", "replace")[:150])
    pages = p.stdout.decode("utf-8", "replace").split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return pages


def document(url):
    """(kind, [page or block text], readVia)."""
    browser = cache_path(url)
    if browser.exists():
        pages = browser.read_text(encoding="utf-8").split("\f")
        return ("pdf" if len(pages) > 1 else "web"), pages, "browser"
    data = fetch(url)
    if data[:5] == b"%PDF-":
        return "pdf", pdf_pages(CACHE / (key(url) + ".bin")), "fetch"
    if data[:2] == b"PK":
        return "docx", docx_blocks(data), "fetch"
    parser = Blocks()
    parser.feed(data.decode("utf-8", "replace"))
    parser.flush()
    if len(" ".join(parser.blocks)) < 200:
        raise IOError("page has no readable text")
    return "web", parser.blocks, "fetch"


def norm(s):
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", s)
    return re.sub(r"[\W_]+", "", s.lower())


def fragments(quote):
    return [f for f in (norm(x) for x in re.split(r"\.\.\.|…", quote)) if f]


def contains(text, frags):
    at = 0
    for f in frags:
        at = text.find(f, at)
        if at < 0:
            return False
        at += len(f)
    return True


def find(pages, frags):
    """1-based positions where the quote starts (a quote may run over one break)."""
    normed = [norm(p) for p in pages]
    hits = [i + 1 for i, p in enumerate(normed) if contains(p, frags)]
    if not hits:
        hits = [i + 1 for i in range(len(normed) - 1)
                if contains(normed[i] + normed[i + 1], frags)]
    return hits


def stated_number(page):
    m = re.search(r"\d+", str(page))
    return int(m.group()) if m else None


def check(item, doc):
    """(ok, reason). Mutates item: page, screened, readVia."""
    kind, pages, via = doc
    frags = fragments(item.get("quote", ""))
    if not frags or sum(map(len, frags)) < 12:
        return False, "quote missing or too short to check"
    hits = find(pages, frags)
    if not hits:
        return False, "quote not found in the document"
    want = stated_number(item.get("page"))
    at = want if want in hits else min(hits, key=lambda h: abs(h - (want or h)))
    if kind == "pdf":
        if at != want:
            item["page"] = at
        if len(pages) > SCREEN_OVER_PAGES:
            item["screened"] = True
    elif at != want or "paragraph" not in str(item.get("page")):
        item["page"] = "paragraph %d (%s, no page numbers)" % (
            at, "Word document" if kind == "docx" else "web page")
    item["readVia"] = via
    return True, ""


def load(rel):
    p = ROOT / rel
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def save(rel, doc):
    (ROOT / rel).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def today():
    return datetime.date.today().isoformat()


def verify(recheck_all=False):
    held_doc = load(HELD) or {"note": "Items whose quote could not be confirmed at source. "
                              "Not published: no Hub page reads this file.", "items": []}
    docs = {r: load(r) for r in FILES}
    # Held items are retried every run: a site that was down, or a paper since
    # read in the browser, lets the item back in.
    retry = held_doc["items"]
    held_doc["items"] = []
    for it in retry:
        rel = it.pop("file", FILES[0])
        it.pop("heldReason", None)
        it.pop("heldOn", None)
        if docs.get(rel):
            docs[rel]["items"].append(it)
    todo = {}
    for rel, d in docs.items():
        for it in (d or {}).get("items", []):
            if recheck_all or not it.get("verifiedOn"):
                todo.setdefault(it["paperUrl"], None)

    def get(url):
        try:
            return url, document(url)
        except Exception as e:  # noqa: BLE001 - any failure holds the item
            return url, str(e)

    with concurrent.futures.ThreadPoolExecutor(6) as ex:
        todo = dict(ex.map(get, list(todo)))
    passed = failed = 0
    for rel, d in docs.items():
        if not d:
            continue
        keep = []
        for it in d["items"]:
            url = it["paperUrl"]
            if url not in todo:
                keep.append(it)
                continue
            got = todo[url]
            if isinstance(got, str):
                # A paper that has already passed stays published if its site is
                # briefly unreachable; its verifiedOn date does not move.
                if it.get("verifiedOn"):
                    keep.append(it)
                    continue
                ok, why = False, "document could not be opened: " + got
            else:
                ok, why = check(it, got)
            if ok:
                it["verifiedOn"] = today()
                keep.append(it)
                passed += 1
            else:
                it.pop("verifiedOn", None)
                held_doc["items"].append(dict(it, file=rel, heldReason=why, heldOn=today()))
                failed += 1
        d["items"] = keep
        save(rel, d)
    save(HELD, held_doc)
    print("checked: %d passed, %d held" % (passed, failed))
    for it in held_doc["items"]:
        print("HELD  %s | %s | %s" % (it["heldReason"][:90], it.get("page"), it["paperUrl"]))


def keywords():
    return load(KEYWORDS)["keywords"]


def screen(url):
    kind, pages, _ = document(url)
    pats = [(k, re.compile(r"(?<![a-z])" + re.escape(k.lower()))) for k in keywords()]
    print("%s, %d %s" % (kind, len(pages), "pages" if kind == "pdf" else "paragraphs"))
    for i, text in enumerate(pages, 1):
        low = " ".join(text.lower().split())
        hit = [k for k, rx in pats if rx.search(low)]
        if hit:
            print("p%d: %s" % (i, ", ".join(hit)))


def show(url, spec):
    _, pages, _ = document(url)
    for part in spec.split(","):
        a, _, b = part.partition("-")
        for i in range(int(a), int(b or a) + 1):
            if 0 < i <= len(pages):
                print("\n===== %d =====\n%s" % (i, pages[i - 1]))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--all", action="store_true")
    sub.add_parser("screen").add_argument("url")
    t = sub.add_parser("text")
    t.add_argument("url")
    t.add_argument("pages")
    a = ap.parse_args()
    if a.cmd == "verify":
        verify(a.all)
    elif a.cmd == "screen":
        screen(a.url)
    else:
        show(a.url, a.pages)


if __name__ == "__main__":
    main()
