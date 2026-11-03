from copy import deepcopy
from datetime import date, timedelta
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest

from company_research.batch import prepare_batch, export_batch
from company_research.csv_input import parse_company_csv
from company_research.guide import research_template
from company_research.html_render import render_html
from company_research.input import normalize_company, today_shanghai
from company_research.publication import publishable_profile, publishable_research_process
from company_research.process_render import render_process_html
from company_research.research_process import process_template, sanitize_process
from company_research.source_policy import result_sanitizer
from company_research.validation import schema_issues, validate_profile, validate_process
from test_report_template import task_fixture, profile_fixture, process_fixture


class Markup(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


class ReportProcessTests(unittest.TestCase):
    def setUp(self):
        self.task = task_fixture()
        self.task['company'].update(name_en='CSV English', company_type='测试大类',
            industry_level1='测试一级', industry_level2='测试二级', logo_url='https://www.iana.org/logo.svg')
        self.profile = profile_fixture(self.task)
        self.document = process_template(self.task)
        self.document['research_process'] = process_fixture()

    def test_csv_header_aliases_preserve_identity_and_logo(self):
        raw = '公司名称,英文名,官网,大类,一级分类,二级分类,Logo URL\n测试,CSV English,https://www.iana.org/,A,B,C,https://www.iana.org/logo.svg\n'
        row = parse_company_csv(raw.encode('utf-8'))[0]
        self.assertEqual(row['error'], '')
        self.assertEqual(row['company']['name_en'], 'CSV English')
        self.assertEqual(row['company']['industry_level1'], 'B')
        self.assertEqual(row['company']['logo_url'], 'https://www.iana.org/logo.svg')
        with self.assertRaises(ValueError):
            parse_company_csv('公司名称,官网,一级行业,一级分类\n测试,https://www.iana.org/,B,C\n'.encode('utf-8'))

    def test_invalid_logo_is_rejected_instead_of_becoming_active_html(self):
        for url in ('javascript:alert(1)', 'data:image/svg+xml,<svg/>', 'file:///logo.png',
                    'https://u:p@www.iana.org/logo.png', 'https://www.iana.org/a\nb'):
            with self.subTest(url=url):
                with self.assertRaises(Exception) as exc:
                    normalize_company({'name_en': 'Test', 'official_website': 'https://www.iana.org/', 'logo_url': url})

                self.assertEqual(exc.exception.code, 'invalid_logo')

    def test_missing_header_fields_and_logo_do_not_break_report(self):
        self.profile['input_context'].update(logo_url='', name_en='', company_type='', industry_level1='', industry_level2='')
        html = render_html(publishable_profile(self.profile))
        self.assertFalse(any(tag == 'img' for tag, _ in Markup(html).tags))
        hero = html.split('<div class="company-hero">', 1)[1].split('<section class="profile-section"', 1)[0]
        self.assertNotIn('english-name', hero)
        self.assertNotIn('<dd>-</dd>', hero)

    def test_user_header_has_no_research_citations_but_body_keeps_evidence(self):
        for legal_name in (None, '另行核实的法定主体'):
            with self.subTest(legal_name=legal_name):
                if legal_name:
                    self.profile['entity']['legal_name_zh'] = legal_name
                    self.profile['basic_info'][0]['value'] = legal_name
                html = render_html(publishable_profile(self.profile))
                hero = html.split('<div class="company-hero">', 1)[1].split('<section class="profile-section"', 1)[0]
                self.assertIn('CSV English', hero)
                self.assertIn('测试大类', hero)
                self.assertNotIn('class="citations"', hero)
                if legal_name:
                    self.assertNotIn(legal_name, hero)
                    self.assertIn(legal_name, html.split('<section class="profile-section"', 1)[1])
                self.assertTrue(any(tag == 'a' and attrs.get('href') == '#source-1'
                                    for tag, attrs in Markup(html).tags))

    def test_individual_missing_header_fields_are_hidden_without_changing_input(self):
        self.profile['input_context'].update(name_zh='', name_en='English Only')
        html = render_html(publishable_profile(self.profile))
        self.assertIn('<h1>English Only</h1>', html)
        self.assertIn('<title>English Only｜企业百科</title>', html)
        self.profile['input_context'].update(name_zh='测试', name_en=' \t ',
            company_type=' ', industry_level1='\t', industry_level2='\n')
        html = render_html(publishable_profile(self.profile))
        self.assertNotIn('<span>英文名</span>-</p>', html)
        hero = html.split('<div class="company-hero">', 1)[1].split('<section class="profile-section"', 1)[0]
        self.assertEqual(hero.count('<dd>-</dd>'), 0)
        self.assertEqual(self.profile['input_context']['industry_level2'], '\n')

    def test_malformed_sources_are_validation_errors_instead_of_sanitizer_crashes(self):
        self.profile['sources'].append(None)
        clean = result_sanitizer('SYNTHETIC_PRIVATE_MARKER')(self.profile)
        self.assertFalse(validate_profile(self.task, clean)['ok'])

    def test_input_format_requires_independent_process_and_rejects_embedded_process(self):
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        self.profile['research_process'] = process_fixture()
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])
        self.profile.pop('research_process')
        self.profile['schema_version'] = '0.2'
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_process_skeleton_is_not_a_finished_process(self):
        self.assertFalse(validate_process(self.task, self.profile, process_template(self.task))['ok'])

    def test_process_checks_references_coverage_and_source_completeness(self):
        for mutation in ('unknown', 'duplicate', 'missing_note', 'coverage'):
            with self.subTest(mutation=mutation):
                value = deepcopy(self.document)
                process = value['research_process']
                if mutation == 'unknown': process['summary'][0]['source_ids'] = ['NO_SOURCE']
                if mutation == 'duplicate': process['source_notes'].append(deepcopy(process['source_notes'][0]))
                if mutation == 'missing_note': process['source_notes'] = []
                if mutation == 'coverage': process['coverage'].pop()
                self.assertFalse(validate_process(self.task, self.profile, value)['ok'])

    def test_read_source_needs_excerpt_or_a_specific_reason(self):
        self.profile['sources'].append({'id': 'S2', 'type': 'official', 'title': '合成测试来源',
                                        'url': 'https://www.iana.org/', 'accessed_on': today_shanghai()})
        note = {'source_id': 'S2', 'locator': '页面标题', 'excerpts': [],
                'summary': '仅用于测试页面的记录方式。', 'limitations': '合成示例。'}
        self.document['research_process']['source_notes'].append(note)
        result = validate_process(self.task, self.profile, self.document)
        self.assertIn('missing_excerpt_reason', {e['code'] for e in result['errors']})
        note['excerpt_note'] = '页面只有图片，无可可靠提取的文字摘录。'
        self.assertTrue(validate_process(self.task, self.profile, self.document)['ok'])

    def test_failed_sources_reject_future_dates_and_unsafe_links(self):
        failed = {'url': 'https://www.iana.org/not-read', 'attempted_on': today_shanghai(),
                  'reason': '读取失败。', 'handling': '使用其它已读取资料核对。'}
        self.document['research_process']['failed_sources'] = [failed]
        self.assertTrue(validate_process(self.task, self.profile, self.document)['ok'])
        failed['attempted_on'] = (date.fromisoformat(today_shanghai()) + timedelta(days=1)).isoformat()
        self.assertFalse(validate_process(self.task, self.profile, self.document)['ok'])
        failed['attempted_on'] = today_shanghai()
        for url in ('javascript:alert(1)', 'https://user:pass@www.iana.org/', 'https://example.com/'):
            failed['url'] = url
            self.assertFalse(validate_process(self.task, self.profile, self.document)['ok'])

    def test_standalone_process_is_escaped_private_and_has_working_local_citations(self):
        self.document['research_process']['summary'][0]['text'] = '<script>alert(1)</script>'
        self.document['research_process']['source_notes'][0].update(locator='D:/private/source.txt',
            excerpts=['PRIVATE_EXCERPT_FRAGMENT'], summary='SYNTHETIC_PRIVATE_MARKER')
        clean = sanitize_process(self.document, self.profile['sources'], 'SYNTHETIC_PRIVATE_MARKER')
        public = publishable_research_process(self.profile, clean)
        value = json.dumps(public, ensure_ascii=False)
        for private in ('SYNTHETIC_PRIVATE_MARKER', 'PRIVATE_EXCERPT_FRAGMENT', 'D:/private/source.txt'):
            self.assertNotIn(private, value)
        self.assertEqual(schema_issues('process-publication', public), [])
        html = render_process_html(public)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('<script>alert(1)</script>', html)
        self.assertIn('id="process-source-1"', html)
        self.assertIn('href="#process-source-1"', html)
        self.assertNotIn('href="#source-1"', html)

    def test_public_process_schema_rejects_arbitrary_data(self):
        public = publishable_research_process(self.profile, self.document)
        public['research_process']['internal_thoughts'] = 'not public'
        self.assertNotEqual(schema_issues('process-publication', public), [])
        public['research_process'].pop('internal_thoughts')
        public['input_context']['logo_url'] = 'javascript:alert(1)'
        self.assertNotEqual(schema_issues('process-publication', public), [])

    def test_invalid_report_keeps_a_sanitized_process_diagnostic(self):
        work = Path(__file__).resolve().parents[1] / '.local'
        work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as folder:
            base = Path(folder)
            source = base / 'company.json'
            source.write_text(json.dumps(self.task['company']), encoding='utf-8')
            material = base / 'material.txt'
            material.write_text('prefix PRIVATE_EXCERPT_FRAGMENT suffix', encoding='utf-8')
            ready = prepare_batch(source, kind='json', out_dir=base/'batch', supplementary_file=material)
            manifest = Path(ready['artifacts']['batch.json'])
            row = json.loads(manifest.read_text('utf-8'))['rows'][0]
            task = json.loads((manifest.parent/row['task']).read_text('utf-8'))
            document = process_template(task)
            document['research_process'] = process_fixture()
            document['research_process']['summary'][0]['text'] = 'PROCESS_RECORD_KEPT'
            document['research_process']['source_notes'][0].update(locator='D:/private/source.txt', excerpts=['PRIVATE_EXCERPT_FRAGMENT'])
            (manifest.parent/row['result']).write_text('{ invalid JSON PRIVATE_EXCERPT_FRAGMENT D:/private/source.txt', encoding='utf-8')
            (manifest.parent/row['process']).write_text(json.dumps(document), encoding='utf-8')
            self.assertFalse(export_batch(manifest)['ok'])
            failure = next((manifest.parent/row['result']).parent.glob('failure-*.json')).read_text('utf-8')
            self.assertIn('PROCESS_RECORD_KEPT', failure)
            self.assertNotIn('PRIVATE_EXCERPT_FRAGMENT', failure)
            self.assertNotIn('D:/private/source.txt', failure)

    def test_syntax_invalid_process_does_not_leak_private_fragments(self):
        work = Path(__file__).resolve().parents[1] / '.local'
        work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as folder:
            base = Path(folder)
            source = base / 'company.json'
            source.write_text(json.dumps(self.task['company']), encoding='utf-8')
            material = base / 'material.txt'
            material.write_text('prefix PRIVATE_EXCERPT_FRAGMENT suffix', encoding='utf-8')
            ready = prepare_batch(source, kind='json', out_dir=base/'batch', supplementary_file=material)
            manifest = Path(ready['artifacts']['batch.json'])
            row = json.loads(manifest.read_text('utf-8'))['rows'][0]
            task = json.loads((manifest.parent/row['task']).read_text('utf-8'))
            document = process_template(task)
            document['research_process'] = process_fixture()
            document['research_process']['source_notes'][0].update(locator='D:/private/source.txt', excerpts=['PRIVATE_EXCERPT_FRAGMENT'])
            (manifest.parent/row['result']).write_text(json.dumps(profile_fixture(task)), encoding='utf-8')
            broken = json.dumps(document)[:-1]
            process_path = manifest.parent/row['process']
            process_path.write_text(broken, encoding='utf-8')
            self.assertFalse(export_batch(manifest)['ok'])
            failure = next((manifest.parent/row['result']).parent.glob('failure-*.json')).read_text('utf-8')
            self.assertNotIn('PRIVATE_EXCERPT_FRAGMENT', failure)
            self.assertNotIn('D:/private/source.txt', failure)
            self.assertEqual(process_path.read_text('utf-8'), broken)

    def test_malformed_process_cards_remain_private_in_failure_snapshots(self):
        shapes = ('object', 'nested', 'serialized', 'process_list', 'numeric_id', 'sources_object')
        work = Path(__file__).resolve().parents[1] / '.local'
        work.mkdir(exist_ok=True)
        for shape in shapes:
            with self.subTest(shape=shape), tempfile.TemporaryDirectory(dir=work) as folder:
                base = Path(folder)
                source = base / 'company.json'
                source.write_text(json.dumps(self.task['company']), encoding='utf-8')
                material = base / 'material.txt'
                material.write_text('prefix PRIVATE_EXCERPT_FRAGMENT suffix', encoding='utf-8')
                ready = prepare_batch(source, kind='json', out_dir=base/'batch', supplementary_file=material)
                manifest = Path(ready['artifacts']['batch.json'])
                row = json.loads(manifest.read_text('utf-8'))['rows'][0]
                task = json.loads((manifest.parent/row['task']).read_text('utf-8'))
                profile = profile_fixture(task)
                document = process_template(task)
                document['research_process'] = process_fixture()
                note = document['research_process']['source_notes'][0]
                note.update(locator='D:/private/source.txt', excerpts=['PRIVATE_EXCERPT_FRAGMENT'])
                if shape == 'object': document['research_process']['source_notes'] = note
                elif shape == 'nested': document['research_process']['source_notes'] = {'cards': [note]}
                elif shape == 'serialized': document['research_process']['source_notes'] = json.dumps(note)
                elif shape == 'process_list': document['research_process'] = [note]
                elif shape == 'numeric_id': note['source_id'] = profile['sources'][0]['id'] = 123
                elif shape == 'sources_object': profile['sources'] = profile['sources'][0]
                (manifest.parent/row['result']).write_text(json.dumps(profile), encoding='utf-8')
                (manifest.parent/row['process']).write_text(json.dumps(document), encoding='utf-8')
                self.assertFalse(export_batch(manifest)['ok'])
                failure = next((manifest.parent/row['result']).parent.glob('failure-*.json')).read_text('utf-8')
                self.assertNotIn('PRIVATE_EXCERPT_FRAGMENT', failure)
                self.assertNotIn('D:/private/source.txt', failure)


if __name__ == '__main__':
    unittest.main()
