"""Research source policy and supplementary input/result boundaries."""

import json
from copy import deepcopy
from importlib.resources import files
from jsonschema import Draft202012Validator
from .research_process import supplementary_note

# Active types for newly prepared tasks; schemas retain legacy encyclopedia records.
SOURCE_TYPES = ['official', 'official_news', 'official_report',
                'supplementary', 'regulatory', 'media', 'industry', 'other']
SOURCE_PRIORITY = ['supplementary', 'official', 'other']
ATTACHMENT_FIELDS = {'attachment', 'attachment_path', 'attachments', 'file_path', 'local_file'}

# Presentation groups do not change evidence priority or source admission.
SOURCE_GROUPS = ('Company materials', 'Regulatory filings', 'Independent news', 'Institutional research', 'Supplementary material', 'Other primary sources', 'Legacy encyclopedia records')
SOURCE_GROUP_LABELS = {
    'official': 'Company materials', 'official_news': 'Company materials', 'official_report': 'Company materials',
    'regulatory': 'Regulatory filings', 'media': 'Independent news', 'industry': 'Institutional research',
    'supplementary': 'Supplementary material', 'other': 'Other primary sources', 'encyclopedia': 'Legacy encyclopedia records',
}
SOURCE_TYPE_LABELS = {
    'official': 'Official webpage', 'official_news': 'Company announcement', 'official_report': 'Company report',
    'regulatory': 'Regulatory filings', 'media': 'Independent news', 'industry': 'Institutional research',
    'supplementary': 'Supplementary material', 'other': 'Other primary sources', 'encyclopedia': 'Legacy encyclopedia records',
}



def checked_material(value):
    if not isinstance(value, str):
        raise ValueError('Supplementary material必须为文本。')
    return value if value.strip() else ''


def source_rank(source):
    kind = source['type']
    return 0 if kind == 'supplementary' else 1 if kind in ('official', 'official_news', 'official_report') else 2


def is_placeholder_host(host):
    host = host.encode('idna').decode('ascii').lower().rstrip('.')
    reserved = ('example.com', 'example.org', 'example.net', 'example', 'invalid', 'test', 'localhost')
    return any(host == domain or host.endswith('.' + domain) for domain in reserved)


def _schema():
    return json.loads(files('company_research').joinpath('schemas','profile.schema.json').read_text('utf-8'))


def _supplementary(source):
    value = {key:source[key] for key in ('id','type','url','accessed_on','published_at') if key in source}
    value.update(title='Supplementary material', url=None)
    return value


def _definition_for(value, definition):
    """Resolve nullable/union shapes before descending into their fields."""
    choices = definition.get('anyOf', definition.get('oneOf'))
    if choices:
        for choice in choices:
            resolved = _definition_for(value,choice)
            if resolved is not None:
                return resolved
        return None
    kinds = definition.get('type')
    if kinds is not None:
        kinds = kinds if isinstance(kinds,list) else [kinds]
        if not any(Draft202012Validator.TYPE_CHECKER.is_type(value,kind) for kind in kinds):
            return None
    return definition


