"""Per-company task files referencing a shared versioned research prompt."""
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


def task_contents(task, *, prompt_path, prompt_revision):
    guide = '\n'.join(['# 本公司研究任务', '',
        '每家公司分别读取本目录的 task.json 和 research-template.json，以 task.company 为研究对象；不沿用其它公司的任务或事实。',
        '统一提示词引用（相对于批次目录）：' + prompt_path,
        '提示词版本摘要：' + prompt_revision,
        '先核对批次 batch.json 的提示词引用及摘要。同一版本规则仍在上下文中时直接复用；新版本或上下文缺失时，读取引用的共享提示词。无需每批或每家公司重新复制、嵌入或读取同一份规则。',
        '首次理解结构时读取 research-schema.json，之后只查有疑问的节点；publication-schema.json 仅在相关报错或明确需要时查阅。',
        '复制本目录 research-template.json 后填写，结果写到本 task 目录上一级的 research-result.json；骨架不能直接交付，公开 JSON 不能用作研究输入。',
        'task_id、input_context、reference、research_as_of 和动态窗口保持本公司任务给定值；generated_on 为实际整理日。按共享提示词研究，保存本公司 research-result.json 初稿后，必须重新读取 business 及相关资料卡，对照索引及匹配案例复核（含 partial）；结论仅补入 business 覆盖记录，再按 README.md 导出，未复核不得导出。',
        '任务 ID：' + task['task_id'], '研究截至日：' + task['research_as_of'],
        '动态窗口：' + task['constraints']['window']['start'] + ' 至 ' + task['research_as_of'], ''])
    dump = lambda obj: json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    return {'task.json':dump(task),'research.md':guide,'research-template.json':dump(research_template(task)),
            'research-schema.json':resource_text('schemas','profile.schema.json'),
            'publication-schema.json':resource_text('schemas','publication.schema.json')}
