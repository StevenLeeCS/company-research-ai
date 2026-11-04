"""Approved six-card display without changing research facts or scope."""
from copy import deepcopy
import unittest
from html.parser import HTMLParser

from company_research.html_render import render_html
from test_release_v1 import v1_fixture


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


class ReadingMetrics(unittest.TestCase):
    def setUp(self):
        _, self.profile, _ = v1_fixture()

    def metric(self, key): return next(n for n in self.profile['basic_info'] if n['key'] == key)

    def render(self): return Document(render_html(self.profile)).root

    def test_four_identity_and_six_operating_cards(self):
        doc = self.render()
        for cls, count in [('identity-grid', 4), ('finance-grid', 6)]:
            self.assertEqual(len([n for n in doc.find(cls=cls).children if isinstance(n, Element)]), count)

    def test_cards_keep_only_times_and_move_every_scope_to_notes(self):
        scope = '集团全球全职员工；另有兼职人数单独披露。'
        self.metric('employees').update(as_of='2026-06-30', scope=scope)
        self.metric('international_revenue')['scope'] = '中国内地以外，含港澳；计算值'
        before = deepcopy(self.profile)
        doc = self.render()
        employees = doc.find(id='metric-employees')
        self.assertIn('2026-06-30', employees.find(tag='small').text())
        self.assertNotIn('全职', employees.text())
        self.assertIn(scope, doc.find(id='note-employees').text())
        self.assertNotIn('港澳', doc.find(id='metric-international_revenue').text())
        self.assertIn('港澳', doc.find(id='note-international_revenue').text())
        self.assertEqual(self.profile, before)

    def test_coverage_emphasizes_count_and_keeps_all_references_in_title(self):
        countries = ['德国', '法国', '英国', '日本', '美国', '澳大利亚']
        item = self.metric('sales_coverage'); item.update(value=countries, scope='澳大利亚预售，尚未交付')
        doc = self.render(); card = doc.find(id='metric-sales_coverage')
        self.assertEqual(card.find(tag='strong').text(), '6')
        self.assertEqual(card.find(tag='dd').text().split('资料截至')[0], '已核实6个境外市场')
        self.assertIn('资料截至 ' + self.profile['research_as_of'], card.find(tag='small').text())
        refs = card.find(tag='dt').find(tag='details')
        self.assertEqual(len([n for n in refs.walk() if n.tag == 'a']), len(item['source_ids']))
        self.assertNotIn('open', refs.attrs)
        self.assertNotIn('德国', card.text())
        note = doc.find(id='note-sales_coverage').text()
        self.assertIn('部分国家/地区', note); self.assertIn('非完整覆盖名单', note); self.assertIn('尚未交付', note)

    def test_small_country_list_and_unknown_values_are_not_invented_counts(self):
        item = self.metric('sales_coverage')
        for value in (['德国', '法国'], '-'):
            with self.subTest(value=value):
                item.update(value=value)
                card = self.render().find(id='metric-sales_coverage')
                self.assertFalse(any(n.tag == 'strong' for n in card.walk()))
                self.assertIn('德国、法国' if isinstance(value, list) else '-', card.find(tag='dd').text())

    def test_count_qualifiers_and_explicit_date_are_preserved(self):
        item = self.metric('sales_coverage')
        item.update(value=50, operator='>', as_of='2026-06-30')
        card = self.render().find(id='metric-sales_coverage')
        self.assertEqual(card.find(tag='strong').text(), '50')
        self.assertTrue(card.find(tag='dd').text().startswith('>50'))
        self.assertIn('2026-06-30', card.find(tag='small').text())
        self.assertNotIn('资料截至', card.find(tag='small').text())

    def test_coverage_explicit_period_is_not_replaced_by_research_cutoff(self):
        item = self.metric('sales_coverage')
        item.update(value=50, period={'start': '2025-01-01', 'end': '2025-12-31', 'basis': 'calendar_year'})
        item.pop('as_of', None)
        time = self.render().find(id='metric-sales_coverage').find(tag='small').text()
        self.assertEqual(time, '2025 年全年')

    def test_fiscal_boundaries_remain_visible_and_absent_dates_are_not_invented(self):
        item = self.metric('international_revenue')
        item.update(period={'start': '2025-07-01', 'end': '2026-06-30', 'basis': 'fiscal_year'}, scope='集团合并；未经审计')
        doc = self.render(); card = doc.find(id='metric-international_revenue')
        self.assertEqual(card.find(tag='small').text(), '财年 2025-07-01 至 2026-06-30')
        self.assertIn('未经审计', doc.find(id='note-international_revenue').text())
        employees = doc.find(id='metric-employees')
        self.assertFalse(any(n.tag == 'small' for n in employees.walk()))

    def test_many_coverage_references_remain_static_and_escape_untrusted_scope(self):
        prototype = self.profile['sources'][0]
        self.profile['sources'] = [dict(prototype, id=f'S{i}') for i in range(1, 10)]
        item = self.metric('sales_coverage')
        item.update(value=11, source_ids=[f'S{i}' for i in range(1, 10)], scope='<img src=x onerror=alert(1)>')
        html = render_html(self.profile); doc = Document(html).root
        refs = doc.find(id='metric-sales_coverage').find(cls='metric-references')
        self.assertEqual(refs.find(tag='summary').text(), '9条来源')
        self.assertEqual([n.attrs['href'] for n in refs.walk() if n.tag == 'a'], [f'#source-{i}' for i in range(1,10)])
        self.assertIn('&lt;img src=x onerror=alert(1)&gt;', html)
        self.assertNotIn('<img src=x', html)


if __name__ == '__main__': unittest.main()
