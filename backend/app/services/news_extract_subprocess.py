"""Offline HTML extraction child. No credentials, database, or network access.

Invoked only with bounded, already-fetched HTML on stdin. This is deliberately
separate from the API process so timeouts can actually terminate parsing.
"""
import json
import os
import sys


class NoArticleText(Exception):
    pass


def trafilatura_text(raw):
    from copy import deepcopy
    from trafilatura import extract
    from trafilatura.settings import DEFAULT_CONFIG
    config = deepcopy(DEFAULT_CONFIG)
    config.set('DEFAULT', 'MAX_TREE_SIZE', '50000')
    return extract(raw, output_format='txt', fast=True,
                   include_comments=False, include_tables=False, include_images=False,
                   include_links=False, with_metadata=False, deduplicate=True,
                   config=config)


def newspaper_text(raw):
    # fulltext is the reviewed, bytes-only entry point. Article.parse also
    # processes images/metadata, and Source/api.hot perform network I/O. None
    # of those APIs belong in this child. The transitive feedparser sanitizer
    # is not used: fail closed if a future upstream change tries to invoke it.
    import feedparser

    def no_feed(*args, **kwargs):
        sys.audit('baotuo.feed.parse')
        raise RuntimeError('feed_parser_disabled')

    feedparser.parse = no_feed
    from newspaper import fulltext
    from newspaper.parsers import get_unicode_html
    from html.parser import HTMLParser
    import re

    class Language(HTMLParser):
        def __init__(self):
            super().__init__()
            self.zh = False
            self.chinese = self.latin = 0
            self.hidden = None

        def handle_starttag(self, tag, attrs):
            if tag == 'html':
                self.zh = (dict(attrs).get('lang') or '').lower().startswith('zh')
            if tag in {'script', 'style'}:
                self.hidden = tag

        def handle_endtag(self, tag):
            if tag == self.hidden:
                self.hidden = None

        def handle_data(self, text):
            if not self.hidden:
                self.chinese += len(re.findall(r'[㐀-䶿一-鿿]', text))
                self.latin += len(re.findall('[a-zA-Z]', text))

    html = get_unicode_html(raw)
    language = Language()
    language.feed(html)
    language.close()
    if language.zh or (language.chinese >= 40 and language.chinese * 2 > language.latin):
        # Jieba's dictionary cache contains no article data. Keep it local to
        # this child and clean it up instead of writing a shared user cache.
        import jieba
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(prefix='baotuo-news-tokenizer-') as directory:
            jieba.dt.tmp_dir = directory
            return fulltext(html, language='zh')
    return fulltext(html, language='en')


def main():
    if os.name == 'posix':
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024,) * 2)
        resource.setrlimit(resource.RLIMIT_CPU, (10, 10))

    network_attempted = False

    def no_network(event, args):
        nonlocal network_attempted
        if event == 'socket.bind':
            # urllib3 probes IPv6 support during import by binding ::1. Deny
            # the bind; its handled probe failure does not initiate traffic.
            raise RuntimeError('network_disabled')
        if (event in {'socket.connect', 'socket.getaddrinfo',
                      'socket.gethostbyname', 'socket.gethostbyaddr', 'socket.getnameinfo',
                      'socket.sendto', 'socket.sendmsg', 'subprocess.Popen', 'os.system',
                      'baotuo.feed.parse'}
                or event.startswith(('os.exec', 'os.spawn', 'os.posix_spawn'))):
            network_attempted = True
            raise RuntimeError('network_disabled')
    sys.addaudithook(no_network)
    raw = sys.stdin.buffer.read(2 * 1024 * 1024 + 1)
    if not raw or len(raw) > 2 * 1024 * 1024:
        raise ValueError('input_size')
    from importlib.metadata import version
    engine = sys.argv[1] if len(sys.argv) == 2 else ''
    engines = {'trafilatura': trafilatura_text, 'newspaper4k': newspaper_text}
    if engine not in engines:
        raise ValueError('engine_invalid')
    try:
        text = engines[engine](raw)
    finally:
        # A library catching our denial must not turn a network attempt into
        # an apparently successful extraction. This remains Python-level
        # containment; native-code egress needs OS enforcement at deployment.
        if network_attempted:
            sys.exit(4)
    if not text or not 80 <= len(text) <= 100000 or len(text.encode('utf-8')) > 400000:
        raise NoArticleText()
    sys.stdout.buffer.write(json.dumps({'text': text, 'engine': engine,
        'version': version(engine)}, ensure_ascii=False).encode('utf-8'))


if __name__ == '__main__':
    try:
        main()
    except NoArticleText:
        sys.exit(2)
    except Exception:
        # Never expose page contents, parser exceptions or paths in logs.
        sys.exit(3)
