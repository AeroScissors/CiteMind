from citemind.agents.discovery import discover
from citemind.agents.prompt_research import generate_prompts
from citemind.audit.checks import CHECKS, run_audit
from citemind.config import get_settings
from citemind.crawler.crawler import Crawler
from citemind.crawler.fetcher import SafeFetcher
from citemind.crawler.parser import parse_html
from citemind.crawler.robots import Robots
from citemind.crawler.sitemap import parse_sitemap

HTML = """<!doctype html><html lang="en"><head><title>Acme Repairs</title>
<meta name="description" content="Fast repairs">
<link rel="canonical" href="/">
<script type="application/ld+json">{"@type":"LocalBusiness","name":"Acme"}</script>
<script type="application/ld+json">{broken</script></head>
<body><h1>Acme</h1><h3>Skipped level</h3><p>We fix things quickly and well.</p>
<a href="/about">About</a><a href="https://other.example/">Other</a><img src="x.png"></body></html>"""


def test_parse_html():
    p = parse_html(HTML, "https://acme.example/")
    assert p.title == "Acme Repairs" and p.lang == "en" and p.meta_description == "Fast repairs"
    assert [h["level"] for h in p.headings] == [1, 3]
    assert p.structured_data[0]["@type"] == "LocalBusiness" and p.structured_data_errors
    assert p.internal_links == ["https://acme.example/about"] and p.external_links == ["https://other.example/"]
    assert p.images_total == 1 and p.images_missing_alt == 1


def test_robots_and_sitemap():
    r = Robots("User-agent: GPTBot\nDisallow: /\n\nUser-agent: *\nAllow: /\nSitemap: https://a.example/sitemap.xml",
               "https://a.example/robots.txt")
    access = r.ai_access("https://a.example/")
    assert access["GPTBot"] is False and access["PerplexityBot"] is True
    assert r.sitemaps() == ["https://a.example/sitemap.xml"]
    urls, nested = parse_sitemap(b'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                 b"<url><loc>https://a.example/x</loc></url></urlset>")
    assert urls == ["https://a.example/x"] and nested == []


def test_sitemap_rejects_entities():
    xml = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><urlset><url><loc>&e;</loc></url></urlset>'
    urls, _ = parse_sitemap(xml)
    assert not any("root:" in u for u in urls)


def crawl_demo(demo_site):
    s = get_settings()
    with SafeFetcher(s) as f:
        return Crawler(s, f).crawl(demo_site + "/", max_pages=20, max_depth=2)


def test_crawl_and_audit_demo_site(demo_site):
    res = crawl_demo(demo_site)
    urls = {p.url.rsplit("/", 1)[-1] for p in res.pages}
    assert {"", "services.html", "about.html", "faq.html", "contact.html"} <= urls
    assert res.ai_bot_access["GPTBot"] is False
    assert res.sitemap_page_urls
    about = next(p for p in res.pages if p.url.endswith("about.html"))
    assert "ignore_instructions" in about.injection_flags
    ids = {f.check_id for f in run_audit(res)}
    assert {"ai_bot_blocked", "broken_internal_link", "prompt_injection_text", "js_dependent",
            "organization_schema_missing"} <= ids
    assert "sitemap_missing" not in ids
    assert ids <= set(CHECKS)


def test_discovery_and_prompts(demo_site):
    res = crawl_demo(demo_site)
    pages = [{"url": p.final_url, "depth": p.depth, "title": p.parsed.title, "text": p.parsed.text, "headings": p.parsed.headings,
              "structured_data": p.parsed.structured_data, "open_graph": p.parsed.open_graph,
              "meta_description": p.parsed.meta_description, "paragraphs": p.parsed.paragraphs}
             for p in res.pages if p.parsed and p.status_code == 200]
    prof = discover(pages, demo_site + "/", description="Fictional bike repair workshop", name_hint=None,
                    category_hint="bike repair shop", location_hint="Lakeside")
    assert prof.name == "Northwind Cycle Works"
    assert prof.sources["name"]
    prompts = generate_prompts(brand=prof.name, category="bike repair shop", services=prof.services,
                               locations=["Lakeside"], competitors=["Spoke & Chain"], limit=10)
    assert len(prompts) == 10
    assert {"commercial", "informational", "comparison", "local", "brand"} <= {p.intent for p in prompts}
    assert len({p.text for p in prompts}) == len(prompts)


def test_crawl_starts_at_the_page_given(demo_site):
    s = get_settings()
    with SafeFetcher(s) as f:
        res = Crawler(s, f).crawl(demo_site + "/services.html", max_pages=3, max_depth=1)
    assert res.pages[0].url.endswith("/services.html")
    assert res.root_url == demo_site + "/"
    assert res.ai_bot_access["GPTBot"] is False  # robots.txt still read from the root
