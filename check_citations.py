#!/usr/bin/env python3
"""Checks the web links in a piece of writing against the pages they point at. Plain code, no AI.

  python3 check_citations.py report.md                     check every link in a file
  python3 check_citations.py report.md --read urls.txt     also flag links nobody actually opened
  some-agent | python3 check_citations.py - --json         from another program

For each link it asks, in this order:
  1. Was it read?   With a list of the pages that were really opened, any other link is made up.
  2. Is it there?   A 404 or 410 is a dead or invented link.
  3. Does it say so?  Words in quotation marks next to the link must be on the page, word for word.
                      Without a quote, the share of the line's own words found on the page is measured.

Verdicts: QUOTE_FOUND, SUPPORTED, WEAK, QUOTE_MISSING, NOT_READ, DEAD, UNCHECKED.
Exit code: 0 fine, 2 something is NOT_READ, DEAD or QUOTE_MISSING, 1 the checker itself couldn't run.

What it can't do: judge meaning. "The latest version is 3.2" passes if the page mentions 3.2 at all.
"""
import argparse
import html
import ipaddress
import json
import re
import socket
import sys
import unicodedata
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit, urlunsplit

TIMEOUT = 12
PAGE_LIMIT = 3_000_000
USER_AGENT = "citation-checker/1.0"
BAD = ("NOT_READ", "DEAD", "QUOTE_MISSING")
ENOUGH = 0.40                                  # share of a line's words that has to be on the page
STOP = set("""the a an and or of to in on for with is are was were be been by as at from this that it its their his
her our your they we you he she has have had will would can could not no yes also more than says said according
source sources link read via http https www com org net html""".split())

LINK = re.compile(r"https?://[^\s<>\"'\]}|\\^`]+", re.I)
QUOTE = re.compile(r"[\"\u201c]([^\"\u201c\u201d]{8,600})[\"\u201d]")


def trim(url):
    """Drops punctuation that belongs to the sentence, and keeps brackets that belong to the address."""
    while url:
        if url[-1] in ".,;:!?*_":
            url = url[:-1]
        elif url[-1] == ")" and url.count(")") > url.count("("):
            url = url[:-1]
        else:
            break
    return url


def same(url):
    """One spelling per page: no fragment, no trailing slash, host in lower case. The path keeps its case."""
    p = urlsplit(url.strip())
    return urlunsplit(("https" if p.scheme.lower() in ("http", "https") else p.scheme, p.netloc.lower(), p.path.rstrip("/"), p.query, ""))


def plain(text):
    """Text with the differences that don't matter taken out: case, spacing, curly quotes, long dashes."""
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub("[\u2018\u2019\u02bc]", "'", text)
    text = re.sub("[\u201c\u201d]", '"', text)
    text = re.sub("[\u2010-\u2015\u2212]", "-", text)
    return re.sub(r"\s+", " ", re.sub("[\u00ad\u200b-\u200d\ufeff]", "", text)).strip()


def citations(text):
    """[(url, the line it's on)], each address once per line."""
    out = []
    for line in text.splitlines():
        for url in dict.fromkeys(trim(m.group(0)) for m in LINK.finditer(line)):
            words = LINK.sub(" ", re.sub(r"\]\([^)\s]*(?:\([^)\s]*\)[^)\s]*)*\)", "] ", line))
            out.append((url, re.sub(r"[#>*`\[\]|]+", " ", words).strip()))
    return out


def page_text(raw, charset):
    try:
        text = raw.decode(charset or "utf-8", "replace")
    except LookupError:
        text = raw.decode("utf-8", "replace")
    text = re.sub(r"(?is)<(script|style|noscript|template)\b.*?</\1\s*>|<!--.*?-->", " ", text)
    text = re.sub(r"(?i)</?(b|i|em|strong|a|span|sup|sub|code|mark|u|small|abbr|cite|q|wbr)\b[^>]*>", "", text)   # these don't break a word
    return html.unescape(re.sub(r"(?s)<[^>]+>", " ", text))


def public(url):
    """False for this computer and private networks. A link in a report has no business there."""
    try:
        p = urlsplit(url)
        found = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80), type=socket.SOCK_STREAM)
        return all(ipaddress.ip_address(f[4][0].split("%")[0]).is_global for f in found)
    except (OSError, ValueError, UnicodeError):
        return None


