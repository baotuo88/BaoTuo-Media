import pytest

from app.services.news_feed_parser import parse_feed
from app.services.provider_keys import AIError


def test_parses_rss_fields_and_drops_full_content_and_active_markup():
    data = b"""<?xml version='1.0'?>
    <rss version='2.0' xmlns:content='http://purl.org/rss/1.0/modules/content/'>
      <channel><title>Publisher</title><item>
        <guid isPermaLink='false'>story-17</guid>
        <title>Report &amp; update</title>
        <link>https://news.example.org/story/17#top</link>
        <pubDate>Tue, 01 Dec 2026 10:30:00 +0800</pubDate>
        <author>A. Writer</author>
        <description><![CDATA[<p>Brief <b>summary</b></p><script>steal()</script>]]></description>
        <content:encoded><![CDATA[full article must not be stored]]></content:encoded>
      </item></channel>
    </rss>"""

    parsed = parse_feed(data)

    assert parsed.format == "rss" and parsed.entries_seen == 1 and parsed.entries_skipped == 0
    item = parsed.items[0]
    assert item.native_id == "story-17"
    assert item.title == "Report & update"
    assert item.url == "https://news.example.org/story/17"
    assert item.published_at.isoformat() == "2026-12-01T02:30:00+00:00"
    assert item.author == "A. Writer"
    assert item.summary == "Brief summary"
    assert "full article" not in (item.summary or "")


def test_parses_atom_namespaces_links_and_iso_dates():
    data = b"""<?xml version='1.0' encoding='utf-8'?>
    <feed xmlns='http://www.w3.org/2005/Atom'>
      <title>Example</title><entry>
        <id>tag:example.org,2026:42</id><title>Atom story</title>
        <link rel='self' href='https://news.example.org/api/42'/>
        <link rel='alternate' href='https://news.example.org/story/42'/>
        <published>2026-12-06T20:15:00-05:00</published>
        <author><name>Reporter</name></author>
        <summary type='html'>&lt;p&gt;Short &amp;amp; safe&lt;/p&gt;</summary>
        <content type='html'>entire article ignored</content>
      </entry></feed>"""

    item = parse_feed(data).items[0]

    assert item.native_id == "tag:example.org,2026:42"
    assert item.url == "https://news.example.org/story/42"
    assert item.published_at.isoformat() == "2026-12-07T01:15:00+00:00"
    assert item.author == "Reporter"
    assert item.summary == "Short & safe"


def test_rejects_dtd_and_entity_declarations():
    payload = b"<!DOCTYPE rss [<!ENTITY x 'expanded'>]><rss><channel/></rss>"

    with pytest.raises(AIError) as error:
        parse_feed(payload)

    assert error.value.code == "news_feed_xml_unsafe"


@pytest.mark.parametrize('encoding', ['utf-8', 'utf-16', 'utf-16-le', 'utf-16-be'])
@pytest.mark.parametrize('declaration', [
    '<!DOCTYPE rss [<!ENTITY x "expanded">]>',
    '<!DOCTYPE rss SYSTEM "http://127.0.0.1/private.dtd">',
])
def test_rejects_encoded_internal_and_external_dtd(encoding, declaration):
    payload = (declaration + '<rss><channel><item><title>&x;</title></item></channel></rss>').encode(encoding)
    with pytest.raises(AIError) as error:
        parse_feed(payload)
    assert error.value.code == 'news_feed_xml_unsafe'


def test_accepts_utf16_feed_without_declarations():
    payload = '<rss><channel><item><title>新闻标题</title></item></channel></rss>'.encode('utf-16')
    assert parse_feed(payload).items[0].title == '新闻标题'


