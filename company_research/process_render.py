"""Render the evidence appendix from the same structured data as the public JSON."""

from . import __version__
from .source_policy import SOURCE_GROUPS, SOURCE_GROUP_LABELS, SOURCE_TYPE_LABELS


def render_process(profile, text, link, citations):
    process = profile['research_process']
    sources = {source['id']: (i, source) for i, source in enumerate(profile['sources'], 1)}

    def table(headers, rows):
        if not rows:
            return '<p>-</p>'
        return ('<div class="process-table-wrap"><table><thead><tr>'
                + ''.join('<th scope="col">' + text(h) + '</th>' for h in headers)
                + '</tr></thead><tbody>'
                + ''.join('<tr>' + ''.join('<td>' + cell + '</td>' for cell in row) + '</tr>' for row in rows)
                + '</tbody></table></div>')

    def group(title, body):
        return '<section class="process-group"><h2>' + text(title) + '</h2>' + body + '</section>'

    context = profile['input_context']
    window = profile['window']
    info = [
        ('研究对象', profile['entity']['name_zh'] + ' · ' + profile['entity']['scope']),
        ('用户指定官网', context['official_website']),
        ('研究截至日', profile['research_as_of']),
        ('动态窗口', window['start'] + ' — ' + window['end']),
        ('整理日期', profile['generated_on']),
        ('补充材料', '已使用' if any(s['type'] == 'supplementary' for s in profile['sources']) else '未使用'),
    ]
    body = group('调研信息', '<dl class="process-info">' + ''.join(
        '<div><dt>' + text(k) + '</dt><dd>' + text(v) + '</dd></div>' for k, v in info) + '</dl>')
    body += group('资料要点索引', table(('主题', '已取得的资料与口径', '主要来源'), [
        (text(row['topic']), text(row['text']), citations(row['source_ids'])) for row in process['summary']]))

    cards = {label: [] for label in SOURCE_GROUPS}
    for note in process['source_notes']:
        number, source = sources[note['source_id']]
        metadata = ('来源编号：' + text(source['id']) + ' · 分类：' + text(SOURCE_GROUP_LABELS[source['type']])
            + ' · 类型：' + text(SOURCE_TYPE_LABELS[source['type']])
            + ' · 发布日期：' + text(source.get('published_at') or '-')
            + ' · 读取日期：' + text(source['accessed_on']))
        content = '<p class="process-source-meta">' + metadata + '</p>'
        if source['type'] != 'supplementary':
            content += link(source['url'], '原始链接')
        if source.get('evidence_pages'):
            content += '<p>报告页码：' + text('、'.join(str(n) for n in source['evidence_pages'])) + '</p>'
        content += '<h4>文本定位</h4><p>' + text(note['locator']) + '</p>'
        content += '<h4>原文短摘录</h4>'
        if note['excerpts']:
            content += ''.join('<blockquote>' + text(quote) + '</blockquote>' for quote in note['excerpts'])
        else:
            content += '<p>' + text(note.get('excerpt_note') or '补充资料原文不公开。') + '</p>'
        content += '<h4>中文整理</h4><p>' + text(note['summary']) + '</p>'
        content += '<h4>使用限制</h4><p>' + text(note['limitations']) + '</p>'
        cards[SOURCE_GROUP_LABELS[source['type']]].append('<details class="process-source" id="process-source-' + str(number) + '"><summary>'
                     + text('[' + str(number) + '] ' + source['title']) + '</summary><div class="process-source-body">'
                     + content + '</div></details>')
    body += group('来源资料卡', ''.join(
        '<section class="process-source-group"><h3>' + text(label) + '</h3>'
        + ''.join(rows) + '</section>' for label, rows in cards.items() if rows))
    body += group('交叉核对与取舍', table(('事项', '差异或问题', '采用与未采用的处理'), [
        (text(row['topic']), text(row['description']), text(row['resolution']) + citations(row['source_ids']))
        for row in process['cross_checks']]))
    labels = {'basic_info': '基本信息与经营情况', 'business': '海外品牌、产品与服务',
              'global_presence': '海外布局', 'developments': '海外动态'}
    coverage = table(('研究内容', '已检查入口', '结果与范围'), [
        (text(labels[row['area']]), text(row['checked']), text(row['findings']) + citations(row['source_ids']))
        for row in process['coverage']])
    coverage += '<h3>剩余缺口与限制</h3>' + table(('事项', '具体缺口或限制'), [
        (text(row['topic']), text(row['description']) + citations(row['source_ids'])) for row in process['limitations']])
    coverage += '<h3>未能读取的来源</h3>' + table(('链接与尝试日期', '失败情况', '替代或处理方式'), [
        (link(row['url'], row['url']) + '<small>' + text(row['attempted_on']) + '</small>',
         text(row['reason']), text(row['handling'])) for row in process['failed_sources']])
    body += group('覆盖与剩余缺口', coverage)
    return '<section class="process-body" id="research-process">' + body + '</section>'


def render_process_html(document):
    from importlib.resources import files
    from .html_render import _text, _link
    numbers = {source['id']: i for i, source in enumerate(document['sources'], 1)}
    def citations(ids):
        return '<sup class="citations">' + ' '.join(
            f'<a href="#process-source-{numbers[sid]}">[{numbers[sid]}]</a>' for sid in ids) + '</sup>' if ids else ''
    name = document['input_context']['name_zh'] or document['input_context']['name_en']
    css = files('company_research').joinpath('assets', 'profile.css').read_text('utf-8')
    body = render_process(document, _text, _link, citations)
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="generator" content="company-research-toolkit/' + _text(__version__) + '">'
            '<title>' + _text(name + '｜调研过程') + '</title><style>' + css + '</style></head>'
            '<body><main class="container"><div class="company-hero"><h1>' + _text(name)
            + ' · 调研过程</h1></div>' + body + '</main><script>'
            'function reveal(){const id=decodeURIComponent(location.hash.slice(1));'
            'const el=document.getElementById(id);if(el){if(el.tagName==="DETAILS")el.open=true;el.scrollIntoView();}}'
            'window.addEventListener("hashchange",reveal);document.addEventListener("click",e=>{'
            'const link=e.target.closest("a");'
            'if(link&&(link.getAttribute("href")||"").startsWith("#"))setTimeout(reveal,0);});if(location.hash)reveal();'
            '</script></body></html>')
