from copy import deepcopy
from datetime import date
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest

from company_research.batch import prepare_batch, export_batch
from company_research.guide import research_template
from company_research.html_render import render_html
from company_research.input import task_for_company
from company_research.publication import publishable_profile
from company_research.validation import validate_profile
from test_report_template import profile_fixture, process_fixture


def v1_fixture(task=None):
    task = task or task_for_company(
        {'name_zh': '离线测试公司', 'official_website': 'https://www.iana.org/'},
        {'input_path': '/not-present/offline.json', 'sha256': '0' * 64, 'kind': 'json'},
        as_of='2026-10-26', supplementary_material='SYNTHETIC_PRIVATE_MARKER')
    profile = profile_fixture(task)
    process = {'schema_version': '1.0', 'artifact_kind': 'company_research_process',
               'task_id': task['task_id'], 'research_as_of': task['research_as_of'],
               'research_process': process_fixture()}
    return task, profile, process


class Anchors(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.urls = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.urls.append(dict(attrs).get('href'))


class V1Contracts(unittest.TestCase):
    def setUp(self):
        self.task, self.profile, self.process = v1_fixture()

    def test_prepared_report_has_ten_slots_and_two_region_tables_without_process(self):
        template = research_template(self.task)
        self.assertEqual(len(template['basic_info']), 10)
        self.assertNotIn('research_process', template)
        self.assertEqual(len(template['global_presence']['market_regions']), 6)
        self.assertEqual(len(template['global_presence']['operating_regions']), 6)

    def test_valid_ten_item_report_is_accepted_and_extra_item_is_rejected(self):
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        self.profile['basic_info'].append({'key': 'extra', 'label': '多余指标', 'value': '-', 'source_ids': []})
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_calendar_revenues_require_last_full_year_and_matching_share_period(self):
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        for period in ({'start': '2026-01-01', 'end': '2026-06-30'},
                       {'start': '2024-01-01', 'end': '2024-12-31'},
                       {'start': '2025-01-01', 'end': '2025-12-31', 'basis': 'fiscal_year'}):
            with self.subTest(period=period):
                bad = deepcopy(self.profile)
                bad['basic_info'][5]['period'] = period
                self.assertFalse(validate_profile(self.task, bad)['ok'])
        self.profile['basic_info'][5].pop('period')
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_full_non_calendar_fiscal_year_is_accepted_but_half_year_is_not(self):
        for item in self.profile['basic_info']:
            if item['key'] not in ('revenue', 'international_revenue', 'international_revenue_share'):
                continue
            item['period'] = {'start': '2025-07-01', 'end': '2026-06-30', 'basis': 'fiscal_year'}
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        self.profile['basic_info'][7]['period']['start'] = '2026-01-01'
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_market_excludes_china_aliases_while_operating_sites_can_include_china(self):
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        for country in ('中国', '中国香港', '香港', 'China', 'PRC', '中国大陆'):
            with self.subTest(country=country):
                self.profile['global_presence']['market_regions'][0]['countries'] = [country]
                self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_empty_continents_are_hidden_and_tables_keep_order(self):
        for key in ('market_regions', 'operating_regions'):
            self.profile['global_presence'][key][2].update(countries=['-'], source_ids=[])
            self.profile['quality']['missing_fields'].append({'path': 'global_presence.' + key + '.非洲', 'reason': '离线资料缺失。'})
        html = render_html(publishable_profile(self.profile))
        self.assertIn('全球市场覆盖', html)
        self.assertIn('办公地、工厂与仓库', html)
        self.assertLess(html.index('全球市场覆盖'), html.index('办公地、工厂与仓库'))
        self.assertNotIn('<h4>非洲</h4>', html)

    def test_display_subset_does_not_lose_countries_or_claim_full_coverage(self):
        row = self.profile['global_presence']['market_regions'][0]
        row.update(countries=['日本', '韩国', '新加坡'], display_countries=['日本', '韩国'], coverage='partial')
        public = publishable_profile(self.profile)
        self.assertEqual(public['global_presence']['market_regions'][0]['countries'], ['日本', '韩国', '新加坡'])
        self.assertIn('部分国家/地区', render_html(public))
        self.assertIn('非完整覆盖名单', render_html(public))
        row['display_countries'] = ['美国']
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_only_category_link_is_clickable_and_names_are_escaped(self):
        self.profile['business']['brands'] = [{
            'name': '合成品牌', 'description': '合成产品分类。', 'source_ids': ['S1'],
            'industries': [{'level1': '消费品', 'level2': '测试'}], 'services': [],
            'products': [{'category': '喂哺器具', 'description': '仅为链接验收数据。', 'source_ids': ['S1'],
                          'series': [], 'website': 'https://www.iana.org/products',
                          'representative_products': [{'name': '<测试奶瓶>', 'website': 'https://www.iana.org/bottle?a=1&b=2'},
                                                      {'name': '无链接产品', 'website': None}]}]}]
        self.profile['quality']['missing_fields'].append({'path': 'business.brands[0].services', 'reason': '无服务资料。'})
        html = render_html(publishable_profile(self.profile))
        self.assertIn('https://www.iana.org/products', Anchors(html).urls)
        self.assertNotIn('https://www.iana.org/bottle?a=1&b=2', Anchors(html).urls)
        self.assertIn('&lt;测试奶瓶&gt;', html)
        self.assertIn('无链接产品', html)
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        self.profile['business']['brands'][0]['products'][0]['representative_products'][0]['website'] = 'javascript:alert(1)'
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_report_has_no_process_body_or_navigation(self):
        public = publishable_profile(self.profile)
        self.assertNotIn('research_process', public)
        html = render_html(public)
        self.assertNotIn('调研过程', html)
        self.assertNotIn('id="research-process"', html)
        self.assertNotIn('#research-process', Anchors(html).urls)

    def test_process_rejects_cross_company_references_and_dates(self):
        from company_research.validation import validate_process
        self.assertTrue(validate_process(self.task, self.profile, self.process)['ok'])
        for key, value in (('task_id', 'foreign-task'), ('research_as_of', '2025-10-26')):
            bad = deepcopy(self.process)
            bad[key] = value
            self.assertFalse(validate_process(self.task, self.profile, bad)['ok'])
        self.process['research_process']['summary'][0]['source_ids'] = ['NO_SOURCE']
        self.assertFalse(validate_process(self.task, self.profile, self.process)['ok'])

    def test_batch_requires_separate_process_and_exports_four_files_without_report_link(self):
        work = Path(__file__).resolve().parents[1] / '.local'
        work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as folder:
            base = Path(folder)
            source = base / 'company.json'
            source.write_text(json.dumps(self.task['company']), encoding='utf-8')
            material = base / 'material.txt'
            material.write_text('SYNTHETIC_PRIVATE_MARKER', encoding='utf-8')
            ready = prepare_batch(source, kind='json', out_dir=base / 'batch', supplementary_file=material)
            manifest = Path(ready['artifacts']['batch.json'])
            row = json.loads(manifest.read_text('utf-8'))['rows'][0]
            self.assertIn('process', row)
            task = json.loads((manifest.parent / row['task']).read_text('utf-8'))
            _, profile, process = v1_fixture(task)
            (manifest.parent / row['result']).write_text(json.dumps(profile), encoding='utf-8')
            self.assertFalse(export_batch(manifest)['ok'])
            self.assertEqual(list((manifest.parent / 'json').glob('*.json')), [])
            (manifest.parent / row['process']).write_text(json.dumps(process), encoding='utf-8')
            done = export_batch(manifest)
            self.assertTrue(done['ok'], done['errors'])
            self.assertEqual(len(list((manifest.parent / 'process/json').glob('*.json'))), 1)
            self.assertEqual(len(list((manifest.parent / 'process/html').glob('*.html'))), 1)
            report = next((manifest.parent / 'html').glob('*.html')).read_text('utf-8')
            standalone = next((manifest.parent / 'process/html').glob('*.html')).read_text('utf-8')
            self.assertNotIn('调研过程', report)
            self.assertIn('来源资料卡', standalone)
            self.assertNotIn('SYNTHETIC_PRIVATE_MARKER', standalone)
            self.assertTrue(export_batch(manifest)['ok'])
            previous = next((manifest.parent / 'json').glob('*.json')).read_bytes()
            process['research_process']['coverage'][0]['findings'] = '改变独立过程。'
            (manifest.parent / row['process']).write_text(json.dumps(process), encoding='utf-8')
            self.assertFalse(export_batch(manifest)['ok'])
            self.assertEqual(next((manifest.parent / 'json').glob('*.json')).read_bytes(), previous)

    def test_a_missing_process_only_blocks_its_own_company(self):
        work = Path(__file__).resolve().parents[1] / '.local'
        work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as folder:
            base = Path(folder)
            source = base / 'companies.csv'
            source.write_text('公司名称,官网,补充资料\n甲,https://www.iana.org/,合成资料\n乙,https://www.iana.org/,合成资料\n', encoding='utf-8')
            ready = prepare_batch(source, kind='csv', out_dir=base / 'batch')
            manifest = Path(ready['artifacts']['batch.json'])
            rows = json.loads(manifest.read_text('utf-8'))['rows']
            for index, row in enumerate(rows):
                task = json.loads((manifest.parent / row['task']).read_text('utf-8'))
                _, profile, process = v1_fixture(task)
                (manifest.parent / row['result']).write_text(json.dumps(profile), encoding='utf-8')
                if index:
                    (manifest.parent / row['process']).write_text(json.dumps(process), encoding='utf-8')
            done = export_batch(manifest)
            self.assertFalse(done['ok'])
            self.assertEqual(done['summary']['failed'], 1)
            self.assertEqual(done['summary']['partial'], 1)
            self.assertEqual([p.stem for p in (manifest.parent / 'json').glob('*.json')], ['002_乙'])
            self.assertEqual([p.stem for p in (manifest.parent / 'process/html').glob('*.html')], ['002_乙'])

    def test_process_path_cannot_point_at_another_company_or_input(self):
        work = Path(__file__).resolve().parents[1] / '.local'
        work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as folder:
            base = Path(folder)
            source = base / 'company.json'
            source.write_text(json.dumps(self.task['company']), encoding='utf-8')
            original = source.read_bytes()
            ready = prepare_batch(source, kind='json', out_dir=base / 'batch')
            manifest = Path(ready['artifacts']['batch.json'])
            value = json.loads(manifest.read_text('utf-8'))
            value['rows'][0]['process'] = '../company.json'
            manifest.write_text(json.dumps(value), encoding='utf-8')
            from company_research.errors import TaskError
            with self.assertRaises(TaskError):
                export_batch(manifest)
            self.assertEqual(source.read_bytes(), original)
