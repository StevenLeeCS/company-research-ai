"""Delivery contracts for CSV identity and the public research appendix."""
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
from company_research.input import normalize_company, task_for_company, today_shanghai
from company_research.publication import publishable_profile
from company_research.source_policy import result_sanitizer
from company_research.validation import schema_issues, validate_profile
from test_report_template import task_fixture, profile_fixture, process_fixture


def new_fixture():
    task = task_fixture()
    task['schema_version'] = '0.2'
    task['constraints']['report_template'] = 'core-v2'
    task['company'].update(name_en='CSV English', company_type='测试大类',
                           industry_level1='测试一级', industry_level2='测试二级',
                           logo_url='https://www.iana.org/logo.svg')
    profile = profile_fixture(task)
    profile.update(schema_version='0.2', report_template='core-v2', research_process=process_fixture())
    return task, profile


class Markup(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


class ReportProcessTests(unittest.TestCase):
    def setUp(self):
        self.task, self.profile = new_fixture()

    def codes(self, value=None):
        return {e['code'] for e in validate_profile(self.task, value or self.profile)['errors']}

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

    def test_new_format_requires_process_and_does_not_accept_old_documents(self):
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        self.profile.pop('research_process')
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])
        self.profile['research_process'] = process_fixture()
        self.profile['schema_version'] = '0.1'
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_skeleton_provides_sections_but_is_not_a_finished_process(self):
        template = research_template(self.task)
        self.assertEqual(set(template['research_process']), set(process_fixture()))
        self.assertFalse(validate_profile(self.task, template)['ok'])

    def test_process_checks_references_coverage_and_source_completeness(self):
        for mutation in ('unknown', 'duplicate', 'missing_note', 'coverage'):
            with self.subTest(mutation=mutation):
                value = deepcopy(self.profile)
                process = value['research_process']
                if mutation == 'unknown': process['summary'][0]['source_ids'] = ['NO_SOURCE']
                if mutation == 'duplicate': process['source_notes'].append(deepcopy(process['source_notes'][0]))
                if mutation == 'missing_note': process['source_notes'] = []
                if mutation == 'coverage': process['coverage'].pop()
                self.assertFalse(validate_profile(self.task, value)['ok'])

    def test_read_source_needs_excerpt_or_a_specific_reason(self):
        self.profile['sources'].append({'id': 'S2', 'type': 'official', 'title': '合成测试来源',
                                        'url': 'https://www.iana.org/', 'accessed_on': today_shanghai()})
        note = {'source_id': 'S2', 'locator': '页面标题', 'excerpts': [],
                'summary': '仅用于测试页面的记录方式。', 'limitations': '合成示例。'}
        self.profile['research_process']['source_notes'].append(note)
        self.assertIn('missing_excerpt_reason', self.codes())
        note['excerpt_note'] = '页面只有图片，无可可靠提取的文字摘录。'
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        note['excerpts'] = ['Short source quotation.']
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])

    def test_failed_source_is_not_a_read_source_and_attempt_date_is_real(self):
        failed = {'url': 'https://www.iana.org/not-read', 'attempted_on': today_shanghai(),
                  'reason': '读取失败。', 'handling': '使用其它已读取资料核对。'}
        self.profile['research_process']['failed_sources'] = [failed]
        self.assertTrue(validate_profile(self.task, self.profile)['ok'])
        failed['attempted_on'] = (date.fromisoformat(today_shanghai()) + timedelta(days=1)).isoformat()
        self.assertIn('future_date', self.codes())
        failed['attempted_on'] = today_shanghai()
        failed['excerpts'] = ['Never read.']
        self.assertFalse(validate_profile(self.task, self.profile)['ok'])

    def test_header_uses_csv_values_and_appendix_is_in_same_html(self):
        self.profile['entity']['name_en'] = 'Research alternative'
        public = publishable_profile(self.profile)
        self.assertEqual(public['schema_version'], '3.0')
        self.assertEqual(public['input_context']['logo_url'], self.task['company']['logo_url'])
        self.assertEqual(public['research_process']['summary'], self.profile['research_process']['summary'])
        self.assertEqual(public['research_process']['source_notes'][0]['source_id'], 'S1')
        html = render_html(public)
        for value in ('CSV English', '测试大类', '测试一级', '测试二级', '资料要点索引', '交叉核对与取舍', '覆盖与剩余缺口'):
            self.assertIn(value, html)
        tags = Markup(html).tags
        details = [attrs for tag, attrs in tags if tag == 'details' and attrs.get('id') == 'research-process']
        self.assertEqual(len(details), 1)
        self.assertNotIn('open', details[0])
        self.assertTrue(any(tag == 'a' and attrs.get('href') == '#research-process' for tag, attrs in tags))
        self.assertTrue(any(tag == 'img' and attrs.get('src') == self.task['company']['logo_url'] for tag, attrs in tags))
        self.assertGreater(html.index('<details'), html.index('id="sources"'))
        self.assertNotIn('.md"', html)

    def test_missing_header_fields_and_logo_do_not_break_report(self):
        self.profile['input_context'].update(logo_url='', name_en='', company_type='', industry_level1='', industry_level2='')
        html = render_html(publishable_profile(self.profile))
        self.assertFalse(any(tag == 'img' for tag, _ in Markup(html).tags))
        self.assertIn('英文名', html)
        self.assertIn('一级分类', html)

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

    def test_individual_header_fields_display_dash_for_blank_text(self):
        self.profile['input_context'].update(name_zh='', name_en='English Only')
        html = render_html(publishable_profile(self.profile))
        self.assertIn('<h1>-</h1>', html)
        self.assertIn('<title>English Only｜企业百科</title>', html)
        self.profile['input_context'].update(name_zh='测试', name_en=' \t ',
            company_type=' ', industry_level1='\t', industry_level2='\n')
        html = render_html(publishable_profile(self.profile))
        self.assertIn('<span>英文名</span>-</p>', html)
        self.assertEqual(html.count('<dd>-</dd>'), 3)

    def test_process_is_escaped_and_does_not_publish_private_originals(self):
        process = self.profile['research_process']
        process['summary'][0]['text'] = '<script>alert(1)</script>'
        process['source_notes'][0].update(locator='D:/private/source.txt',
            excerpts=['SYNTHETIC_PRIVATE_MARKER'], summary='SYNTHETIC_PRIVATE_MARKER')
        clean = result_sanitizer('SYNTHETIC_PRIVATE_MARKER')(self.profile)
        public = publishable_profile(clean)
        text = json.dumps(public, ensure_ascii=False)
        self.assertNotIn('SYNTHETIC_PRIVATE_MARKER', text)
        self.assertNotIn('D:/private/source.txt', text)
        self.assertEqual(public['research_process']['source_notes'][0]['excerpts'], [])
        html = render_html(public)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('<script>alert(1)</script>', html)
        self.assertEqual(schema_issues('publication', public), [])

    def test_public_schema_rejects_arbitrary_process_data_and_bad_logo(self):
        public = publishable_profile(self.profile)
        public['research_process']['internal_thoughts'] = 'not a public field'
        self.assertNotEqual(schema_issues('publication', public), [])
        public['research_process'].pop('internal_thoughts')
        public['input_context']['logo_url'] = 'javascript:alert(1)'
        self.assertNotEqual(schema_issues('publication', public), [])

    def test_new_delivery_roundtrip_contains_only_json_and_html_public_files(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder:
            base = Path(folder)
            source = base / 'company.json'
            source.write_text(json.dumps(self.task['company']), encoding='utf-8')
            material = base / 'material.txt'
            material.write_text('SYNTHETIC_PRIVATE_MARKER', encoding='utf-8')
            ready = prepare_batch(source, kind='json', out_dir=base/'batch', supplementary_file=material)
            manifest = Path(ready['artifacts']['batch.json'])
            row = json.loads(manifest.read_text('utf-8'))['rows'][0]
            task = json.loads((manifest.parent/row['task']).read_text('utf-8'))
            profile = profile_fixture(task)
            profile.update(schema_version='0.2', report_template='core-v2', research_process=process_fixture())
            (manifest.parent/row['result']).write_text(json.dumps(profile), encoding='utf-8')
            report = export_batch(manifest)
            self.assertTrue(report['ok'], report['errors'])
            public = json.loads(next((manifest.parent/'json').glob('*.json')).read_text('utf-8'))
            self.assertIn('research_process', public)
            self.assertEqual(len(list((manifest.parent/'html').glob('*.html'))), 1)
            self.assertEqual(list(manifest.parent.rglob('调研过程.md')), [])

    def test_failed_draft_diagnostics_do_not_retain_private_source_cards(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder:
            base = Path(folder)
            source = base / 'company.json'
            source.write_text(json.dumps(self.task['company']), encoding='utf-8')
            material = base / 'material.txt'
            material.write_text('SYNTHETIC_PRIVATE_MARKER', encoding='utf-8')
            ready = prepare_batch(source, kind='json', out_dir=base/'batch', supplementary_file=material)
            manifest = Path(ready['artifacts']['batch.json'])
            row = json.loads(manifest.read_text('utf-8'))['rows'][0]
            task = json.loads((manifest.parent/row['task']).read_text('utf-8'))
            profile = profile_fixture(task)
            profile['status'] = 'invalid'
            profile['research_process']['source_notes'][0].update(
                locator='D:/private/source.txt', excerpts=['PRIVATE_EXCERPT_FRAGMENT'],
                summary='SYNTHETIC_PRIVATE_MARKER')
            result = manifest.parent/row['result']
            result.write_text(json.dumps(profile), encoding='utf-8')
            self.assertFalse(export_batch(manifest)['ok'])
            failure = next(result.parent.glob('failure-*.json')).read_text('utf-8')
            for private in ('SYNTHETIC_PRIVATE_MARKER', 'PRIVATE_EXCERPT_FRAGMENT', 'D:/private/source.txt'):
                self.assertNotIn(private, failure)

    def test_malformed_sources_are_validation_errors_instead_of_sanitizer_crashes(self):
        self.profile['sources'].append(None)
        clean = result_sanitizer('SYNTHETIC_PRIVATE_MARKER')(self.profile)
        self.assertFalse(validate_profile(self.task, clean)['ok'])

    def test_malformed_process_cards_are_private_in_failure_snapshots(self):
        shapes = ('object', 'nested', 'serialized', 'process_list', 'numeric_id', 'sources_object')
        for shape in shapes:
            with self.subTest(shape=shape), tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder:
                base = Path(folder)
                source = base/'company.json'
                source.write_text(json.dumps(self.task['company']), encoding='utf-8')
                material = base/'material.txt'
                material.write_text('prefix PRIVATE_EXCERPT_FRAGMENT suffix', encoding='utf-8')
                ready = prepare_batch(source, kind='json', out_dir=base/'batch', supplementary_file=material)
                manifest = Path(ready['artifacts']['batch.json'])
                row = json.loads(manifest.read_text('utf-8'))['rows'][0]
                task = json.loads((manifest.parent/row['task']).read_text('utf-8'))
                profile = profile_fixture(task)
                note = profile['research_process']['source_notes'][0]
                note.update(locator='D:/private/source.txt', excerpts=['PRIVATE_EXCERPT_FRAGMENT'])
                if shape == 'object': profile['research_process']['source_notes'] = note
                elif shape == 'nested': profile['research_process']['source_notes'] = {'cards': [note]}
                elif shape == 'serialized': profile['research_process']['source_notes'] = json.dumps(note)
                elif shape == 'process_list': profile['research_process'] = [note]
                elif shape == 'numeric_id':
                    note['source_id'] = profile['sources'][0]['id'] = 123
                elif shape == 'sources_object': profile['sources'] = profile['sources'][0]
                result = manifest.parent/row['result']
                result.write_text(json.dumps(profile), encoding='utf-8')
                self.assertFalse(export_batch(manifest)['ok'])
                failure = next(result.parent.glob('failure-*.json')).read_text('utf-8')
                self.assertNotIn('PRIVATE_EXCERPT_FRAGMENT', failure)
                self.assertNotIn('D:/private/source.txt', failure)


if __name__ == '__main__':
    unittest.main()
