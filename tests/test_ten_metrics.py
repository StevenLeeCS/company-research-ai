"""Ten-slot report and bounded country presentation contracts."""
from copy import deepcopy
import unittest

from company_research.guide import research_template
from company_research.html_render import render_html
from company_research.publication import publishable_profile
from company_research.validation import validate_profile, schema_issues
from test_release_v1 import v1_fixture


COUNTRIES = ['德国', '法国', '英国', '意大利', '西班牙', '葡萄牙', '荷兰', '比利时',
             '瑞士', '奥地利', '波兰', '捷克', '丹麦', '瑞典', '挪威', '芬兰']


def ten_fixture():
    task, profile, process = v1_fixture()
    task['schema_version'] = profile['schema_version'] = '0.4'
    task['constraints']['report_template'] = profile['report_template'] = 'core-v4'
    if not any(x['key'] == 'current_year_revenue' for x in profile['basic_info']):
        profile['basic_info'].insert(6, {'key': 'current_year_revenue', 'label': '今年营业收入',
            'value': '-', 'source_ids': []})
        profile['quality']['missing_fields'].append({'path': 'basic_info.current_year_revenue',
                                                   'reason': '未取得当年已披露累计收入。'})
    return task, profile, process


class TenMetricContracts(unittest.TestCase):
    def setUp(self):
        self.task, self.profile, self.process = ten_fixture()

    def metric(self, key):
        return next(x for x in self.profile['basic_info'] if x['key'] == key)

    def codes(self):
        return {x['code'] for x in validate_profile(self.task, self.profile)['errors']}

    def current(self, start='2026-01-01', end='2026-09-30', **fields):
        item = self.metric('current_year_revenue')
        item.update(value=900, unit='元人民币', period={'start': start, 'end': end},
                    statement_date='2026-10-26', source_ids=['S1'])
        item.update(fields)
        return item

    def test_prepared_and_published_ten_slots_keep_full_year_and_current_year_separate(self):
        template = research_template(self.task)
        keys = [x['key'] for x in template['basic_info']]
        self.assertEqual(len(keys), 10)
        self.assertEqual(keys[5:9], ['revenue', 'current_year_revenue',
                                   'international_revenue', 'international_revenue_share'])
        self.current()
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        public = publishable_profile(self.profile)
        self.assertEqual(public['schema_version'], '5.0')
        self.assertEqual(public['report_template'], 'core-v4')
        self.assertEqual(schema_issues('publication', public), [])
        item = next(x for x in public['basic_info'] if x['key'] == 'current_year_revenue')
        self.assertEqual(item['statement_date'], '2026-10-26')
        html = render_html(public)
        self.assertIn('今年营业收入', html)
        self.assertIn('2026-01-01 至 2026-09-30', html)
        self.assertEqual(self.metric('revenue')['period']['end'], '2025-12-31')

    def test_current_revenue_accepts_disclosed_cumulative_quarter_half_and_nine_months(self):
        for end in ['2026-03-31', '2026-06-30', '2026-09-30']:
            with self.subTest(end=end):
                self.current(end=end)
                self.assertTrue(validate_profile(self.task, self.profile)['ok'])

    def test_current_revenue_rejects_standalone_quarter_prior_year_and_future_period(self):
        for start, end in [('2026-04-01', '2026-06-30'), ('2025-01-01', '2025-09-30'),
                           ('2026-01-01', '2026-10-28')]:
            with self.subTest(start=start, end=end):
                self.current(start, end)
                self.assertIn('current_revenue_period', self.codes())

    def test_current_disclosure_date_is_required_and_not_later_than_cutoff_or_before_period_end(self):
        item = self.current()
        for day in (None, '2026-10-27', '2026-09-01'):
            with self.subTest(day=day):
                item.pop('statement_date', None)
                if day:
                    item['statement_date'] = day
                self.assertIn('current_revenue_disclosure', self.codes())

    def test_current_fiscal_year_starts_after_last_full_fiscal_year(self):
        for key in ('revenue', 'international_revenue', 'international_revenue_share'):
            self.metric(key)['period'] = {'start': '2025-07-01', 'end': '2026-06-30', 'basis': 'fiscal_year'}
        item = self.current('2026-07-01', '2026-09-30')
        item['period'].update(basis='fiscal_year', fiscal_year_end='2027-06-30')
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        item['period']['start'] = '2025-07-01'
        self.assertIn('current_revenue_period', self.codes())

    def test_current_fiscal_year_is_valid_even_when_previous_year_annual_report_is_not_yet_public(self):
        for key in ('revenue', 'international_revenue', 'international_revenue_share'):
            self.metric(key)['period'] = {'start': '2024-07-01', 'end': '2025-06-30', 'basis': 'fiscal_year'}
        item = self.current('2026-07-01', '2026-09-30')
        item['period'].update(basis='fiscal_year', fiscal_year_end='2027-06-30')
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        current = next(x for x in publishable_profile(self.profile)['basic_info'] if x['key'] == 'current_year_revenue')
        self.assertEqual(current['period']['fiscal_year_end'], '2027-06-30')

    def test_just_ended_fiscal_year_is_not_current_even_in_its_first_new_week(self):
        from company_research.report_template import financial_period_issues
        from datetime import date
        for key in ('revenue', 'international_revenue', 'international_revenue_share'):
            self.metric(key)['period'] = {'start': '2024-07-01', 'end': '2025-06-30', 'basis': 'fiscal_year'}
        item = self.current('2025-07-01', '2026-06-30', statement_date='2026-07-01')
        item['period'].update(basis='fiscal_year', fiscal_year_end='2026-06-30')
        codes = {e['code'] for e in financial_period_issues(self.profile, date(2026, 7, 3))}
        self.assertIn('current_revenue_period', codes)

    def test_current_income_uses_the_same_calendar_or_fiscal_basis_as_annual_income(self):
        item = self.current('2026-07-01', '2026-09-30')
        item['period'].update(basis='fiscal_year', fiscal_year_end='2027-06-30')
        self.assertIn('current_revenue_period', self.codes())
        for key in ('revenue', 'international_revenue', 'international_revenue_share'):
            self.metric(key)['period'] = {'start': '2025-07-01', 'end': '2026-06-30', 'basis': 'fiscal_year'}
        self.current('2026-01-01', '2026-09-30')
        self.assertIn('current_revenue_period', self.codes())

    def test_week_based_fiscal_calendar_keeps_explicit_current_year_boundaries(self):
        for key in ('revenue', 'international_revenue', 'international_revenue_share'):
            self.metric(key)['period'] = {'start': '2024-07-01', 'end': '2025-06-29', 'basis': 'fiscal_year'}
        item = self.current('2026-06-29', '2026-09-27')
        item['period'].update(basis='fiscal_year', fiscal_year_end='2027-06-27')
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])

    def test_week_based_fiscal_year_can_start_on_january_first_without_being_calendar_year(self):
        from company_research.report_template import financial_period_issues
        from datetime import date
        for key in ('revenue', 'international_revenue', 'international_revenue_share'):
            self.metric(key)['period'] = {'start': '2028-01-03', 'end': '2028-12-31', 'basis': 'fiscal_year'}
        item = self.current('2029-01-01', '2029-07-01', statement_date='2029-07-02')
        item['period'].update(basis='fiscal_year', fiscal_year_end='2029-12-30')
        self.assertEqual(financial_period_issues(self.profile, date(2029, 7, 16)), [])

    def test_unknown_current_income_is_an_explicit_gap_and_not_a_validation_block(self):
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        public = publishable_profile(self.profile)
        item = next(x for x in public['basic_info'] if x['key'] == 'current_year_revenue')
        self.assertEqual(item['value'], '-')
        self.assertIn('<dt>今年营业收入</dt><dd>-', render_html(public))

    def test_old_nine_slot_version_is_distinct_and_rejected_for_new_tasks(self):
        self.profile['schema_version'] = '0.3'
        self.profile['report_template'] = 'core-v3'
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_large_basic_list_keeps_all_values_but_only_shows_five_country_examples(self):
        item = self.metric('sales_coverage')
        item.update(value=COUNTRIES)
        public = publishable_profile(self.profile)
        result = next(x for x in public['basic_info'] if x['key'] == 'sales_coverage')
        self.assertEqual(result['value'], COUNTRIES)
        self.assertEqual(result['display'], '已核实16个境外市场')
        self.assertEqual(result['display_countries'], COUNTRIES[:5])
        cell = render_html(public).split('<dt>销售覆盖国家及地区</dt><dd>')[1].split('</dd>')[0]
        self.assertIn('已核实16个境外市场', cell)
        for name in COUNTRIES[:5]:
            self.assertIn(name, cell)
        for name in COUNTRIES[5:]:
            self.assertNotIn(name, cell)
        self.assertEqual(item['value'], COUNTRIES)
        self.assertNotIn('display_countries', item)

    def test_small_basic_list_has_no_count_prefix_or_redundant_example_line(self):
        self.metric('sales_coverage').update(value=COUNTRIES[:5])
        html = render_html(self.profile)
        cell = html.split('<dt>销售覆盖国家及地区</dt><dd>')[1].split('</dd>')[0]
        self.assertTrue(cell.startswith('、'.join(COUNTRIES[:5]) + '<sup'))
        self.assertNotIn('部分国家/地区', cell)

    def test_each_region_table_caps_presentation_at_ten_without_losing_json_countries(self):
        for group in ('market_regions', 'operating_regions'):
            self.profile['global_presence'][group][1].update(countries=COUNTRIES, coverage='partial')
        public = publishable_profile(self.profile)
        for group in ('market_regions', 'operating_regions'):
            row = public['global_presence'][group][1]
            self.assertEqual(row['countries'], COUNTRIES)
            self.assertEqual(row['display_countries'], COUNTRIES[:10])
        global_html = render_html(public).split('id="global"')[1].split('id="news"')[0]
        self.assertIn('展示部分国家/地区', global_html)
        self.assertNotIn('主要国家/地区', global_html)
        for name in COUNTRIES[10:]:
            self.assertNotIn(name, global_html)

    def test_selected_subsets_are_preserved_and_invalid_or_excessive_subsets_rejected(self):
        metric = self.metric('sales_coverage')
        metric.update(value=COUNTRIES, display_countries=COUNTRIES[-5:])
        row = self.profile['global_presence']['market_regions'][1]
        row.update(countries=COUNTRIES, display_countries=COUNTRIES[-10:])
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        public = publishable_profile(self.profile)
        self.assertEqual(public['basic_info'][-1]['display_countries'], COUNTRIES[-5:])
        self.assertEqual(public['global_presence']['market_regions'][1]['display_countries'], COUNTRIES[-10:])
        for countries in (COUNTRIES[:6], ['中国'], ['未核实国家']):
            metric['display_countries'] = countries
            self.assertFalse(validate_profile(self.task, self.profile)['ok'])
        metric['display_countries'] = COUNTRIES[:5]
        row['display_countries'] = COUNTRIES[:11]
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_disclosed_lower_bound_and_examples_preserve_qualification(self):
        self.metric('sales_coverage').update(value='50多个国家及地区', display='50多个国家及地区',
            display_countries=['日本', '德国', '美国'])
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        result = publishable_profile(self.profile)
        self.assertEqual(result['basic_info'][-1]['display'], '50多个国家及地区')
        cell = render_html(result).split('<dt>销售覆盖国家及地区</dt><dd>')[1].split('</dd>')[0]
        self.assertIn('50多个国家及地区', cell)
        self.assertIn('日本、德国、美国', cell)

    def test_malaysian_presale_market_retains_the_commercial_status_note(self):
        self.metric('sales_coverage').update(value=['马来西亚'], scope='面向当地客户开放预售，尚未确认交付。')
        self.profile['global_presence']['market_regions'][0]['countries'] = ['马来西亚']
        self.profile['global_presence']['paragraphs'] = [{
            'text': '合成验收：马来西亚已面向当地客户开放预售，尚未确认交付。', 'source_ids': ['S1']}]
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        public = publishable_profile(self.profile)
        self.assertEqual(public['global_presence']['market_regions'][0]['countries'], ['马来西亚'])
        self.assertIn('尚未确认交付', render_html(public))

    def test_exhibition_only_country_can_stay_in_context_without_becoming_market_coverage(self):
        self.profile['global_presence']['paragraphs'] = [{
            'text': '合成验收：在马来西亚参加展示，未确认预售、渠道启动或销售。', 'source_ids': ['S1']}]
        public = publishable_profile(self.profile)
        countries = [name for row in public['global_presence']['market_regions'] for name in row['countries']]
        self.assertNotIn('马来西亚', countries)
        self.assertIn('参加展示', render_html(public))

    def test_fixed_slot_schemas_validate_types_and_limits_instead_of_ignoring_them(self):
        for field, bad in [('unit', 100), ('display_countries', ['德国'] * 6), ('source_ids', 'S1')]:
            with self.subTest(field=field):
                profile = deepcopy(self.profile)
                profile['basic_info'][-1][field] = bad
                self.assertNotEqual(schema_issues('profile', profile), [])
