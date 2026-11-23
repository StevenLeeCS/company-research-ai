"""Read company fields and build portable research tasks."""

import calendar
from datetime import date, datetime
import json
import math
from pathlib import Path
from urllib.parse import urlsplit
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .errors import TaskError
from .source_policy import SOURCE_TYPES, SOURCE_PRIORITY, checked_material
from .report_template import TEMPLATE

FIELDS = {
    "中文简称": "name_zh", "英文简称": "name_en", "一级行业": "industry_level1",
    "二级行业": "industry_level2", "官方网站": "official_website", "大类": "company_type",
    "Logo URL": "logo_url",
}


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise TaskError("duplicate_json_key", key, "JSON 键重复，不能确定字段值。")
        result[key] = value
    return result


def _finite_float(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError(value)
    return parsed


def parse_json(text, path="$"):
    try:
        value = json.loads(text, object_pairs_hook=_object, parse_float=_finite_float,
                           parse_constant=lambda v: (_ for _ in ()).throw(ValueError(v)))
    except (ValueError, TypeError) as exc:
        raise TaskError("invalid_json", path, "JSON 格式错误或包含非有限数字。") from exc
    if not isinstance(value, dict):
        raise TaskError("invalid_json", path, "输入必须是 JSON 对象。")
    return value


def read_json(path):
    path = Path(path)
    try:
        return parse_json(path.read_text(encoding="utf-8-sig"), path)
    except (OSError, UnicodeError) as exc:
        raise TaskError("read_failed", path, "无法读取 UTF-8 JSON 文件。", 3) from exc


def parse_date(value, path):
    try:
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError(value)
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError(value)
        return parsed
    except ValueError as exc:
        raise TaskError("invalid_date", path, "Use a valid YYYY-MM-DD date.") from exc


def today_shanghai():
    try:
        return datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    except ZoneInfoNotFoundError:
        # Windows may not ship IANA timezone data. Shanghai is UTC+8 today.
        from datetime import timedelta, timezone
        return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def normalize_company(value):
    if not isinstance(value, dict) or set(value) - set(FIELDS.values()):
        raise TaskError("invalid_company", "company", "Accept only company name, website, classification and Logo URL fields.")
    result = {key: value.get(key, "") for key in FIELDS.values()}
    if any(not isinstance(v, str) for v in result.values()):
        raise TaskError("invalid_company", "company", "公司输入字段必须为字符串。")
    if not (result["name_zh"].strip() or result["name_en"].strip()):
        raise TaskError("missing_name", "company", "Provide at least one non-empty company name.")
    logo = result['logo_url']
    if logo:
        try:
            parts = urlsplit(logo)
            parts.port
            if (parts.scheme not in ('http', 'https') or not parts.hostname
                    or parts.username is not None or parts.password is not None
                    or any(c.isspace() or ord(c) < 32 for c in logo)):
                raise ValueError(logo)
        except ValueError as exc:
            raise TaskError('invalid_logo', 'logo_url', 'Logo URL 须为空或无登录凭据的 HTTP(S) 图片地址。') from exc
    return result


def start_url(website):
    value = website.strip()
    if not value:
        return None
    candidate = value if "://" in value else "https://" + value
    try:
        parsed = urlsplit(candidate)
        host = parsed.hostname
        parsed.port
    except ValueError as exc:
        raise TaskError("invalid_website", "official_website", "官网地址不合法。") from exc
    if parsed.scheme not in ("http", "https") or not host or parsed.username or parsed.password:
        raise TaskError("invalid_website", "official_website", "官网必须是无登录凭据的 HTTP(S) 地址或域名。")
    if any(c.isspace() for c in host):
        raise TaskError("invalid_website", "official_website", "官网域名不能包含空白。")
    return candidate


def task_for_company(company, reference, *, as_of=None, supplementary_material=''):
    """Build the same task for an already selected CSV row without rewriting input."""
    selected = normalize_company(company)
    cutoff = parse_date(as_of or today_shanghai(), "research_as_of")
    if cutoff.year < 2:
        raise TaskError("invalid_research_cutoff", "research_as_of", "研究截止日必须能向前回看一个完整日历年。")
    first = cutoff.replace(year=cutoff.year - 1,
                           day=min(cutoff.day, calendar.monthrange(cutoff.year - 1, cutoff.month)[1]))
    task = {
        "schema_version": "0.4", "task_id": str(uuid.uuid4()), "company": selected,
        "reference": reference, "research_as_of": cutoff.isoformat(),
        "start_url": start_url(selected["official_website"]),
        "constraints": {
            "report_template": TEMPLATE,
            "source_types": SOURCE_TYPES.copy(), "source_priority": SOURCE_PRIORITY.copy(),
            "window": {"start": first.isoformat(), "end": cutoff.isoformat()},
            "max_developments": 5, "body_word_min": 400, "body_word_max": 900,
            "sections": ["basic_info", "overview", "business", "global_presence", "developments"],
            "exclude_remarks": True,
        },
    }
    if checked_material(supplementary_material):
        task['supplementary_material'] = supplementary_material
    return task
