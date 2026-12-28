"""python3 -m unittest discover test"""
import json, subprocess, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import check_citations as c

PAGE = "<html><script>secret words here</script><p>The reef lost <b>forty</b> percent of its coral between 2015 and 2020.</p><p>It\u2019s a \u201cslow&nbsp;recovery,\u201d divers said.</p></html>"


def one(text, body=PAGE, status=200, read=None):
    page = (status, None if body is None else c.page_text(body.encode(), "utf-8"), "blocked")
    return c.check(text, read, lambda u: page)["results"][0]["verdict"]


class Checks(unittest.TestCase):
    U = "https://example.com/reef"

    def test_quotes_are_word_for_word(self):
        self.assertEqual(one(f'"lost forty percent of its coral" ({self.U})'), "QUOTE_FOUND")
        self.assertEqual(one(f"\u201cIt's a slow recovery\u201d {self.U}"), "QUOTE_MISSING")
        self.assertEqual(one(f'"The reef lost forty percent ... between 2015 and 2020." {self.U}'), "QUOTE_FOUND")
        self.assertEqual(one(f'"lost fifty percent of its coral" {self.U}'), "QUOTE_MISSING")
        self.assertEqual(one(f'"secret words here" {self.U}'), "QUOTE_MISSING")

    def test_a_good_quote_does_not_hide_a_bad_one(self):
        self.assertEqual(one(f'"lost forty percent" and "divers were all paid" {self.U}'), "QUOTE_MISSING")

    def test_lines_without_a_quote(self):
        self.assertEqual(one(f"The reef lost coral between 2015 and 2020: {self.U}"), "SUPPORTED")
        self.assertEqual(one(f"Quarterly revenue doubled after the merger closed {self.U}"), "WEAK")
        self.assertEqual(one(f"See {self.U}"), "UNCHECKED")

    def test_words_must_match_whole(self):
        self.assertEqual(one(f"art cent fort vers lost {self.U}"), "WEAK")

    def test_only_a_missing_page_counts_against_the_writer(self):
        self.assertEqual([one(f"x {self.U}", None, s) for s in (404, 410, 403, 429, 500, None)], ["DEAD"] * 2 + ["UNCHECKED"] * 4)

    def test_links_nobody_opened(self):
        t = f"Coral fell between 2015 and 2020 on the reef {self.U}#top"
        self.assertEqual(one(t, read=["HTTPS://Example.com/reef/"]), "SUPPORTED")
        self.assertEqual(one(t, read=["https://example.com/REEF"]), "NOT_READ")
        self.assertEqual(one(t, read=[]), "NOT_READ")

    def test_finding_links(self):
        t = "See [the wiki](https://en.wikipedia.org/wiki/Reef_(sea)), (https://a.example/x). **https://b.example/y**\n<https://c.example/?a=1&b=2>"
        self.assertEqual([u for u, _ in c.citations(t)], ["https://en.wikipedia.org/wiki/Reef_(sea)", "https://a.example/x", "https://b.example/y", "https://c.example/?a=1&b=2"])
        self.assertNotIn("wikipedia", c.citations(t)[0][1])

    def test_private_addresses_are_never_opened(self):
        with mock.patch.object(c.urllib.request, "build_opener", side_effect=AssertionError("opened")):
            for u in ("http://127.0.0.1/", "http://localhost:8080/x", "http://10.0.0.5/", "http://192.168.1.1/", "http://169.254.169.254/", "http://[::1]/", "http://100.64.0.1/"):
                self.assertEqual(c.fetch(u)[0], None, u)

    def test_a_redirect_to_a_private_address_is_refused(self):
        class H(BaseHTTPRequestHandler):
            hits = []
            def log_message(self, *a): pass
            def do_GET(self):
                self.hits.append(self.path); self.send_response(302); self.send_header("Location", "/inside"); self.end_headers()
        s = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
        with mock.patch.object(c, "public", side_effect=[True, False]):
            self.assertIsNone(c.fetch(f"http://127.0.0.1:{s.server_port}/start")[1])
        s.shutdown(); s.server_close()
        self.assertEqual(H.hits, ["/start"])

    def test_command_line(self):
        d = Path(tempfile.mkdtemp()); (d / "r.md").write_text("No links."); (d / "bad.md").write_text(f"Made up {self.U}"); (d / "read.txt").write_text("https://other.example/\n")
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / "check_citations.py"), *a], capture_output=True, text=True)
        self.assertEqual(run(str(d / "r.md")).returncode, 0)
        r = run(str(d / "bad.md"), "--read", str(d / "read.txt"), "--json")
        self.assertEqual((r.returncode, json.loads(r.stdout)["counts"]), (2, {"NOT_READ": 1}))
        self.assertEqual(run(str(d / "missing.md")).returncode, 1)


if __name__ == "__main__":
    unittest.main()
