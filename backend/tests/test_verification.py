"""Citation verification states (Phase 3). HTTP 200 alone is never support."""
from dataclasses import dataclass, field

from citemind.analysis.verification import Verifier, claim_for_url, claim_kind, judge_response, judge_support
from citemind.crawler.fetcher import FetchError

PAGE = ("<html><head><title>Monzo fees</title></head><body><p>Monzo charges no fees for spending abroad. "
        "Cash withdrawals abroad are free up to 200 pounds every 30 days. " + "Filler text about banking. " * 60 +
        "</p></body></html>")
NOT_FOUND = "<html><head><title>Page not found</title></head><body><p>Sorry, we can't find that page.</p></body></html>"


@dataclass
class Res:
    url: str
    status_code: int
    text: str = ""
    final_url: str = ""
    headers: dict = field(default_factory=lambda: {"content-type": "text/html"})

    @property
    def content_type(self):
        return self.headers.get("content-type", "")


class FakeFetcher:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def fetch(self, url):
        self.calls.append(url)
        r = self.routes.get(url)
        if isinstance(r, Exception):
            raise r
        if r is None:
            return Res(url, 404, "", url)
        status, body, final = (r + (url,))[:3] if len(r) == 2 else r
        ctype = "text/plain" if url.endswith("robots.txt") else "text/html"
        return Res(url, status, body, final or url, {"content-type": ctype})


def _v(routes, **kw):
    return Verifier(FakeFetcher(routes), "CiteMindBot/1.0", delay=0, **kw)


def test_page_that_supports_the_claim_is_verified():
    v = _v({"https://monzo.com/robots.txt": (404, ""), "https://monzo.com/fees": (200, PAGE)})
    out = v.verify("https://monzo.com/fees", "Monzo charges no fees for spending abroad.", "statement", ["Monzo"])
    assert out.status == "verified" and out.support_status == "supported"


def test_page_that_loads_but_does_not_back_the_claim_is_unsupported():
    v = _v({"https://monzo.com/robots.txt": (404, ""), "https://monzo.com/fees": (200, PAGE)})
    out = v.verify("https://monzo.com/fees", "Monzo offers mortgages with a fixed rate for five years.", "statement",
                   ["Monzo"])
    assert out.http_status == 200 and out.status == "unsupported"


def test_number_in_the_claim_must_be_on_the_page():
    v = _v({"https://monzo.com/robots.txt": (404, ""), "https://monzo.com/fees": (200, PAGE)})
    out = v.verify("https://monzo.com/fees", "Cash withdrawals abroad are free up to 400 pounds every 30 days.",
                   "statement", ["Monzo"])
    assert out.status == "unsupported" and "400" in out.missing


def test_missing_page_states():
    routes = {"https://a.org/robots.txt": (404, ""), "https://a.org/gone": (404, ""),
              "https://a.org/soft": (200, NOT_FOUND),
              "https://a.org/deep/page": (200, PAGE, "https://a.org/"),
              "https://a.org/private": (403, ""), "https://a.org/err": (503, "")}
    v = _v(routes)
    assert v.verify("https://a.org/gone", "x", "reference", []).status == "broken"
    assert v.verify("https://a.org/soft", "x", "reference", []).status == "broken"
    assert v.verify("https://a.org/deep/page", "x", "reference", []).status == "broken"
    assert v.verify("https://a.org/private", "x", "reference", []).status == "inaccessible"
    assert v.verify("https://a.org/err", "x", "reference", []).status == "inaccessible"


def test_dns_failure_is_broken_and_timeout_is_inaccessible():
    v = _v({"https://nope.citemind-check.net/robots.txt": FetchError("blocked: cannot resolve host nope.citemind-check.net")})
    assert v.verify("https://nope.citemind-check.net/a", "x", "reference", []).status == "broken"
    v = _v({"https://slow.org/robots.txt": FetchError("network error: ReadTimeout")})
    assert v.verify("https://slow.org/a", "x", "reference", []).status == "inaccessible"


def test_robots_disallow_is_inaccessible_and_page_not_fetched():
    f = FakeFetcher({"https://b.org/robots.txt": (200, "User-agent: *\nDisallow: /")})
    v = Verifier(f, "CiteMindBot/1.0", delay=0)
    out = v.verify("https://b.org/page", "x", "reference", [])
    assert out.status == "inaccessible" and "robots" in out.reason
    assert "https://b.org/page" not in f.calls


def test_reserved_domain_and_budget_are_unchecked():
    v = _v({}, budget=0)
    assert v.verify("https://shop.example/a", "x", "reference", []).status == "unchecked"
    assert v.verify("https://real.org/a", "x", "reference", []).status == "unchecked"


def test_reference_link_needs_the_named_organisation():
    v = _v({"https://monzo.com/robots.txt": (404, ""), "https://monzo.com/fees": (200, PAGE)})
    assert v.verify("https://monzo.com/fees", "Website", "reference", ["Monzo"]).status == "verified"
    assert v.verify("https://monzo.com/fees", "Website", "reference", ["Starling"]).status == "unsupported"


def test_claim_extraction():
    answer = "Monzo has no foreign fees ([monzo.com](https://monzo.com/fees)). Website: https://monzo.com"
    claim, kind = claim_for_url(answer, "https://monzo.com/fees")
    assert "no foreign fees" in claim and "https" not in claim and kind == "statement"
    assert claim_kind("Website:") == "reference"


def test_judge_response_ignores_short_paths_redirecting_home():
    assert judge_response("https://a.org/", 200, "https://a.org/", "text/html", "Home", "welcome " * 200) is None


def test_placeholder_domains_are_not_checked_or_counted_broken():
    v = _v({})
    for url in ("https://example.com/file.zip", "https://api.example.com/users", "https://www.example.org"):
        assert v.verify(url, "curl -O", "statement", []).status == "unchecked"


def test_domain_lists_are_references_not_statements():
    assert claim_kind("Website: patagonia.com | arcteryx.com | rei.com") == "reference"
    assert claim_kind("brookings.edu & piie.com") == "reference"
    assert claim_kind("Monzo has no foreign fees abroad") == "statement"


def test_move_to_another_host_is_not_a_dead_link_sent_home():
    assert judge_response("https://torproject.org/donate", 200, "https://donate.torproject.org/", "text/html",
                          "Donate", "Support Tor " * 200) is None
    v = judge_response("https://monzo.com/old-page", 200, "https://monzo.com/", "text/html", "Monzo", "x " * 300)
    assert v and v.status == "broken"


def test_home_page_cited_for_a_description_of_the_organisation():
    v = judge_support("London School of Economics publishes policy briefs and expert views", "statement",
                      "The London School of Economics and Political Science ... research", "LSE",
                      names=[], final_url="https://www.lse.ac.uk/", http_status=200)
    assert v.status == "verified" and "not checked" in v.reason
    v = judge_support("London School of Economics publishes 400 policy briefs", "statement",
                      "The London School of Economics and Political Science", "LSE",
                      names=[], final_url="https://www.lse.ac.uk/", http_status=200)
    assert v.status == "unsupported"


def test_text_urls_drop_trailing_backticks():
    from citemind.providers.http_adapters import extract_text_urls
    assert extract_text_urls("run `curl https://example.com/file.zip` now") == ["https://example.com/file.zip"]
