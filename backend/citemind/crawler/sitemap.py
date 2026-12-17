"""Minimal XML sitemap reader (urlset and sitemapindex)."""
from __future__ import annotations

from lxml import etree


def parse_sitemap(xml: bytes, limit: int = 500) -> tuple[list[str], list[str]]:
    """Return ``(page_urls, child_sitemaps)``."""
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
        root = etree.fromstring(xml, parser=parser)
    except etree.XMLSyntaxError:
        return [], []
    tag = etree.QName(root).localname
    locs = [el.text.strip() for el in root.iter() if etree.QName(el).localname == "loc" and el.text]
    if tag == "sitemapindex":
        return [], locs[:limit]
    return locs[:limit], []
