"""Publish the shop's RSS product catalog with its public storefront links."""
import gzip
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import format_datetime
from functools import lru_cache
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

SHOP = "https://kaasenmeerbijgill.nl/webshop"
SHOPIFY_HOST = "borrel-van-gill-rhhywyry.myshopify.com"
PUBLIC_FEED = "https://raw.githubusercontent.com/MotifAgency2025/kaas-en-meer-bij-gill-productfeed/main/productfeed.xml"
GOOGLE = "http://base.google.com/ns/1.0"
ATOM = "http://www.w3.org/2005/Atom"
G = "{" + GOOGLE + "}"
ET.register_namespace("g", GOOGLE)
ET.register_namespace("atom", ATOM)


def storefront_url(value):
    source = urlsplit(value)
    if source.scheme != "https" or source.hostname != SHOPIFY_HOST:
        raise ValueError("Unexpected product domain in the source feed")
    match = re.fullmatch(r"/products/([a-zA-Z0-9_%.-]+)/?", source.path)
    if not match or match[1] in (".", ".."):
        raise ValueError("Invalid source product path")
    return urlunsplit(("https", "kaasenmeerbijgill.nl", "/webshop/" + match[1], source.query, ""))


@lru_cache(maxsize=None)
def published(url):
    try:
        request = Request(url, headers={"User-Agent": "Motif-productfeed/1.0"})
        with urlopen(request, timeout=30) as page:
            target = urlsplit(page.geturl())
            expected = urlsplit(url)
            return (target.scheme, target.netloc, target.path.rstrip("/")) == (
                expected.scheme, expected.netloc, expected.path.rstrip("/")
            ) and page.headers.get_content_type() == "text/html"
    except HTTPError as error:
        if error.code in (404, 410):
            return False
        raise


def refresh():
    with urlopen(os.environ["SOURCE_FEED_URL"], timeout=45) as response:
        body = response.read()
    if body.startswith(b"\x1f\x8b"):
        body = gzip.decompress(body)
    root = ET.fromstring(body)
    channel = root.find("channel")
    items = root.findall("./channel/item")
    if channel is None or not items:
        raise ValueError("Empty or invalid upstream feed")

    seen = set()
    included = 0
    for item in items:
        product_id = item.findtext(G + "id")
        link = item.find(G + "link")
        if not product_id or product_id in seen or link is None or not link.text:
            raise ValueError("A variant is missing its ID or link, or has a duplicate ID")
        seen.add(product_id)
        link.text = storefront_url(link.text.strip())
        if published(link.text):
            included += 1
        else:
            # A product can reach Shopify before its Framer page is published.
            channel.remove(item)
            print(f"Waiting for the storefront page for variant {product_id}: {link.text}")
    if not included:
        raise ValueError("No accessible storefront product pages; retaining the previous feed")

    for tag, value in {
        "title": "Kaas & Meer bij Gill",
        "link": SHOP,
        "description": "Borrelplanken en aanvullende producten van Kaas & Meer bij Gill.",
        "lastBuildDate": format_datetime(datetime.now(timezone.utc), usegmt=True),
    }.items():
        element = channel.find(tag)
        if element is None:
            element = ET.Element(tag)
            channel.insert(0, element)
        element.text = value
    for link in channel.findall("{" + ATOM + "}link"):
        if link.get("rel") == "self":
            link.set("href", PUBLIC_FEED)
    path = Path(__file__).with_name("productfeed.xml")
    content = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    ET.fromstring(content)
    path.write_bytes(content)
    print(f"Published {included} of {len(items)} variants.")


if __name__ == "__main__":
    refresh()
