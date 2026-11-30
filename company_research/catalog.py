"""Browse published company reports and bundle selected batches for upload."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from html import escape
from pathlib import Path
import re
from shutil import copyfileobj
from tempfile import TemporaryFile
from urllib.parse import quote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from .auto_batch import FILES, LABELS
from .errors import TaskError
from .files import publish_files
from .input import parse_date, parse_json, read_json, start_url
from .validation import schema_issues


PUBLISHED = {'completed', 'partial'}
UPLOAD_FILES = ('profile.html', 'profile.json')
MANUAL_DIRS = {'profile.html': 'html', 'profile.json': 'json',
               'process.html': 'process/html', 'process.json': 'process/json'}


@dataclass(frozen=True)
class Report:
    batch: str
    name: str
    aliases: str
    website: str
    identity: tuple
    cutoff: str
    generated: str
    status: str
    files: dict
    hashes: dict


def batch_rows(batch, automatic):
    manifest = read_json(batch / ('state.json' if automatic else 'batch.json'))
    cutoff = manifest.get('as_of' if automatic else 'research_as_of')
    parse_date(cutoff, batch.name)
    rows = manifest.get('jobs' if automatic else 'rows')
    if automatic and isinstance(rows, dict):
        rows = [{'id': key, 'status': value.get('status')} if isinstance(value, dict) else {}
                for key, value in rows.items()]
    if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get('status'), str)
                                         or row['status'] not in LABELS for row in rows):
        raise TaskError('invalid_batch', batch.name, '批次清单缺少有效的公司状态。')
    return cutoff, rows


def report_for_row(batch, row, cutoff, automatic):
    identifier = row.get('id')
    pattern = r'company-[0-9]{3,}' if automatic else r'[0-9]{3,}_[^<>:"/\\|?*\x00-\x1f]+'
    if not isinstance(identifier, str) or not re.fullmatch(pattern, identifier):
        raise TaskError('invalid_report_path', batch.name, '已交付公司的编号无效。')
    hashes = {}
    if automatic:
        delivery = batch / 'delivery' / identifier
        manifest = delivery / 'manifest.json'
        if manifest.resolve() != manifest:
            raise TaskError('invalid_report_path', batch.name, '交付清单是路径别名。')
        published = read_json(manifest)
        hashes = published.get('files')
        if (published.get('job') != identifier or published.get('status') != row['status']
                or not isinstance(hashes, dict) or set(hashes) != set(FILES)):
            raise TaskError('invalid_delivery', batch.name, '自动批次的交付清单与公司状态不一致。')
        files = {filename: delivery / filename for filename in FILES}
    else:
        files = {filename: batch / folder / (identifier + Path(filename).suffix)
                 for filename, folder in MANUAL_DIRS.items()}
        recorded = row.get('artifacts')
        if not isinstance(recorded, dict) or any(recorded.get(name) != path.relative_to(batch).as_posix()
                                                for name, path in files.items()):
            raise TaskError('invalid_delivery', batch.name, '手动批次的交付清单与公开文件路径不一致。')
    for path in files.values():
        if path.resolve() != path or not path.is_file():
            raise TaskError('missing_delivery', batch.name, f'交付文件缺失或路径无效：{path.name}')
    content = files['profile.json'].read_bytes()
    digest = sha256(content).hexdigest()
    if automatic and digest != hashes['profile.json']:
        raise TaskError('changed_delivery', batch.name, '公开报告 JSON 与交付时的内容不一致。')
    if not automatic:
        hashes['profile.json'] = digest
    public = parse_json(content.decode('utf-8-sig'), files['profile.json'])
    if public.get('artifact_kind') != 'company_profile' or public.get('research_as_of') != cutoff:
        raise TaskError('invalid_public_report', batch.name, '公开报告类型或研究截至日与批次不一致。')
    company = public.get('input_context')
    if not isinstance(company, dict):
        raise TaskError('invalid_public_report', batch.name, '公开报告缺少公司信息。')
    names = [company.get(key, '') for key in ('name_zh', 'name_en')]
    website = company.get('official_website', '')
    if any(not isinstance(value, str) for value in [*names, website]):
        raise TaskError('invalid_public_report', batch.name, '公开报告的公司名称或官网无效。')
    names = [name.strip() for name in names if name.strip()]
    url = start_url(website)
    if not names or not url:
        raise TaskError('invalid_public_report', batch.name, '公开报告缺少公司名称或官网。')
    parts = urlsplit(url)
    identity = (names[0].casefold(), parts.hostname.removeprefix('www.'), parts.port,
                parts.path.rstrip('/'), parts.query)
    generated = public.get('generated_on')
    parse_date(generated, batch.name)
    return Report(batch.name, names[0], ' '.join(names[1:]), website, identity, cutoff, generated,
                  row['status'], files, hashes)


def scan(root, selected=()):
    if not root.is_dir():
        raise TaskError('missing_results', root, '成果目录不存在。请指定存放批次的目录。')
    reports, batches, problems = [], {}, []
    for batch in sorted(root.iterdir(), key=lambda path: path.name.casefold()):
        if selected and batch.name not in selected:
            continue
        try:
            if not batch.is_dir() or batch.resolve() != batch:
                continue
            automatic = (batch / 'state.json').is_file()
            if not automatic and not (batch / 'batch.json').is_file():
                continue
            cutoff, rows = batch_rows(batch, automatic)
        except (TaskError, OSError) as exc:
            problems.append({'code': getattr(exc, 'code', 'unreadable_batch'), 'path': batch.name,
                             'message': getattr(exc, 'message', '无法读取批次目录。')})
            continue
        batches[batch.name] = Counter(row['status'] for row in rows)
        for row in rows:
            if row['status'] in PUBLISHED:
                try:
                    reports.append(report_for_row(batch, row, cutoff, automatic))
                except (TaskError, OSError, UnicodeError) as exc:
                    problems.append({'code': getattr(exc, 'code', 'unreadable_delivery'),
                                     'path': f'{batch.name}/{row.get("id")}',
                                     'message': getattr(exc, 'message', '交付文件无法读取。')})
    return reports, batches, problems


def history_by_company(reports):
    history = defaultdict(list)
    for report in reports:
        history[report.identity].append(report)
    for versions in history.values():
        versions.sort(key=lambda report: (report.cutoff, report.generated, report.batch.casefold(),
                                          report.files['profile.json'].name), reverse=True)
    return sorted(history.values(), key=lambda versions: (versions[0].name.casefold(), versions[0].website))


def catalog_html(root, history, batches, problems):
    def links(report):
        anchors = ' · '.join(
            f'<a href="{quote(path.relative_to(root).as_posix())}">{FILES[name]}</a>'
            for name, path in report.files.items())
        return (f'<span>{report.cutoff} · {escape(report.batch)} · {LABELS[report.status]}</span>'
                f'<div class="links">{anchors}</div>')

    cards = []
    for versions in history:
        latest, *older = versions
        searchable = ' '.join(f'{report.name} {report.aliases} {report.website}' for report in versions)
        previous = ''.join(f'<li>{links(report)}</li>' for report in older)
        details = f'<details><summary>历史报告（{len(older)}）</summary><ul>{previous}</ul></details>' if older else ''
        cards.append(f'<article data-company="{escape(searchable)}"><h2>{escape(latest.name)}</h2>'
                     f'<p class="website">{escape(latest.website)}</p>{links(latest)}{details}</article>')
    listing = ''.join(f'<li>{escape(name)} · ' + ' · '.join(f'{LABELS[key]} {value}'
                      for key, value in counts.items()) + '</li>' for name, counts in batches.items())
    warning_items = ''.join(f'<li>{escape(item["path"])} · {escape(item["message"])}</li>' for item in problems)
    warnings = (f'<details><summary>读取问题（{len(problems)}）</summary><ul>{warning_items}</ul></details>'
                if problems else '')
    return rf"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>公司研究成果总目录</title><style>
body{{margin:0;background:#f5f6f8;color:#202a3a;font:16px/1.6 system-ui,sans-serif}}
main{{max-width:900px;margin:auto;padding:2rem 1rem}}h1{{margin:0 0 .4rem}}h2{{font-size:1.2rem;margin:0}}
input{{box-sizing:border-box;width:100%;font:inherit;padding:.6rem .8rem;border:1px solid #8490a3;border-radius:6px}}
article{{background:white;border:1px solid #d8dee7;border-radius:8px;padding:1rem;margin:.8rem 0}}
.website{{overflow-wrap:anywhere;color:#4e5b70;margin:.1rem 0 .6rem}}.links{{margin:.3rem 0}}
a{{color:#194d9d}}summary{{cursor:pointer}}li{{margin:.5rem 0}}
</style></head><body><main>
<h1>公司研究成果总目录</h1><p>{len(history)} 家公司 · {sum(map(len, history))} 份报告 · {len(batches)} 个批次</p>
<label for="query">搜索公司名称或官网</label><input type="search" id="query" autocomplete="off">
<details><summary>按批次查看状态</summary><ul>{listing}</ul></details>{warnings}
<p id="empty" role="status" hidden>没有匹配的公司。</p>
{''.join(cards) if cards else '<p>当前没有已交付报告。</p>'}
</main><script>
const field = document.getElementById('query');
const cards = [...document.querySelectorAll('[data-company]')];
const filter = () => {{
  const terms = field.value.toLowerCase().trim().split(/\s+/);
  for (const card of cards) {{
    card.hidden = !terms.every(term => card.dataset.company.toLowerCase().includes(term));
  }}
  document.getElementById('empty').hidden = !field.value.trim() || cards.some(card => !card.hidden);
}};
field.addEventListener('input', filter);
filter();
</script></body></html>
"""


