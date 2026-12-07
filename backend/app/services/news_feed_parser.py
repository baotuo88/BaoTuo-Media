"""Bounded, network-free RSS 2.0 / RDF / Atom parser.

The caller must fetch bytes through SafeNewsFetcher first. This module never
accepts a URL and never performs network access. It stores short plain-text
summaries only, not RSS/Atom full-content elements.
"""
from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree as ET
from xml.parsers import expat

from app.services.news_sources import validate_feed_url
from app.services.provider_keys import AIError

MAX_FEED_BYTES = 2 * 1024 * 1024
MAX_ENTRIES = 200
MAX_XML_DEPTH = 64
MAX_XML_NODES = 50_000
MAX_TITLE_LENGTH = 1000
MAX_SUMMARY_LENGTH = 1200
MAX_AUTHOR_LENGTH = 300
MAX_NATIVE_ID_LENGTH = 500
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass(frozen=True, slots=True)
class FeedItem:
    native_id: str
    title: str
    url: str | None
    url_hash: str | None
    published_at: datetime | None
    author: str | None
    summary: str | None
    full_content: str | None = None


@dataclass(frozen=True, slots=True)
class ParsedFeed:
    format: str
    items: tuple[FeedItem, ...]
    entries_seen: int
    entries_skipped: int


class _PlainText(HTMLParser):
    _DROP = {"script", "style", "iframe", "object", "svg", "math"}
    _BLOCK = {"p", "br", "div", "li", "blockquote", "h1", "h2", "h3"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.drop_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self._DROP:
            self.drop_depth += 1
        elif not self.drop_depth and tag in self._BLOCK:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._DROP and self.drop_depth:
            self.drop_depth -= 1
        elif not self.drop_depth and tag in self._BLOCK:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.drop_depth:
            self.parts.append(data)


def _plain_text(value: str | None, limit: int) -> str | None:
    if not value:
        return None
    parser = _PlainText()
    try:
        parser.feed(value[: limit * 8])
        parser.close()
    except (ValueError, AssertionError):
        return None
    text = html.unescape(" ".join(parser.parts))
    text = _CONTROL_CHARS.sub("", text)
    text = " ".join(text.split()).strip()
    return text[:limit] or None


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1].casefold()


def _child(parent: ET.Element, *names: str) -> ET.Element | None:
    wanted = {name.casefold() for name in names}
    return next((element for element in parent if _local_name(element.tag) in wanted), None)


def _text(element: ET.Element | None, *, limit: int = 16_000) -> str | None:
    if element is None:
        return None
    parts: list[str] = []
    remaining = limit

    def append(value):
        nonlocal remaining
        if value and remaining > 0:
            part = value[:remaining]
            parts.append(part)
            remaining -= len(part)

    def visit(node):
        if _local_name(node.tag) in _PlainText._DROP:
            return
        append(node.text)
        for child in node:
            if remaining <= 0:
                break
            visit(child)
            append(child.tail)

    visit(element)
    return " ".join(parts).strip() or None


def _feed_date(value: str | None) -> datetime | None:
    if not value:
        return None
    candidate = value.strip()
    try:
        parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(candidate)
        except (TypeError, ValueError, OverflowError):
            return None
    if parsed.tzinfo is None:
        return None
    try:
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def canonical_item_url(value: str | None) -> tuple[str | None, str | None]:
    if not value or len(value) > 2048 or any(char.isspace() or ord(char) < 0x20 for char in value):
        return None, None
    try:
        parts = urlsplit(value.strip())
        if (parts.scheme.casefold() not in {"http", "https"} or not parts.hostname
                or parts.username is not None or parts.password is not None):
            return None, None
        _ = parts.port  # Validate malformed/out-of-range port values.
        host = parts.hostname.encode("idna").decode("ascii").lower()
        netloc = f"[{host}]" if ":" in host else host
        if parts.port is not None and parts.port != (443 if parts.scheme.casefold() == "https" else 80):
            netloc += f":{parts.port}"
        canonical = urlunsplit((parts.scheme.casefold(), netloc, parts.path or "/", parts.query, ""))
        validate_feed_url(canonical)
    except (AIError, UnicodeError, ValueError):
        return None, None
    return canonical, hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _element_base(parent_url: str | None, element: ET.Element) -> str | None:
    value = element.attrib.get('{http://www.w3.org/XML/1998/namespace}base')
    if value is None:
        return parent_url
    if len(value) > 2048:
        return None
    try:
        return urljoin(parent_url or '', value.strip())
    except ValueError:
        return None


def _entry_url(entry: ET.Element, feed_format: str, base_url: str | None) -> str | None:
    candidates = [element for element in entry if _local_name(element.tag) == "link"]
    if feed_format == "atom":
        candidates = [element for element in candidates
                      if element.attrib.get("rel", "alternate").casefold() == "alternate"]
        candidates.sort(key=lambda node: node.attrib.get('type', 'text/html') not in {'text/html', 'application/xhtml+xml'})
        if not candidates:
            return None  # Atom self/edit/enclosure links are not article URLs.
        link = candidates[0]
        value = link.attrib.get("href")
    elif candidates:
        link = candidates[0]
        value = _text(link, limit=2048)
    else:
        link = _child(entry, 'guid')
        if link is None or link.attrib.get('isPermaLink', 'true').casefold() != 'true':
            return None
        value = _text(link, limit=2048)
        try:
            scheme = urlsplit(value).scheme.casefold() if value else None
        except ValueError:
            return None
        if scheme not in {'http', 'https'}:
            return None
    try:
        return urljoin(_element_base(base_url, link) or '', value.strip()) if value else None
    except ValueError:
        return None


