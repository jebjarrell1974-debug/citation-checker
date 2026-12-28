# Citation Checker

Checks the links in a piece of writing against the pages they point at. Plain code, no AI, so it can't be talked into agreeing.

I built the first version after one of my AI agents invented three sources in a report, and a person had to catch it by hand.

## What it checks

1. **Was the page read?** Give it the list of pages your agent really opened, and any other link is called out as made up.
2. **Does the page exist?** A 404 is a dead or invented link.
3. **Does the page say it?** Words in quotation marks have to be on the page, word for word. Without a quote, it measures how many of the line's words are on the page.

## Use it

You need [Python](https://www.python.org) 3.9 or newer and nothing else.

```bash
git clone https://github.com/jebjarrell1974-debug/citation-checker.git
cd citation-checker
python3 check_citations.py report.md
```

```
Problems found. Checked 3 of 3 links
  ok   QUOTE_FOUND   https://example.com/reef
       the quoted words are on the page
  weak WEAK          https://example.com/budget
       18% of the line's words are on the page. Right page, maybe the wrong claim
  BAD  DEAD          https://example.com/invented
       the site answered 404, so the page isn't there
```

## Use it on an AI agent

Save every address the agent's web tool opens, one per line. Then check the finished text before it goes anywhere:

```bash
python3 check_citations.py draft.md --read opened.txt --json
```

It exits with 0 when the text is fine and 2 when it found a problem, so a script can hold the draft back. Exit code 1 means the checker itself couldn't run.

| Verdict | Meaning | Stops the draft |
|---|---|---|
| `QUOTE_FOUND` | The quoted words are on the page | no |
| `SUPPORTED` | At least 40% of the line's words are on the page | no |
| `WEAK` | Fewer than that. Take a look | no |
| `UNCHECKED` | The site blocked it, was busy, or it's a PDF | no |
| `QUOTE_MISSING` | The quoted words aren't there | **yes** |
| `NOT_READ` | The agent never opened that page | **yes** |
| `DEAD` | The page doesn't exist | **yes** |

## What it can't do

- **It can't judge meaning.** "The newest version is 3.2" passes if the page mentions 3.2 anywhere.
- **It reads the page as sent.** Text that a page adds later with JavaScript isn't seen, so a real quote can come back missing.
- **PDFs** aren't read.
- **It opens the links it finds.** Addresses on your own network are refused.

## Tests

```bash
python3 -m unittest discover test
```

Built by Jeb with Claude. MIT license, see [LICENSE](LICENSE).
