"""Read-only company inputs and independent batch exports."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import re

from .errors import TaskError
from .files import publish_files, same_file
from .guide import AGENT_PROMPT, resource_text, task_contents
from .input import parse_date, read_json, task_for_company, today_shanghai
from .source_policy import result_sanitizer
from .validation import schema_issues
from .csv_input import checked_company, parse_company_csv
from .workflow import check_result, dumped, public_contents

STATUSES = ('pending', 'completed', 'partial', 'failed', 'duplicate', 'invalid')


def summary(rows):
    counts = Counter(row['status'] for row in rows)
    return {status: counts[status] for status in STATUSES}


def read_text(path):
    try:
        return Path(path).read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError) as exc:
        raise TaskError('read_failed', path, '无法读取 UTF-8 文本文件。', 3) from exc


def batch_prompt_path(root, manifest):
    """Resolve a versioned shared prompt or a legacy batch-local snapshot."""
    revision = manifest.get('prompt_revision')
    if not isinstance(revision, str) or not re.fullmatch('[0-9a-f]{64}', revision):
        raise TaskError('invalid_batch', root / 'batch.json', '提示词版本摘要不合法。')
    if 'prompt_path' not in manifest:
        prompt = root / 'research-prompt.md'
        allowed = root
    else:
        expected = f'../_resources/prompts/{revision}.md'
        if manifest['prompt_path'] != expected:
            raise TaskError('invalid_batch', root / 'batch.json', '共享提示词引用与版本不一致。')
        prompt = root / expected
        allowed = root.parent
    if not prompt.resolve().is_relative_to(allowed.resolve()):
        raise TaskError('invalid_batch', prompt, '提示词引用超出允许的保存目录。')
    return prompt.resolve()


def store_shared_prompt(root, manifest, text, protected):
    prompt = batch_prompt_path(root, manifest)
    if not prompt.exists():
        try:
            publish_files(prompt.parent, {prompt.name: text}, protected)
        except TaskError as exc:
            # Another preparation may have published this same revision first.
            if exc.code != 'output_exists':
                raise
    try:
        content = prompt.read_bytes()
    except OSError as exc:
        raise TaskError('invalid_prompt_resource', prompt, '共享提示词无法读取，未覆盖已有内容。') from exc
    if sha256(content).hexdigest() != manifest['prompt_revision']:
        raise TaskError('invalid_prompt_resource', prompt, '共享提示词内容与摘要不符，未覆盖已有内容。')
    return prompt


def prepare_batch(source, *, kind, out_dir=None, as_of=None, encoding='utf-8-sig',
                  supplementary_file=None, prompt_file=None):
    source = Path(source).resolve()
    cutoff = parse_date(as_of or today_shanghai(), 'research_as_of')
    if cutoff.year < 2:
        raise TaskError('invalid_research_cutoff', 'research_as_of', '研究截止日必须能向前回看一个完整日历年。')
    if kind == 'csv' and supplementary_file:
        raise TaskError('invalid_arguments', 'supplementary_file', '批量补充资料请放入各行“补充资料”列。')
    try:
        raw = source.read_bytes()
    except OSError as exc:
        raise TaskError('read_failed', source, '无法读取公司输入文件。', 3) from exc
    if kind == 'csv':
        try:
            rows = parse_company_csv(raw, {'utf-8': 'utf-8-sig', 'gbk': 'gb18030'}.get(encoding, encoding))
        except ValueError as exc:
            raise TaskError('invalid_csv', source, str(exc)) from exc
    else:
        try:
            company = checked_company(read_json(source))
        except ValueError as exc:
            raise TaskError('invalid_company', source, str(exc)) from exc
        rows = [{'record_number': 1, 'company': company, 'error': '',
                 'supplementary_material': read_text(supplementary_file) if supplementary_file else ''}]
    prompt = read_text(prompt_file) if prompt_file else resource_text('prompts', AGENT_PROMPT)
    if not prompt.strip():
        raise TaskError('invalid_prompt', 'prompt', '统一模板不能为空。')
    reference = {'input_path': str(source), 'sha256': sha256(raw).hexdigest(), 'kind': kind}
    revision = sha256(prompt.encode('utf-8')).hexdigest()
    prompt_reference = f'../_resources/prompts/{revision}.md'
    records, contents = [], {}
    for row in rows:
        number, company = row['record_number'], row['company']
        name = company['name_zh'].strip() or company['name_en'].strip() or 'Company'
        safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip('. ')[:64] or 'Company'
        identifier = f'{number:03d}_{safe_name}'
        entry = {'id': identifier, 'record_number': number, 'company': company, 'status': 'pending',
                 'error': row['error'], 'task_id': None, 'task': None, 'result': None, 'artifacts': {}}
        if row['error']:
            entry['status'] = 'duplicate' if row.get('error_code') == 'duplicate' else 'invalid'
        else:
            record_reference = dict(reference)
            if kind == 'csv':
                record_reference['record_number'] = number
            task = task_for_company(company, record_reference, as_of=cutoff.isoformat(),
                                    supplementary_material=row['supplementary_material'])
            errors = schema_issues('task', task, 'task_schema_error')
            if errors:
                raise TaskError(errors[0]['code'], errors[0]['path'], errors[0]['message'])
            entry['task'] = f'records/{identifier}/task/task.json'
            entry['task_id'] = task['task_id']
            entry['result'] = f'records/{identifier}/research-result.json'
            entry['process'] = f'records/{identifier}/research-process.json'
            for name, text in task_contents(task, prompt_path=prompt_reference, prompt_revision=revision).items():
                contents[f'records/{identifier}/task/{name}'] = text
        records.append(entry)
    manifest = {'schema_version': '2.0', 'artifact_kind': 'company_research_batch',
                'research_as_of': cutoff.isoformat(), 'source': reference,
                'prompt_revision': revision, 'prompt_path': prompt_reference,
                'rows': records, 'summary': summary(records)}
    contents['batch.json'] = dumped(manifest)
    # Validate and assemble all input before reserving the output directory.
    if out_dir is None:
        parent = Path.cwd() / 'results'
        parent.mkdir(parents=True, exist_ok=True)
        index = 1
        while True:
            root = parent / f'{today_shanghai()}_batch{index:02d}'
            try:
                root.mkdir()
                break
            except FileExistsError:
                index += 1
    else:
        root = Path(out_dir).absolute()
        try:
            root.mkdir(parents=True, exist_ok=False)
        except FileExistsError as exc:
            raise TaskError('output_exists', root, 'This batch directory already exists; choose a new directory.') from exc
    root = root.resolve()
    protected = [source] + ([prompt_file] if prompt_file else []) + ([supplementary_file] if supplementary_file else [])
    shared_prompt = store_shared_prompt(root, manifest, prompt, protected)
    artifacts = publish_files(root, contents, protected + [shared_prompt], nested=True)
    for directory in ('json', 'html', 'process/json', 'process/html', 'records'):
        (root / directory).mkdir(parents=True, exist_ok=True)
    ready = any(row['status'] == 'pending' for row in records)
    warnings = [{'code': 'duplicate_company' if row['status'] == 'duplicate' else 'invalid_company_row',
                 'path': f"record[{row['record_number']}]", 'message': row['error']}
                for row in records if row['status'] in ('duplicate', 'invalid')]
    return {'ok': ready, 'errors': [] if ready else [{'code': 'no_valid_companies', 'path': 'rows', 'message': 'No valid company rows to research.'}], 'warnings': warnings,
            'artifacts': {'batch.json': artifacts['batch.json'], 'research-prompt.md': str(shared_prompt)},
            'summary': manifest['summary']}


def load_batch(path):
    path = Path(path).absolute()
    root = path.parent.resolve()
    if path.name != 'batch.json' or path.resolve().parent != root:
        raise TaskError('invalid_batch', path, '请提供批次目录内的 batch.json。')
    manifest = read_json(path)
    valid = (manifest.get('schema_version') == '2.0' and manifest.get('artifact_kind') == 'company_research_batch'
             and isinstance(manifest.get('rows'), list) and bool(manifest['rows']))
    if not valid:
        raise TaskError('invalid_batch', path, '批次清单格式错误。')
    source = manifest.get('source')
    if (not isinstance(source, dict) or not isinstance(source.get('input_path'), str)
            or not source['input_path'].strip() or source.get('kind') not in ('csv', 'json')
            or not isinstance(source.get('sha256'), str) or not re.fullmatch('[0-9a-f]{64}', source['sha256'])):
        raise TaskError('invalid_batch', path, '批次输入关联格式错误。')
    seen = set()
    for row in manifest['rows']:
        if (not isinstance(row, dict) or not isinstance(row.get('id'), str)
                or not re.fullmatch(r'\d{3,}_[^<>:"/\\|?*\x00-\x1f]+', row['id'])
                or len(row['id']) > 100 or row['id'].endswith(('.', ' ')) or row['id'] in seen or row.get('status') not in STATUSES):
            raise TaskError('invalid_batch', path, '公司编号、状态或路径不合法。')
        seen.add(row['id'])
        if row['status'] not in ('duplicate', 'invalid'):
            if (not isinstance(row.get('company'), dict) or not isinstance(row.get('record_number'), int)
                    or row['record_number'] < 1 or not isinstance(row.get('task_id'), str)):
                raise TaskError('invalid_batch', path, '公司任务关联不完整。')
            for key, expected in [('task', f"records/{row['id']}/task/task.json"),
                                  ('result', f"records/{row['id']}/research-result.json"),
                                  ('process', f"records/{row['id']}/research-process.json")]:
                if row.get(key) != expected or not (root / expected).resolve().is_relative_to(root):
                    raise TaskError('invalid_batch', path, '任务文件必须位于本公司的批次目录内。')
    prompt = batch_prompt_path(root, manifest)
    try:
        content = prompt.read_bytes()
    except OSError as exc:
        raise TaskError('invalid_batch', prompt, '本批次引用的提示词版本无法读取；请恢复对应共享资源。') from exc
    if sha256(content).hexdigest() != manifest['prompt_revision']:
        raise TaskError('invalid_batch', prompt, '批次统一模板已改变或版本不匹配。')
    return root, manifest


def publish_unchanged_or_new(root, contents, protected):
    """Idempotent batch export; preflight the whole company before publishing."""
    protected = [Path(path) for path in protected]
    fresh = {}
    for name, content in contents.items():
        target = root / name
        if not target.resolve().is_relative_to(root):
            raise TaskError('invalid_output_path', target, '输出位置超出批次目录。')
        if any(same_file(target, path) for path in protected):
            raise TaskError('protected_input', target, '输出会覆盖输入或其别名。')
        if target.exists():
            if not target.is_file() or target.read_bytes() != content.encode('utf-8'):
                raise TaskError('output_exists', target, '已有结果内容不同，已保留；请使用新批次。')
        else:
            fresh[name] = content
    if fresh:
        publish_files(root, fresh, protected, nested=True)
    return {name: str(root / name) for name in contents}


def export_batch(path):
    root, manifest = load_batch(path)
    errors, warnings, artifacts = [], [], {'batch.json': str(root / 'batch.json')}
    for row in manifest['rows']:
        if row['status'] in ('duplicate', 'invalid'):
            continue
        task_path, result_path, process_path = root / row['task'], root / row['result'], root / row['process']
        if not result_path.exists() and row['status'] == 'pending':
            continue
        check, task = None, None
        try:
            task = read_json(task_path)
            expected_reference = dict(manifest['source'])
            if expected_reference['kind'] == 'csv':
                expected_reference['record_number'] = row['record_number']
            if (task.get('task_id') != row['task_id'] or task.get('company') != row['company']
                    or task.get('reference') != expected_reference
                    or task.get('research_as_of') != manifest.get('research_as_of')):
                raise TaskError('batch_task_mismatch', task_path, '任务与批次公司、原始输入或日期不一致，请使用对应公司的任务和研究结果。')
            task, profile, document, check = check_result(task_path, result_path, process_path)
            warnings.extend(check['warnings'])
            if not check['ok']:
                raise TaskError('invalid_research_result', result_path, '研究未通过校验。')
            flat, public_errors = public_contents(profile, document)
            if public_errors:
                check['ok'] = False
                check['errors'].extend(public_errors)
                raise TaskError('invalid_research_result', result_path, '公开资料未通过校验。')
            identifier = row['id']
            names = {'profile.json': f'json/{identifier}.json', 'profile.html': f'html/{identifier}.html',
                     'process.json': f'process/json/{identifier}.json', 'process.html': f'process/html/{identifier}.html',
                     'research-record.json': f'records/{identifier}/research-record.json'}
            contents = {names[name]: text for name, text in flat.items()}
            validation_name = f'records/{identifier}/validation.json'
            check['artifacts'] = {name: str(root / relative) for name, relative in names.items()}
            check['artifacts']['validation.json'] = str(root / validation_name)
            contents[validation_name] = dumped(check)
            protected = [task_path, result_path, process_path, task['reference']['input_path'], root / 'batch.json', batch_prompt_path(root, manifest)]
            published = publish_unchanged_or_new(root, contents, protected)
            row['artifacts'] = {name: relative for name, relative in names.items()}
            row['artifacts']['validation.json'] = validation_name
            row['status'] = 'partial' if profile['status'] == 'partial' else 'completed'
            row['error'] = ''
            artifacts.update(published)
        except (TaskError, OSError) as exc:
            problem = exc.issue() if isinstance(exc, TaskError) else {'code': 'io_error', 'path': str(result_path), 'message': str(exc)}
            row['status'] = 'failed'
            row['error'] = problem['message']
            failure = check if check is not None else {'ok': False, 'errors': [problem], 'warnings': []}
            if failure['ok']:
                failure = dict(failure, ok=False, errors=[problem])
            # Keep each unsuccessful attempt, including a changed result on retry.
            record = root / 'records' / row['id']
            material = task.get('supplementary_material', '') if isinstance(task, dict) else ''
            material = material if isinstance(material, str) else ''
            try:
                draft = read_json(result_path)
                content = dumped(draft)
            except (OSError, TaskError):
                draft = {}
                content = '[正文无法安全解析或读取；诊断不保存未清理原文，原文件仍保留。]'
            clean = result_sanitizer(material)({'error': failure, 'model_content': content})
            failure = dict(clean['error'], model_content=clean['model_content'])
            try:
                process_content = read_json(process_path)
            except (OSError, TaskError):
                failure['process_content'] = '[过程无法安全解析或读取；诊断不保存未清理原文，原文件仍保留。]'
            else:
                clean_process = result_sanitizer(material)({'research_process': process_content, 'sources': draft.get('sources')})
                failure['process_content'] = dumped(clean_process['research_process'])
            errors.extend(failure['errors'])
            try:
                error_name, index = 'failure-01.json', 1
                while (record / error_name).exists():
                    try:
                        if (record / error_name).is_file() and (record / error_name).read_bytes() == dumped(failure).encode('utf-8'):
                            break
                    except OSError:
                        pass
                    index += 1
                    error_name = f'failure-{index:02d}.json'
                diagnostic_protected = [task_path, result_path, process_path, root / 'batch.json', manifest['source']['input_path']]
                publish_unchanged_or_new(root, {f'records/{row["id"]}/{error_name}': dumped(failure)}, diagnostic_protected)
                row['last_failure'] = f'records/{row["id"]}/{error_name}'
            except (TaskError, OSError) as diagnostic_error:
                errors.append({'code': 'diagnostic_write_failed', 'path': str(record),
                               'message': '失败记录无法写入，原研究文件仍保留：' + str(diagnostic_error)})
    manifest['summary'] = summary(manifest['rows'])
    # Source and task paths are protected even for the mutable batch progress file.
    protected = [batch_prompt_path(root, manifest)]
    protected.extend(root / row[key] for row in manifest['rows'] for key in ('task', 'result', 'process') if row.get(key))
    source = manifest.get('source', {}).get('input_path')
    if source:
        protected.append(source)
    publish_files(root, {'batch.json': dumped(manifest)}, protected, replace=True)
    if manifest['summary']['pending']:
        warnings.append({'code': 'batch_pending', 'path': 'rows', 'message': '仍有未完成研究；已导出合格公司，可稍后继续。'})
    return {'ok': not errors, 'errors': errors, 'warnings': warnings, 'artifacts': artifacts,
            'summary': manifest['summary']}
