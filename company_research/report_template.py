"""Fixed response slots; missing research is explicit rather than silently omitted."""

TEMPLATE = 'core-v2'
CORE_METRICS = (
    ('legal_name', '法定主体或所属主体'), ('founded', '成立时间'),
    ('headquarters', '总部'), ('listing', '上市情况'),
    ('employees', '员工人数'), ('revenue', '营业收入'),
    ('international_revenue', '国际业务收入'),
    ('international_revenue_share', '国际收入占比'),
    ('international_revenue_growth', '国际收入同比'),
    ('sales_coverage', '销售覆盖国家及地区'),
)
CONTINENTS = ('亚洲', '欧洲', '非洲', '北美洲', '南美洲', '大洋洲')


def template_issues(profile):
    errors = []

    def error(code, path, message):
        errors.append({'code': code, 'path': path, 'message': message})

    missing = profile['quality']['missing_fields']

    def has_reason(*paths):
        return any(path == item['path'] or path.startswith(item['path'] + '.')
                   or path.startswith(item['path'] + '[')
                   for item in missing for path in paths)

    def placeholder(record, path, *reason_paths):
        if record.get('source_ids'):
            error('placeholder_evidence', path + '.source_ids', '未知内容用 -，不得附加看似支持该占位符的引用。')
        if not has_reason(path, *reason_paths):
            error('missing_reason', path, '已查询但暂缺的内容须在 quality.missing_fields 说明具体原因。')

    items = profile['basic_info']
    by_key = {}
    for index, item in enumerate(items):
        path = f'basic_info[{index}]'
        key = item['key']
        if 'source_ids' not in item:
            error('missing_evidence_field', path + '.source_ids', '每项保留 source_ids；未知项使用空数组。')
        if key in by_key:
            error('duplicate_metric', path + '.key', '指标 key 重复；额外统计期使用独立 key。')
        by_key[key] = item
        if item['value'] == '-':
            placeholder(item, path, 'basic_info.' + key)
            if item.get('display', '-') != '-' or any(
                    field in item for field in ('unit', 'operator', 'as_of', 'period', 'scope', 'statement_date')):
                error('placeholder_metadata', path, '未知指标只保留 -，不附数值展示、单位、时间、运算符或口径。')
        elif item['value'] is None or item['value'] == '' or item['value'] == []:
            error('invalid_core_value', path + '.value', '未知业务内容须填字符串 -，不能用 null、空字符串或空列表。')
    for key, label in CORE_METRICS:
        if key not in by_key:
            error('missing_core_metric', 'basic_info.' + key, '核心项必须回应：' + label + '；查后无结果填 - 并说明原因。')
        elif by_key[key]['label'] != label:
            error('core_metric_label', 'basic_info.' + key + '.label', '核心项使用固定名称：' + label)
    if all(key in by_key for key, _ in CORE_METRICS) and [x['key'] for x in items[:len(CORE_METRICS)]] != [key for key, _ in CORE_METRICS]:
        error('core_metric_order', 'basic_info', '核心项按骨架顺序保留在前，扩展项追加在后。')

    regions = profile['global_presence']['office_regions']
    if [row['region'] for row in regions] != list(CONTINENTS):
        error('office_continents', 'global_presence.office_regions', '主要办公地须按亚洲、欧洲、非洲、北美洲、南美洲、大洋洲保留六项。')
    countries = set()
    for index, row in enumerate(regions):
        path = f'global_presence.office_regions[{index}]'
        if row['countries'] == ['-']:
            placeholder(row, path, 'global_presence.office_regions.' + row['region'])
            continue
        if not row['countries'] or '-' in row['countries']:
            error('office_countries', path + '.countries', '填写已核实的国家列表；无可确认资料时只填 ["-"]。')
        for country in row['countries']:
            normalized = country.strip().casefold()
            if normalized in countries:
                error('duplicate_office_country', path + '.countries', '同一国家只能在一个洲中出现一次。')
            countries.add(normalized)

    for section in ('overview', 'business', 'global_presence'):
        rows = profile[section]['paragraphs']
        if not rows and not has_reason(section):
            error('missing_reason', section, '固定区块须填写内容或说明查询后的缺失原因。')
        for index, row in enumerate(rows):
            if row['text'] == '-':
                placeholder(row, f'{section}.paragraphs[{index}]', section)
        if len(rows) > 1 and any(row['text'] == '-' for row in rows):
            error('mixed_placeholder', section + '.paragraphs', '已有正文时不再添加占位段落。')

    def business_record(record, path, name_field):
        if record[name_field] == '-':
            error('unknown_business_identity', path + '.' + name_field, '不能为填模板虚构品牌、产品或服务；未知清单保留空数组并说明原因。')
        if record['description'] == '-' and not has_reason(path + '.description'):
            error('missing_reason', path + '.description', '介绍暂缺时填写 - 并说明原因。')

    for index, brand in enumerate(profile['business']['brands']):
        path = f'business.brands[{index}]'
        business_record(brand, path, 'name')
        for group, name_field in (('products', 'category'), ('services', 'name')):
            if not brand[group] and not has_reason(path + '.' + group):
                error('missing_reason', path + '.' + group, '已知品牌须回应产品与服务，空清单需说明缺失或不适用。')
            for child, record in enumerate(brand[group]):
                business_record(record, path + f'.{group}[{child}]', name_field)
    for index, service in enumerate(profile['business']['services']):
        business_record(service, f'business.services[{index}]', 'name')
    for index, event in enumerate(profile['developments']['items']):
        if any(event[field] == '-' for field in ('id', 'title', 'summary')):
            error('unknown_development', f'developments.items[{index}]', '不能导出占位动态；未取得可确认事项时保留 items=[] 并说明原因。')
    if profile['entity']['name_zh'] == '-' or profile['entity']['scope'] == '-':
        error('unknown_entity', 'entity', '研究主体尚未确认时不能导出公开报告。')
    return errors
