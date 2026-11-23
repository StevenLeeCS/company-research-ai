"""Explicitly project validated research into public company content."""

from copy import deepcopy
from urllib.parse import urlsplit
from .errors import TaskError
from .research_process import public_process
from .report_template import fixed_metric_display, reader_metric_scope, country_examples, BASIC_COUNTRY_LIMIT, REGION_COUNTRY_LIMIT


def select(record, keys):
    return {key:deepcopy(record[key]) for key in keys if key in record}


def homepage_url(value):
    """Normalize a known official website for navigation, without inventing evidence."""
    if not isinstance(value, str) or not value:
        return None
    value = value.strip()
    candidate = value if '://' in value else 'https://' + value
    try:
        parts = urlsplit(candidate)
        parts.port
        if (parts.scheme not in ('http', 'https') or not parts.hostname or
                parts.username is not None or parts.password is not None or
                any(c.isspace() or ord(c) < 33 for c in candidate)):
            return None
    except ValueError:
        return None
    return candidate


def publishable_business(business, default_website=None):
    result={'paragraphs':[select(p,['text','source_ids']) for p in business['paragraphs']]}
    def linked(record, keys, fallback):
        result = select(record, keys)
        result['website'] = record.get('website') or fallback
        if not result['website']:
            raise TaskError('missing_business_website', 'business', 'Every product/service title needs a corresponding page, supporting source or relevant brand/company homepage.')
        return result
    def services(items, fallback):
        return [linked(item,['name','description','source_ids','website'], fallback) for item in items]
    brands=[]
    for brand in business['brands']:
        public=select(brand,['name','description','source_ids','website'])
        public['industries']=[select(item,['level1','level2']) for item in brand['industries']]
        fallback = homepage_url(brand.get('website')) or default_website
        public['products']=[linked(item,['category','series','representative_products',
            'description','source_ids','website'], fallback) for item in brand['products']]
        public['services']=services(brand['services'], fallback)
        brands.append(public)
    result['brands']=brands
    result['services']=services(business['services'], default_website)
    return result


def publishable_profile(research):
    paragraphs=lambda section: [select(p,['text','source_ids']) for p in research[section]['paragraphs']]
    entity=select(research['entity'],['name_zh','name_en','scope','legal_name_zh','consumer_brand',
        'corporate_website','corporate_website_en','retail_website','parent_website','source_ids'])
    metrics=[select(item,['key','label','value','display','unit','as_of','period','scope',
        'statement_date','display_countries','operator','source_ids']) for item in research['basic_info'] if item['value'] is not None]
    for metric in metrics:
        display = fixed_metric_display(metric)
        if display is not None:
            metric['display'] = display
        if 'scope' in metric:
            scope = reader_metric_scope(metric)
            if scope:
                metric['scope'] = scope
            else:
                metric.pop('scope')
        if metric['key'] == 'sales_coverage' and (metric.get('display_countries') or
                isinstance(metric['value'], list) and len(metric['value']) > BASIC_COUNTRY_LIMIT):
            metric['display_countries'] = country_examples(metric, 'value', BASIC_COUNTRY_LIMIT)
        if 'period' in metric: metric['period']=select(metric['period'],['start','end','basis','fiscal_year_end'])
        value=metric['value']
        scalar=lambda v: isinstance(v,(str,int,float,bool))
        if scalar(value) or isinstance(value,list) and all(scalar(v) for v in value):
            continue
        if metric['key']=='listing' and isinstance(value,list) and all(
            isinstance(v,dict) and all(isinstance(v.get(k),str) and v[k].strip() for k in ['exchange','ticker'])
            for v in value):
            metric['value']=[select(v,['exchange','ticker']) for v in value]
            continue
        raise TaskError('invalid_public_metric_value','basic_info.'+metric['key']+'.value',
            '发布基础值仅接受文字、数值、布尔值、简单值列表或 exchange/ticker 上市列表；请将其他结构拆成明确的基础信息项。')
    def region(row):
        public = select(row, ['region','countries','display_countries','coverage','source_ids'])
        if row.get('display_countries') or len(row['countries']) > REGION_COUNTRY_LIMIT:
            public['display_countries'] = country_examples(row, 'countries', REGION_COUNTRY_LIMIT)
        return public

    result = {
        'schema_version':'5.0','artifact_kind':'company_profile','language':research['language'],
        'generated_on':research['generated_on'],'research_as_of':research['research_as_of'],
        'input_context':select(research['input_context'],['name_zh','name_en','industry_level1',
            'industry_level2','official_website','company_type','logo_url']),
        'entity':entity,
        'basic_info':metrics,
        'overview':{'paragraphs':paragraphs('overview')},
        'business':publishable_business(research['business'], next((url for value in (
            research['input_context'].get('official_website'), entity.get('corporate_website'),
            entity.get('corporate_website_en'), entity.get('retail_website'))
            if (url := homepage_url(value))), None)),
        'global_presence':{'paragraphs':paragraphs('global_presence'),
            **{group: [region(item)
                       for item in research['global_presence'][group]]
               for group in ('market_regions', 'operating_regions')}},
        'developments':{'window':deepcopy(research['developments']['window']), 'items':[select(item,['id','title','category','importance','display_date','summary','status',
            'future_plan','source_ids']) for item in research['developments']['items']]},
        'sources':[dict(select(source, ['id','type','accessed_on','published_at']), title='Supplementary material', url=None)
            if source['type'] == 'supplementary' else select(source,['id','title','url','type','accessed_on','published_at','report_period','evidence_pages'])
            for source in research['sources']],
    }
    result['report_template'] = research['report_template']
    return result


def publishable_research_process(research, document):
    report = publishable_profile(research)
    return {'schema_version': '1.0', 'artifact_kind': 'company_research_process_publication',
            'task_id': document['task_id'], 'research_as_of': document['research_as_of'],
            'generated_on': report['generated_on'], 'input_context': report['input_context'],
            'entity': report['entity'], 'window': report['developments']['window'],
            'sources': report['sources'],
            'research_process': public_process(document['research_process'], report['sources'])}
