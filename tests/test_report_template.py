"""Contract checks for required research responses and public missing values."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from html_assertions import metric_value, metric_body

from company_research.batch import prepare_batch, export_batch
from company_research.guide import research_template
from company_research.html_render import render_html
from company_research.input import task_for_company, today_shanghai
from company_research.publication import publishable_profile
from company_research.validation import schema_issues, validate_profile


# Literal fixtures: the consumer must keep these responses even when data is missing.
METRICS = [
    ('legal_name', '法定主体或所属主体', '离线测试公司'),
    ('founded', '成立时间', 2001),
    ('headquarters', '总部', '测试市'),
    ('listing', '上市情况', '未上市'),
    ('employees', '员工人数', 100),
    ('revenue', '营业收入', 1200),
    ('current_year_revenue', '今年营业收入', '-'),
    ('international_revenue', '国际业务收入', 100),
    ('international_revenue_share', '国际收入占比', 8.33),
    ('sales_coverage', '销售覆盖国家及地区', '2个国家'),
]
CONTINENTS = ['亚洲', '欧洲', '非洲', '北美洲', '南美洲', '大洋洲']


def task_fixture():
    return task_for_company(
        {'name_zh': '离线测试公司', 'official_website': 'https://example.com/'},
        {'input_path': '/not-present/offline.json', 'sha256': '0' * 64, 'kind': 'json'},
        supplementary_material='SYNTHETIC_PRIVATE_MARKER',
    )


def process_fixture():
    return {
        'summary': [{'topic': '主体', 'text': '合成资料用于验证交付流程。', 'source_ids': ['S1']}],
        'source_notes': [{'source_id': 'S1', 'locator': '补充资料', 'excerpts': [],
                          'summary': '已采用整理后的合成事实。', 'limitations': '不公开补充原文。'}],
        'cross_checks': [],
        'coverage': [{'area': area, 'checked': '检查适用入口。', 'findings': '合成资料范围有限。',
                      'source_ids': ['S1']} for area in ('basic_info', 'business', 'global_presence', 'developments')],
        'limitations': [{'topic': '资料范围', 'description': '仅为合成测试数据。', 'source_ids': []}],
        'failed_sources': [],
    }


def profile_fixture(task):
    paragraph = {'text': '离线合成数据，仅验证程序行为，不是真实公司研究。', 'source_ids': ['S1']}
    return {
        'schema_version': '0.4', 'report_template': 'core-v4', 'task_id': task['task_id'],
        'artifact_kind': 'ai_research_result', 'production_method': 'upstream_ai_research',
        'generated_on': today_shanghai(), 'research_as_of': task['research_as_of'],
        'language': 'zh-CN', 'status': 'partial', 'input_context': task['company'],
        'reference': task['reference'],
        'entity': {'name_zh': '离线测试公司', 'scope': '离线合成主体', 'source_ids': ['S1']},
        'basic_info': [{'key': key, 'label': label, 'value': value, 'source_ids': [] if key == 'current_year_revenue' else ['S1'],
                       **({'period': {'start': str(int(task['research_as_of'][:4])-1) + '-01-01',
                                      'end': str(int(task['research_as_of'][:4])-1) + '-12-31'}}
                          if key in ('revenue', 'international_revenue', 'international_revenue_share') else {})}
                       for key, label, value in METRICS],
        'overview': {'paragraphs': [deepcopy(paragraph)]},
        'business': {'paragraphs': [deepcopy(paragraph)], 'brands': [], 'services': []},
        'global_presence': {
            'paragraphs': [deepcopy(paragraph)],
            'operating_regions': [
                {'region': region, 'countries': [country], 'source_ids': ['S1']}
                for region, country in zip(CONTINENTS, ['中国', '德国', '南非', '美国', '巴西', '澳大利亚'])
            ],
            'market_regions': [
                {'region': region, 'countries': [country], 'source_ids': ['S1']}
                for region, country in zip(CONTINENTS, ['日本', '德国', '南非', '美国', '巴西', '澳大利亚'])
            ],
        },
        'developments': {'window': dict(task['constraints']['window'], max_items=5), 'items': []},
        'sources': [{'id': 'S1', 'type': 'supplementary', 'title': '补充资料',
                     'url': None, 'accessed_on': today_shanghai()}],
        'quality': {'missing_fields': [
            {'path': 'basic_info.current_year_revenue', 'reason': '合成资料未提供当年累计收入。'},
            {'path': 'business', 'reason': '离线测试未提供品牌及服务资料。'},
            {'path': 'developments', 'reason': '离线测试未提供动态。'},
        ], 'conflicts': []},
    }


def missing_metric(profile, key):
    item = next(x for x in profile['basic_info'] if x['key'] == key)
    item.update(value='-', source_ids=[])
    for field in ('period', 'unit', 'display', 'as_of', 'scope', 'operator', 'statement_date'):
        item.pop(field, None)
    profile['quality']['missing_fields'].append(
        {'path': 'basic_info.' + key, 'reason': '已检查适用入口，未取得可确认的信息。'})
    return item


class RequiredReportTests(unittest.TestCase):
    def setUp(self):
        self.task = task_fixture()
        self.profile = profile_fixture(self.task)

    def codes(self, profile=None):
        return {x['code'] for x in validate_profile(self.task, profile or self.profile)['errors']}

    def test_prepared_skeleton_contains_required_responses_and_six_continents(self):
        template = research_template(self.task)
        self.assertEqual([x['key'] for x in template['basic_info']], [x[0] for x in METRICS])
        self.assertTrue(all(x['value'] == '-' and x['source_ids'] == [] for x in template['basic_info']))
        self.assertEqual([x['region'] for x in template['global_presence']['operating_regions']], CONTINENTS)
        self.assertTrue(all(x['countries'] == ['-'] for x in template['global_presence']['operating_regions']))
        self.assertFalse(validate_profile(self.task, template)['ok'])

    def test_each_core_response_cannot_be_silently_omitted(self):
        for key, _, _ in METRICS:
            with self.subTest(key=key):
                profile = deepcopy(self.profile)
                profile['basic_info'] = [x for x in profile['basic_info'] if x['key'] != key]
                self.assertFalse(validate_profile(self.task, profile)['ok'])

    def test_known_values_keep_types_units_dates_and_citations(self):
        revenue = next(x for x in self.profile['basic_info'] if x['key'] == 'revenue')
        revenue.update(unit='元人民币', display='1200元人民币',
                       period={'start': '2025-01-01', 'end': '2025-12-31'})
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        public = publishable_profile(self.profile)
        shown = next(x for x in public['basic_info'] if x['key'] == 'revenue')
        self.assertEqual(shown, dict(revenue, display='1,200元人民币'))
        self.assertEqual(revenue['display'], '1200元人民币')
        self.assertEqual(schema_issues('publication', public), [])

    def test_unknown_metric_exports_as_dash_without_units_or_citations(self):
        missing_metric(self.profile, 'international_revenue')
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        public = publishable_profile(self.profile)
        item = next(x for x in public['basic_info'] if x['key'] == 'international_revenue')
        self.assertEqual(item['value'], '-')
        self.assertEqual(item['source_ids'], [])
        self.assertEqual(metric_value(render_html(public), '国际业务收入'), '-')

    def test_unknown_metric_requires_specific_reason_and_no_fake_evidence(self):
        item = missing_metric(self.profile, 'international_revenue')
        self.profile['quality']['missing_fields'].pop()
        self.assertIn('missing_reason', self.codes())
        self.profile['quality']['missing_fields'].append({'path': 'basic_info.international_revenue', 'reason': '未取得资料。'})
        item['source_ids'] = ['S1']
        self.assertIn('placeholder_evidence', self.codes())

    def test_unknown_metric_cannot_hide_a_value_or_carry_stale_metadata(self):
        for extra in ({'display': '100亿元'}, {'unit': '元'}, {'operator': '>'},
                      {'as_of': '2025-12-31'}, {'scope': '某地区'}):
            with self.subTest(extra=extra):
                profile = deepcopy(self.profile)
                missing_metric(profile, 'revenue').update(extra)
                self.assertIn('placeholder_metadata', self.codes(profile))

    def test_null_and_duplicate_core_items_are_rejected(self):
        self.profile['basic_info'][0]['value'] = None
        self.assertIn('invalid_core_value', self.codes())
        self.profile['basic_info'][0]['value'] = METRICS[0][2]
        self.profile['basic_info'].append(deepcopy(self.profile['basic_info'][0]))
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_placeholder_must_keep_empty_source_field_and_partial_status(self):
        item = missing_metric(self.profile, 'employees')
        del item['source_ids']
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])
        item['source_ids'] = []
        self.profile['status'] = 'complete'
        self.assertIn('partial_status_required', self.codes())

    def test_complete_missing_report_preserves_all_slots_without_fake_facts(self):
        for key, _, _ in METRICS:
            missing_metric(self.profile, key)
        for section in ('overview', 'business', 'global_presence'):
            self.profile[section]['paragraphs'] = [{'text': '-', 'source_ids': []}]
            self.profile['quality']['missing_fields'].append({'path': section, 'reason': '离线测试未提供该类资料。'})
        for region in self.profile['global_presence']['operating_regions']:
            region.update(countries=['-'], source_ids=[])
        report = validate_profile(self.task, self.profile)
        self.assertTrue(report['ok'], report['errors'])
        public = publishable_profile(self.profile)
        self.assertEqual(schema_issues('publication', public), [])
        self.assertEqual([x['value'] for x in public['basic_info']], ['-'] * 10)
        html = render_html(public)
        for name in CONTINENTS:
            self.assertNotIn('<h4>' + name + '</h4><p>-</p>', html)

    def test_known_brand_requires_product_and_service_responses(self):
        brand = {'name': 'Offline Brand', 'description': '离线测试品牌。', 'source_ids': ['S1'],
                 'industries': [{'level1': '测试', 'level2': '测试业务'}], 'products': [], 'services': []}
        self.profile['business']['brands'] = [brand]
        self.profile['quality']['missing_fields'] = [x for x in self.profile['quality']['missing_fields'] if x['path'] != 'business']
        self.assertIn('missing_reason', self.codes())
        for group in ('products', 'services'):
            self.profile['quality']['missing_fields'].append({'path': 'business.brands[0].' + group, 'reason': '查后暂缺。'})
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        html = render_html(publishable_profile(self.profile))
        self.assertNotIn('<h4>主要产品</h4>', html)
        self.assertNotIn('<h4>主要服务</h4>', html)

    def test_template_marker_and_core_labels_cannot_be_changed_to_bypass_checks(self):
        self.profile.pop('report_template')
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])
        self.profile['report_template'] = 'core-v4'
        self.profile['basic_info'][5]['label'] = '营业收入（2025全年）'
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_six_continent_shape_and_global_country_uniqueness(self):
        for mutation in ('missing', 'alias', 'order', 'duplicate_country', 'empty'):
            with self.subTest(mutation=mutation):
                profile = deepcopy(self.profile)
                rows = profile['global_presence']['operating_regions']
                if mutation == 'missing': rows.pop()
                if mutation == 'alias': rows[0]['region'] = '中东'
                if mutation == 'order': rows.reverse()
                if mutation == 'duplicate_country': rows[1]['countries'] = ['中国']
                if mutation == 'empty': rows[1]['countries'] = []
                self.assertFalse(validate_profile(self.task, profile)['ok'])

    def test_unknown_continent_is_hidden_without_citation(self):
        row = self.profile['global_presence']['operating_regions'][2]
        row.update(countries=['-'], source_ids=[])
        self.profile['quality']['missing_fields'].append(
            {'path': 'global_presence.operating_regions.非洲', 'reason': '未取得非洲办公地址资料。'})
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        public = publishable_profile(self.profile)
        self.assertEqual(schema_issues('publication', public), [])
        self.assertNotIn('<h4>非洲</h4><p>-</p>', render_html(public))
        row.update(countries=['-', '南非'], source_ids=['S1'])
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_public_schema_checks_each_fixed_continent_country_list(self):
        for countries in ([], ['中国', '中国']):
            with self.subTest(countries=countries):
                public = publishable_profile(self.profile)
                public['global_presence']['operating_regions'][0]['countries'] = countries
                self.assertNotEqual(schema_issues('publication', public), [])

    def test_missing_overview_can_be_dash_but_known_paragraph_needs_evidence(self):
        self.profile['overview']['paragraphs'] = [{'text': '-', 'source_ids': []}]
        self.profile['quality']['missing_fields'].append({'path': 'overview', 'reason': '缺乏可核实的概览资料。'})
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        public = publishable_profile(self.profile)
        self.assertEqual(schema_issues('publication', public), [])
        self.assertIn('<p>-</p>', render_html(public))
        self.profile['overview']['paragraphs'][0]['text'] = '未经证据支持的陈述'
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_empty_business_and_news_are_visible_as_dash_not_fake_entries(self):
        self.profile['business']['paragraphs'] = []
        html = render_html(publishable_profile(self.profile))
        self.assertIn('id="business"', html)
        self.assertIn('id="news"', html)
        self.assertNotIn('datetime="-"', html)

    def test_old_task_and_template_are_rejected(self):
        self.task['schema_version'] = '0.1'
        self.task['constraints']['report_template'] = 'core-v1'
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_known_business_names_keep_evidence_when_description_is_missing(self):
        self.profile['business']['brands'] = [{
            'name': 'Known Brand', 'description': '-', 'source_ids': ['S1'],
            'industries': [{'level1': '测试行业', 'level2': '测试业务'}],
            'products': [{'category': 'Known Product', 'description': '-', 'source_ids': ['S1'],
                          'series': [], 'representative_products': []}],
            'services': [{'name': 'Known Brand Service', 'description': '-', 'source_ids': ['S1']}],
        }]
        self.profile['business']['services'] = [{'name': 'Known Company Service', 'description': '-', 'source_ids': ['S1']}]
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        html = render_html(publishable_profile(self.profile))
        for name in ('Known Brand', 'Known Product', 'Known Brand Service', 'Known Company Service'):
            suffix = '<sup class="citations">' if name == 'Known Brand' else '<span aria-hidden="true"> ↗</span></a><sup class="citations">'
            self.assertIn(name + suffix, html)
        self.assertNotIn('<p>-<sup', html)

    def test_placeholder_events_cannot_be_published(self):
        event = {'id': 'D1', 'title': '合成测试事项', 'summary': '只测试事件结构，不代表真实事项。',
                 'display_date': self.task['research_as_of'], 'event_date': self.task['research_as_of'],
                 'published_at': self.task['research_as_of'], 'date_basis': 'event_date',
                 'date_precision': 'day', 'date_note': '合成事件日期，不代表真实事项。',
                 'significance': '合成测试', 'status': 'reported', 'source_ids': ['S1']}
        for field in ('id', 'title', 'summary'):
            with self.subTest(field=field):
                bad = dict(event, **{field: '-'})
                self.profile['developments']['items'] = [bad]
                self.assertIn('unknown_development', self.codes())

    def test_batch_roundtrip_preserves_missing_values_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as directory:
            base = Path(directory)
            source = base / 'company.json'
            source.write_text(json.dumps({'name_zh': '离线测试公司', 'official_website': 'https://example.com/'}), encoding='utf-8')
            material = base / 'material.txt'
            material.write_text('SYNTHETIC_PRIVATE_MARKER', encoding='utf-8')
            prepared = prepare_batch(source, kind='json', out_dir=base / 'batch', supplementary_file=material)
            manifest_path = Path(prepared['artifacts']['batch.json'])
            manifest = json.loads(manifest_path.read_text('utf-8'))
            row = manifest['rows'][0]
            task = json.loads((manifest_path.parent / row['task']).read_text('utf-8'))
            self.assertEqual(task['constraints'].get('report_template'), 'core-v4')
            profile = profile_fixture(task)
            missing_metric(profile, 'revenue')
            result = manifest_path.parent / row['result']
            result.write_text(json.dumps(profile), encoding='utf-8')
            (manifest_path.parent / row['process']).write_text(json.dumps(dict(schema_version='1.0', artifact_kind='company_research_process', task_id=task['task_id'], research_as_of=task['research_as_of'], research_process=process_fixture())), encoding='utf-8')
            self.assertTrue(export_batch(manifest_path)['ok'])
            output = next((base / 'batch/json').glob('*.json'))
            previous = output.read_bytes()
            self.assertNotIn(b'SYNTHETIC_PRIVATE_MARKER', previous)
            self.assertEqual(json.loads(previous)['basic_info'][5]['value'], '-')
            self.assertTrue(export_batch(manifest_path)['ok'])
            profile['basic_info'][0]['value'] = '更名后的测试主体'
            result.write_text(json.dumps(profile), encoding='utf-8')
            self.assertFalse(export_batch(manifest_path)['ok'])
            self.assertEqual(output.read_bytes(), previous)


if __name__ == '__main__':
    unittest.main()
