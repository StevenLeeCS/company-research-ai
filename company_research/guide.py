"""Self-contained task files built from the single research prompt."""
from copy import deepcopy
from importlib.resources import files
import json

from .input import today_shanghai
from .report_template import TEMPLATE, CORE_METRICS, CONTINENTS
from .research_process import process_template

AGENT_PROMPT = 'research.md'


def resource_text(directory, name):
    return files('company_research').joinpath(directory, name).read_text(encoding='utf-8')


def research_template(task):
    result = {'schema_version':'0.2','task_id':task['task_id'],'artifact_kind':'ai_research_result',
            'production_method':'upstream_ai_research','generated_on':today_shanghai(),
            'research_as_of':task['research_as_of'],'language':'zh-CN','status':'partial',
            'input_context':deepcopy(task['company']),'reference':deepcopy(task['reference']),
            'entity':{'name_zh':task['company']['name_zh'] or task['company']['name_en'],'scope':'','source_ids':[]},
            'basic_info':[],'overview':{'paragraphs':[]},'business':{'paragraphs':[],'brands':[],'services':[]},
            'global_presence':{'paragraphs':[],'office_count':None,'office_regions':[]},
            'developments':{'window':dict(task['constraints']['window'],max_items=5),'items':[]},
            'sources':[],'quality':{'missing_fields':[],'conflicts':[]},
            'research_process': process_template(), 'report_template': TEMPLATE}
    result['basic_info'] = [{'key': key, 'label': label, 'value': '-', 'source_ids': []}
                                for key, label in CORE_METRICS]
    for section in ('overview', 'business', 'global_presence'):
        result[section]['paragraphs'] = [{'text': '-', 'source_ids': []}]
    result['global_presence']['office_regions'] = [
            {'region': region, 'countries': ['-'], 'source_ids': []} for region in CONTINENTS]
    result['global_presence'].pop('office_count')
    return result


def task_contents(task, *, prompt=None):
    prompt = resource_text('prompts', AGENT_PROMPT) if prompt is None else prompt
    guide = '\n'.join(['# 本公司研究任务', '',
        '每家公司读取自己的 task.json 和 research-template.json，以 task.company 为研究对象，不沿用其它公司的数据。',
        '下文已包含完整批次提示词。首次处理本批次时读取本说明和 research-schema.json；同批可复用规则，字段有疑问时查相关 Schema 节点。换批次或上下文缺失、规则不一致时重读；publication-schema.json 只在相关报错或需要时查阅。',
        '按 README.md 操作流程研究并填写骨架，写到本 task 目录上一级的 research-result.json。骨架不是成果，公开 JSON 也不是研究输入。',
        'task_id、input_context、reference、research_as_of、动态窗口和模板标识保持任务值；generated_on 填实际整理日。',
        '任务 ID：' + task['task_id'], '研究截至日：' + task['research_as_of'],
        '动态窗口：' + task['constraints']['window']['start'] + ' 至 ' + task['research_as_of'], '',
        prompt.rstrip(), ''])
    dump = lambda obj: json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    return {'task.json':dump(task),'research.md':guide,'research-template.json':dump(research_template(task)),
            'research-schema.json':resource_text('schemas','profile.schema.json'),
            'publication-schema.json':resource_text('schemas','publication.schema.json')}
