"""Offline structure and consistency checks; not independent fact verification."""

import calendar
from datetime import date
from functools import lru_cache
from importlib.resources import files
import json
import ipaddress
import math
import re
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, FormatChecker

from .errors import TaskError
from .input import parse_date, today_shanghai
from .source_policy import source_rank, is_placeholder_host
from .report_template import template_issues, financial_period_issues
from .research_process import process_issues


@lru_cache(maxsize=5)
def schema_validator(name):
    schema = json.loads(files('company_research').joinpath('schemas', name+'.schema.json').read_text(encoding='utf-8'))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def schema_issues(name, data, code='schema_error'):
    return [{'code':code, 'path':'$'+''.join('['+str(p)+']' if isinstance(p,int) else '.'+p for p in e.absolute_path),
             'message':e.message} for e in schema_validator(name).iter_errors(data)]


def body_texts(profile):
    texts = [p['text'] for section in ['overview','business','global_presence'] for p in profile[section]['paragraphs']]
    business=profile['business']
    for brand in business.get('brands',[]):
        texts.append(brand['description'])
        texts += [item['description'] for group in ('products','services') for item in brand[group]]
    texts += [item['description'] for item in business.get('services',[])]
    return texts


def validate_profile(task, profile):
    report = {'ok':False, 'errors':[], 'warnings':[], 'body_word_count':0,
              'facts_independently_verified':False,
              'verification_scope':'Offline structure, citations, dates and task consistency; source content and factual support are checked by the researching agent.'}
    errors, warnings = report['errors'], report['warnings']
    errors.extend(schema_issues('task', task, 'task_schema_error'))
    errors.extend(schema_issues('profile', profile))
    if errors:
        return report

    def error(code, path, message):
        errors.append({'code':code,'path':path,'message':message})

    if profile.get('report_template') != task['constraints'].get('report_template'):
        error('template_mismatch', 'report_template', 'The result template must match this company task.')
    errors.extend(template_issues(profile))

    def dated(value, path, allow_month=False):
        if value is None:
            return None
        try:
            if allow_month and isinstance(value,str) and re.fullmatch(r'\d{4}-\d{2}', value):
                return parse_date(value+'-01',path)
            return parse_date(value,path)
        except TaskError as exc:
            error('invalid_date',path,exc.message)
            return None

    cutoff = dated(task['research_as_of'],'task.research_as_of')
    operation_day = parse_date(today_shanghai(), 'today')
    start = dated(task['constraints']['window']['start'],'task.constraints.window.start')
    end = dated(task['constraints']['window']['end'],'task.constraints.window.end')
    if cutoff is None or start is None or end is None:
        return report
    if cutoff.year < 2:
        error('invalid_research_cutoff','task.research_as_of','研究截止日必须能向前回看一个完整日历年。')
        return report
    errors.extend(financial_period_issues(profile, cutoff))
    expected_start = cutoff.replace(year=cutoff.year-1,day=min(cutoff.day,calendar.monthrange(cutoff.year-1,cutoff.month)[1]))
    if start != expected_start or end != cutoff:
        error('window_mismatch','task.constraints.window','任务窗口必须是截止日向前 12 个日历月。')
    if profile['task_id'] != task['task_id']:
        error('task_mismatch','task_id','The result does not belong to this task.')
    if profile['input_context'] != task['company']:
        error('input_changed','input_context','Keep original company header fields and Logo URL unchanged.')
    if profile['reference'] != task['reference']:
        error('reference_mismatch','reference','输入文件关联与任务不一致。')
    if profile['research_as_of'] != task['research_as_of']:
        error('cutoff_mismatch','research_as_of','研究截止日期与任务不一致。')
    wanted_window = dict(task['constraints']['window'], max_items=5)
    if profile['developments']['window'] != wanted_window:
        error('window_mismatch','developments.window','动态窗口与任务不一致。')

    sources = {}
    for i, source in enumerate(profile['sources']):
        if source['id'] in sources:
            error('duplicate_source',f'sources[{i}].id','Duplicate source ID.')
        sources[source['id']] = source
    def http_host(url, path):
        try:
            parts=urlsplit(url)
            parts.port
            if (parts.scheme not in ('http','https') or not parts.hostname
                    or parts.username is not None or parts.password is not None
                    or any(c.isspace() for c in url)):
                raise ValueError(url)
            host=parts.hostname.lower()
            try:
                ipaddress.ip_address(host)
            except ValueError:
                ascii_host=host.encode('idna').decode('ascii')
                labels=ascii_host.rstrip('.').split('.')
                if len(ascii_host)>253 or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',label) for label in labels):
                    raise ValueError(url)
            if is_placeholder_host(host):
                error('placeholder_url', path, '示例、测试或占位域名不能作为公司网站或事实来源：' + url +
                      '。请提供实际读取的来源页面；无法核实的事实留空并说明缺失，不得虚构链接。')
                return None
            return host
        except (ValueError, TypeError, AttributeError, UnicodeError):
            error('invalid_url',path,'Source and website URLs must use HTTP(S) without embedded credentials.')
            return None

    for i, source in enumerate(profile['sources']):
        if source['type'] not in task['constraints']['source_types']:
            error('disallowed_source_type', f'sources[{i}].type', '该来源类型不在本任务允许范围内：' + source['type'])
        if source['type'] == 'supplementary':
            if not task.get('supplementary_material', '').strip():
                error('missing_supplementary_material', f'sources[{i}]', '任务未提供补充资料，不能引用补充资料。')
        else:
            http_host(source['url'], f'sources[{i}].url')

    if task['constraints'].get('source_priority'):
        for i, conflict in enumerate(profile['quality'].get('conflicts', [])):
            path = f'quality.conflicts[{i}].selected_source_id'
            selected = conflict.get('selected_source_id')
            refs = conflict['source_ids']
            if not selected:
                error('missing_conflict_selection', path, '冲突须注明采用的 selected_source_id 及取舍原因。')
            elif selected not in sources:
                error('unknown_source', path, '采用的来源 ID 不存在：' + selected)
            elif selected not in refs:
                error('conflict_selection_mismatch', path, '采用的来源须在本次冲突的 source_ids 中。')
            elif all(ref in sources for ref in refs) and source_rank(sources[selected]) > min(source_rank(sources[ref]) for ref in refs):
                error('source_priority_mismatch', path, '同主体、同统计期及口径的冲突须按补充资料 > 官网 > 其它选择。')

    def walk(value, path='$'):
        if isinstance(value,dict):
            for key, item in value.items():
                field=path+'.'+key
                if key in ('source_ids','source_id','selected_source_id'):
                    refs=item if key=='source_ids' else [item]
                    if not isinstance(refs,list) or any(not isinstance(r,str) for r in refs):
                        error('schema_error',field,'引用须为字符串 ID 列表。')
                    else:
                        for ref in refs:
                            if ref not in sources:
                                error('unknown_source',field,'Unknown cited source ID: '+ref)
                elif key in ('as_of','observed_on','statement_date','accessed_on','attempted_on','published_at','generated_on','research_as_of','event_date'):
                    parsed=dated(item,field,allow_month=key=='event_date')
                    limit = operation_day if key in ('generated_on','accessed_on','attempted_on') else cutoff
                    if parsed and parsed>limit:
                        error('future_date',field,'操作日期晚于当天。' if key in ('generated_on','accessed_on','attempted_on') else '事实／事件日期晚于研究截止日。')
                else:
                    walk(item,field)
        elif isinstance(value,list):
            for index,item in enumerate(value):
                walk(item,path+f'[{index}]')
        elif isinstance(value,float) and not math.isfinite(value):
            error('nonfinite_number',path,'数值必须为有限数字。')
    walk(profile)
    for i,item in enumerate(profile['basic_info']):
        if item['value'] is not None and item['value'] != '-' and not item.get('source_ids'):
            error('missing_evidence',f'basic_info[{i}].source_ids','Known key information requires evidence.')
        if item.get('period'):
            pstart=dated(item['period']['start'],f'basic_info[{i}].period.start')
            pend=dated(item['period']['end'],f'basic_info[{i}].period.end')
            if pstart and pend and (pstart>pend or pend>cutoff):
                error('invalid_period',f'basic_info[{i}].period','统计期间无效或晚于截止日。')
    for section in ['entity']:
        for key in ['corporate_website','corporate_website_en','retail_website','parent_website']:
            if profile[section].get(key):
                http_host(profile[section][key],section+'.'+key)

    def business_website(record,path):
        if record.get('website'):
            http_host(record['website'],path+'.website')
    for i,brand in enumerate(profile['business'].get('brands',[])):
        path=f'business.brands[{i}]'
        business_website(brand,path)
        for group in ('products','services'):
            for j,item in enumerate(brand[group]):
                business_website(item,path+f'.{group}[{j}]')
                if group == 'products':
                    for k, product in enumerate(item['representative_products']):
                        business_website(product, path + f'.products[{j}].representative_products[{k}]')
    for i,item in enumerate(profile['business'].get('services',[])):
        business_website(item,f'business.services[{i}]')

    brand_names=set()
    for i,brand in enumerate(profile['business'].get('brands',[])):
        key=brand['name'].strip().casefold()
        if key in brand_names:
            error('duplicate_brand',f'business.brands[{i}].name','同一品牌应合并产品与服务，不能重复列出。')
        brand_names.add(key)

    tiers = [item.get('importance') for item in profile['developments']['items']]
    if any(tier is not None for tier in tiers):
        if any(tier is None for tier in tiers):
            error('incomplete_development_tiers', 'developments.items', '已使用动态分级时，逐条标明重要或一般，不能推定未标记项。')
        if tiers.count('major') > 2 and 'regular' in tiers:
            error('development_tier_mismatch', 'developments.items', '重要动态超过2条时，不补充一般动态。')

    news_ids=set()
    for i,item in enumerate(profile['developments']['items']):
        path=f'developments.items[{i}]'
        if item['id'] in news_ids:
            error('duplicate_development',path+'.id','动态 ID 重复。')
        news_ids.add(item['id'])
        if item.get('future_plan') and item['status'] not in ('announced','planned'):
            error('plan_status_mismatch',path+'.status','含未完成未来计划的动态必须标记 announced 或 planned；完成事项请拆分记录。')
        conflict_dates=[]
        for j,reported in enumerate(item.get('reported_event_dates',[])):
            parsed=dated(reported['value'],path+f'.reported_event_dates[{j}].value')
            if parsed:
                conflict_dates.append(parsed)
                if parsed>cutoff:
                    error('future_date',path+f'.reported_event_dates[{j}].value','来源所述已发生事件日期不能晚于研究截止日。')
        expected=item['published_at'] if item['date_basis']=='published_at' else item['event_date']
        if item['display_date']!=expected:
            error('date_basis_mismatch',path+'.display_date','展示日期必须对应声明的日期依据。')
        month=item['date_precision']=='month'
        if month != (len(item['display_date'])==7) or month != (item['date_basis']=='event_month'):
            error('date_precision_mismatch',path+'.date_precision','日期精度与日期格式／依据不一致。')
        first=dated(item['display_date'],path+'.display_date',allow_month=month)
        if first:
            last=first.replace(day=calendar.monthrange(first.year,first.month)[1]) if month else first
            if first<start or last>end:
                error('development_outside_window',path+'.display_date','动态必须完整落在最近 12 个月窗口内。')
        if item['date_basis']=='published_at' and (item['event_date'] is not None or item.get('reported_event_dates')):
            if len(set(conflict_dates)) < 2:
                error('date_basis_mismatch',path+'.event_date','已知且无冲突事件日应优先用于展示。')

    missing=profile['quality']['missing_fields']
    def missing_reason(path):
        return any(path==item['path'] or path.startswith(item['path']+'.') for item in missing)
    empties=[]
    if not profile['basic_info']: empties.append('basic_info')
    business=profile['business']
    if profile['quality']['missing_fields'] and profile['status'] != 'partial':
        error('partial_status_required','status','Use partial when information gaps are declared.')
    if not business['brands'] and not business['services']:
        empties.append('business')
    if not profile['global_presence']['paragraphs'] and not profile['global_presence']['operating_regions']: empties.append('global_presence')
    if not profile['developments']['items']: empties.append('developments')
    for path in empties:
        if not missing_reason(path):
            error('missing_reason',path,'An empty section requires a specific missing/not-applicable reason.')
    if profile['status']=='partial' and not missing:
        error('missing_reason','quality.missing_fields','A partial result must explain its gaps or limitations.')
    text=' '.join(body_texts(profile))
    count=len(re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*",text))
    report['body_word_count']=count
    if count<400:
        if profile['status']!='partial' or not missing:
            error('short_body','overview','For a body under 400 words, retain partial status and explain the evidence limits.')
        else:
            warnings.append({'code':'short_body','path':'overview','message':'Limited evidence: retaining a short supported body.'})
    elif count>900:
        warnings.append({'code':'long_body','path':'overview','message':'The body exceeds the approximate 900-word target; review for unnecessary repetition.'})
    if profile['status']=='partial':
        warnings.append({'code':'partial_result','path':'status','message':'The report has declared research limitations.'})
    report['ok']=not errors
    return report


def validate_process(task, profile, document):
    errors = schema_issues('process', document, 'process_schema_error')
    result = {'ok': False, 'errors': errors, 'warnings': []}
    if errors:
        return result
    def error(code, path, message):
        errors.append({'code': code, 'path': path, 'message': message})
    for key in ('task_id', 'research_as_of'):
        if document[key] != task[key]:
            error('process_task_mismatch', key, '独立过程不属于本公司任务或截止日。')
    process = document['research_process']
    errors.extend(process_issues({'research_process': process, 'sources': profile['sources']}))
    sources = {s['id'] for s in profile['sources']}
    def walk(value, path='research_process'):
        if isinstance(value, dict):
            for key, item in value.items():
                field = path + '.' + key
                if key in ('source_id', 'source_ids'):
                    for ref in item if isinstance(item, list) else [item]:
                        if ref not in sources:
                            error('unknown_source', field, '过程引用的来源 ID 不在本公司正文来源中：' + ref)
                else:
                    walk(item, field)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, path + f'[{index}]')
    walk(process)
    for index, row in enumerate(process['failed_sources']):
        path = f'research_process.failed_sources[{index}]'
        try:
            attempted = parse_date(row['attempted_on'], path + '.attempted_on')
            if attempted > parse_date(today_shanghai(), 'today'):
                error('future_date', path + '.attempted_on', '尝试日期不能晚于当天。')
        except TaskError as exc:
            error('invalid_date', path + '.attempted_on', exc.message)
        try:
            parts = urlsplit(row['url'])
            parts.port
            if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username is not None
                    or parts.password is not None or any(c.isspace() for c in row['url'])):
                raise ValueError(row['url'])
            if is_placeholder_host(parts.hostname):
                error('placeholder_url', path + '.url', 'Placeholder links are not allowed.')
        except (ValueError, UnicodeError):
            error('invalid_url', path + '.url', '失败入口须为无登录凭据的 HTTP(S) URL。')
    result['ok'] = not errors
    return result
