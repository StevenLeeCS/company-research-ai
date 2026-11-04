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
    from test_reading_metrics import Document, Element
    document = Document(html).root
    card = next(n for n in document.walk() if n.attrs.get('class') == 'metric'
                and (n.find(cls='metric-label').text() if any(c.attrs.get('class') == 'metric-label' for c in n.walk())
                     else n.find(tag='dt').text()) == label)
    dd = card.find(tag='dd')
    primary = ''.join(n.text() if isinstance(n, Element) else n for n in dd.children
                      if not isinstance(n, Element) or n.tag not in ('small', 'sup', 'a'))
    result = primary
    for n in dd.children:
        if isinstance(n, Element) and n.tag == 'small':
            result += '<small>' + n.text() + '</small>'
    target_id = 'note-' + card.attrs['id'].removeprefix('metric-')
    note = next((n for n in document.walk() if n.attrs.get('id') == target_id), None)
    if note:
        result += '<small>' + note.find(tag='dd').text() + '</small>'
    return result


def metric_value(html, label):
    body = metric_body(html, label)
    primary = re.split(r'<sup|<small|<a class="metric-note-link"', body, maxsplit=1)[0]
    return ''.join(Text(primary).parts)
