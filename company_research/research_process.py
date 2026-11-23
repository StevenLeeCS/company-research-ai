"""Public evidence records, distinct from private quality notes and reasoning."""
from copy import deepcopy


COVERAGE_AREAS = ('basic_info', 'business', 'global_presence', 'developments')


def process_template(task):
    return {'schema_version': '1.0', 'artifact_kind': 'company_research_process',
            'task_id': task['task_id'], 'research_as_of': task['research_as_of'],
            'research_process': {'summary': [], 'source_notes': [], 'cross_checks': [],
                                 'coverage': [], 'limitations': [], 'failed_sources': []}}


def sanitize_process(value, sources, material=''):
    from .source_policy import result_sanitizer
    clean = result_sanitizer(material)
    result = clean(value)
    if isinstance(result, dict) and 'research_process' in result:
        result['research_process'] = clean({'research_process': value['research_process'],
                                            'sources': sources})['research_process']
    return result


def supplementary_note(source_id):
    return {'source_id': source_id, 'locator': 'Supplementary material', 'excerpts': [],
            'summary': 'User material was used; only attributed synthesized facts are retained.',
            'limitations': 'Originals, excerpts and attachment paths are private.'}


def public_process(value, sources):
    """Export an explicit set of public fields; never expose supplied originals."""
    fields = {
        'summary': ('topic', 'text', 'source_ids'),
        'source_notes': ('source_id', 'locator', 'excerpts', 'excerpt_note', 'summary', 'limitations'),
        'cross_checks': ('topic', 'description', 'resolution', 'source_ids'),
        'coverage': ('area', 'checked', 'findings', 'source_ids'),
        'limitations': ('topic', 'description', 'source_ids'),
        'failed_sources': ('url', 'attempted_on', 'reason', 'handling'),
    }
    result = {name: [{key: deepcopy(row[key]) for key in keys if key in row}
                     for row in value[name]] for name, keys in fields.items()}
    private = {s['id'] for s in sources if s['type'] == 'supplementary'}
    for i, note in enumerate(result['source_notes']):
        if note['source_id'] in private:
            result['source_notes'][i] = supplementary_note(note['source_id'])
    return result


def process_issues(profile):
    process = profile['research_process']
    sources = {s['id']: s for s in profile['sources']}
    errors, seen = [], set()

    def error(code, path, message):
        errors.append({'code': code, 'path': 'research_process.' + path, 'message': message})

    for i, note in enumerate(process['source_notes']):
        path = f'source_notes[{i}]'
        sid = note['source_id']
        if sid in seen:
            error('duplicate_process_source', path + '.source_id', 'Keep one evidence note per source.')
        seen.add(sid)
        if sid in sources and sources[sid]['type'] != 'supplementary':
            if not note['excerpts'] and not note.get('excerpt_note', '').strip():
                error('missing_excerpt_reason', path + '.excerpts', '保留Short original excerpts；无可用摘录时填写 excerpt_note 说明原因。')
    for sid in sources.keys() - seen:
        error('missing_process_source', 'source_notes', '已读来源缺少资料卡：' + sid)
    if sorted(row['area'] for row in process['coverage']) != sorted(COVERAGE_AREAS):
        error('process_coverage', 'coverage', '分别回应基本经营、品牌产品服务、Geographic presence和动态四类入口。')
    return errors
