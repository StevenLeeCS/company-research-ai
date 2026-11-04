"""Output contracts approved for the 1.0.1 correction release."""
from copy import deepcopy
from html.parser import HTMLParser
import unittest

from company_research.html_render import render_html
from company_research.publication import publishable_profile, publishable_research_process
from company_research.process_render import render_process_html
from company_research.validation import validate_profile, schema_issues
from test_release_v1 import v1_fixture
from html_assertions import metric_value, metric_body


class Cards(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.cards = []
        self.current = None
        self.heading = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'article' and attrs.get('class') == 'business-card':
            self.current = {'title_links': [], 'other_links': []}
            self.cards.append(self.current)
        if tag == 'h5':
            self.heading = True
        if tag == 'a' and self.current is not None:
            href = attrs.get('href', '')
            if not href.startswith('#'):
                self.current['title_links' if self.heading else 'other_links'].append(href)

    def handle_endtag(self, tag):
        if tag == 'h5':
            self.heading = False
        if tag == 'article':
            self.current = None


class OutputRules(unittest.TestCase):
    def setUp(self):
        self.task, self.profile, self.process = v1_fixture()

    def metric(self, key):
        return next(x for x in self.profile['basic_info'] if x['key'] == key)

    def codes(self):
        return {x['code'] for x in validate_profile(self.task, self.profile)['errors']}

    def business(self, website='https://www.iana.org/category?a=1&b=2'):
        product = {'category': '<产品大类>', 'description': '合成产品用途。', 'source_ids': ['S1'],
                   'series': ['真实系列'], 'website': website,
                   'representative_products': [{'name': '<代表产品>', 'website': 'https://www.iana.org/detail'}]}
        service = {'name': '独立服务', 'description': '合成交付。', 'source_ids': ['S1']}
        self.profile['business']['brands'] = [{'name': '真实品牌', 'description': '合成品牌。',
            'website': 'https://www.iana.org/brand', 'source_ids': ['S1'],
            'industries': [{'level1': '软件', 'level2': '测试'}],
            'products': [product], 'services': [dict(service, name='品牌服务')]}]
        self.profile['business']['services'] = [dict(service, name='公司服务')]
        return product

    def test_employee_has_one_primary_number_and_secondary_scope(self):
        item = self.metric('employees')
        item.update(value=43709, unit='人', display='43,709人', scope='全职；另有兼职62,738人。', as_of='2025-12-31')
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        public = publishable_profile(self.profile)
        html = render_html(public)
        cell = metric_body(html, '员工人数')
        self.assertEqual(metric_value(html, '员工人数'), '43,709人')
        self.assertNotIn('62,738', cell.split('<small>')[0])
        self.assertIn('兼职62,738人', ''.join(cell.split('<small>')[1:]))
        self.assertEqual(public['basic_info'][4]['value'], 43709)
        self.assertEqual(public['basic_info'][4]['display'], '43,709人')

    def test_employee_rejects_two_primary_counts_and_mismatched_display(self):
        item = self.metric('employees')
        for value, display in [(43709, '全职43,709人；另有兼职62,738人'),
                               (43709, '62,738人'), (['43,709人', '62,738人'], '43,709人')]:
            with self.subTest(value=value, display=display):
                item.update(value=value, display=display)
                self.assertIn('employee_primary_value', self.codes())

    def test_employee_single_rounded_count_and_integral_number_keep_their_units(self):
        item = self.metric('employees')
        for value, expected in [(1234567.0, '1,234,567人'), ('4.3万', '4.3万人'), ('43,709人', '43,709人')]:
            with self.subTest(value=value):
                item.update(value=value)
                self.assertTrue(validate_profile(self.task, self.profile)['ok'])
                self.assertEqual(metric_value(render_html(self.profile), '员工人数'), expected)

    def test_employee_rounded_unit_and_operator_keep_one_qualified_headcount(self):
        item = self.metric('employees')
        for fields, expected in [({'value': 4.3, 'unit': '万人'}, '4.3万人'),
                                 ({'value': 43709, 'unit': '人', 'operator': '~', 'display': '约43,709人'}, '约43,709人')]:
            with self.subTest(fields=fields):
                item.update(fields)
                self.assertTrue(validate_profile(self.task, self.profile)['ok'])
                public = publishable_profile(self.profile)
                self.assertEqual(public['basic_info'][4]['display'], expected)
                self.assertEqual(metric_value(render_html(public), '员工人数'), expected)

    def test_sales_numeric_overseas_count_can_use_a_single_consistent_display(self):
        self.metric('sales_coverage').update(value=20, display='20个国家及地区', scope='境外，未披露完整名单。')
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        self.metric('sales_coverage').update(unit='个国家及地区', operator='~', display='约20个国家及地区')
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        self.assertEqual(metric_value(render_html(self.profile), '销售覆盖国家及地区'), '约20个国家及地区')

    def test_sales_display_does_not_drop_count_qualifiers_or_hide_prefixes_in_lists(self):
        item = self.metric('sales_coverage')
        for value, display in [('20多个国家及地区', '20个国家及地区'),
                               ('约20个国家', '20个国家'),
                               (['3个国家：新加坡', '美国', '马来西亚'], None)]:
            with self.subTest(value=value):
                item.update(value=value)
                item.pop('display', None)
                if display:
                    item['display'] = display
                self.assertIn('sales_coverage_display', self.codes())

    def test_sales_country_list_has_no_count_prefix_in_json_and_html(self):
        item = self.metric('sales_coverage')
        item.update(value=['新加坡', '马来西亚', '美国'])
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        public = publishable_profile(self.profile)
        self.assertEqual(public['basic_info'][-1]['value'], ['新加坡', '马来西亚', '美国'])
        self.assertEqual(metric_value(render_html(public), '销售覆盖国家及地区'), '新加坡、马来西亚、美国')
        item['display'] = '3个国家：新加坡、马来西亚、美国'
        self.assertIn('sales_coverage_display', self.codes())

    def test_sales_rejects_china_in_value_or_display_and_count_list_mismatch(self):
        item = self.metric('sales_coverage')
        for value, display in [(['中国', '新加坡'], None), (['Hong Kong', '美国'], None),
                               (4, '4个国家：中国、新加坡、马来西亚、美国'),
                               (4, '新加坡、马来西亚、美国')]:
            with self.subTest(value=value):
                item.update(value=value)
                item.pop('display', None)
                if display is not None:
                    item['display'] = display
                self.assertFalse(validate_profile(self.task, self.profile)['ok'])
        item.update(value='20多个国家及地区', display='20多个国家及地区', scope='仅境外销售市场，未披露名单。')
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])

    def test_selected_url_links_only_the_category_title_for_each_supported_target(self):
        for url in ('https://www.iana.org/category?a=1&b=2', 'https://www.iana.org/detail',
                    'https://www.iana.org/original'):
            with self.subTest(url=url):
                self.business(url)
                public = publishable_profile(self.profile)
                self.assertEqual(public['business']['brands'][0]['products'][0]['website'], url)
                html = render_html(public)
                self.assertEqual(Cards(html).cards[0], {'title_links': [url], 'other_links': []})
                self.assertIn('&lt;代表产品&gt;', html)
                self.assertIn('href="#source-1"', html)
                self.assertEqual(schema_issues('publication', public), [])

    def test_both_service_scopes_link_titles_with_appropriate_homepage_fallback(self):
        self.business(None)
        public = publishable_profile(self.profile)
        html = render_html(public)
        cards = Cards(html).cards
        self.assertEqual([c['title_links'] for c in cards], [
            ['https://www.iana.org/brand'], ['https://www.iana.org/brand'], ['https://www.iana.org/']])
        self.assertTrue(all(not c['other_links'] for c in cards))
        self.assertNotIn('服务官网', html)
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])

    def test_fallback_normalizes_input_domain_without_using_evidence_url(self):
        self.business(None)
        self.profile['business']['brands'][0].pop('website')
        self.profile['input_context']['official_website'] = 'www.iana.org'
        public = publishable_profile(self.profile)
        self.assertEqual(public['business']['brands'][0]['products'][0]['website'], 'https://www.iana.org')
        self.assertEqual(public['business']['brands'][0]['services'][0]['website'], 'https://www.iana.org')
        self.assertEqual(public['business']['services'][0]['website'], 'https://www.iana.org')

    def test_facilities_title_and_process_heading_hierarchy(self):
        self.assertIn('办公地、工厂与仓库', render_html(self.profile))
        html = render_process_html(publishable_research_process(self.profile, self.process))
        self.assertIn('class="process-group"><h2>', html)
        self.assertNotIn('class="process-group"><h3>', html)

    def test_two_major_and_regular_are_retained_in_date_order_and_short_list_is_valid(self):
        base = {'summary': '合成海外变化。', 'category': '海外经营', 'status': 'reported',
                'date_basis': 'event_date', 'date_precision': 'day', 'date_note': '合成日期。',
                'significance': '合成变化。', 'source_ids': ['S1']}
        self.profile['developments']['items'] = [dict(base, id='D'+str(i), title='事项'+str(i),
            importance=tier, event_date=day, published_at=day, display_date=day)
            for i, (tier, day) in enumerate([('major','2026-09-28'), ('major','2026-08-03'), ('regular','2026-09-01')])]
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        html = render_html(self.profile)
        dates = ['datetime="2026-09-28"', 'datetime="2026-09-01"', 'datetime="2026-08-03"']
        self.assertEqual(sorted(dates, key=html.index), dates)
        self.assertEqual(len(publishable_profile(self.profile)['developments']['items']), 3)
        self.profile['developments']['items'].pop()
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
