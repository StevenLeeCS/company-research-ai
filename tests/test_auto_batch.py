import json
import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from company_research.auto_batch import Coordinator, FILES, deliver, prepare, read, verify
from company_research.auto_runtime import CodexError, save_json
from test_release_v1 import v1_fixture


class FixtureCodex:
    def __init__(self):
        self.calls = []
        self.hit_quota = False

    async def invoke(self, folder, prompt, *, work=None, resume=None, on_event=None, **options):
        role = folder.name.split('-', 1)[1]
        session = resume or str(uuid4())
        self.calls.append((role, work.name if work else None, session))
        if on_event:
            on_event({'session': session})
        if role == 'dispatch':
            snapshot = json.loads(prompt.rsplit('\n', 1)[-1])
            return session, json.dumps({'dispatch': snapshot['pending'], 'accept': list(snapshot['verified']),
                                        'repair': list(snapshot['repairs'])})
        if role == 'quota':
            return session, 'READY'
        if role == 'review' and not self.hit_quota:
            self.hit_quota = True
            raise CodexError('quota', 'usage_limit_reached')
        if role == 'draft':
            entry = read(work / 'batch.json')['rows'][0]
            _, profile, process = v1_fixture(read(work / entry['task']))
            (work / entry['result']).write_text(json.dumps(profile), encoding='utf-8')
            (work / entry['process']).write_text(json.dumps(process), encoding='utf-8')
        return session, '已保存'


class AutomaticResearch(unittest.IsolatedAsyncioTestCase):
    async def test_quota_resume_keeps_draft_and_delivers_only_accepted_company(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / 'companies.csv'
            source.write_text('公司名称,官网,补充资料\n验证公司,https://www.iana.org/,SYNTHETIC_PRIVATE_MARKER\n'
                              '验证公司,https://www.iana.org/,\n缺官网,,\n待取消,https://example.com/,\n', encoding='utf-8')
            batch = base / 'run'
            prepare(source, batch, parallel=1, encoding='utf-8-sig')
            (batch / 'controls').mkdir()
            (batch / 'controls' / 'cancel.json').write_text('{"cancel": "company-004"}', encoding='utf-8')
            backend = FixtureCodex()
            original_pause = Coordinator.pause_quota

            def quota_without_wait(coordinator):
                original_pause(coordinator)
                self.assertFalse(list(batch.glob('*.zip')))
                coordinator.state['next_probe_at'] = time.time()
                coordinator.save()

            with patch.object(Coordinator, 'pause_quota', quota_without_wait):
                report = await Coordinator(batch, backend).run()
            self.assertEqual(report['status'], 'completed')
            self.assertEqual(report['counts'], {'partial': 1, 'duplicate': 1, 'invalid': 1, 'cancelled': 1})
            self.assertEqual([call[0] for call in backend.calls].count('quota'), 1)
            self.assertEqual([call for call in backend.calls if call[0] == 'draft'][0][1], 'company-001')
            self.assertEqual([call[0] for call in backend.calls].count('draft'), 1)
            self.assertEqual(len({call[2] for call in backend.calls if call[1]}), 1)
            self.assertEqual(set(read(batch / 'delivery/company-001/manifest.json')['files']), set(FILES))
            self.assertIn('delivery/company-001/profile.html', (batch / 'index.html').read_text(encoding='utf-8'))
            output = Path(report['archive'])
            self.assertEqual(output.name, 'run_成果.zip')
            with ZipFile(output) as archive:
                self.assertEqual(set(archive.namelist()), {
                    'index.html', '交付清单.csv', '上传网站/001_验证公司.html', '上传网站/001_验证公司.json',
                    '调研过程/001_验证公司.html', '调研过程/001_验证公司.json'})
                self.assertIsNone(archive.testzip())
                csv_text = archive.read('交付清单.csv').decode('utf-8-sig')
                self.assertEqual([row['交付状态'] for row in csv.DictReader(io.StringIO(csv_text))],
                                 ['部分资料缺失', '重复', '无效', '已取消'])
                self.assertNotIn('SYNTHETIC_PRIVATE_MARKER', csv_text)
                self.assertEqual(archive.read('上传网站/001_验证公司.json'),
                                 (batch / 'delivery/company-001/profile.json').read_bytes())
            archive_bytes = output.read_bytes()
            call_count = len(backend.calls)
            recovered = read(batch / 'state.json')
            recovered['status'] = 'packaging'
            recovered.pop('archive')
            save_json(batch / 'state.json', recovered)
            await Coordinator(batch, backend).run(resume=True)
            self.assertEqual(len(backend.calls), call_count)
            self.assertEqual(output.read_bytes(), archive_bytes)
            self.assertTrue(read(batch / 'state.json')['archive']['sha256'])

    async def test_pack_failure_retries_all_accepted_reports_without_codex(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / 'companies.csv'
            source.write_text('公司名称,官网,补充资料\n=公司甲,https://example.com/,合成资料\n'
                              '离线测试公司,https://example.net/,合成资料\n', encoding='utf-8')
            batch = base / '交付样例'
            state = prepare(source, batch, parallel=2, encoding='utf-8-sig', as_of='2026-11-26')
            self.assertFalse(list(batch.glob('*.zip')))
            for jid, job in state['jobs'].items():
                work = batch / 'work' / jid
                entry = read(work / 'batch.json')['rows'][0]
                _, profile, process = v1_fixture(read(work / entry['task']))
                save_json(work / entry['result'], profile)
                save_json(work / entry['process'], process)
                job['status'] = deliver(batch, jid, verify(batch, jid, job))
            save_json(batch / 'state.json', state)

            damaged = batch / 'delivery/company-002/profile.json'
            original = damaged.read_bytes()
            damaged.write_text('{}', encoding='utf-8')
            report = await Coordinator(batch, None).run(resume=True)
            self.assertEqual(report['status'], 'packaging_failed')
            self.assertFalse(list(batch.glob('*.zip')))
            self.assertFalse(list(batch.glob('.archive-*.tmp')))
            damaged.write_bytes(original)

            result = subprocess.run(
                [sys.executable, '-m', 'company_research', 'auto', 'resume', '--out-dir', str(batch),
                 '--codex', str(base / 'does-not-exist.exe')],
                capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report['status'], 'completed')
            with ZipFile(report['archive']) as archive:
                self.assertEqual(len(archive.namelist()), 10)
                csv_text = archive.read('交付清单.csv').decode('utf-8-sig')
                self.assertEqual(next(csv.DictReader(io.StringIO(csv_text)))['公司名称'], "'=公司甲")
            self.assertEqual(read(batch / 'state.json')['calls'], 0)


class Preparation(unittest.TestCase):
    def test_large_list_has_one_cutoff_and_material_bound_to_each_row(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / 'companies.csv'
            csv = '公司名称,官网,补充资料\n' + ''.join(f'样例{i},https://example.com/{i},{"仅第六百家公司" if i == 600 else ""}\n' for i in range(1, 601))
            source.write_bytes(csv.encode('gb18030'))
            root = base / 'batch'
            result = prepare(source, root, parallel=5, encoding='gb18030', as_of='2026-11-26')
            self.assertEqual(len(result['jobs']), 600)
            self.assertEqual((root / 'companies.csv').read_bytes(), source.read_bytes())
            for jid, material in (('company-001', ''), ('company-600', '仅第六百家公司')):
                batch = root / 'work' / jid
                manifest = read(batch / 'batch.json')
                task = read(batch / manifest['rows'][0]['task'])
                self.assertEqual(task['research_as_of'], '2026-11-26')
                self.assertEqual(task.get('supplementary_material', ''), material)
