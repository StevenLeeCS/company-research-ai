"""Explicitly project validated research into public company content."""

from copy import deepcopy
from .errors import TaskError
from .research_process import public_process


def select(record, keys):
    return {key:deepcopy(record[key]) for key in keys if key in record}


def publishable_business(business):
    result={'paragraphs':[select(p,['text','source_ids']) for p in business['paragraphs']]}
    def services(items):
        return [select(item,['name','description','source_ids','website']) for item in items]
    brands=[]
    for brand in business['brands']:
        public=select(brand,['name','description','source_ids','website'])
        public['industries']=[select(item,['level1','level2']) for item in brand['industries']]
        public['products']=[select(item,['category','series','representative_products',
            'description','source_ids','website']) for item in brand['products']]
        public['services']=services(brand['services'])
        brands.append(public)
    result['brands']=brands
    result['services']=services(business['services'])
    return result


def publishable_profile(research):
    paragraphs=lambda section: [select(p,['text','source_ids']) for p in research[section]['paragraphs']]
    entity=select(research['entity'],['name_zh','name_en','scope','legal_name_zh','consumer_brand',
        'corporate_website','corporate_website_en','retail_website','parent_website','source_ids'])
    metrics=[select(item,['key','label','value','display','unit','as_of','period','scope',
        'operator','source_ids']) for item in research['basic_info'] if item['value'] is not None]
    for metric in metrics:
        if 'period' in metric: metric['period']=select(metric['period'],['start','end'])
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
    result = {
        'schema_version':'3.0','artifact_kind':'company_profile','language':research['language'],
        'generated_on':research['generated_on'],'research_as_of':research['research_as_of'],
        'input_context':select(research['input_context'],['name_zh','name_en','industry_level1',
            'industry_level2','official_website','company_type','logo_url']),
        'entity':entity,
        'basic_info':metrics,
        'overview':{'paragraphs':paragraphs('overview')},
        'business':publishable_business(research['business']),
        'global_presence':{'paragraphs':paragraphs('global_presence'),
            'office_count':select(research['global_presence']['office_count'],['value','operator','unit','as_of','source_ids'])
                if research['global_presence'].get('office_count') else None,
            'office_regions':[select(item,['region','countries','source_ids'])
                for item in research['global_presence']['office_regions']]},
        'developments':{'window':deepcopy(research['developments']['window']), 'items':[select(item,['id','title','category','importance','display_date','summary','status',
            'future_plan','source_ids']) for item in research['developments']['items']]},
        'sources':[dict(select(source, ['id','type','accessed_on','published_at']), title='补充资料', url=None)
            if source['type'] == 'supplementary' else select(source,['id','title','url','type','accessed_on','published_at','report_period','evidence_pages'])
            for source in research['sources']],
    }
    result['report_template'] = research['report_template']
    result['research_process'] = public_process(research['research_process'], research['sources'])
    if research['global_presence'].get('office_count') is None:
        result['global_presence'].pop('office_count')
    return result
