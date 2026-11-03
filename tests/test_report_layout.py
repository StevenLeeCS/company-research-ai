"""User-facing presentation and static content contracts for the 1.2 layout."""
from copy import deepcopy
from html.parser import HTMLParser
import unittest

from company_research.html_render import render_html
from company_research.publication import publishable_profile
from test_release_v1 import v1_fixture


class Nodes(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.nodes = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.nodes.append((tag, dict(attrs)))


class ReportLayout(unittest.TestCase):
    def setUp(self):
        _, self.profile, _ = v1_fixture()

    def brand(self, count=8):
        return {'name': '<测试品牌>', 'description': '独立品牌说明', 'source_ids': ['S1'],
                'industries': [{'level1': '消费品', 'level2': '测试分类'}], 'services': [],
                'products': [{'category': f'分类 {i}', 'description': f'用途 {i}',
                    'source_ids': ['S1'], 'website': 'https://www.iana.org/' + str(i),
                    'series': ['系列'], 'representative_products': [{'name': '型号', 'website': None}]}
                    for i in range(count)]}

    def news(self, count):
        self.profile['developments']['items'] = [dict(
            title=f'事件 {i}', summary=f'完整事实 {i}，不因摘要裁切而删除。',
            display_date=f'2026-10-{20+i:02d}', status='planned', category='渠道合作',
            future_plan=f'下一阶段计划 {i}', importance='major', source_ids=['S1'])
            for i in range(count)]

    def test_brands_and_extra_products_fold_without_losing_items_or_input(self):
        self.profile['business']['brands'] = [self.brand(), self.brand(1)]
        before = deepcopy(self.profile)
        html = render_html(self.profile)
        nodes = Nodes(html).nodes
        brands = [a for tag, a in nodes if tag == 'details' and 'brand' in a.get('class', '').split()]
        self.assertEqual(len(brands), 2)
        self.assertIn('open', brands[0])
        self.assertNotIn('open', brands[1])
        self.assertEqual(sum(tag == 'article' and a.get('class') == 'business-card' for tag, a in nodes), 9)
        self.assertTrue(any(tag == 'details' and a.get('class') == 'more-products' for tag, a in nodes))
        self.assertIn('8 类产品', html)
        self.assertIn('分类 0、分类 1、分类 2等', html)
        self.assertNotIn('<测试品牌>', html)
        self.assertEqual(self.profile, before)

    def test_news_full_text_occurs_once_and_works_without_dialog_or_network(self):
        self.news(3)
        html = render_html(self.profile)
        for i in range(3):
            self.assertEqual(html.count(f'完整事实 {i}，不因摘要裁切而删除。'), 1)
            self.assertEqual(html.count(f'下一阶段计划 {i}'), 1)
        self.assertIn('class="news-list"', html)
        self.assertNotIn('news-track', html)
        self.assertNotIn('data-news-dialog', html)
        self.assertNotIn('data-news-prev', html)
        self.assertNotIn('<dialog', html)
        self.assertNotIn('阅读全文', html)
        self.assertIn('<noscript>', html)
        self.assertNotIn('主题示意', html)
        self.assertIn('渠道合作', html)
        self.assertIn('计划', html)
        self.assertLess(html.index('事件 2'), html.index('事件 0'))

    def test_news_has_static_original_source_links_and_preserves_references(self):
        self.news(1)
        public = publishable_profile(self.profile)
        public['sources'][0]['url'] = 'https://example.com/original?a=1&b=2'
        public['sources'][0]['type'] = 'official_news'
        html = render_html(public)
        news = html.split('id="news"', 1)[1].split('id="sources"', 1)[0]
        self.assertIn('href="https://example.com/original?a=1&amp;b=2"', news)
        self.assertIn('查看原文', news)
        self.assertIn('href="#source-1"', news)

    def test_news_deduplicates_public_links_and_omits_unsafe_or_internal_urls(self):
        self.news(1)
        public = publishable_profile(self.profile)
        source = public['sources'][0]
        public['sources'] = [dict(source, id='S1', type='official', url='https://www.iana.org/'),
                             dict(source, id='B', type='official', url='https://www.iana.org/'),
                             dict(source, id='C', type='supplementary', url=None),
                             dict(source, id='D', type='other', url='javascript:alert(1)')]
        public['developments']['items'][0]['source_ids'] = ['S1', 'B', 'C', 'D']
        html = render_html(public)
        news = html.split('id="news"', 1)[1].split('id="sources"', 1)[0]
        self.assertEqual(news.count('href="https://www.iana.org/"'), 1)
        self.assertNotIn('javascript:', news)
        for i in range(1, 5):
            self.assertIn(f'href="#source-{i}"', news)

    def test_reading_layout_has_overview_first_and_static_brand_shortcuts(self):
        self.profile['business']['brands'] = [self.brand(1)]
        html = render_html(self.profile)
        self.assertIn('class="reading-rail"', html)
        self.assertIn('class="report-layout container"', html)
        self.assertLess(html.index('id="overview"'), html.index('id="basic"'))
        self.assertIn('aria-label="品牌速览"', html)

    def test_empty_news_does_not_generate_nonfunctional_carousel(self):
        html = render_html(self.profile)
        # Ignore JS source; this checks actual controls.
        self.assertFalse(any('data-news-prev' in a for _, a in Nodes(html).nodes))
        self.assertIn('id="news"', html)

    def test_company_services_can_fold_without_brands(self):
        self.profile['business']['services'] = [dict(name=f'公司服务 {i}', description='合成交付',
            source_ids=['S1'], website='https://www.iana.org/') for i in range(8)]
        html = render_html(self.profile)
        self.assertIn('id="company-services-more"', html)
        self.assertIn('公司服务 7', html)
        self.assertEqual(sum(tag == 'article' and a.get('class') == 'business-card' for tag, a in Nodes(html).nodes), 8)

    def test_fixed_metrics_have_identity_finance_and_coverage_groups(self):
        html = render_html(self.profile)
        for group in ('identity-grid', 'finance-grid', 'coverage-grid'):
            self.assertTrue(any(a.get('class') == group for _, a in Nodes(html).nodes), group)
        self.assertEqual(sum('metric-' in a.get('id', '') and a.get('class') == 'metric' for _, a in Nodes(html).nodes), 10)

    def test_long_metric_scope_and_actual_period_are_preserved(self):
        scope = '按客户所在地统计，含港澳；' + '本项包含独立用途的真实范围说明。' * 5
        self.profile['basic_info'][7]['scope'] = scope
        public = publishable_profile(self.profile)
        html = render_html(public)
        self.assertIn(scope, html)
        self.assertIn('class="data-notes"', html)
        self.assertEqual(public['basic_info'][7]['scope'], scope)
        self.assertIn('2025 年全年', html)

    def test_empty_identity_placeholders_are_not_rendered_as_category_values(self):
        self.profile['input_context']['industry_level2'] = ''
        html = render_html(self.profile)
        self.assertNotIn('<dd>-</dd></div></dl>', html.split('company-classification')[-1].split('company-actions')[0])


if __name__ == '__main__':
    unittest.main()
