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
            'research_as_of':task['research_as_of'],'language':'en','status':'partial',
            'input_context':deepcopy(task['company']),'reference':deepcopy(task['reference']),
            'entity':{'name_zh':task['company']['name_en'] or task['company']['name_zh'],'scope':'','source_ids':[]},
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
    guide = '\n'.join(['# Company research task', '',
        'Read this company task.json, research-template.json and process-template.json. Use task.company; never carry another company\'s facts across records.',
        'Shared prompt relative to the batch: ' + prompt_path,
        'Prompt SHA256: ' + prompt_revision,
        'Confirm this reference and hash against batch.json. Read the shared English prompt once per version; reuse it while still in context.',
        'Read research-schema.json and process-schema.json on first use, then only relevant nodes. Fill ../research-result.json and ../research-process.json.',
        'Keep task_id, input_context, reference, research_as_of, report_template and the window unchanged. generated_on is the actual preparation date.',
        'Save a draft, then complete the focused business/case review in prompt section 4, including partial reports. Do not export before this review. Commands are in README.md.',
        'Task ID: ' + task['task_id'], 'Research cutoff: ' + task['research_as_of'],
        'Development window: ' + task['constraints']['window']['start'] + ' to ' + task['research_as_of'], ''])
    dump = lambda obj: json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    return {'task.json':dump(task),'research.md':guide,'research-template.json':dump(research_template(task)),
            'process-template.json':dump(process_template(task)),
            'research-schema.json':resource_text('schemas','profile.schema.json'),
            'process-schema.json':resource_text('schemas','process.schema.json'),
            'publication-schema.json':resource_text('schemas','publication.schema.json')}