def _entry_date(entry: ET.Element) -> datetime | None:
    for name in ("published", "pubdate", "date", "updated", "modified"):
        parsed = _feed_date(_text(_child(entry, name), limit=200))
        if parsed is not None:
            return parsed
    return None


def _entry_author(entry: ET.Element) -> str | None:
    author = _child(entry, "author", "creator")
    if author is None:
        return None
    author_name = _child(author, "name")
    return _plain_text(_text(author_name if author_name is not None else author, limit=2000), MAX_AUTHOR_LENGTH)


def _entry_summary(entry: ET.Element) -> str | None:
    # RSS content:encoded and Atom content may contain complete copyrighted articles.
    summary = _child(entry, "description", "summary", "subtitle", "abstract")
    return _plain_text(_text(summary, limit=12_000), MAX_SUMMARY_LENGTH)


def _entry_native_id(entry: ET.Element) -> str | None:
    element = _child(entry, "guid", "id")
    if element is None:
        return None
    # GUID/Atom IDs are opaque identifiers, not HTML. Do not truncate them or
    # discard angle brackets: either action can merge different publisher IDs.
    value = "".join(element.itertext()).strip()
    if not value:
        return None
    if len(value) > MAX_NATIVE_ID_LENGTH:
        return "opaque:sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()
    return value


def _entry_item(entry: ET.Element, feed_format: str, base_url: str | None, include_full_content: bool = False) -> FeedItem | None:
    title = _plain_text(_text(_child(entry, "title"), limit=12_000), MAX_TITLE_LENGTH)
    if not title:
        return None
    url, url_hash = canonical_item_url(_entry_url(entry, feed_format, _element_base(base_url, entry)))
    native = _entry_native_id(entry)
    published = _entry_date(entry)
    if not native:
        identity = f"url:{url_hash}" if url_hash else (
            f"title:{unicodedata.normalize('NFKC', title).casefold()}:{published.isoformat() if published else ''}"
        )
        native = "fallback:v1:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()
    full_content = None
    if include_full_content:
        content = (entry.find('{http://purl.org/rss/1.0/modules/content/}encoded')
                   if feed_format == 'rss' else _child(entry, 'content'))
        # Atom src is an external resource, not inline article text. No second
        # request is ever issued here. Only recognised inline content is used.
        if content is not None and 'src' not in content.attrib and content.attrib.get('type', 'text') in {'text', 'html', 'xhtml'}:
            full_content = _plain_text(_text(content, limit=800008), 100001)
    return FeedItem(native, title, url, url_hash, published, _entry_author(entry), _entry_summary(entry), full_content)


def _validated_xml(data: bytes) -> ET.Element:
    # Expat invokes declaration handlers after decoding the XML encoding. A
    # byte regex would miss UTF-16 declarations and permit entity expansion.
    validator = expat.ParserCreate()
    depth = nodes = 0

    def reject_declaration(*args):
        raise AIError("news_feed_xml_unsafe", "订阅 XML 不允许包含 DTD 或实体声明。", 422)

    def start_element(*args):
        nonlocal depth, nodes
        depth += 1
        nodes += 1
        if depth > MAX_XML_DEPTH or nodes > MAX_XML_NODES:
            raise AIError("news_feed_complexity_limit", "订阅 XML 结构过于复杂。", 413)

    def end_element(*args):
        nonlocal depth
        depth -= 1

    validator.StartDoctypeDeclHandler = reject_declaration
    validator.EntityDeclHandler = reject_declaration
    validator.ExternalEntityRefHandler = reject_declaration
    validator.StartElementHandler = start_element
    validator.EndElementHandler = end_element
    validator.Parse(data, True)
    return ET.fromstring(data)


def parse_feed(data: bytes, *, base_url: str | None = None, include_full_content: bool = False) -> ParsedFeed:
    """Parse bounded RSS/Atom bytes without URL fetching or content execution."""
    if not isinstance(data, bytes) or not data or len(data) > MAX_FEED_BYTES:
        raise AIError("news_feed_size_invalid", "订阅内容为空或超过大小限制。", 413)
    feed_format: str | None = None
    items: list[FeedItem] = []
    entries_seen = entries_skipped = 0
    try:
        root = _validated_xml(data)
        root_base = _element_base(base_url, root)
        root_name = _local_name(root.tag)
        if root_name in {"rss", "rdf"}:
            feed_format = "rss"
            parents = [root] if root_name == "rdf" else [child for child in root if _local_name(child.tag) == "channel"]
            entries = ((child, root_base if parent is root else _element_base(root_base, parent))
                       for parent in parents for child in parent if _local_name(child.tag) == "item")
        elif root_name == "feed":
            feed_format = "atom"
            entries = ((child, root_base) for child in root if _local_name(child.tag) == "entry")
        else:
            raise AIError("news_feed_format_unsupported", "响应不是受支持的 RSS 或 Atom 订阅。", 422)
        for element, entry_base in entries:
            entries_seen += 1
            if entries_seen > MAX_ENTRIES:
                raise AIError("news_feed_entry_limit", "订阅条目数量超过单次处理限制。", 413)
            item = _entry_item(element, feed_format, entry_base, include_full_content)
            if item is None:
                entries_skipped += 1
            else:
                items.append(item)
            element.clear()
    except AIError:
        raise
    except (expat.ExpatError, ET.ParseError, ValueError, LookupError, UnicodeError, RecursionError, OverflowError):
        raise AIError("news_feed_xml_invalid", "订阅 XML 格式无效或无法安全解析。", 422) from None

    if feed_format is None:
        raise AIError("news_feed_format_unsupported", "响应不是受支持的 RSS 或 Atom 订阅。", 422)
    return ParsedFeed(feed_format, tuple(items), entries_seen, entries_skipped)
