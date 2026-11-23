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
    result = {'schema_version':'0.4','task_id':task['task_id'],'artifact_kind':'ai_research_result',
            'production_method':'upstream_ai_research','generated_on':today_shanghai(),
            'research_as_of':task['research_as_of'],'language':'zh-CN','status':'partial',
            'input_context':deepcopy(task['company']),'reference':deepcopy(task['reference']),
            'entity':{'name_zh':task['company']['name_zh'] or task['company']['name_en'],'scope':'','source_ids':[]},
            'basic_info':[],'overview':{'paragraphs':[]},'business':{'paragraphs':[],'brands':[],'services':[]},
            'global_presence':{'paragraphs':[],'market_regions':[],'operating_regions':[]},
            'developments':{'window':dict(task['constraints']['window'],max_items=5),'items':[]},
            'sources':[],'quality':{'missing_fields':[],'conflicts':[]},
            'report_template': TEMPLATE}
    result['basic_info'] = [{'key': key, 'label': label, 'value': '-', 'source_ids': []}
                                for key, label in CORE_METRICS]
    for section in ('overview', 'business', 'global_presence'):
        result[section]['paragraphs'] = [{'text': '-', 'source_ids': []}]
    for group in ('market_regions', 'operating_regions'):
        result['global_presence'][group] = [
            {'region': region, 'countries': ['-'], 'source_ids': []} for region in CONTINENTS]
    return result


def task_contents(task, *, prompt_path, prompt_revision):
    guide = '\n'.join(['# 本公司研究任务', '',
        '每家公司分别读取本目录 task.json、research-template.json 和 process-template.json，以 task.company 为研究对象；不沿用其它公司的任务或事实。',
        '统一提示词引用（相对于批次目录）：' + prompt_path,
        '提示词版本摘要：' + prompt_revision,
        '先核对批次 batch.json 的提示词引用及摘要。同一版本规则仍在上下文中时直接复用；新版本或上下文缺失时，读取引用的共享提示词。无需每批或每家公司重新复制、嵌入或读取同一份规则。',
        '首次理解结构时读取 research-schema.json 和 process-schema.json，之后只查相关节点；公开格式仅在相关报错时查阅。',
        '复制两份骨架分别填写：正文写到本 task 目录上一级 research-result.json，过程写到同目录 research-process.json；骨架不能直接交付，公开 JSON 不能用作研究输入。',
        'task_id、input_context、reference、research_as_of 和动态窗口保持本公司任务给定值；generated_on 为实际整理日。',
        '保存初稿后，按共享提示词第四节完成一次品牌、产品与服务必做复核（含 partial），未复核不得导出；具体范围、补查、结束条件及记录位置见该节，操作命令见 README.md。',
        '任务 ID：' + task['task_id'], '研究截至日：' + task['research_as_of'],
        '动态窗口：' + task['constraints']['window']['start'] + ' 至 ' + task['research_as_of'], ''])
    dump = lambda obj: json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    return {'task.json':dump(task),'research.md':guide,'research-template.json':dump(research_template(task)),
            'process-template.json':dump(process_template(task)),
            'research-schema.json':resource_text('schemas','profile.schema.json'),
            'process-schema.json':resource_text('schemas','process.schema.json'),
            'publication-schema.json':resource_text('schemas','publication.schema.json')}
