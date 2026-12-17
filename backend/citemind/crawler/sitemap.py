"""Minimal XML sitemap reader (urlset and sitemapindex)."""
from __future__ import annotations

from lxml import etree


def parse_sitemap(xml: bytes, limit: int = 500) -> tuple[list[str], list[str]]:
    """Return ``(page_urls, child_sitemaps)``."""
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, load_dtd=False)
        root = etree.fromstring(xml, parser=parser)
    except etree.XMLSyntaxError:
        return [], []
    tag = etree.QName(root).localname
    # root.iter(tag=etree.Element) skips entity references, comments and
    # processing instructions, which a hostile sitemap can contain.
    locs = [el.text.strip() for el in root.iter(tag=etree.Element)
            if etree.QName(el).localname == "loc" and el.text and el.text.strip().startswith(("http://", "https://"))]
    if tag == "sitemapindex":
        return [], locs[:limit]
    return locs[:limit], []
