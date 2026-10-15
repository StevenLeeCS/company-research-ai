"""Self-contained task files built from the single research prompt."""
from copy import deepcopy
from importlib.resources import files
import json

from .input import today_shanghai

AGENT_PROMPT = 'research.md'


def resource_text(directory, name):
    return files('company_research').joinpath(directory, name).read_text(encoding='utf-8')


def research_template(task):
    return {'schema_version':'0.1','task_id':task['task_id'],'artifact_kind':'ai_research_result',
            'production_method':'upstream_ai_research','generated_on':today_shanghai(),
            'research_as_of':task['research_as_of'],'language':'zh-CN','status':'partial',
            'input_context':deepcopy(task['company']),'reference':deepcopy(task['reference']),
            'entity':{'name_zh':task['company']['name_zh'] or task['company']['name_en'],'scope':'','source_ids':[]},
            'basic_info':[],'overview':{'paragraphs':[]},'business':{'paragraphs':[],'brands':[],'services':[]},
            'global_presence':{'paragraphs':[],'office_count':None,'office_regions':[]},
            'developments':{'window':dict(task['constraints']['window'],max_items=5),'items':[]},
            'sources':[],'quality':{'missing_fields':[],'conflicts':[]}}


def task_contents(task, *, prompt=None):
    prompt = resource_text('prompts', AGENT_PROMPT) if prompt is None else prompt
    guide = '\n'.join(['# 本公司研究任务', '',
        '阅读 task.json、research-template.json、research-schema.json 和 publication-schema.json。',
        '以 task.company 为唯一研究对象。按 README.md 的操作流程完成本公司的研究结果。',
        '结果写到本 task 目录上一级的 research-result.json；不得把公开 JSON 当作研究输入。',
        '任务 ID：' + task['task_id'], '研究截至日：' + task['research_as_of'],
        '动态窗口：' + task['constraints']['window']['start'] + ' 至 ' + task['research_as_of'], '',
        prompt.rstrip(), '', '完成后执行 export-batch，按 errors[].path 修正已有结果再试。',
        'task_id、input_context、reference、research_as_of 保持任务给定值；骨架不是完成的研究。', ''])
    dump = lambda obj: json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    return {'task.json':dump(task),'research.md':guide,'research-template.json':dump(research_template(task)),
            'research-schema.json':resource_text('schemas','profile.schema.json'),
            'publication-schema.json':resource_text('schemas','publication.schema.json')}