class Guard(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith(("http://", "https://")) or public(newurl) is False:
            raise urllib.error.URLError("sent on to a private address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url):
    """(status or None, text or None, why not)"""
    if public(url) is False:
        return None, None, "it's a private address, so it wasn't opened"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain,*/*;q=0.5"})
        with urllib.request.build_opener(Guard).open(req, timeout=TIMEOUT) as r:
            kind = r.headers.get_content_type()
            if not (kind.startswith("text/") or kind.endswith(("xml", "json"))):
                return r.status, None, f"the page is {kind}, which it can't read"
            return r.status, page_text(r.read(PAGE_LIMIT), r.headers.get_content_charset()), ""
    except urllib.error.HTTPError as e:
        return e.code, None, f"the site answered {e.code}"
    except Exception as e:                     # no network, bad certificate, timeout and so on
        return None, None, f"it couldn't be opened ({getattr(e, 'reason', None) or type(e).__name__})"


def judge(line, text):
    page = plain(text)
    quotes = [q.strip(" .,;:!?") for q in map(plain, QUOTE.findall(line)) if len(q.split()) >= 3]
    if quotes:
        gone = [q for q in quotes if not all(part.strip(" .,") in page for part in re.split(r"\s*(?:\.\.\.|\[[^\]]*\])\s*", q))]
        if gone:
            return "QUOTE_MISSING", f'these words aren\'t on the page: "{gone[0][:120]}"'
        return "QUOTE_FOUND", "the quoted words are on the page"
    words = {w.strip(".-'") for w in re.findall(r"[^\W_][\w.'-]+", plain(line))} - STOP
    words = {w for w in words if len(w) > 2 or w.isdigit()}
    if len(words) < 3:
        return "UNCHECKED", "the page opens, but there's too little text beside the link to compare"
    on_page = set(w.strip(".-'") for w in re.findall(r"[^\W_][\w.'-]+", page))
    share = len(words & on_page) / len(words)
    note = f"{share:.0%} of the line's words are on the page"
    return ("SUPPORTED", note) if share >= ENOUGH else ("WEAK", note + ". Right page, maybe the wrong claim")


def check(text, read=None, fetcher=fetch):
    """read: the addresses that were really opened, or None to skip that question."""
    found = citations(text)
    opened = None if read is None else {same(u) for u in read}
    need = list(dict.fromkeys(u for u, _ in found if opened is None or same(u) in opened))
    with ThreadPoolExecutor(6) as pool:
        pages = dict(zip(need, pool.map(fetcher, need)))
    results = []
    for url, line in found:
        if url not in pages:
            verdict, why = "NOT_READ", "it isn't in the list of pages that were opened"
        else:
            status, body, why = pages[url]
            if status in (404, 410):
                verdict, why = "DEAD", f"the site answered {status}, so the page isn't there"
            elif body is None:
                verdict = "UNCHECKED"          # blocked, busy or offline says nothing about the writer
            else:
                verdict, why = judge(line, body)
        results.append({"url": url, "verdict": verdict, "why": why})
    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    return {"ok": not any(r["verdict"] in BAD for r in results), "links": len(results), "counts": counts, "results": results}


def report(res):
    if not res["links"]:
        return "No links in this text, so there was nothing to check."
    mark = {"QUOTE_FOUND": "ok  ", "SUPPORTED": "ok  ", "UNCHECKED": "?   ", "WEAK": "weak"}
    lines = [f"  {mark.get(r['verdict'], 'BAD ')} {r['verdict']:<13} {r['url']}\n       {r['why']}" for r in res["results"]]
    done = res["links"] - res["counts"].get("UNCHECKED", 0)
    return "\n".join([("No problems found" if res["ok"] else "Problems found") + f". Checked {done} of {res['links']} link{'s' * (res['links'] != 1)}"] + lines)


def main():
    ap = argparse.ArgumentParser(description="Check the links in a piece of writing against their pages.")
    ap.add_argument("file", help="a text or Markdown file, or - for standard input")
    ap.add_argument("--read", metavar="FILE", help="a file listing the addresses that were really opened, one per line")
    ap.add_argument("--json", action="store_true", help="print JSON for another program")
    a = ap.parse_args()
    try:
        text = sys.stdin.read() if a.file == "-" else open(a.file, encoding="utf-8", errors="replace").read()
        read = None if a.read is None else [x for x in open(a.read, encoding="utf-8").read().split() if LINK.match(x)]
    except OSError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    res = check(text, read)
    print(json.dumps(res, indent=2) if a.json else report(res))
    sys.exit(0 if res["ok"] else 2)


if __name__ == "__main__":
    main()