def result_sanitizer(material=''):
    """Preserve typed facts; remove supplied text echoes from metadata and diagnostics."""
    schema = _schema()

    def redact(value):
        if not material:
            return value
        forms = {material}
        for ascii_only in (False, True):
            escaped = material
            while len(escaped) <= len(value):
                encoded = json.dumps(escaped, ensure_ascii=ascii_only)[1:-1]
                forms.add(encoded)
                if encoded == escaped:
                    break
                escaped = encoded
        for form in sorted(forms,key=len,reverse=True):
            value = value.replace(form,'[Supplied original not retained]')
        return value

    def metadata(value):
        if isinstance(value,dict):
            if value.get('type') == 'supplementary':
                return _supplementary(value)
            return {key:'[Supplied original not retained]' if key=='supplementary_material' else metadata(item)
                    for key,item in value.items() if key not in ATTACHMENT_FIELDS}
        if isinstance(value,list):
            return [metadata(item) for item in value]
        if isinstance(value,str):
            try:
                decoded = json.loads(value)
            except (ValueError,TypeError):
                return redact(value)
            cleaned = metadata(decoded)
            return json.dumps(cleaned,ensure_ascii=False) if cleaned != decoded else redact(value)
        return value

    def process_metadata(value, sources):
        # Failure snapshots also contain malformed drafts. Protect known private
        # cards without repairing their invalid container or identifier shapes.
        private = []
        unknown_sources = sources is None

        def collect(item):
            if isinstance(item, dict):
                if item.get('type') == 'supplementary' and 'id' in item:
                    private.append(item['id'])
                for child in item.values():
                    collect(child)
            elif isinstance(item, list):
                for child in item:
                    collect(child)
            elif isinstance(item, str):
                try:
                    decoded = json.loads(item)
                except ValueError:
                    return
                if isinstance(decoded, (dict, list)):
                    collect(decoded)

        def protect(item):
            if isinstance(item, dict):
                if 'source_id' in item and (unknown_sources or item['source_id'] in private):
                    return supplementary_note(item['source_id'])
                return {key: protect(child) for key, child in item.items()}
            if isinstance(item, list):
                return [protect(child) for child in item]
            if isinstance(item, str):
                try:
                    decoded = json.loads(item)
                except ValueError:
                    return item
                if isinstance(decoded, (dict, list)):
                    cleaned = protect(decoded)
                    if cleaned != decoded:
                        return json.dumps(cleaned, ensure_ascii=False)
            return item

        collect(sources)
        return protect(metadata(value))

    def raw_result(value):
        if not isinstance(value,str):
            return metadata(value)
        try:
            decoded = json.loads(value)
        except (ValueError,TypeError):
            return redact(value)
        if isinstance(decoded,dict) and set(decoded) & set(schema['properties']):
            cleaned = typed(decoded,schema)
        else:
            cleaned = metadata(decoded)
        return json.dumps(cleaned,ensure_ascii=False) if cleaned != decoded else value

    def typed(value,definition):
        definition = _definition_for(value,definition)
        if definition is None:
            return metadata(value)
        if isinstance(value,dict):
            if value.get('type') == 'supplementary':
                return _supplementary(value)
            properties = definition.get('properties')
            if properties is None:
                return metadata(value)
            result = {}
            for key,item in value.items():
                if key not in properties and key in ATTACHMENT_FIELDS:
                    continue
                if key == 'supplementary_material':
                    result[key] = '[Supplied original not retained]'
                elif key == 'model_content':
                    result[key] = raw_result(item)
                elif key == 'research_process':
                    result[key] = process_metadata(item, value.get('sources'))
                elif key == 'quality' or key not in properties:
                    result[key] = metadata(item)
                elif key == 'value' and value.get('key') == 'listing' and isinstance(item,list):
                    result[key] = [{field:deepcopy(fact) if field in ('exchange','ticker') else metadata(fact)
                                    for field,fact in entry.items()} if isinstance(entry,dict) else typed(entry,{})
                                   for entry in item]
                else:
                    result[key] = typed(item,properties[key])
            return result
        if isinstance(value,list):
            return [typed(item,definition.get('items',{})) for item in value]
        return value if Draft202012Validator(definition).is_valid(value) else metadata(value)

    return lambda value: typed(value, schema)


def research_record(profile):
    """Project the internal record to documented fields; retain sanitized quality data."""
    def project(value,definition):
        definition = _definition_for(value,definition) or {}
        if isinstance(value,dict):
            if value.get('type') == 'supplementary':
                return _supplementary(value)
            properties = definition.get('properties')
            if properties is None:
                return deepcopy(value)
            return {key:project(value[key],child) for key,child in properties.items() if key in value}
        if isinstance(value,list):
            return [project(item,definition.get('items',{})) for item in value]
        return value
    record = project(profile,_schema())
    for metric in record['basic_info']:
        if metric['key'] == 'listing' and isinstance(metric['value'],list):
            metric['value'] = [{key:item[key] for key in ('exchange','ticker')} if isinstance(item,dict) else item
                               for item in metric['value']]
    return record


