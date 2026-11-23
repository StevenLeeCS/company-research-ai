from copy import deepcopy
import unittest

from company_research.html_render import render_html
from company_research.publication import publishable_profile
from company_research.validation import schema_issues
from test_release_v1 import v1_fixture
from test_ten_metrics import COUNTRIES
from html_assertions import metric_value, metric_body


class DisplayPresentation(unittest.TestCase):
    def setUp(self):
        self.task, self.profile, self.process = v1_fixture()

    def metric(self, key):
        return next(item for item in self.profile['basic_info'] if item['key'] == key)

    def assert_display(self, key, fields, expected, html_expected=None):
        self.metric(key).update(fields)
        if key == 'current_year_revenue':
            self.metric(key).update(source_ids=['S1'], period={'start': '2026-01-01', 'end': '2026-06-30'},
                                    statement_date='2026-08-29')
        before = deepcopy(self.profile)
        public = publishable_profile(self.profile)
        item = next(item for item in public['basic_info'] if item['key'] == key)
        self.assertEqual(item.get('display'), expected)
        self.assertEqual(item['value'], before['basic_info'][list(public['basic_info']).index(item)]['value'])
        self.assertEqual(schema_issues('publication', public), [])
        for html in (render_html(public), render_html(self.profile)):
            self.assertEqual(metric_value(html, item['label']), html_expected or expected)
        self.assertEqual(self.profile, before)

    def test_cimc_financial_display_uses_readable_amounts_and_percent(self):
        for key, fields, expected in (
            ('revenue', {'value': 156611446000, 'unit': 'CNY'}, '1,566.11亿元人民币'),
            ('current_year_revenue', {'value': 78913080000, 'unit': 'CNY'}, '789.13亿元人民币'),
            ('international_revenue', {'value': 74582661000, 'unit': 'CNY'}, '745.83亿元人民币'),
            ('international_revenue_share', {'value': 47.62, 'unit': '%'}, '47.62%'),
        ):
            with self.subTest(key=key):
                self.assert_display(key, fields, expected)

    def test_yuan_units_and_decimal_strings_are_normalized_without_changing_values(self):
        for value, unit, expected in (
            (156611446, '人民币千元', '1,566.11亿元人民币'),
            ('156,611,446', '千元', '1,566.11亿元人民币'),
            (12.5, '万元人民币', '12.5万元人民币'),
            ('2.50亿元人民币', None, '2.5亿元人民币'),
            (1234.5, '人民币元', '1,234.5元人民币'),
            (0, 'CNY', '0元人民币'),
            (-12500, 'RMB', '-1.25万元人民币'),
        ):
            with self.subTest(value=value, unit=unit):
                self.metric('revenue').pop('unit', None)
                self.metric('revenue').pop('display', None)
                self.assert_display('revenue', {'value': value, **({'unit': unit} if unit else {})}, expected)

    def test_rounding_does_not_show_a_nonzero_amount_as_zero(self):
        self.assert_display('revenue', {'value': 0.001, 'unit': '元'}, '0.001元人民币')

    def test_unknown_currency_and_complex_text_are_preserved_without_guessing(self):
        for fields, expected in (
            ({'value': 123456, 'unit': '未注明币种'}, '123456 未注明币种'),
            ({'value': '收入约1亿元，包含其他业务'}, '收入约1亿元，包含其他业务'),
            ({'value': 123456}, '123456'),
            ({'value': 123456, 'unit': 'CNY', 'display': '约12.35万元人民币（含其他业务）'}, '约12.35万元人民币（含其他业务）'),
        ):
            with self.subTest(fields=fields):
                item = self.metric('revenue')
                for key in ('unit', 'display'):
                    item.pop(key, None)
                item.update(fields)
                before = deepcopy(self.profile)
                html = render_html(publishable_profile(self.profile))
                self.assertEqual(metric_value(html, '营业收入'), expected)
                self.assertEqual(self.profile, before)

    def test_foreign_currency_is_formatted_without_exchange_conversion(self):
        self.assert_display('revenue', {'value': 1234567.89, 'unit': 'USD'}, '1,234,567.89美元', '123.46万美元')
        self.metric('revenue').pop('display', None)
        self.assert_display('revenue', {'value': 12.5, 'unit': '万港元'}, '125,000港元', '12.5万港元')

    def test_qualifiers_survive_formatting_in_json_and_html(self):
        for operator, expected in (('~', '约1亿元人民币'), ('>', '超过1亿元人民币'),
                                   ('>=', '至少1亿元人民币'), ('<', '少于1亿元人民币')):
            with self.subTest(operator=operator):
                self.assert_display('revenue', {'value': 100000000, 'unit': 'CNY', 'operator': operator}, expected)
        self.metric('revenue').pop('operator', None)
        self.assert_display('revenue', {'value': '约100000000', 'unit': 'CNY'}, '约1亿元人民币')

    def test_existing_simple_display_keeps_its_qualification(self):
        self.assert_display('revenue', {'value': 100000000, 'unit': 'CNY', 'display': '超过100000000 CNY'}, '超过1亿元人民币')

    def test_percent_rounding_and_qualification_are_consistent(self):
        self.assert_display('international_revenue_share', {'value': 47.6227395, 'unit': '%', 'operator': '~'}, '约47.62%')
        self.metric('international_revenue_share').pop('operator', None)
        self.assert_display('international_revenue_share', {'value': '超过47.62%'}, '超过47.62%')

    def test_percentage_without_explicit_unit_does_not_guess_a_scale(self):
        item = self.metric('international_revenue_share')
        item.update(value=0.4762, display='47.62%')
        public = publishable_profile(self.profile)
        self.assertEqual(public['basic_info'][-2]['display'], '47.62%')
        self.assertEqual(metric_value(render_html(public), '国际收入占比'), '47.62%')
        item.pop('display')
        public = publishable_profile(self.profile)
        self.assertNotIn('display', public['basic_info'][-2])
        self.assertEqual(metric_value(render_html(public), '国际收入占比'), '0.4762')

    def test_partial_sales_count_is_explicitly_a_research_subset(self):
        self.metric('sales_coverage').update(value=COUNTRIES)
        before = deepcopy(self.profile)
        public = publishable_profile(self.profile)
        item = public['basic_info'][-1]
        self.assertEqual(item['display'], '已核实16个境外市场')
        self.assertEqual(item['value'], COUNTRIES)
        cell = metric_body(render_html(public), '销售覆盖国家及地区')
        self.assertIn('非完整覆盖名单', cell)
        self.assertEqual(cell.count('非完整覆盖名单'), 1)
        self.assertIn('、'.join(COUNTRIES[:5]), cell)
        for name in COUNTRIES[5:]:
            self.assertNotIn(name, cell)
        self.assertEqual(self.profile, before)

    def test_reported_total_is_not_replaced_by_number_of_examples(self):
        self.metric('sales_coverage').update(value='50多个国家及地区', display_countries=COUNTRIES[:3])
        public = publishable_profile(self.profile)
        cell = metric_body(render_html(public), '销售覆盖国家及地区')
        self.assertTrue(cell.startswith('50多个国家及地区'))
        self.assertNotIn('已核实3', cell)
        self.assertNotIn('非完整覆盖名单', cell)

    def brand(self, products=None, services=None):
        return {'name': '合成品牌', 'description': '仅用于展示验收。', 'source_ids': ['S1'],
                'website': 'https://www.iana.org/parent-info',
                'industries': [{'level1': '测试', 'level2': '测试'}],
                'products': products or [], 'services': services or []}

    def test_empty_subsections_are_hidden_without_deleting_brand_or_json_responses(self):
        self.profile['business']['brands'] = [self.brand()]
        public = publishable_profile(self.profile)
        html = render_html(public)
        self.assertIn('<h3>合成品牌</h3>', html)
        self.assertNotIn('<h4>主要产品</h4>', html)
        self.assertNotIn('<h4>主要服务</h4>', html)
        self.assertEqual(public['business']['brands'][0]['products'], [])
        self.assertEqual(public['business']['brands'][0]['services'], [])
        self.assertEqual(len(public['basic_info']), 10)
        self.assertEqual(metric_value(html, '今年营业收入'), '-')

    def test_brand_link_label_is_neutral_and_product_navigation_stays_at_title(self):
        product = {'category': '合成产品', 'description': '合成用途。', 'source_ids': ['S1'],
                   'website': 'https://www.iana.org/category', 'series': [],
                   'representative_products': [{'name': '代表产品', 'website': 'https://www.iana.org/detail'}]}
        self.profile['business']['brands'] = [self.brand(products=[product])]
        html = render_html(self.profile)
        self.assertIn('品牌资料<span', html)
        self.assertNotIn('品牌官网', html)
        self.assertIn('href="https://www.iana.org/parent-info"', html)
        self.assertIn('<h4>主要产品</h4>', html)
        self.assertNotIn('<h4>主要服务</h4>', html)
        self.assertIn('<h5><a class="text-link" href="https://www.iana.org/category"', html)
        self.assertNotIn('href="https://www.iana.org/detail"', html)

    def test_region_notes_distinguish_missing_coverage_and_truncated_display(self):
        for group in ('market_regions', 'operating_regions'):
            row = self.profile['global_presence'][group][1]
            for countries, coverage, expected in (
                (COUNTRIES[:2], 'complete', ''),
                (COUNTRIES[:2], 'partial', '非完整覆盖名单'),
                (COUNTRIES, 'complete', '展示部分国家/地区'),
                (COUNTRIES, 'partial', '展示部分国家/地区，非完整覆盖名单'),
            ):
                with self.subTest(group=group, coverage=coverage, count=len(countries)):
                    row.update(countries=countries, coverage=coverage)
                    public = publishable_profile(self.profile)
                    html = render_html(public).split('id="global"')[1].split('id="news"')[0]
                    if group == 'operating_regions':
                        html = html.split('办公地、工厂与仓库')[1]
                    else:
                        html = html.split('办公地、工厂与仓库')[0]
                    region = html.split('<h4>欧洲</h4>')[1].split('</article>')[0]
                    self.assertEqual(region.count('<small>'), bool(expected))
                    if expected:
                        self.assertIn('<small>（' + expected + '）</small>', region)
                    self.assertEqual(public['global_presence'][group][1]['countries'], countries)

    def test_reordering_a_full_region_list_is_not_display_truncation(self):
        row = self.profile['global_presence']['market_regions'][1]
        row.update(countries=COUNTRIES[:3], display_countries=COUNTRIES[:3][::-1], coverage='complete')
        html = render_html(self.profile).split('id="global"')[1].split('办公地、工厂与仓库')[0]
        region = html.split('<h4>欧洲</h4>')[1].split('</article>')[0]
        self.assertNotIn('<small>', region)
        self.assertIn('、'.join(COUNTRIES[:3][::-1]), region)


if __name__ == '__main__':
    unittest.main()
