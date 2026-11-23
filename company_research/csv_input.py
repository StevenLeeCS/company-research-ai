"""Read-only company CSV parsing with row validation."""

import csv
import io
from urllib.parse import urlsplit

from .errors import TaskError
from .input import FIELDS, normalize_company, start_url

MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_CSV_ROWS = 1000
csv.field_size_limit(MAX_CSV_BYTES)
ALIASES = {**FIELDS, **{key: key for key in FIELDS.values()},
           '公司名称': 'name_zh', '中文名': 'name_zh', '英文名': 'name_en', '英文名称': 'name_en',
           '官网': 'official_website', '公司类型': 'company_type',
           '一级分类': 'industry_level1', '二级分类': 'industry_level2',
           'Logo': 'logo_url', 'logo': 'logo_url', 'LOGO': 'logo_url',
           'Logo链接': 'logo_url', 'Logo地址': 'logo_url',
           '补充资料': 'supplementary_material', 'supplementary_material': 'supplementary_material'}


def checked_company(company):
    try:
        result = normalize_company(company)
        if not result['official_website'].strip():
            raise ValueError('官方网站不能为空。')
        start_url(result['official_website'])
        return result
    except TaskError as exc:
        raise ValueError(str(exc)) from exc


def parse_company_csv(raw: bytes, encoding='utf-8-sig') -> list[dict]:
    if len(raw) > MAX_CSV_BYTES:
        raise ValueError('CSV 不能超过 5 MB。')
    if encoding not in ('utf-8-sig', 'gb18030'):
        raise ValueError('请选择 UTF-8 或 GB18030 编码。')
    try:
        reader = csv.reader(io.StringIO(raw.decode(encoding).lstrip('\ufeff'), newline=''), strict=True)
        headers = [value.strip() for value in next(reader)]
        mapped = [ALIASES.get(header) for header in headers]
        known = [field for field in mapped if field]
        if len(set(headers)) != len(headers) or len(set(known)) != len(known):
            raise ValueError('CSV 表头重复，或多个表头对应同一个公司字段。')
        if not {'name_zh', 'name_en'} & set(known) or 'official_website' not in known:
            raise ValueError('CSV 需要公司名称和官网列，例如「中文简称」与「官方网站」。')
        results, seen = [], set()
        for number, values in enumerate(reader, 1):
            if not values or all(not value.strip() for value in values):
                continue
            if len(results) >= MAX_CSV_ROWS:
                raise ValueError('一次最多导入 1000 条公司记录，请拆分文件。')
            company = {field: values[index] for index, field in enumerate(mapped) if field and index < len(values)}
            material = company.pop('supplementary_material', '')
            company = {field: company.get(field, '') for field in FIELDS.values()}
            error, error_code = '', ''
            try:
                if len(values) != len(headers):
                    raise ValueError('字段数量与表头不一致。')
                checked_company(company)
                url = urlsplit(start_url(company['official_website']))
                host = url.hostname.lower().removeprefix('www.')
                identity = (company['name_zh'].strip().casefold(), company['name_en'].strip().casefold(),
                            host, url.port, url.path.rstrip('/'), url.query)
                if identity in seen:
                    error_code = 'duplicate'
                    raise ValueError('本文件中已有相同名称与官网的记录，重复行不参与研究。')
                seen.add(identity)
            except ValueError as exc:
                error = str(exc)
                error_code = error_code or 'invalid'
            results.append({'record_number': number, 'company': company, 'supplementary_material': material, 'error': error, 'error_code': error_code})
        if not results:
            raise ValueError('CSV 中没有公司记录。')
        return results
    except UnicodeError as exc:
        raise ValueError('文件编码不匹配，请切换 UTF-8 / GB18030 后重新导入。') from exc
    except (csv.Error, StopIteration) as exc:
        raise ValueError('CSV 为空或引号格式错误，请检查文件。') from exc
