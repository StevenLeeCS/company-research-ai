from copy import deepcopy
from html.parser import HTMLParser
import unittest

from company_research import __version__
from company_research.html_render import render_html
from company_research.process_render import render_process_html
from company_research.publication import publishable_profile, publishable_research_process
from company_research.validation import schema_issues
from test_release_v1 import v1_fixture
from html_assertions import metric_body


class GeneratorMeta(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.generators = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'meta' and attrs.get('name') == 'generator':
            self.generators.append(attrs.get('content', ''))


class ReaderCopy(unittest.TestCase):
    def setUp(self):
        self.task, self.profile, self.process = v1_fixture()

    def metric(self, key, profile=None):
        return next(item for item in (profile or self.profile)['basic_info'] if item['key'] == key)

    def cell(self, key, public):
        label = self.metric(key, public)['label']
        return metric_body(render_html(public), label)

    def test_exact_statistical_date_is_shown_once_and_scope_keeps_the_population(self):
        self.metric('employees').update(as_of='2026-06-30', scope='截至2026-06-30；集团全球全职员工')
        public = publishable_profile(self.profile)
        self.assertEqual(self.metric('employees', public)['scope'], '集团全球全职员工')
        self.assertEqual(self.cell('employees', public).count('2026-06-30'), 1)

    def test_exact_year_annotation_deduplicates_but_keeps_region_and_calculation_flag(self):
        self.metric('international_revenue').update(scope='2025年全年；中国内地以外，含港澳；计算值')
        public = publishable_profile(self.profile)
        self.assertEqual(self.metric('international_revenue', public)['scope'], '中国内地以外，含港澳；计算值')
        cell = self.cell('international_revenue', public)
        self.assertEqual(cell.count('2025'), 1)
        self.assertIn('中国内地以外，含港澳；计算值', cell)

    def test_exact_fiscal_annotation_deduplicates_without_losing_fiscal_boundaries(self):
        item = self.metric('revenue')
        item.update(period={'start': '2025-07-01', 'end': '2026-06-30', 'basis': 'fiscal_year'},
                    scope='财年2025-07-01至2026-06-30 · 集团合并收入，未经审计')
        public = publishable_profile(self.profile)
        self.assertEqual(self.metric('revenue', public)['scope'], '集团合并收入，未经审计')
        cell = self.cell('revenue', public)
        self.assertEqual(cell.count('2025-07-01'), 1)
        self.assertEqual(cell.count('2026-06-30'), 1)
        self.assertIn('财年', cell)

    def test_sales_summary_deduplicates_only_generated_fragments_and_keeps_presale_state(self):
        countries = ['德国', '法国', '英国', '日本', '美国', '澳大利亚']
        self.metric('sales_coverage').update(value=countries, scope=(
            '已核实6个境外市场；非完整覆盖名单；部分国家/地区：德国、法国、英国、日本、美国；'
            '澳大利亚面向当地客户开放预售，尚未确认交付'))
        public = publishable_profile(self.profile)
        self.assertEqual(self.metric('sales_coverage', public)['scope'], '澳大利亚面向当地客户开放预售，尚未确认交付')
        cell = self.cell('sales_coverage', public)
        self.assertEqual(cell.count('已核实6个境外市场'), 1)
        self.assertEqual(cell.count('非完整覆盖名单'), 1)
        self.assertEqual(cell.count('部分国家/地区'), 1)
        self.assertIn('尚未确认交付', cell)
        self.assertEqual(self.metric('sales_coverage', public)['value'], countries)

    def test_scope_with_only_generated_context_can_be_omitted_from_publication(self):
        self.metric('employees').update(as_of='2026-06-30', scope='截至 2026-06-30')
        public = publishable_profile(self.profile)
        self.assertNotIn('scope', self.metric('employees', public))
        self.assertEqual(self.metric('employees', public)['as_of'], '2026-06-30')
        self.assertEqual(self.cell('employees', public).count('2026-06-30'), 1)
        self.assertEqual(schema_issues('publication', public), [])

    def test_similar_date_phrase_with_extra_meaning_is_not_deleted(self):
        note = '2025年全年（未经审计）；2025年并表范围包含新收购业务；中国内地以外，含港澳'
        self.metric('revenue')['scope'] = note
        public = publishable_profile(self.profile)
        self.assertEqual(self.metric('revenue', public)['scope'], note)
        self.assertIn(note, self.cell('revenue', public))

    def test_long_explanations_and_negative_facts_are_not_automatically_cut_or_removed(self):
        note = '部分目的地不配送液体树脂；预售订单尚未完成交付。' + '按客户所在地统计，地区口径与收货地址不同。' * 5
        self.metric('sales_coverage')['scope'] = note
        self.profile['business']['paragraphs'] = [{'text': '不将合作方视为旗下品牌。部分国家不配送液体树脂。', 'source_ids': ['S1']}]
        public = publishable_profile(self.profile)
        self.assertEqual(self.metric('sales_coverage', public)['scope'], note)
        self.assertIn(note, self.cell('sales_coverage', public))
        self.assertEqual(public['business']['paragraphs'], self.profile['business']['paragraphs'])

    def test_plain_date_cannot_be_removed_without_matching_structured_date(self):
        self.metric('employees')['scope'] = '截至2026-06-30；集团全职员工'
        public = publishable_profile(self.profile)
        self.assertEqual(self.metric('employees', public)['scope'], self.metric('employees')['scope'])

    def test_deduplication_preserves_middle_dots_in_names_and_remaining_punctuation(self):
        for note, expected in (
            ('截至 2026-06-30；路易·威登集团全职员工', '路易·威登集团全职员工'),
            ('截至2026-06-30；路易 · 威登集团;全职员工', '路易 · 威登集团;全职员工'),
            ('截至2026-06-30 · 集团全职员工；含境外员工;不含实习生', '集团全职员工；含境外员工;不含实习生'),
        ):
            with self.subTest(note=note):
                self.metric('employees').update(as_of='2026-06-30', scope=note)
                public = publishable_profile(self.profile)
                self.assertEqual(self.metric('employees', public)['scope'], expected)
                self.assertIn(expected, self.cell('employees', public))

    def test_amount_equal_to_a_year_does_not_hide_the_structured_period(self):
        self.metric('revenue')['value'] = 2025
        cell = self.cell('revenue', publishable_profile(self.profile))
        self.assertIn('2025 年全年', cell)

    def test_input_process_and_fact_fields_are_unchanged_and_renders_are_consistent(self):
        item = self.metric('revenue')
        item.update(unit='CNY', scope='2025 年全年；集团合并收入')
        self.process['research_process']['cross_checks'] = [{
            'topic': '收入换算', 'description': '原披露以千元计，乘1000换算为元。',
            'resolution': '采用一致币种和合并范围。', 'source_ids': ['S1']}]
        before, process_before = deepcopy(self.profile), deepcopy(self.process)
        public = publishable_profile(self.profile)
        for key in ('value', 'unit', 'source_ids', 'period'):
            self.assertEqual(self.metric('revenue', public)[key], item[key])
        self.assertEqual(render_html(self.profile), render_html(public))
        self.assertEqual(render_html(public), render_html(deepcopy(public)))
        process = publishable_research_process(self.profile, self.process)
        self.assertEqual(process['research_process']['cross_checks'], process_before['research_process']['cross_checks'])
        self.assertNotIn('原披露以千元计', render_html(public))
        self.assertIn('原披露以千元计', render_process_html(process))
        self.assertEqual(self.profile, before)
        self.assertEqual(self.process, process_before)

    def test_both_html_documents_record_runtime_version_only_in_metadata(self):
        report = render_html(publishable_profile(self.profile))
        process = render_process_html(publishable_research_process(self.profile, self.process))
        for html in (report, process):
            with self.subTest(document='report' if html == report else 'process'):
                values = GeneratorMeta(html).generators
                self.assertEqual(len(values), 1)
                self.assertIn('company-research-toolkit/' + __version__, values[0])
                self.assertNotIn('company-research-toolkit/' + __version__, html.split('<body', 1)[1].split('>', 1)[1])


if __name__ == '__main__':
    unittest.main()
