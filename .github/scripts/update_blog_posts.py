#!/usr/bin/env python3
"""Replace the latest-posts block in the profile README from an RSS or Atom feed.

Feed failures leave the README unchanged and exit 0, so the workflow stays
green until https://theaielwaste.io/rss.xml is published. A missing marker
pair is a broken README and exits 1.
"""

from __future__ import annotations

import html
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime

START = "<!-- BLOG-POST-LIST:START -->"
END = "<!-- BLOG-POST-LIST:END -->"
MAX_BYTES = 2_000_000
TIMEOUT_SECONDS = 15


def main() -> int:
    feed_url = os.environ.get("FEED_URL", "").strip()
    readme_path = os.environ.get("README_PATH", "README.md")
    max_posts = int(os.environ.get("MAX_POSTS", "5"))

    if not feed_url:
        print("FEED_URL is not set. Leaving the README unchanged.")
        return 0
    if max_posts < 1:
        print("MAX_POSTS must be at least 1. Leaving the README unchanged.")
        return 0

    try:
        original = open(readme_path, encoding="utf-8").read()
    except OSError as exc:
        print(f"Could not read {readme_path}: {exc}")
        return 1

    if START not in original or END not in original:
        print(f"Missing {START} or {END} in {readme_path}.")
        return 1

    try:
        posts = fetch_posts(feed_url, max_posts)
    except FeedUnavailable as exc:
        print(f"Feed unavailable ({exc}). Leaving the README unchanged.")
        return 0

    if not posts:
        print("Feed returned no posts. Leaving the README unchanged.")
        return 0

    updated = replace_block(original, render_posts(posts))
    if updated == original:
        print("README already up to date.")
        return 0

    with open(readme_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(updated)
    print(f"Updated {readme_path} with {len(posts)} post(s).")
    return 0


class FeedUnavailable(Exception):
    pass


def fetch_posts(feed_url: str, max_posts: int) -> list[tuple[str, str, str | None]]:
    request = urllib.request.Request(
        feed_url,
        headers={"User-Agent": "theaielwaste-profile-readme", "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            status = getattr(response, "status", 200)
            if status >= 400:
                raise FeedUnavailable(f"HTTP {status}")
            payload = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise FeedUnavailable(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FeedUnavailable(exc) from exc

    if len(payload) > MAX_BYTES:
        raise FeedUnavailable("response exceeded size limit")

    try:
        root = ET.fromstring(payload.decode("utf-8", errors="replace").lstrip("\ufeff"))
    except ET.ParseError as exc:
        raise FeedUnavailable(f"not valid XML ({exc})") from exc

    posts = parse_feed(root)
    return posts[:max_posts]


def parse_feed(root: ET.Element) -> list[tuple[str, str, str | None]]:
    posts: list[tuple[str, str, str | None]] = []
    for element in root.iter():
        name = local_name(element.tag)
        if name not in {"item", "entry"}:
            continue
        title = text_of(element, "title")
        link = link_of(element)
        if not title or not link or not link.startswith(("http://", "https://")):
            continue
        posts.append((clean_title(title), link.strip(), date_of(element)))
    return posts


def link_of(element: ET.Element) -> str | None:
    hrefs: list[tuple[str, str]] = []
    for child in list(element):
        if local_name(child.tag) != "link":
            continue
        href = (child.get("href") or "").strip() or (child.text or "").strip()
        rel = (child.get("rel") or "alternate").strip()
        if href:
            hrefs.append((rel, href))
    for rel, href in hrefs:
        if rel == "alternate":
            return href
    return hrefs[0][1] if hrefs else None


def text_of(element: ET.Element, name: str) -> str | None:
    for child in list(element):
        if local_name(child.tag) == name and child.text and child.text.strip():
            return child.text.strip()
    return None


def date_of(element: ET.Element) -> str | None:
    for name in ("pubDate", "published", "updated", "date"):
        raw = text_of(element, name)
        formatted = format_date(raw) if raw else None
        if formatted:
            return formatted
    return None


def format_date(raw: str) -> str | None:
    raw = raw.strip()
    parsed = None
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError, OverflowError):
        parsed = None
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    return f"{parsed.day} {parsed.strftime('%b %Y')}"


def clean_title(title: str) -> str:
    title = html.unescape(title)
    title = re.sub(r"\s+", " ", title).strip()
    title = title.replace("[", "(").replace("]", ")")
    return title.replace("<", "&lt;").replace(">", "&gt;")


def render_posts(posts: list[tuple[str, str, str | None]]) -> str:
    lines = []
    for title, link, when in posts:
        if when:
            lines.append(f"- [{title}]({link}) · {when}")
        else:
            lines.append(f"- [{title}]({link})")
    return "\n".join(lines)


def replace_block(original: str, body: str) -> str:
    start = original.find(START)
    end = original.find(END)
    if start == -1 or end == -1 or end < start:
        raise RuntimeError("markers missing")
    prefix = original[: start + len(START)]
    suffix = original[end:]
    return f"{prefix}\n{body.rstrip()}\n{suffix}"


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


if __name__ == "__main__":
    sys.exit(main())
