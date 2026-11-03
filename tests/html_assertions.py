"""Semantic metric assertions independent of numeric emphasis markup."""
from html.parser import HTMLParser
import re


class Text(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.parts = []
        self.feed(html)

    def handle_data(self, text):
        self.parts.append(text)


def metric_body(html, label):
    body = html.split('<dt>' + label + '</dt><dd>', 1)[1].split('</dd>', 1)[0]
    target = re.search(r'class="metric-note-link" href="#([^\"]+)"', body)
    if target:
        detail = html.split('id="' + target[1] + '"', 1)[1].split('<dd>', 1)[1].split('</dd>', 1)[0]
        body += '<small>' + detail + '</small>'
    return body


def metric_value(html, label):
    body = metric_body(html, label)
    primary = re.split(r'<sup|<small|<a class="metric-note-link"', body, maxsplit=1)[0]
    return ''.join(Text(primary).parts)
