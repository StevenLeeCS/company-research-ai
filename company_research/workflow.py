"""Offline research validation and fixed report rendering."""
import hashlib
import json
from pathlib import Path

from .errors import TaskError
from .html_render import render_html
from .input import read_json
from .publication import publishable_profile, publishable_research_process
from .process_render import render_process_html
from .research_process import sanitize_process
from .source_policy import result_sanitizer, research_record
from .validation import schema_issues, validate_profile, validate_process


def dumped(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'


def fingerprint_issues(task):
    path = Path(task['reference']['input_path'])
    if not path.exists():
        return [], [{'code': 'input_not_available', 'path': 'reference.input_path', 'message': 'Original input is unavailable in this environment; its fingerprint was not rechecked.'}]
    try:
        fingerprint = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise TaskError('read_failed', path, '无法重新核对输入文件。', 3) from exc
    if fingerprint != task['reference']['sha256']:
        return [{'code': 'input_fingerprint_changed', 'path': 'reference.sha256', 'message': 'The original input has changed; prepare a fresh task.'}], []
    return [], []


def check_result(task_path, result_path, process_path):
    task = read_json(task_path)
    task_errors = schema_issues('task', task, 'task_schema_error')
    if task_errors:
        return task, {}, {}, {'ok': False, 'task_id': task.get('task_id'), 'errors': task_errors, 'warnings': []}
    profile = result_sanitizer(task.get('supplementary_material', ''))(read_json(result_path))
    document = sanitize_process(read_json(process_path), profile.get('sources', []), task.get('supplementary_material', ''))
    report = validate_profile(task, profile)
    report['task_id'] = task.get('task_id')
    if report['ok']:
        process_report = validate_process(task, profile, document)
        report['errors'].extend(process_report['errors'])
        report['warnings'].extend(process_report['warnings'])
        report['ok'] = not report['errors']
    if report['ok']:
        errors, warnings = fingerprint_issues(task)
        report['errors'].extend(errors)
        report['warnings'].extend(warnings)
        report['ok'] = not report['errors']
    return task, profile, document, report


def public_contents(profile, document):
    public = publishable_profile(profile)
    process = publishable_research_process(profile, document)
    errors = schema_issues('publication', public, 'publication_schema_error')
    errors.extend(schema_issues('process-publication', process, 'process_publication_schema_error'))
    if errors:
        return {}, errors
    contents = {'profile.json': dumped(public), 'profile.html': render_html(public),
                'process.json': dumped(process), 'process.html': render_process_html(process),
                'research-record.json': dumped(research_record(profile))}
    return contents, []
