"""Fixed response slots; missing research is explicit rather than silently omitted."""

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import re

TEMPLATE = 'core-v4'
CORE_METRICS = (
    ('legal_name', '法定主体或所属主体'), ('founded', '成立时间'),
    ('headquarters', '总部'), ('listing', '上市情况'),
    ('employees', '员工人数'), ('revenue', '营业收入'),
    ('current_year_revenue', '今年营业收入'),
    ('international_revenue', '国际业务收入'),
    ('international_revenue_share', '国际收入占比'),
    ('sales_coverage', '销售覆盖国家及地区'),
)
CONTINENTS = ('亚洲', '欧洲', '非洲', '北美洲', '南美洲', '大洋洲')
BASIC_COUNTRY_LIMIT = 5
REGION_COUNTRY_LIMIT = 10
CHINA = {'中国', '中国大陆', '中国内地', '中国香港', '中国澳门', '香港', '澳门',
         '中华人民共和国', 'china', 'prc', 'p.r.c.', 'mainland china', 'hong kong', 'macao', 'macau'}
OPERATOR_WORDS = {'~': ('约', '大约', '~'), '>': ('超过', '多于', '>'),
                  '>=': ('至少', '不少于', '>='), '<': ('少于', '不足', '<'),
                  '<=': ('至多', '不超过', '<=')}

_AMOUNT_KEYS = {'revenue', 'current_year_revenue', 'international_revenue'}
_CURRENCIES = {'CNY': '人民币', 'RMB': '人民币', '人民币': '人民币', '元': '人民币',
               'USD': '美元', '美元': '美元', 'HKD': '港元', '港元': '港元',
               'EUR': '欧元', '欧元': '欧元', 'GBP': '英镑', '英镑': '英镑',
               'JPY': '日元', '日元': '日元', 'AUD': '澳元', '澳元': '澳元',
               'CAD': '加元', '加元': '加元', 'SGD': '新加坡元', '新加坡元': '新加坡元'}
_SIMPLE_NUMBER = re.compile(
    r'\s*(至少|不少于|超过|多于|少于|不足|至多|不超过|约|大约|>=|<=|>|<|~)?\s*'
    r'([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[+-]?\.\d+)\s*([^\d\s]*)\s*')