def test_nested_xml_markup_keeps_text_order_and_excludes_active_elements():
    payload = b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry>
      <title>Story</title><summary type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">
      Start <b>middle <i>inside</i> after</b> end<script>dangerous()</script> safe
      <svg><text>hidden</text></svg> final</div></summary></entry></feed>'''
    assert parse_feed(payload).items[0].summary == 'Start middle inside after end safe final'


def test_out_of_range_utc_date_does_not_drop_entire_feed():
    payload = b'''<feed><entry><title>Story</title>
      <published>0001-01-01T00:00:00+23:59</published></entry></feed>'''
    assert parse_feed(payload).items[0].published_at is None


def test_long_opaque_ids_with_same_prefix_do_not_collapse():
    prefix = 'same-prefix-' + 'a' * 5000
    payload = ('<rss><channel>' + ''.join(
        f'<item><guid>{prefix}{suffix}</guid><title>Same title</title></item>'
        for suffix in ('first', 'second')
    ) + '</channel></rss>').encode()
    first, second = parse_feed(payload).items
    assert first.native_id != second.native_id
    assert first.native_id.startswith('opaque:sha256:')
    assert parse_feed(payload).items[0].native_id == first.native_id


def test_native_id_is_opaque_and_not_interpreted_as_html():
    payload = b'<rss><channel><item><guid>&lt;opaque-id&gt;</guid><title>Story</title></item></channel></rss>'
    assert parse_feed(payload).items[0].native_id == '<opaque-id>'


@pytest.mark.parametrize("payload", [
    b"",
    b"<html><body>not a feed</body></html>",
    b"<rss><channel><item><title>unterminated</item></channel></rss>",
])
def test_rejects_empty_wrong_or_malformed_documents(payload):
    with pytest.raises(AIError):
        parse_feed(payload)


def test_feed_without_entries_is_valid_but_produces_no_records():
    parsed = parse_feed(b"<rss version='2.0'><channel><title>Empty</title></channel></rss>")

    assert parsed.items == () and parsed.entries_seen == 0


def test_rejects_unsafe_item_url_without_dropping_story():
    parsed = parse_feed(b"""<rss><channel><item>
      <title>Keep title</title><link>javascript:alert(1)</link>
    </item></channel></rss>""")

    assert parsed.items[0].title == "Keep title"
    assert parsed.items[0].url is None and parsed.items[0].url_hash is None


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/admin", "http://10.0.0.4/story", "http://localhost/story",
    "https://news.example.org/story?access_token=secret", "https://news.example.org:8443/story",
])
def test_feed_item_links_reject_local_credentials_and_nonstandard_ports(url):
    payload = (f"<rss><channel><item><title>Story</title><link>{url}</link>"
               "</item></channel></rss>").encode()

    item = parse_feed(payload).items[0]

    assert item.url is None and item.url_hash is None


def test_fallback_identity_is_stable_when_guid_and_link_are_missing():
    first = parse_feed(b"<rss><channel><item><title>  Same story </title></item></channel></rss>")
    second = parse_feed(b"<rss><channel><item><title>Same story</title></item></channel></rss>")

    assert first.items[0].native_id == second.items[0].native_id
    assert first.items[0].native_id.startswith("fallback:")


def test_entry_limit_and_xml_depth_are_enforced(monkeypatch):
    import app.services.news_feed_parser as parser

    monkeypatch.setattr(parser, "MAX_ENTRIES", 1)
    with pytest.raises(AIError) as too_many:
        parse_feed(b"<rss><channel><item><title>A</title></item><item><title>B</title></item></channel></rss>")
    assert too_many.value.code == "news_feed_entry_limit"

    monkeypatch.setattr(parser, "MAX_XML_DEPTH", 3)
    with pytest.raises(AIError) as too_deep:
        parse_feed(b"<rss><channel><item><title>A</title></item></channel></rss>")
    assert too_deep.value.code == "news_feed_complexity_limit"


def test_relative_atom_links_inherit_each_xml_base_level():
    payload = b'''<feed xmlns="http://www.w3.org/2005/Atom" xml:base="../news/">
      <entry xml:base="2026/"><id>entry-1</id><title>Story</title>
      <link rel="self" href="api.xml"/><link rel="alternate" xml:base="12/" href="article.html#top"/>
      </entry></feed>'''
    item = parse_feed(payload, base_url='https://publisher.example.org/feeds/atom.xml').items[0]
    assert item.url == 'https://publisher.example.org/news/2026/12/article.html'


def test_relative_rss_links_use_redirected_document_url_and_channel_base():
    payload = b'''<rss><channel xml:base="../articles/"><item>
      <title>Story</title><link>one.html</link></item></channel></rss>'''
    item = parse_feed(payload, base_url='https://cdn.example.org/feeds/latest.xml').items[0]
    assert item.url == 'https://cdn.example.org/articles/one.html'


def test_atom_self_link_is_not_an_article_url():
    payload = b'<feed><entry><id>id-1</id><title>Story</title><link rel="self" href="https://publisher.example.org/api"/></entry></feed>'
    assert parse_feed(payload).items[0].url is None


def test_rss_guid_permalink_is_used_only_when_permitted():
    payload = b'''<rss><channel>
      <item><title>Permalink</title><guid>https://publisher.example.org/one</guid></item>
      <item><title>Opaque</title><guid isPermaLink="false">https://publisher.example.org/two</guid></item>
      </channel></rss>'''
    first, second = parse_feed(payload).items
    assert first.url == 'https://publisher.example.org/one'
    assert second.url is None


def test_private_xml_base_drops_article_url_without_dropping_story():
    payload = b'''<feed xml:base="http://127.0.0.1/"><entry><title>Story</title><link href="private"/></entry></feed>'''
    item = parse_feed(payload, base_url='https://publisher.example.org/feed').items[0]
    assert item.url is None and item.title == 'Story'


def test_opaque_rss_guid_is_not_invented_into_an_article_path():
    payload = b'<rss><channel><item><title>Story</title><guid>opaque-story-1</guid></item></channel></rss>'
    item = parse_feed(payload, base_url='https://publisher.example.org/feed').items[0]
    assert item.url is None and item.native_id == 'opaque-story-1'


def test_malformed_guid_url_does_not_discard_other_feed_entries():
    payload = b'''<rss><channel>
      <item><title>Malformed link</title><guid>https://[broken/</guid></item>
      <item><title>Valid story</title><link>https://publisher.example.org/valid</link></item>
      </channel></rss>'''
    first, second = parse_feed(payload).items
    assert first.url is None and first.native_id == 'https://[broken/'
    assert second.url == 'https://publisher.example.org/valid'
