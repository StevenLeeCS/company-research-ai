"""Offline research validation and fixed report rendering."""
import hashlib
import json
from pathlib import Path

from .errors import TaskError
from .html_render import render_html
from .input import read_json
from .publication import publishable_profile
from .source_policy import result_sanitizer, research_record
from .validation import schema_issues, validate_profile


def dumped(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'


def fingerprint_issues(task):
    path = Path(task['reference']['input_path'])
    if not path.exists():
        return [], [{'code': 'input_not_available', 'path': 'reference.input_path', 'message': '原输入文件已不在此环境，未重新核对指纹。'}]
    try:
        fingerprint = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise TaskError('read_failed', path, '无法重新核对输入文件。', 3) from exc
    if fingerprint != task['reference']['sha256']:
        return [{'code': 'input_fingerprint_changed', 'path': 'reference.sha256', 'message': '原输入内容已变化，请重新准备任务。'}], []
    return [], []


def check_result(task_path, result_path):
    task = read_json(task_path)
    task_errors = schema_issues('task', task, 'task_schema_error')
    if task_errors:
        return task, {}, {'ok': False, 'task_id': task.get('task_id'), 'errors': task_errors, 'warnings': []}
    profile = result_sanitizer(task.get('supplementary_material', ''))(read_json(result_path))
    report = validate_profile(task, profile)
    report['task_id'] = task.get('task_id')
    if report['ok']:
        errors, warnings = fingerprint_issues(task)
        report['errors'].extend(errors)
        report['warnings'].extend(warnings)
        report['ok'] = not report['errors']
    return task, profile, report


def public_contents(profile):
    public = publishable_profile(profile)
    errors = schema_issues('publication', public, 'publication_schema_error')
    if errors:
        return {}, errors
    contents = {'profile.json': dumped(public), 'profile.html': render_html(public),
                'research-record.json': dumped(research_record(profile))}
    return contents, []
