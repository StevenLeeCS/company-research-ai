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
        '每家公司分别读取 task.json 和 research-template.json，不沿用上一家公司的任务数据。',
        '首次处理本批次时读取本研究说明和 research-schema.json；同批规则仍在上下文中时可复用，字段有疑问时查相关 Schema 节点。',
        '换批次、上下文缺失或规则不一致时重新读取；publication-schema.json 仅在相关报错或明确需要时查阅。',
        '以 task.company 为唯一研究对象。按 README.md 的操作流程完成本公司的研究结果。',
        '同批只复用规则；每家公司仍按下文检查关键入口、补查重要缺口，并在现有 quality 字段简记实际结果。',
        '表头的中英文名、分类和 Logo URL 由用户提供准确真实的内容，直接采用 input_context 原值，无需搜索核对或附来源，不自行补填或改写；正文事实仍按下文核实。',
        '阅读时同步填写 research_process，公开 JSON 和 HTML 使用同一份过程数据，不另写 Markdown；不要仅为表头创建来源或资料卡。',
        '保留骨架中的核心项、六洲及模板标识；逐项查询后，无法确认的业务内容用字符串 -，填写缺失原因且不造引用。',
        '复制本公司 research-template.json 后填写，结果写到本 task 目录上一级的 research-result.json；不得把公开 JSON 当作研究输入。',
        '任务 ID：' + task['task_id'], '研究截至日：' + task['research_as_of'],
        '动态窗口：' + task['constraints']['window']['start'] + ' 至 ' + task['research_as_of'], '',
        prompt.rstrip(), '', '按上述结束条件完成研究，并将已核实的重要内容对照草稿自检后，直接执行 export-batch，无需另加完整预校验。',
        '读取 errors[] 的 code、path、message，集中局部修正后再次导出；格式错误只查相关字段，事实问题只补查相关资料，不重写全文或重新搜索无关内容。',
        'task_id、input_context、reference、research_as_of 和动态窗口保持本公司任务给定值；generated_on 为实际整理日，骨架不是完成的研究。', ''])
    dump = lambda obj: json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    return {'task.json':dump(task),'research.md':guide,'research-template.json':dump(research_template(task)),
            'research-schema.json':resource_text('schemas','profile.schema.json'),
            'publication-schema.json':resource_text('schemas','publication.schema.json')}
