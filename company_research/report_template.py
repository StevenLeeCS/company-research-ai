"""Fixed response slots; missing research is explicit rather than silently omitted."""

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import re

TEMPLATE = 'core-v4-en-preview'
CORE_METRICS = (
    ('legal_name', 'Legal entity / parent'), ('founded', 'Founded'),
    ('headquarters', 'Headquarters'), ('listing', 'Listing status'),
    ('employees', 'Employees'), ('revenue', 'Annual revenue'),
    ('current_year_revenue', 'Current-year revenue'),
    ('international_revenue', 'International revenue'),
    ('international_revenue_share', 'International revenue share'),
    ('sales_coverage', 'Sales coverage'),
)
CONTINENTS = ('Asia', 'Europe', 'Africa', 'North America', 'South America', 'Oceania')
BASIC_COUNTRY_LIMIT = 5
REGION_COUNTRY_LIMIT = 10
CHINA = {'中国', '中国大陆', '中国内地', '中国香港', '中国澳门', '香港', '澳门',
         '中华人民共和国', 'china', 'prc', 'p.r.c.', 'mainland china', 'hong kong', 'macao', 'macau', 'hong kong sar', 'macao sar', 'macau sar', 'china (mainland)', "people's republic of china"}
OPERATOR_WORDS = {'~': ('about ', 'approximately ', '~'), '>': ('over ', 'more than ', '>'),
                  '>=': ('at least ', '>='), '<': ('under ', 'less than ', '<'),
                  '<=': ('at most ', '<=')}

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
    compact = re.sub(r'\s+', '', str(unit)).upper()
    aliases = {'USD':'USD','US$':'USD','EUR':'EUR','GBP':'GBP','HKD':'HKD','JPY':'JPY','CNY':'CNY','RMB':'CNY','AUD':'AUD','CAD':'CAD','SGD':'SGD'}
    for scale,multiplier in (('BILLION',1000000000),('MILLION',1000000),('THOUSAND',1000),('',1)):
        for name,currency in aliases.items():
            if compact in ({name+scale,scale+name} if scale else {name}):
                return currency,Decimal(multiplier)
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
    number,qualifier,inline = parts
    qualifier = OPERATOR_WORDS.get(item.get('operator'), (qualifier,))[0]
    if item['key']=='international_revenue_share':
        return qualifier+_readable_number(number)+'%' if item.get('unit',inline) in ('%','％') else None
    currency = _money_unit(inline or item.get('unit',''))
    if not currency:
        return None
    name,multiplier=currency
    with localcontext() as context:
        context.prec=max(28,len(number.as_tuple().digits)+15)
        amount=number*multiplier
        if compact_currency:
            for divisor,suffix in ((1000000000,' billion'),(1000000,' million'),(1000,' thousand'),(1,'')):
                if abs(amount)>=divisor or divisor==1:
                    return qualifier+name+' '+_readable_number(amount/divisor)+suffix
        return qualifier+name+' '+_readable_number(amount)


def country_examples(record, field, limit):
    """Select presentation names without modifying the full research list."""
    names = record.get('display_countries', record.get(field, []))
    return names[:limit] if isinstance(names, list) else []


def fixed_metric_display(item, *, compact_currency=False):
    value=item['value']
    if value=='-':return '-'
    if item['key']=='employees':
        if isinstance(value,(int,float)) and not isinstance(value,bool):
            display=format(int(value) if isinstance(value,float) and value.is_integer() else value,',')
        else:display=str(value)
        if not re.search(r'\b(?:people|employees)\s*$',display,re.I):display+=' '+item.get('unit','people').strip()
        words=OPERATOR_WORDS.get(item.get('operator'),())
        return (words[0] if words else '')+display
    if item['key']=='sales_coverage' and isinstance(value,list):
        return f'Verified {len(value)} markets outside China' if len(value)>BASIC_COUNTRY_LIMIT else ', '.join(v.strip() for v in value)
    if item['key'] in _AMOUNT_KEYS or item['key']=='international_revenue_share':
        return _financial_display(item,compact_currency=compact_currency)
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
            notes.append('Examples: ' + ', '.join(examples))
        if isinstance(value, list):
            notes.append('Non-exhaustive list')
    display = fixed_metric_display(item) or item.get('display', str(value))
    if item.get('as_of') and item['as_of'] not in display:
        notes.append('As of ' + item['as_of'])
    if item.get('period'):
        period = item['period']
        year = period['start'][:4]
        full = period['start'] == year + '-01-01' and period['end'] == year + '-12-31'
        if not (full and year + '年' in re.sub(r'\s+', '', display + item['label'])):
            notes.append(('Fiscal year ' if period.get('basis') == 'fiscal_year' else '')
                         + (year + ' full year' if full else period['start'] + ' to ' + period['end']))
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