def _number_parts(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    if isinstance(value, (int, float)):
        number = Decimal(str(value))
        return (number, '', '') if number.is_finite() else None
    match = _SIMPLE_NUMBER.fullmatch(str(value))
    if not match:
        return None
    try:
        number = Decimal(match[2].replace(',', ''))
    except InvalidOperation:
        return None
    return number, match[1] or '', match[3]


def _money_unit(unit):
    unit = unit.strip().upper()
    for scale, multiplier in (('亿', 100000000), ('万', 10000), ('千', 1000), ('', 1)):
        for name, currency in _CURRENCIES.items():
            forms = {scale + name, name + scale} if scale else {name}
            if currency == '人民币':
                forms |= {'人民币' + scale + '元', scale + '元人民币'}
            if unit in forms:
                return currency, Decimal(multiplier)
    return None


def _readable_number(number):
    # Keep tiny nonzero values rather than rounding them to a false zero.
    if number and abs(number) < Decimal('0.005'):
        text = format(number, ',f')
    else:
        with localcontext() as context:
            context.prec = max(28, len(number.as_tuple().digits) + abs(number.as_tuple().exponent) + 4)
            text = format(number.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP), ',f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def _financial_display(item, *, compact_currency=False):
    parts = _number_parts(item['value'])
    if parts is None:
        return None
    number, qualifier, inline_unit = parts
    unit = item.get('unit', '')
    display_parts = _number_parts(item['display']) if item.get('display') else None
    if item.get('display') and display_parts is None:
        return None  # Retain unstructured explanations and their qualifications.
    if display_parts and display_parts[2]:
        known_unit = (display_parts[2] in ('%', '％') if item['key'] == 'international_revenue_share'
                      else _money_unit(display_parts[2]) is not None)
        if not known_unit:
            return None
    qualifier = OPERATOR_WORDS.get(item.get('operator'), (qualifier or (
        display_parts[1] if display_parts else ''),))[0]
    if item['key'] == 'international_revenue_share':
        if (not (unit or inline_unit) or
                any(value not in ('', '%', '％') for value in (unit, inline_unit))):
            return None
        return qualifier + _readable_number(number) + '%'
    currency = _money_unit(inline_unit or unit)
    if not currency or (inline_unit and unit and _money_unit(unit) != currency):
        return None
    name, multiplier = currency
    with localcontext() as context:
        context.prec = max(28, len(number.as_tuple().digits) + 12)
        amount = number * multiplier
        if name == '人民币' or compact_currency:
            suffix = '元人民币' if name == '人民币' else name
            for divisor, label in ((100000000, '亿' + suffix), (10000, '万' + suffix), (1, suffix)):
                if abs(amount) >= divisor or divisor == 1:
                    return qualifier + _readable_number(amount / divisor) + label
    return qualifier + _readable_number(amount) + name


def country_examples(record, field, limit):
    """Select presentation names without modifying the full research list."""
    names = record.get('display_countries', record.get(field, []))
    return names[:limit] if isinstance(names, list) else []


def fixed_metric_display(item, *, compact_currency=False):
    """Canonical display, without changing the underlying research values."""
    value = item['value']
    if value == '-':
        return '-'
    if item['key'] == 'employees':
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            number = int(value) if isinstance(value, float) and value.is_integer() else value
            display = format(number, ',') + item.get('unit', '人')
        else:
            text = str(value)
            display = text if text.endswith(('人', '名')) else text + item.get('unit', '人')
        words = OPERATOR_WORDS.get(item.get('operator'), ())
        return (words[0] if words else '') + display
    if item['key'] == 'sales_coverage' and isinstance(value, list):
        if len(value) > BASIC_COUNTRY_LIMIT:
            return f'已核实{len(value)}个境外市场'
        return '、'.join(str(v).strip() for v in value)
    if item['key'] in _AMOUNT_KEYS or item['key'] == 'international_revenue_share':
        return _financial_display(item, compact_currency=compact_currency)
    return None


def metric_annotations(item):
    """Short annotations generated only from explicit structured fields."""
    if item['value'] == '-':
        return []
    notes = []
    value = item['value']
    if item['key'] == 'sales_coverage' and not (isinstance(value, list) and len(value) <= BASIC_COUNTRY_LIMIT):
        examples = country_examples(item, 'value', BASIC_COUNTRY_LIMIT)
        if examples:
            notes.append('部分国家/地区：' + '、'.join(examples))
        if isinstance(value, list):
            notes.append('非完整覆盖名单')
    display = fixed_metric_display(item) or item.get('display', str(value))
    if item.get('as_of') and item['as_of'] not in display:
        notes.append('截至 ' + item['as_of'])
    if item.get('period'):
        period = item['period']
        year = period['start'][:4]
        full = period['start'] == year + '-01-01' and period['end'] == year + '-12-31'
        if not (full and year + '年' in re.sub(r'\s+', '', display + item['label'])):
            notes.append(('财年 ' if period.get('basis') == 'fiscal_year' else '')
                         + (year + ' 年全年' if full else period['start'] + ' 至 ' + period['end']))
    return notes


def reader_metric_scope(item):
    """Drop only standalone exact copies of generated notes, never prose."""
    scope = item.get('scope', '')
    if not scope:
        return scope
    normalize = lambda text: re.sub(r'\s+', '', text)
    known = {normalize(note) for note in metric_annotations(item)}
    if item['key'] == 'sales_coverage' and isinstance(item['value'], list) and len(item['value']) > BASIC_COUNTRY_LIMIT:
        known.add(normalize(fixed_metric_display(item)))
    tokens = re.split(r'(\s*[；;]\s*|\s+·\s+)', scope)
    parts, separators = tokens[::2], tokens[1::2]
    kept = [index for index, part in enumerate(parts) if normalize(part) not in known]
    if len(kept) == len(parts):
        return scope
    if not kept:
        return ''
    # Retain original separators between surviving fragments, including names.
    return parts[kept[0]].strip() + ''.join(
        separators[index - 1] + parts[index].strip() for index in kept[1:])


def metric_issues(item, path):
    errors = []
    value = item['value']
    if value == '-':
        return errors
    compact = lambda text: re.sub(r'[\s,，]', '', str(text))
    if item['key'] == 'employees':
        # A headcount may be reported as a rounded single figure, but not as several populations.
        valid = (not isinstance(value, bool) and (
            isinstance(value, int) and value >= 0 or
            isinstance(value, float) and value >= 0 or
            isinstance(value, str) and re.fullmatch(r'\d+(?:\.\d+)?(?:千|万|百万|亿)?(?:人|名)?', compact(value))))
        primary = fixed_metric_display(item)
        words = OPERATOR_WORDS.get(item.get('operator'), ())
        bare = primary[len(words[0]):] if words else primary
        allowed = {compact(bare), compact(primary)} | {word + compact(bare) for word in words}
        if (not valid or not re.fullmatch(r'(?:千|万|百万|亿)?(?:人|名)', item.get('unit', '人')) or
                not re.fullmatch(r'\d+(?:\.\d+)?(?:千|万|百万|亿)?(?:人|名)', compact(bare)) or
                item.get('display') and compact(item['display']) not in allowed):
            errors.append({'code': 'employee_primary_value', 'path': path,
                           'message': '员工主值只填一个人数，display须与value一致；全职、兼职及其它人数放scope。'})
    if item['key'] == 'sales_coverage':
        primary = fixed_metric_display(item)
        display = item.get('display')
        texts = (value if isinstance(value, list) else [value]) + ([display] if display else [])
        for text in texts:
            parts = re.split(r'[、,，;；:：/\n]+', str(text).strip().casefold())
            if any(part.strip() in CHINA or re.search(r'中国|香港|澳门|\b(?:china|hong kong|macao|macau|prc)\b', part) for part in parts):
                errors.append({'code': 'domestic_sales_coverage', 'path': path,
                               'message': '销售覆盖国家及地区仅填非中国市场；数量也须为境外口径。'})
                break
        if primary is not None:
            mismatch = any(not isinstance(v, str) or not v.strip() or
                           re.search(r'[\d:：;；、\n]', v) for v in value)
            mismatch = mismatch or len({str(v).strip().casefold() for v in value}) != len(value)
            mismatch = mismatch or bool(display and compact(display) != compact(primary))
        else:
            # A count is a valid fallback when no named markets have been disclosed.
            count = r'(?:约|超过|至少|不少于|多于|>|>=|~)?\d+(?:\.\d+)?(?:多|余|\+)?(?:个)?(?:国家(?:及地区|和地区)?|国家/地区|市场)'
            raw = compact(value) + (str(item.get('unit', '')) if isinstance(value, (int, float)) else '')
            if isinstance(value, (int, float)) and not isinstance(value, bool) and not item.get('unit') and display:
                raw = compact(display) if re.findall(r'\d+(?:\.\d+)?', compact(display)) == [compact(value)] else raw
            mismatch = not bool(re.fullmatch(count, raw))
            if display:
                match = re.fullmatch(count, compact(display))
                count_key = raw.replace('个', '')
                equivalents = {count_key}
                for word in OPERATOR_WORDS.get(item.get('operator'), ()):
                    equivalents.add(word + count_key)
                mismatch = (mismatch or not bool(match) or
                            compact(display).replace('个', '') not in equivalents)
        if mismatch:
            errors.append({'code': 'sales_coverage_display', 'path': path,
                           'message': '已知名单用字符串数组直接列出，不加数量前缀；value与display口径一致。仅有境外数量时可保留数量与单位。'})
    return errors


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
        errors.extend(metric_issues(item, path))
        if 'source_ids' not in item:
            error('missing_evidence_field', path + '.source_ids', '每项保留 source_ids；未知项使用空数组。')
        if key in by_key:
            error('duplicate_metric', path + '.key', '固定指标不能重复。')
        by_key[key] = item
        if item['value'] == '-':
            placeholder(item, path, 'basic_info.' + key)
            if item.get('display', '-') != '-' or any(
                    field in item for field in ('unit', 'operator', 'as_of', 'period', 'scope', 'statement_date', 'display_countries')):
                error('placeholder_metadata', path, '未知指标只保留 -，不附数值展示、单位、时间、运算符或口径。')
        elif item['value'] is None or item['value'] == '' or item['value'] == []:
            error('invalid_core_value', path + '.value', '未知业务内容须填字符串 -，不能用 null、空字符串或空列表。')
        if key == 'sales_coverage' and item.get('display_countries'):
            allowed = item['value'] if isinstance(item['value'], list) else [
                country for row in profile['global_presence']['market_regions'] for country in row['countries'] if country != '-']
            if any(country not in allowed for country in item['display_countries']):
                error('invalid_sales_examples', path + '.display_countries', '展示国家只能取自本项完整名单或已核实市场表，不能填中国或未核实国家。')
    for key, label in CORE_METRICS:
        if key not in by_key:
            error('missing_core_metric', 'basic_info.' + key, '核心项必须回应：' + label + '；查后无结果填 - 并说明原因。')
        elif by_key[key]['label'] != label:
            error('core_metric_label', 'basic_info.' + key + '.label', '核心项使用固定名称：' + label)
    if all(key in by_key for key, _ in CORE_METRICS) and [x['key'] for x in items[:len(CORE_METRICS)]] != [key for key, _ in CORE_METRICS]:
        error('core_metric_order', 'basic_info', '固定十项按骨架顺序保留，不添加扩展项。')
    if len(items) != len(CORE_METRICS) or set(by_key) != {key for key, _ in CORE_METRICS}:
        error('fixed_metric_count', 'basic_info', '基本信息只允许固定十项。')

    for group in ('market_regions', 'operating_regions'):
        regions = profile['global_presence'][group]
        if [row['region'] for row in regions] != list(CONTINENTS):
            error('region_continents', 'global_presence.' + group, '两表均按固定六洲顺序填写。')
        countries = set()
        for index, row in enumerate(regions):
            path = f'global_presence.{group}[{index}]'
            if row['countries'] == ['-']:
                placeholder(row, path, f'global_presence.{group}.' + row['region'])
            elif not row['countries'] or '-' in row['countries']:
                error('region_countries', path + '.countries', '填写已核实国家清单，未知时只填 ["-"]。')
            elif not row['source_ids']:
                error('missing_evidence', path + '.source_ids', '已知国家须有实际来源。')
            shown = row.get('display_countries')
            if shown and (row['countries'] == ['-'] or any(x not in row['countries'] for x in shown)):
                error('invalid_display_countries', path, '展示清单只能是已核实完整清单的非空子集。')
            for country in row['countries']:
                if country == '-':
                    continue
                normalized = country.strip().casefold()
                if group == 'market_regions' and normalized in CHINA:
                    error('domestic_market', path + '.countries', '全球市场覆盖表不含中国。')
                if normalized in countries:
                    error('duplicate_region_country', path + '.countries', '同一国家在同一张表中只出现一次。')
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


def financial_period_issues(profile, cutoff):
    errors, periods = [], []
    annual = next((m['period'] for m in profile['basic_info']
                   if m['key'] in ('revenue', 'international_revenue', 'international_revenue_share')
                   and m['value'] != '-' and isinstance(m.get('period'), dict)), None)
    for index, metric in enumerate(profile['basic_info']):
        if metric['key'] == 'current_year_revenue' and metric['value'] != '-':
            path = f'basic_info[{index}]'
            valid = False
            end = None
            try:
                period = metric['period']
                start, end = date.fromisoformat(period['start']), date.fromisoformat(period['end'])
                fiscal = period.get('basis') == 'fiscal_year'
                valid = start <= end <= cutoff
                if annual:
                    valid = valid and fiscal == (annual.get('basis') == 'fiscal_year')
                if fiscal:
                    fiscal_end = date.fromisoformat(period['fiscal_year_end'])
                    valid = (valid and not (start == date(start.year, 1, 1) and fiscal_end == date(start.year, 12, 31))
                             and start <= cutoff <= fiscal_end and 350 <= (fiscal_end - start).days + 1 <= 371)
                    if annual:
                        annual_start, annual_end = date.fromisoformat(annual['start']), date.fromisoformat(annual['end'])
                        days = (annual_end - annual_start).days + 1
                        if days in (365, 366):
                            valid = valid and (start.month, start.day) == (annual_start.month, annual_start.day)
                            valid = valid and (fiscal_end.month, fiscal_end.day) == (annual_end.month, annual_end.day)
                        elif days in (364, 371):
                            valid = valid and start.weekday() == annual_start.weekday() and fiscal_end.weekday() == annual_end.weekday()
                else:
                    valid = valid and start == date(cutoff.year, 1, 1)
            except (KeyError, TypeError, ValueError):
                valid = False
            if not valid:
                errors.append({'code': 'current_revenue_period', 'path': path + '.period',
                               'message': '今年营业收入须从当年1月1日或当前非自然年财年起始日累计至已披露期末，不能用单季或旧财年替代。'})
            try:
                disclosed = date.fromisoformat(metric['statement_date'])
                disclosed_ok = end is not None and end <= disclosed <= cutoff
            except (KeyError, TypeError, ValueError):
                disclosed_ok = False
            if not disclosed_ok:
                errors.append({'code': 'current_revenue_disclosure', 'path': path + '.statement_date',
                               'message': '记录实际公开披露日，须不早于累计期末且不晚于研究截至日。'})
            continue
        if metric['key'] not in ('revenue', 'international_revenue', 'international_revenue_share') or metric['value'] == '-':
            continue
        path = f'basic_info[{index}].period'
        period = metric.get('period')
        valid = isinstance(period, dict)
        if valid:
            try:
                start, end = date.fromisoformat(period['start']), date.fromisoformat(period['end'])
                calendar_year = (start == date(cutoff.year - 1, 1, 1) and end == date(cutoff.year - 1, 12, 31))
                fiscal = period.get('basis') == 'fiscal_year'
                valid = (end <= cutoff and 350 <= (end - start).days + 1 <= 371
                         and (not fiscal and calendar_year or fiscal and not (start.month == 1 and start.day == 1 and end.month == 12 and end.day == 31)))
            except (KeyError, TypeError, ValueError):
                valid = False
        if not valid:
            errors.append({'code': 'annual_financial_period', 'path': path,
                           'message': '收入及占比须为去年自然年全年；非自然年完整财年须明确 basis=fiscal_year 和起止日期。'})
        else:
            periods.append((period['start'], period['end'], period.get('basis', 'calendar_year')))
    if len(set(periods)) > 1:
        errors.append({'code': 'financial_period_mismatch', 'path': 'basic_info', 'message': '营业收入、国际业务收入及占比须采用同一完整年度。'})
    return errors
