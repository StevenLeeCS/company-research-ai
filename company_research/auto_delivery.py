"""Publish one standalone ZIP from a finished automatic batch."""

import csv
from hashlib import file_digest, sha256
from html import escape
import io
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .auto_runtime import replace
from .input import read_json


FILES = {'profile.json': '报告 JSON', 'profile.html': '报告 HTML',
         'process.json': '调研过程 JSON', 'process.html': '调研过程 HTML'}
ACCEPTED = {'completed', 'partial'}
UNDELIVERED = {
    'failed': '研究或复核未能通过验收',
    'cancelled': '任务已取消',
    'invalid': '名单中的公司信息无效',
    'duplicate': '名单中已有相同公司及官网',
}


def delivery_manifest(root, jid):
    directory = root / 'delivery' / jid
    manifest_path = directory / 'manifest.json'
    if manifest_path.resolve() != manifest_path:
        raise ValueError(f'{jid} 的交付清单路径无效')
    manifest = read_json(manifest_path)
    hashes = manifest.get('files')
    if (manifest.get('job') != jid or manifest.get('status') not in ('completed', 'partial')
            or not isinstance(hashes, dict) or set(hashes) != set(FILES)):
        raise ValueError(f'{jid} 的已交付成果清单不一致')
    return manifest


def checked_file(path, expected):
    if path.resolve() != path:
        raise ValueError(f'{path.parent.name} 的交付文件路径无效')
    content = path.read_bytes()
    if sha256(content).hexdigest() != expected:
        raise ValueError(f'{path.parent.name} 的已交付文件 {path.name} 内容已改变')
    return content


def archive_digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def csv_cell(value):
    # Keep company names and URLs literal when the manifest is opened in Excel.
    return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value


def write_bundle(archive, root, state, labels):
    def put(name, content):
        # Stable metadata lets a retry recognize an archive saved just before a shutdown.
        archive.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)

    cutoff = state['as_of']
    table = []
    headings = ('任务编号', '公司名称', '官网', '研究截至日', '交付状态', '未交付原因')
    csv_text = io.StringIO(newline='')
    writer = csv.writer(csv_text)
    writer.writerow([*headings, *FILES.values()])
    for jid, job in state['jobs'].items():
        if not re.fullmatch(r'company-[0-9]{3,}', jid):
            raise ValueError('成果清单包含无效的任务编号')
        status = job['status']
        paths = {}
        if status in ACCEPTED:
            manifest = delivery_manifest(root, jid)
            if manifest['status'] != status:
                raise ValueError(f'{jid} 的交付状态与批次记录不一致')
            company = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', job['name']).strip('. ')[:50] or '公司'
            stem = jid.removeprefix('company-') + '_' + company
            for filename in FILES:
                folder = '上传网站' if filename.startswith('profile.') else '调研过程'
                path = f'{folder}/{stem}{Path(filename).suffix}'
                put(path, checked_file(root / 'delivery' / jid / filename, manifest['files'][filename]))
                paths[filename] = path
        reason = UNDELIVERED.get(status, '')
        if status == 'failed' and job.get('transient_failures', 0) > 2:
            reason = '研究执行多次失败'
        cells = (jid, job['name'], job['website'], cutoff, labels[status], reason)
        writer.writerow([*(csv_cell(value) for value in cells), *(paths.get(key, '') for key in FILES)])
        links = ' · '.join(f'<a href="{quote(path)}">{FILES[key]}</a>' for key, path in paths.items())
        table.append('<tr>' + ''.join(f'<td>{escape(value)}</td>' for value in cells) + f'<td>{links}</td></tr>')
    columns = ''.join(f'<th scope="col">{value}</th>' for value in (*headings, '成果'))
    page = ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width"><title>公司研究交付清单</title><style>'
            'body{font:16px system-ui,sans-serif;margin:32px auto;max-width:1200px;padding:0 16px}'
            'div{overflow-x:auto}table{width:100%;border-collapse:collapse}'
            'th,td{text-align:left;padding:10px;border-bottom:1px solid #ddd}</style></head><body>'
            '<h1>公司研究交付清单</h1><p><a href="'
            + quote('交付清单.csv') + '">下载交付清单 CSV</a></p><div><table><thead><tr>'
            + columns + '</tr></thead><tbody>' + ''.join(table) + '</tbody></table></div></body></html>')
    put('index.html', page.encode('utf-8'))
    put('交付清单.csv', csv_text.getvalue().encode('utf-8-sig'))


def publish_archive(root, state, labels):
    destination = root / f'{root.name[:80] or "研究批次"}_成果.zip'
    if destination.is_symlink():
        raise ValueError('成果包路径指向其他位置')
    saved = state.get('archive') or {}
    if destination.exists() and saved.get('name') == destination.name:
        if archive_digest(destination) != saved.get('sha256'):
            raise ValueError('已有成果包的内容已改变，请移走该文件后再恢复打包')
        return saved
    with NamedTemporaryFile(dir=root, prefix='.archive-', suffix='.tmp', delete=False) as output:
        temporary = Path(output.name)
    try:
        with ZipFile(temporary, 'w') as archive:
            write_bundle(archive, root, state, labels)
        fingerprint = archive_digest(temporary)
        if destination.exists():
            if archive_digest(destination) != fingerprint:
                raise ValueError('已有同名成果包，请移走该文件后再恢复打包')
        else:
            replace(temporary, destination)
        return {'name': destination.name, 'sha256': fingerprint}
    finally:
        temporary.unlink(missing_ok=True)
