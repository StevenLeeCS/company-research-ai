from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
import json
import sys
import unittest
from zipfile import ZipFile

from company_research.auto_batch import prepare, read, verify, deliver
from company_research.auto_runtime import save_json
from company_research.batch import export_batch, prepare_batch
from test_release_v1 import v1_fixture


def finished_batch(root, batch_name, cutoff, website, *, automatic=False):
    source = root / (batch_name + '.csv')
    source.write_text(f'公司名称,官网,补充资料\n离线测试公司,{website},合成资料\n', encoding='utf-8')
    batch = root / batch_name
    if automatic:
        state = prepare(source, batch, parallel=1, encoding='utf-8-sig', as_of=cutoff)
        work = batch / 'work/company-001'
    else:
        prepare_batch(source, kind='csv', out_dir=batch, as_of=cutoff)
        work = batch
    row = read(work / 'batch.json')['rows'][0]
    _, profile, process = v1_fixture(read(work / row['task']))
    save_json(work / row['result'], profile)
    save_json(work / row['process'], process)
    if not automatic:
        result = export_batch(batch / 'batch.json')
        assert result['ok'], result
        return batch / read(batch / 'batch.json')['rows'][0]['artifacts']['profile.json']
    jid = 'company-001'
    job = state['jobs'][jid]
    job['status'] = deliver(batch, jid, verify(batch, jid, job))
    save_json(batch / 'state.json', state)
    return batch / 'delivery' / jid / 'profile.json'


class CatalogCommands(unittest.TestCase):
    def test_history_and_upload_pairs_from_mixed_batches(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            oldest = finished_batch(root, '手动旧批次', '2026-10-12', 'https://example.com/')
            newest = finished_batch(root, '自动 #新批次', '2026-11-26', 'www.example.com', automatic=True)
            other = finished_batch(root, '同名其他主体', '2026-11-25', 'https://example.net/')
            broken = root / '损坏批次'
            broken.mkdir()
            (broken / 'batch.json').write_text('{', encoding='utf-8')

            def command(name, *args, expected=0):
                result = run([sys.executable, '-m', 'company_research', name, '--results-dir', str(root), *args],
                             text=True, encoding='utf-8', capture_output=True)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                return json.loads(result.stdout)

            catalog = command('catalog')
            self.assertEqual(catalog['summary'], {'companies': 2, 'reports': 3, 'batches': 3})
            self.assertTrue(catalog['warnings'])
            html = (root / 'catalog.html').read_text(encoding='utf-8')
            self.assertIn('搜索公司名称或官网', html)
            self.assertIn('历史报告', html)
            self.assertLess(html.index('2026-11-26'), html.index('2026-10-12'))
            self.assertIn('%23', html)

            zip_file = root / 'upload.zip'
            args = ('--batch', '手动旧批次', '--batch', '自动 #新批次', '--batch', '同名其他主体',
                    '--output', str(zip_file))
            packed = command('pack', *args)
            self.assertEqual(packed['summary'], {'batches': 3, 'reports': 2, 'files': 4, 'older_versions': 1})
            with ZipFile(zip_file) as archive:
                names = archive.namelist()
                self.assertEqual(len(names), 4)
                self.assertEqual({Path(name).stem for name in names if name.endswith('.json')},
                                 {Path(name).stem for name in names if name.endswith('.html')})
                self.assertTrue(all('/' not in name and 'process' not in name for name in names))
                profiles = {archive.read(name) for name in names if name.endswith('.json')}
                self.assertEqual(profiles, {newest.read_bytes(), other.read_bytes()})
                self.assertNotIn(oldest.read_bytes(), profiles)

            original_zip = zip_file.read_bytes()
            command('pack', *args, expected=2)
            self.assertEqual(zip_file.read_bytes(), original_zip)
            empty = root / 'invalid.zip'
            command('pack', '--batch', '损坏批次', '--output', str(empty), expected=2)
            self.assertFalse(empty.exists())

    def test_incomplete_or_changed_delivery_is_reported_without_replacing_older_version(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            oldest = finished_batch(root, '旧', '2026-10-12', 'example.com')
            newest = finished_batch(root, '新', '2026-11-26', 'example.com', automatic=True)
            newest.write_text(oldest.read_text(encoding='utf-8'), encoding='utf-8')
            target = root / 'broken.zip'
            result = run([sys.executable, '-m', 'company_research', 'pack', '--results-dir', str(root),
                          '--batch', '旧', '--batch', '新', '--output', str(target)],
                         text=True, encoding='utf-8', capture_output=True)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertFalse(target.exists())