def metric_issues(item,path):
    errors=[];value=item['value']
    if value=='-':return errors
    def issue(code,message):errors.append({'code':code,'path':path,'message':message})
    compact=lambda text:re.sub(r'[\s,]','',str(text)).casefold()
    if item['key']=='employees':
        valid=(not isinstance(value,bool) and (isinstance(value,(int,float)) and value>=0 or isinstance(value,str) and re.fullmatch(r'\d+(?:\.\d+)?(?:thousand|million)?(?:people|employees)?',compact(value))))
        primary=fixed_metric_display(item);words=OPERATOR_WORDS.get(item.get('operator'),())
        bare=primary[len(words[0]):] if words else primary
        allowed={compact(bare),compact(primary)}|{compact(word+bare) for word in words}
        if not valid or item.get('unit','people').strip().casefold() not in ('people','employees') or item.get('display') and compact(item['display']) not in allowed:
            issue('employee_primary_value','Use one headcount; put other employee populations in scope. Display must agree with value and unit.')
    if item['key']=='sales_coverage':
        display=item.get('display');texts=(value if isinstance(value,list) else [value])+([display] if display else [])
        # Generated partial-list text explicitly says outside China; do not mistake that qualification for a named market.
        for text in texts:
            if re.fullmatch(r'Verified \d+ markets outside China',str(text)):continue
            parts=re.split(r'[,;:/\n]+',str(text).strip().casefold())
            if any(p.strip() in CHINA or re.fullmatch(r'(?:mainland )?china(?: \(mainland\))?|hong kong(?: sar)?|maca[ou](?: sar)?|prc',p.strip()) for p in parts):
                issue('domestic_sales_coverage','Commercial market coverage excludes China, Hong Kong and Macao.');break
        if isinstance(value,list):
            mismatch=(any(not isinstance(v,str) or not v.strip() or re.search(r'[\d:;\n]',v) for v in value) or len({str(v).strip().casefold() for v in value})!=len(value) or bool(display and compact(display)!=compact(fixed_metric_display(item))))
        else:
            count=r'(?:about|approximately|over|morethan|atleast|>|>=|~)?\d+(?:\.\d+)?\+?(?:countries(?:andterritories)?|countries/territories|markets)'
            raw=compact(value)+(compact(item.get('unit','')) if isinstance(value,(int,float)) else '')
            equivalent={raw}|{compact(w)+raw for w in OPERATOR_WORDS.get(item.get('operator'),())}
            mismatch=not bool(re.fullmatch(count,raw)) or bool(display and compact(display) not in equivalent)
        if mismatch:issue('sales_coverage_display','Use an English country-name array or a qualified numeric market count. Display must agree with the structured value.')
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
            error('placeholder_evidence', path + '.source_ids', 'Use - without citations for unknown content.')
        if not has_reason(path, *reason_paths):
            error('missing_reason', path, 'Record a specific reason for a researched gap in quality.missing_fields.')

    items = profile['basic_info']
    by_key = {}
    for index, item in enumerate(items):
        path = f'basic_info[{index}]'
        key = item['key']
        errors.extend(metric_issues(item, path))
        if 'source_ids' not in item:
            error('missing_evidence_field', path + '.source_ids', 'Keep source_ids for every metric; use [] for unknown values.')
        if key in by_key:
            error('duplicate_metric', path + '.key', 'Fixed metrics cannot be duplicated.')
        by_key[key] = item
        if item['value'] == '-':
            placeholder(item, path, 'basic_info.' + key)
            if item.get('display', '-') != '-' or any(
                    field in item for field in ('unit', 'operator', 'as_of', 'period', 'scope', 'statement_date', 'display_countries')):
                error('placeholder_metadata', path, 'An unknown metric keeps only - and empty citations, without numerical metadata.')
        elif item['value'] is None or item['value'] == '' or item['value'] == []:
            error('invalid_core_value', path + '.value', 'Use - for unknown business content, not null or empty values.')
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
        error('core_metric_order', 'basic_info', 'Keep the ten metrics in template order without extra fields.')
    if len(items) != len(CORE_METRICS) or set(by_key) != {key for key, _ in CORE_METRICS}:
        error('fixed_metric_count', 'basic_info', 'Key information permits exactly the ten fixed metrics.')

    for group in ('market_regions', 'operating_regions'):
        regions = profile['global_presence'][group]
        if [row['region'] for row in regions] != list(CONTINENTS):
            error('region_continents', 'global_presence.' + group, 'Both geographic tables use the fixed six-continent order.')
        countries = set()
        for index, row in enumerate(regions):
            path = f'global_presence.{group}[{index}]'
            if row['countries'] == ['-']:
                placeholder(row, path, f'global_presence.{group}.' + row['region'])
            elif not row['countries'] or '-' in row['countries']:
                error('region_countries', path + '.countries', 'Use verified country names, or ["-"] when unknown.')
            elif not row['source_ids']:
                error('missing_evidence', path + '.source_ids', 'Known countries need actual supporting sources.')
            shown = row.get('display_countries')
            if shown and (row['countries'] == ['-'] or any(x not in row['countries'] for x in shown)):
                error('invalid_display_countries', path, '展示清单只能是已核实完整清单的非空子集。')
            for country in row['countries']:
                if country == '-':
                    continue
                normalized = country.strip().casefold()
                if group == 'market_regions' and normalized in CHINA:
                    error('domestic_market', path + '.countries', 'Commercial market coverage excludes China, Hong Kong and Macao.')
                if normalized in countries:
                    error('duplicate_region_country', path + '.countries', 'A country can occur only once in each table.')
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
                               'message': 'Current-year revenue must accumulate from the current calendar/fiscal-year opening to a disclosed period end, not a standalone quarter or an old year.'})
            try:
                disclosed = date.fromisoformat(metric['statement_date'])
                disclosed_ok = end is not None and end <= disclosed <= cutoff
            except (KeyError, TypeError, ValueError):
                disclosed_ok = False
            if not disclosed_ok:
                errors.append({'code': 'current_revenue_disclosure', 'path': path + '.statement_date',
                               'message': 'Record the actual public disclosure date, between the cumulative period end and research cutoff.'})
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
                           'message': 'Use the previous complete calendar year, or an explicit complete non-calendar fiscal year with actual dates.'})
        else:
            periods.append((period['start'], period['end'], period.get('basis', 'calendar_year')))
    if len(set(periods)) > 1:
        errors.append({'code': 'financial_period_mismatch', 'path': 'basic_info', 'message': 'Revenue, international revenue and share must use the same complete annual period.'})
    return errors
