"""Small shared HTML parser for report assertions; no test cases or runtime imports."""
from html.parser import HTMLParser


class Element:
    def __init__(self, tag='', attrs=None):
        self.tag, self.attrs, self.children = tag, dict(attrs or []), []

    def walk(self):
        yield self
        for n in self.children:
            if isinstance(n, Element): yield from n.walk()

    def text(self):
        return ''.join(n.text() if isinstance(n, Element) else n for n in self.children)

    def find(self, *, id=None, cls=None, tag=None):
        return next(n for n in self.walk() if (id is None or n.attrs.get('id') == id)
                    and (cls is None or cls in n.attrs.get('class', '').split()) and (tag is None or n.tag == tag))


class Document(HTMLParser):
    def __init__(self, html):
        super().__init__(); self.root = Element(); self.stack = [self.root]; self.feed(html)

    def handle_starttag(self, tag, attrs):
        n = Element(tag, attrs); self.stack[-1].children.append(n)
        if tag not in ('meta', 'link', 'img', 'input', 'br', 'hr', 'source', 'wbr'): self.stack.append(n)

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, 0, -1):
            if self.stack[i].tag == tag: self.stack = self.stack[:i]; break

    def handle_data(self, data): self.stack[-1].children.append(data)