def create_catalog(root):
    root = root.resolve()
    reports, batches, problems = scan(root)
    history = history_by_company(reports)
    artifacts = publish_files(root, {'catalog.html': catalog_html(root, history, batches, problems)}, [], replace=True)
    return {'ok': True, 'warnings': problems, 'artifacts': artifacts,
            'summary': {'companies': len(history), 'reports': len(reports), 'batches': len(batches)}}


def pack_reports(root, selected, output):
    root, output = root.resolve(), output.absolute()
    if output.suffix.lower() != '.zip' or output.exists():
        raise TaskError('invalid_pack_output', output, '请指定尚不存在的 .zip 文件。')
    reports, batches, problems = scan(root, set(selected))
    if problems:
        return {'ok': False, 'errors': problems}
    missing = set(selected) - batches.keys()
    if missing:
        raise TaskError('missing_batch', root, '未找到批次：' + '、'.join(sorted(missing)))
    history = history_by_company(reports)
    if not history:
        raise TaskError('no_reports', root, '所选批次暂无可上传的报告。')

    entries = []
    with TemporaryFile() as staged:
        with ZipFile(staged, 'w', compression=ZIP_DEFLATED) as archive:
            for sequence, (latest, *_) in enumerate(history, 1):
                company = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', latest.name).strip('. ')[:56] or '公司'
                stem = f'{sequence:03d}_{company}_{latest.cutoff}'
                names = []
                for filename in UPLOAD_FILES:
                    path = latest.files[filename]
                    if path.resolve() != path:
                        raise TaskError('invalid_report_path', latest.batch, '报告路径变成了别名。')
                    content = path.read_bytes()
                    if filename in latest.hashes and sha256(content).hexdigest() != latest.hashes[filename]:
                        raise TaskError('changed_delivery', latest.batch, '报告内容与交付时不一致。')
                    if filename == 'profile.json':
                        data = parse_json(content.decode('utf-8-sig'), path)
                        errors = schema_issues('publication', data, 'invalid_public_report')
                        if errors:
                            raise TaskError('invalid_public_report', latest.batch, '公开报告 JSON 未通过格式校验。')
                    name = stem + path.suffix
                    archive.writestr(name, content)
                    names.append(name)
                entries.append({'company': latest.name, 'website': latest.website, 'batch': latest.batch,
                                'research_as_of': latest.cutoff, 'files': names})
        staged.seek(0)
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            target = output.open('xb')
        except FileExistsError as exc:
            raise TaskError('invalid_pack_output', output, '上传包已存在，请使用新文件名。') from exc
        try:
            with target:
                copyfileobj(staged, target)
        except OSError:
            output.unlink(missing_ok=True)
            raise
    return {'ok': True, 'artifacts': {'upload.zip': str(output)}, 'reports': entries,
            'summary': {'batches': len(batches), 'reports': len(entries), 'files': 2 * len(entries),
                        'older_versions': len(reports) - len(entries)}}
